"""Build / refresh the third-party asset index.

    python -m app.build_index                         # all sources
    python -m app.build_index --sources manual        # just re-scan manual_sources/
    python -m app.build_index --sources wikimedia --max-per-category 40

Sources: iconify (permissive sets from github.com/iconify/icon-sets), bioicons (git clone of duerrsimon/bioicons),
togotv (DBCLS TogoTV picture gallery, CC BY 4.0, dbarchive.biosciencedbc.jp/data/togo-pic),
wikimedia (Commons STEM categories, polite + rate-limited), manual (manual_sources/*.svg + sidecar .json).
Re-runnable: rows are upserted by uid (ids and thumbnails stay stable) and rows that disappeared from a source are removed."""
import argparse
import asyncio
import hashlib
import html
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import urllib.error
import urllib.parse
import urllib.request

import numpy as np

from . import config
from .asset_index import (EMB, EMB_IDS, THUMBS, Index, connect, doc_text, embed, license_ok, norm_license,
                          render_thumbs, svg_stats)

D = config.ASSET_INDEX_DIR
CACHE = D / "cache"
ICONIFY_RAW = "https://raw.githubusercontent.com/iconify/icon-sets/master"
ICONIFY_SKIP_CATEGORIES = {"Archive / Unmaintained", "Logos", "Programming", "Flags", "Apps", "Holiday / Seasonal", "Location"}
COMMONS_API = "https://commons.wikimedia.org/w/api.php"

class _Resp:
    def __init__(self, content: bytes):
        self.content = content

    def json(self):
        return json.loads(self.content.decode("utf-8"))


def get(url, params=None, delay=0.0, tries=8):
    """GET with polite pacing and Retry-After handling (Wikimedia rate-limits anonymous clients)."""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": config.HTTP_USER_AGENT})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
            if delay:
                time.sleep(delay)
            return _Resp(body)
        except urllib.error.HTTPError as e:
            if e.code in (429, 503):
                wait = float(e.headers.get("retry-after") or 30)
                print(f"    rate limited ({e.code}); waiting {wait:.0f}s", flush=True)
                time.sleep(wait + 1)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            print(f"    network error {e!r}; retrying", flush=True)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"giving up on {url}")


def uid_hash(uid: str) -> str:
    return hashlib.sha1(uid.encode()).hexdigest()[:16]


# ---------------- sources ----------------
def src_iconify():
    CACHE.mkdir(parents=True, exist_ok=True)
    cf = CACHE / "iconify_collections.json"
    if not cf.exists():
        cf.write_bytes(get(f"{ICONIFY_RAW}/collections.json").content)
    colls = json.loads(cf.read_text(encoding="utf-8"))
    chosen = []
    for prefix, info in colls.items():
        lic = norm_license(info.get("license", {}).get("spdx") or info.get("license", {}).get("title", ""))
        cat = info.get("category") or ""
        if not license_ok(lic) or cat in ICONIFY_SKIP_CATEGORIES or any(prefix.startswith(p) for p in config.ICONIFY_EXCLUDE_PREFIXES):
            continue
        if cat in config.ICONIFY_CATEGORIES or (info.get("palette") and cat not in ICONIFY_SKIP_CATEGORIES):
            chosen.append((prefix, info, lic))
    print(f"  iconify: {len(chosen)} sets selected: {', '.join(p for p, _, _ in chosen)}", flush=True)
    for prefix, info, lic in chosen:
        f = CACHE / "iconify" / f"{prefix}.json"
        f.parent.mkdir(exist_ok=True)
        if not f.exists():
            f.write_bytes(get(f"{ICONIFY_RAW}/json/{prefix}.json").content)
        data = json.loads(f.read_text(encoding="utf-8"))
        cat_of = {}
        for c, names in (data.get("categories") or {}).items():
            for n in names:
                cat_of.setdefault(n, []).append(c)
        dw, dh = data.get("width", 16), data.get("height", 16)
        author = (info.get("author") or {}).get("name", "")
        for name, ic in data.get("icons", {}).items():
            if ic.get("hidden"):
                continue
            w, h = ic.get("width", dw), ic.get("height", dh)
            svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{ic.get("left", 0)} {ic.get("top", 0)} {w} {h}">{ic["body"]}</svg>'
            yield {"uid": f"iconify:{prefix}:{name}", "source": "iconify", "title": name.replace("-", " "),
                   "tags": " ".join([info.get("name", prefix), cat_of and " ".join(cat_of.get(name, [])) or "", info.get("category", "")]),
                   "license": lic, "author": author, "url": f"https://icon-sets.iconify.design/{prefix}/{name}/", "path": None, "svg": svg}


