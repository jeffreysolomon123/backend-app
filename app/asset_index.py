"""Searchable index of third-party SVG assets (Iconify, Bioicons, Wikimedia Commons, manual_sources).
SQLite (metadata + FTS5 keyword search) + a local static embedding model (model2vec) for semantic search."""
import json
import re
import sqlite3
import threading
from pathlib import Path

import numpy as np

from . import config

DB = config.ASSET_INDEX_DIR / "index.sqlite"
EMB = config.ASSET_INDEX_DIR / "embeddings.npy"
EMB_IDS = config.ASSET_INDEX_DIR / "embedding_ids.npy"
THUMBS = config.ASSET_INDEX_DIR / "thumbs"

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets(
  id INTEGER PRIMARY KEY, uid TEXT UNIQUE, source TEXT, title TEXT, tags TEXT, license TEXT, author TEXT,
  url TEXT, path TEXT, svg TEXT, thumb TEXT, width REAL, height REAL, colors INTEGER, shapes INTEGER,
  bytes INTEGER, parts TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(title, tags, content='assets', content_rowid='id');
"""


# ---------------- licences ----------------
def norm_license(s: str) -> str:
    """Normalise licence strings from the different sources to SPDX-like ids."""
    x = (s or "").strip().lower().replace("_", "-")
    if not x:
        return "unknown"
    if "public domain" in x or x in ("pd", "pdm", "cc-pd") or x.startswith("pd-"):
        return "PD"
    if "cc0" in x or x in ("cc-0", "cc-zero"):
        return "CC0-1.0"
    m = re.search(r"cc[\s-]*by((?:[\s-]*(?:sa|nc|nd))*)[\s-]*(\d(?:\.\d)?)?", x)
    if m:
        mods = "".join("-" + t.upper() for t in re.findall(r"sa|nc|nd", m.group(1)))
        ver = m.group(2) or "4.0"
        if "." not in ver:
            ver += ".0"
        return f"CC-BY{mods}-{ver}"
    for k, v in (("apache", "Apache-2.0"), ("mit", "MIT"), ("isc", "ISC"), ("ofl", "OFL-1.1"), ("bsd", "BSD"),
                 ("unlicense", "Unlicense"), ("gfdl", "GFDL"), ("gpl", "GPL"), ("attribution", "Attribution")):
        if re.search(rf"\b{k}", x):
            return v
    return s.strip()


def license_ok(lic: str) -> bool:
    if lic in config.PERMISSIVE:
        return True
    if lic.startswith("CC-BY"):
        if "-NC" in lic or "-ND" in lic:
            return False
        if "-SA" in lic:
            return config.ALLOW_SHARE_ALIKE
        return True
    return False


def needs_credit(lic: str) -> bool:
    return lic not in ("CC0-1.0", "PD", "Unlicense")


# ---------------- svg stats ----------------
SHAPE_RE = re.compile(r"<(path|rect|circle|ellipse|polygon|polyline|line)\b")
COLOR_RE = re.compile(r"(?:fill|stroke|stop-color)\s*[:=]\s*[\"']?\s*(#[0-9a-fA-F]{3,8}|rgba?\([^)]*\)|[a-zA-Z]+)")
JUNK_ID = re.compile(r"^(path|g|svg|rect|circle|ellipse|layer|defs|clippath|lineargradient|radialgradient|use|text|tspan|"
                     r"stop|mask|filter|polygon|polyline|line|image|metadata|namedview|surface|shape|group|object|a)[-_]?\d*$", re.I)


def svg_stats(svg: str) -> dict:
    cols = {c.lower() for c in COLOR_RE.findall(svg) if c.lower() not in ("none", "transparent", "inherit", "url")}
    vb = re.search(r"viewBox=[\"']\s*([-\d.eE]+)[\s,]+([-\d.eE]+)[\s,]+([\d.eE]+)[\s,]+([\d.eE]+)", svg)
    if vb:
        w, h = float(vb.group(3)), float(vb.group(4))
    else:
        mw = re.search(r"<svg[^>]*\swidth=[\"']([\d.]+)", svg)
        mh = re.search(r"<svg[^>]*\sheight=[\"']([\d.]+)", svg)
        w, h = (float(mw.group(1)) if mw else 0), (float(mh.group(1)) if mh else 0)
    return {"colors": len(cols), "shapes": len(SHAPE_RE.findall(svg)), "bytes": len(svg.encode()), "width": w, "height": h,
            "parts": part_names(svg)}


def part_names(svg: str, limit: int = 40) -> list[str]:
    """Meaningful element ids / labels inside an SVG (usable as animatable parts)."""
    out = []
    for m in re.finditer(r"\s(?:id|inkscape:label|data-label|data-part)=[\"']([^\"']+)[\"']", svg):
        n = m.group(1).strip()
        if len(n) < 3 or JUNK_ID.match(n) or re.fullmatch(r"[\w-]*\d{3,}[\w-]*", n) or n in out:
            continue
        out.append(n)
        if len(out) >= limit:
            break
    return out


# ---------------- embeddings ----------------
_model = None
_lock = threading.Lock()


def embed(texts: list[str]) -> np.ndarray:
    global _model
    with _lock:
        if _model is None:
            from model2vec import StaticModel
            _model = StaticModel.from_pretrained(config.EMBED_MODEL)
    e = _model.encode(texts, show_progress_bar=False).astype(np.float32)
    e /= np.linalg.norm(e, axis=1, keepdims=True) + 1e-8
    return e


def doc_text(title: str, tags: str) -> str:
    return f"{title}. {tags}"


# ---------------- index ----------------
def connect() -> sqlite3.Connection:
    config.ASSET_INDEX_DIR.mkdir(exist_ok=True)
    c = sqlite3.connect(DB, check_same_thread=False, timeout=60)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def exists() -> bool:
    return DB.exists() and EMB.exists()


class Index:
    def __init__(self, sources: list[str] | None = None):
        """sources: restrict every search to these sources (default: config.ASSET_SOURCES; empty = all).
        An entry is a whole source ("bioicons", "wikimedia") or one Iconify set ("iconify:fluent-emoji-flat")."""
        self.db = connect()
        self.emb = np.load(EMB).astype(np.float32) if EMB.exists() else None
        self.emb_ids = np.load(EMB_IDS) if EMB_IDS.exists() else None
        self.lock = threading.Lock()
        self.sources = [x for x in (config.ASSET_SOURCES if sources is None else sources) if x]
        self.allowed_ids = None
        if self.sources:
            where, args = self._where()
            self.allowed_ids = {r[0] for r in self.db.execute(f"SELECT id FROM assets WHERE {where}", args)}
            if self.emb is not None:   # restrict the embedding matrix itself so filtered sources never crowd the pool
                keep = np.isin(self.emb_ids, np.fromiter(self.allowed_ids, dtype=np.int64, count=len(self.allowed_ids)))
                self.emb, self.emb_ids = self.emb[keep], self.emb_ids[keep]

    def _where(self) -> tuple[str, list]:
        """SQL condition on the assets table for self.sources."""
        whole = [s for s in self.sources if ":" not in s]
        sets = [s for s in self.sources if ":" in s]
        parts, args = [], []
        if whole:
            parts.append(f"source IN ({','.join('?' * len(whole))})")
            args += whole
        for s in sets:                       # uid of an Iconify icon is "iconify:<set>:<name>"
            parts.append("uid LIKE ?")
            args.append(s.rstrip(":") + ":%")
        return "(" + " OR ".join(parts) + ")", args

    def priority(self, row: dict) -> int:
        """Position of the row's source in self.sources (earlier = preferred)."""
        for i, s in enumerate(self.sources):
            if (":" in s and row["uid"].startswith(s.rstrip(":") + ":")) or row["source"] == s:
                return i
        return len(self.sources)

    def count(self) -> dict:
        return {r[0]: r[1] for r in self.db.execute("SELECT source, COUNT(*) FROM assets GROUP BY source")}

    def get(self, aid: int) -> dict:
        with self.lock:
            r = self.db.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()
        return dict(r) if r else None

    def svg(self, row: dict) -> str:
        if row.get("svg"):
            return row["svg"]
        return (config.ASSET_INDEX_DIR / row["path"]).read_text(encoding="utf-8", errors="replace")

    def title_search(self, stems: list[str], k: int = 10) -> list[dict]:
        """Assets whose TITLE contains every stem as a word prefix (e.g. "mitochondr" -> mitochondria, mitochondrium).
        Shortest titles first, so an icon named exactly after the object beats "mitochondria grey" etc."""
        stems = [s for s in stems if re.fullmatch(r"[a-z0-9]{3,}", s)]
        if not stems:
            return []
        q = " AND ".join(f'title : "{s}"*' for s in stems)
        src_sql, args = "", [q]
        if self.sources:
            where, wargs = self._where()
            src_sql = f" AND rowid IN (SELECT id FROM assets WHERE {where})"
            args += wargs
        with self.lock:
            ids = [r[0] for r in self.db.execute(f"SELECT rowid FROM fts WHERE fts MATCH ?{src_sql} LIMIT 200", args).fetchall()]
        out = []
        for aid in ids:
            row = self.get(aid)
            if row and license_ok(row["license"]) and (self.allowed_ids is None or aid in self.allowed_ids):
                out.append(row)
        out.sort(key=lambda r: (len(re.findall(r"[a-z]+", (r["title"] or "").lower())), self.priority(r), r["title"] or ""))
        return out[:k]

    def search(self, query: str, k: int = 10, pool: int = 60) -> list[dict]:
        """Hybrid search: FTS5 bm25 + embedding cosine, merged with reciprocal-rank fusion."""
        ranks: dict[int, float] = {}
        words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
        if words:
            q = " OR ".join(f'"{w}"*' for w in words)
            src_sql, args = "", [q]
            if self.sources:
                where, wargs = self._where()
                src_sql = f" AND rowid IN (SELECT id FROM assets WHERE {where})"
                args += wargs
            with self.lock:
                rows = self.db.execute(f"SELECT rowid FROM fts WHERE fts MATCH ?{src_sql} ORDER BY bm25(fts, 3.0, 1.0) LIMIT ?",
                                       (*args, pool)).fetchall()
            for i, r in enumerate(rows):
                ranks[r[0]] = ranks.get(r[0], 0) + 1 / (60 + i)
        sim = {}
        if self.emb is not None and len(self.emb):
            qv = embed([query])[0]
            s = self.emb @ qv
            top = np.argpartition(-s, min(pool, len(s) - 1))[:pool] if len(s) > 1 else np.arange(len(s))
            top = top[np.argsort(-s[top])]
            for i, j in enumerate(top):
                aid = int(self.emb_ids[j])
                sim[aid] = float(s[j])
                ranks[aid] = ranks.get(aid, 0) + 1 / (60 + i)
        out = []
        for aid, sc in sorted(ranks.items(), key=lambda x: -x[1]):
            row = self.get(aid)
            if not row or not license_ok(row["license"]) or (self.allowed_ids is not None and aid not in self.allowed_ids):
                continue
            row["score"] = round(sc, 5)
            row["cosine"] = round(sim.get(aid, 0.0), 3)
            out.append(row)
            if len(out) >= k:
                break
        return out


async def render_thumbs(page, index: "Index", rows: list[dict], size: int = 128) -> int:
    """Render PNG thumbnails for rows lacking one (Iconify thumbnails are made lazily, on first use)."""
    import asyncio
    import base64
    THUMBS.mkdir(parents=True, exist_ok=True)
    await page.set_viewport_size({"width": size, "height": size})
    n = 0
    for row in rows:
        if row.get("thumb") and (config.ASSET_INDEX_DIR / row["thumb"]).exists():
            continue
        try:
            svg = index.svg(row)
        except Exception:
            continue
        b64 = base64.b64encode(svg.encode()).decode()
        await page.set_content(f'<html><body style="margin:0;background:#f4f6fb"><img src="data:image/svg+xml;base64,{b64}" '
                               f'style="width:{size}px;height:{size}px;object-fit:contain"></body></html>')
        try:
            await page.wait_for_function("document.images[0].complete", timeout=5000)
        except Exception:
            pass
        import hashlib
        rel = f"thumbs/{hashlib.sha1(row['uid'].encode()).hexdigest()[:16]}.png"
        await page.screenshot(path=str(config.ASSET_INDEX_DIR / rel))
        def _save(rel=rel, aid=row["id"]):
            try:
                with index.lock:
                    index.db.execute("UPDATE assets SET thumb=? WHERE id=?", (rel, aid))
                    index.db.commit()
            except sqlite3.OperationalError:
                pass   # index busy (e.g. a rebuild is running); the PNG is still on disk
        await asyncio.to_thread(_save)   # sqlite may wait on a lock: never block the event loop
        row["thumb"] = rel
        n += 1
    return n