def src_bioicons():
    repo = D / "src_bioicons"
    if not repo.exists():
        subprocess.run(["git", "clone", "-q", "--depth", "1", "https://github.com/duerrsimon/bioicons", str(repo)], check=True)
    else:
        subprocess.run(["git", "-C", str(repo), "pull", "-q", "--ff-only"], check=False)
    base = repo / "static" / "icons"
    authors = json.loads((base / "authors.json").read_text(encoding="utf-8"))
    for f in sorted(base.rglob("*.svg")):
        parts = f.relative_to(base).parts
        if len(parts) != 4:
            continue
        lic_dir, cat, author, name = parts[0], parts[1], parts[2], f.stem
        lic = norm_license(lic_dir)
        if not license_ok(lic):
            continue
        a = author.replace("_", " ")
        yield {"uid": f"bioicons:{'/'.join(parts)}", "source": "bioicons", "title": name.replace("_", " ").replace("-", " "),
               "tags": f"{cat.replace('_', ' ').replace('-', ' ')} biology science", "license": lic, "author": a,
               "url": authors.get(a) or authors.get(author) or "https://bioicons.com", "path": str(f.relative_to(D)).replace("\\", "/"), "svg": None}


def _commons(params, delay=1.0):
    p = {"format": "json", "formatversion": 2, "maxlag": 5, **params}
    return get(COMMONS_API, p, delay=delay).json()


def _members(cat: str, limit: int) -> tuple[list[str], list[str]]:
    files, subcats, cont = [], [], {}
    while len(files) < limit:
        r = _commons({"action": "query", "list": "categorymembers", "cmtitle": f"Category:{cat}", "cmtype": "file|subcat",
                      "cmlimit": 500, **cont})
        for m in r.get("query", {}).get("categorymembers", []):
            if m["ns"] == 14:
                subcats.append(m["title"].split(":", 1)[1])
            elif m["title"].lower().endswith(".svg"):
                files.append(m["title"])
        if "continue" not in r:
            break
        cont = r["continue"]
    return files[:limit], subcats


def src_wikimedia(max_per_cat: int):
    out_dir = D / "files" / "wikimedia"
    out_dir.mkdir(parents=True, exist_ok=True)
    THUMBS.mkdir(parents=True, exist_ok=True)
    seen = set()
    for cat in config.WIKIMEDIA_CATEGORIES:
        files, subs = _members(cat, max_per_cat)
        for sc in subs[:8]:
            if len(files) >= max_per_cat:
                break
            more, _ = _members(sc, max_per_cat - len(files))
            files += more
        files = [f for f in dict.fromkeys(files) if f not in seen][:max_per_cat]
        print(f"  wikimedia: Category:{cat}: {len(files)} svg files", flush=True)
        if not files:
            continue
        for i in range(0, len(files), 50):
            r = _commons({"action": "query", "prop": "imageinfo", "titles": "|".join(files[i:i + 50]), "iiprop": "url|size|extmetadata",
                          "iiurlwidth": 256, "iiextmetadatafilter": "LicenseShortName|Artist|ImageDescription|Categories|ObjectName"})
            for pg in r.get("query", {}).get("pages", []):
                title = pg.get("title")
                ii = (pg.get("imageinfo") or [{}])[0]
                if not ii or title in seen:
                    continue
                seen.add(title)
                meta = ii.get("extmetadata", {})
                lic = norm_license(meta.get("LicenseShortName", {}).get("value", ""))
                if not license_ok(lic) or ii.get("size", 0) > config.WIKIMEDIA_MAX_BYTES:
                    continue
                uid = f"wikimedia:{title}"
                hsh = uid_hash(uid)
                svg_path = out_dir / f"{hsh}.svg"
                if not svg_path.exists():
                    try:
                        svg_path.write_bytes(get(ii["url"], delay=0.5).content)
                    except Exception as e:
                        print(f"    skip {title}: {e}", flush=True)
                        continue
                thumb = THUMBS / f"{hsh}.png"
                if not thumb.exists() and ii.get("thumburl"):
                    try:
                        thumb.write_bytes(get(ii["thumburl"], delay=0.3).content)
                    except Exception:
                        pass
                strip = lambda v: html.unescape(re.sub(r"<[^>]+>", " ", v or "")).strip()
                desc = strip(meta.get("ImageDescription", {}).get("value", ""))[:300]
                cats = meta.get("Categories", {}).get("value", "").replace("|", " ")
                yield {"uid": uid, "source": "wikimedia", "title": re.sub(r"\.svg$", "", title.split(":", 1)[1], flags=re.I).replace("_", " "),
                       "tags": f"{cat} {cats} {desc}"[:800], "license": lic, "author": re.sub(r"\s+", " ", strip(meta.get("Artist", {}).get("value", "")))[:200],
                       "url": ii.get("descriptionurl") or ii["url"], "path": str(svg_path.relative_to(D)).replace("\\", "/"), "svg": None,
                       "thumb": str(thumb.relative_to(D)).replace("\\", "/") if thumb.exists() else None}


TOGO_BASE = "https://dbarchive.biosciencedbc.jp/data/togo-pic/image/"
TOGO_CREDIT = "© 2016 DBCLS TogoTV / CC-BY-4.0"   # attribution wording required by the licensor


def src_togotv():
    """DBCLS TogoTV picture gallery (life-science illustrations, CC BY 4.0). Metadata from the 2018 master CSV;
    pictures added later are titled from their file names."""
    import csv
    import io
    out_dir = D / "files" / "togotv"
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {}
    try:
        raw = get(TOGO_BASE + "20180926_togopic_masterfile.csv").content.decode("utf-8-sig")
        for r in csv.DictReader(io.StringIO(raw)):
            if r.get("original_svg"):
                meta[r["original_svg"]] = r
    except Exception as e:
        print(f"  togotv: master CSV unavailable ({e}); titles from file names", flush=True)
    listing = get(TOGO_BASE).content.decode("utf-8", "replace")
    files = sorted(set(re.findall(r'href="([^"?/]+\.svg)"', listing)))
    print(f"  togotv: {len(files)} svg files ({len(meta)} with catalogue metadata)", flush=True)
    for name in files:
        f = out_dir / name
        if not f.exists():
            try:
                data = get(TOGO_BASE + name, delay=0.2).content   # listing hrefs are already URL-encoded
            except Exception as e:
                print(f"    skip {name}: {e}", flush=True)
                continue
            if len(data) > config.WIKIMEDIA_MAX_BYTES:
                continue
            f.write_bytes(data)
        if f.stat().st_size > config.WIKIMEDIA_MAX_BYTES:
            continue
        m = meta.get(name) or meta.get(urllib.parse.unquote(name)) or {}
        stem = re.sub(r"^\d{6}_", "", urllib.parse.unquote(name)[:-4]).strip()
        title = (m.get("title_en") or stem.replace("_", " ").replace("-", " ")).strip()
        sci = m.get("scientific_name") if m.get("scientific_name") not in (None, "", "-") else ""
        doi = m.get("doi") or ""
        yield {"uid": f"togotv:{name}", "source": "togotv", "title": title,
               "tags": f"{stem.replace('_', ' ')} {sci} life science biology laboratory DBCLS TogoTV",
               "license": "CC-BY-4.0", "author": m.get("Designed_by") or "DBCLS TogoTV",
               "url": f"https://doi.org/10.7875/{doi}" if doi else TOGO_BASE + name,
               "path": str(f.relative_to(D)).replace("\\", "/"), "svg": None}


def src_manual():
    base = config.MANUAL_SOURCES_DIR
    base.mkdir(exist_ok=True)
    for f in sorted(base.rglob("*.svg")):
        side = f.with_suffix(".json")
        if not side.exists():
            print(f"  manual: {f.name} has no sidecar .json (title/tags/license/author/url); skipped", flush=True)
            continue
        m = json.loads(side.read_text(encoding="utf-8"))
        lic = norm_license(m.get("license", ""))
        if not license_ok(lic) and not m.get("license_override"):
            print(f"  manual: {f.name} licence {m.get('license')!r} not permitted; skipped (set \"license_override\": true if you hold rights)", flush=True)
            continue
        yield {"uid": f"manual:{f.relative_to(base).as_posix()}", "source": "manual", "title": m.get("title") or f.stem,
               "tags": " ".join(m.get("tags", [])) if isinstance(m.get("tags"), list) else str(m.get("tags", "")),
               "license": lic, "author": m.get("author", ""), "url": m.get("url", ""), "path": None,
               "svg": f.read_text(encoding="utf-8", errors="replace")}


# ---------------- build ----------------
def upsert(db, source: str, rows) -> int:
    seen, n = [], 0
    for r in rows:
        svg = r["svg"] if r["svg"] is not None else (D / r["path"]).read_text(encoding="utf-8", errors="replace")
        st = svg_stats(svg)
        db.execute("""INSERT INTO assets(uid,source,title,tags,license,author,url,path,svg,thumb,width,height,colors,shapes,bytes,parts)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                      ON CONFLICT(uid) DO UPDATE SET title=excluded.title, tags=excluded.tags, license=excluded.license,
                      author=excluded.author, url=excluded.url, path=excluded.path, svg=excluded.svg,
                      thumb=COALESCE(excluded.thumb, assets.thumb), width=excluded.width, height=excluded.height,
                      colors=excluded.colors, shapes=excluded.shapes, bytes=excluded.bytes, parts=excluded.parts""",
                   (r["uid"], source, r["title"], r["tags"], r["license"], r["author"], r["url"], r["path"], r["svg"], r.get("thumb"),
                    st["width"], st["height"], st["colors"], st["shapes"], st["bytes"], json.dumps(st["parts"])))
        seen.append(r["uid"])
        n += 1
        if n % 25 == 0:          # short transactions: never hold the write lock while waiting on the network
            db.commit()
        if n % 5000 == 0:
            print(f"    {source}: {n} rows", flush=True)
    db.execute("CREATE TEMP TABLE IF NOT EXISTS keep(uid TEXT PRIMARY KEY)")
    db.execute("DELETE FROM keep")
    db.executemany("INSERT OR IGNORE INTO keep VALUES(?)", [(u,) for u in seen])
    gone = db.execute("DELETE FROM assets WHERE source=? AND uid NOT IN (SELECT uid FROM keep)", (source,)).rowcount
    db.commit()
    print(f"  {source}: {n} assets indexed ({gone} stale removed)", flush=True)
    return n


def rebuild_search(db):
    db.execute("INSERT INTO fts(fts) VALUES('rebuild')")
    db.commit()
    rows = db.execute("SELECT id, title, tags FROM assets ORDER BY id").fetchall()
    ids = np.array([r[0] for r in rows], dtype=np.int64)
    vecs = []
    for i in range(0, len(rows), 4096):
        vecs.append(embed([doc_text(r[1], r[2] or "") for r in rows[i:i + 4096]]))
    E = np.vstack(vecs).astype(np.float16) if vecs else np.zeros((0, 256), np.float16)
    import os
    for path, arr in ((EMB, E), (EMB_IDS, ids)):          # atomic replace: running jobs never see a half-written file
        tmp = path.with_suffix(".tmp.npy")
        np.save(tmp, arr)
        os.replace(tmp, path)
    print(f"  search index: FTS5 + {E.shape[0]}x{E.shape[1] if E.ndim == 2 else 0} embeddings ({config.EMBED_MODEL})", flush=True)


async def make_thumbs(sources):
    from playwright.async_api import async_playwright
    idx = Index()
    rows = [dict(r) for r in idx.db.execute(f"SELECT * FROM assets WHERE thumb IS NULL AND source IN ({','.join('?' * len(sources))})", sources)]
    if not rows:
        return
    print(f"  thumbnails: rendering {len(rows)}", flush=True)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        page = await b.new_page()
        n = await render_thumbs(page, idx, rows)
        await b.close()
    print(f"  thumbnails: {n} rendered", flush=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", default="iconify,bioicons,togotv,wikimedia,manual")
    ap.add_argument("--max-per-category", type=int, default=config.WIKIMEDIA_MAX_PER_CATEGORY)
    ap.add_argument("--no-thumbs", action="store_true")
    a = ap.parse_args()
    srcs = [s.strip() for s in a.sources.split(",") if s.strip()]
    t0 = time.time()
    db = connect()
    print(f"asset index at {D} | share-alike allowed: {config.ALLOW_SHARE_ALIKE}", flush=True)
    for s in srcs:
        gen = {"iconify": src_iconify, "bioicons": src_bioicons, "togotv": src_togotv, "manual": src_manual,
               "wikimedia": lambda: src_wikimedia(a.max_per_category)}[s]
        try:
            upsert(db, s, gen())
        except Exception as e:
            db.commit()
            print(f"  {s}: FAILED ({e!r}); keeping previously indexed rows", flush=True)
    rebuild_search(db)
    db.close()
    if not a.no_thumbs:
        asyncio.run(make_thumbs([s for s in ("bioicons", "togotv", "manual") if s in srcs]))
    idx = Index()
    print(f"done in {time.time() - t0:.0f}s: {idx.count()}", flush=True)


if __name__ == "__main__":
    main()
