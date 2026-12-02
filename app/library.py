"""ASSET_MODE=library_only: physical objects come from the external SVG libraries (Iconify, Bioicons, TogoTV,
Wikimedia, manual_sources; limited by ASSET_SOURCES); scene code only draws the abstract parts around them.
If no usable picture exists for an object, that object is drawn in code (logged in qa/library_assets.json).

prepare(): before a scene is written: list its physical objects -> search -> DeepSeek picks (or none_good) ->
restyle() -> hand the pictures to the scene writer as mandatory h.asset(...) slugs.
gate(): during validation: offered pictures must be used, and library objects must not be hand-drawn."""
import asyncio
import hashlib
import json
import re

from . import config, llm
from .asset_index import Index, needs_credit
from .lint import lint_svg
from .restyle import restyle

DISPLAY_PX = 320       # assumed on-screen size of a placed picture (used to normalise stroke widths)


def _prompt(n):
    return (config.PROMPTS_DIR / n).read_text(encoding="utf-8")


VIEW_WORDS = {"the", "and", "with", "for", "cross", "section", "sectional", "cutaway", "cut", "view", "diagram", "illustration",
              "icon", "drawing", "picture", "simple", "outside", "outer", "side", "front", "top", "shaped", "detailed"}


def _stem(w: str) -> str:
    for suf in ("ions", "ion", "ium", "ia", "um", "es", "s", "a"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[:-len(suf)]
    return w


def _core(text: str) -> list[str]:
    """Content-word stems: 'mitochondrion cross-section' -> ['mitochondr']; 'mitochondria' -> ['mitochondr']."""
    out = []
    for w in re.findall(r"[a-z]+", (text or "").lower()):
        if len(w) > 2 and w not in VIEW_WORDS and _stem(w) not in out:
            out.append(_stem(w))
    return out


def _title_match(name: str, row: dict) -> int:
    """2 = the title names exactly this object (ignoring view words); 1 = the title contains it; 0 = no."""
    n, t = set(_core(name)), set(_core(row.get("title")))
    if not n or not t:
        return 0
    if n == t:
        return 2
    return 1 if n <= t else 0


def _candidates(ix: Index, o: dict, k: int = 8) -> list[dict]:
    """Assets named after the object first (like typing the object into bioicons.com), then the semantic search."""
    named = ix.title_search(_core(o["name"]), k)
    rows = ix.search(f"{o.get('query') or o['name']} {o['name']}", k)
    seen, out = set(), []
    for r in sorted(named, key=lambda r: -_title_match(o["name"], r)) + rows:
        if r["uid"] not in seen:
            seen.add(r["uid"])
            out.append(r)
    return out[:k]


def _choice(p: dict, n: int):
    ch = p.get("choice")
    if isinstance(ch, str) and ch.strip().isdigit():
        ch = int(ch.strip())
    return ch if isinstance(ch, int) and 1 <= ch <= n else None


def _slug(row) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (row["title"] or "asset").lower()).strip("-")[:28] or "asset"
    return f"lib-{base}-{hashlib.sha1(row['uid'].encode()).hexdigest()[:6]}"


async def prepare(spec: dict, sb: dict, ix: Index, log) -> dict:
    sid = spec["id"]
    out = {"assets": {}, "chosen": [], "missing": [], "review": {"scene": sid, "objects": []}}
    beats = "\n".join(f"- {s['text']}  [on screen: {s.get('visual_beat', '')}]" for s in spec.get("sentences", []))
    video_objs = sorted({o for c in sb.get("scenes", []) for o in (c.get("objects") or [])})
    user = (f"Topic: {sb.get('topic')}\nScene: {spec.get('title', '')}\nVisual concept: {spec.get('visual_concept', '')}\n"
            f"Objects named by the planner: {spec.get('objects', [])}\nApparatus used anywhere in this video: {video_objs}\nBeats:\n{beats}")
    try:
        lst = await llm.chat_json(log, f"library.objects.{sid}", [{"role": "system", "content": _prompt("library_objects.md")},
                                                                   {"role": "user", "content": user}], config.MODEL_UPGRADE,
                                  max_tokens=800, temperature=0.1)
    except Exception as e:
        out["review"]["error"] = f"object listing failed: {e}"
        return out
    objs = [o for o in lst.get("objects", []) if o.get("name")][:8]
    if not objs:
        out["prompt"] = ""
        return out
    cands = {}
    for o in objs:
        cands[o["name"]] = await asyncio.to_thread(_candidates, ix, o, 8)
    lines = []
    for o in objs:
        lines.append(f"\nObject: {o['name']} (view: {o.get('view', 'any')})")
        for i, c in enumerate(cands[o["name"]], 1):
            ar = f"{c['width'] / c['height']:.2f}" if c["width"] and c["height"] else "?"
            lines.append(f"  [{i}] \"{c['title']}\" ({c['source']}, {c['license']}) tags: {(c['tags'] or '')[:100]} | colours {c['colors']}, shapes {c['shapes']}, aspect {ar}")
        if not cands[o["name"]]:
            lines.append("  (no candidates)")
    try:
        pick = await llm.chat_json(log, f"library.pick.{sid}", [{"role": "system", "content": _prompt("library_pick.md")},
                                                                 {"role": "user", "content": "\n".join(lines)}], config.MODEL_UPGRADE,
                                   max_tokens=1200, temperature=0.1)
    except Exception as e:
        pick = {"picks": []}
        out["review"]["error"] = f"pick failed: {e}"
    picks = [p for p in pick.get("picks", []) if isinstance(p, dict)]
    norm = lambda s: " ".join(_core(s))
    byname = {norm(p.get("object", "")): p for p in picks}
    for i, o in enumerate(objs):
        p = byname.get(norm(o["name"]))
        if p is None and len(picks) == len(objs):    # names paraphrased by the model: fall back to the order
            p = picks[i]
        p = p or {}
        rows = cands[o["name"]]
        entry = {"object": o["name"], "query": o.get("query"), "view": o.get("view"),
                 "candidates": [{"rank": i + 1, "title": c["title"], "source": c["source"], "license": c["license"], "uid": c["uid"]} for i, c in enumerate(rows)],
                 "reason": p.get("reason", "") if p else "no pick returned for this object"}
        ch = _choice(p, len(rows))
        if ch is not None and ch != 1 and rows and _title_match(o["name"], rows[ch - 1]) == 2 and _title_match(o["name"], rows[0]) == 2:
            # several icons are named after this object (mitochondria, mitochondrium 1, 2…): always take the first one,
            # so every scene of the video shows the same picture of it
            entry["reason"] = f"first exact title match \"{rows[0]['title']}\" used for consistency (picker chose #{ch}: {entry['reason']})"
            ch = 1
        if ch is None and rows and _title_match(o["name"], rows[0]) == 2:
            # the library has an icon named exactly after this object (what you'd get typing it into bioicons.com):
            # use it rather than hand-drawing the object
            ch = 1
            entry["reason"] = f"exact title match \"{rows[0]['title']}\" used (picker said: {entry['reason'] or 'nothing'})"
        if ch is None:
            entry["decision"] = "code (no usable library picture)"
            out["missing"].append(o["name"])
            out["review"]["objects"].append(entry)
            continue
        c = rows[ch - 1]
        slug = _slug(c)
        try:
            src = await asyncio.to_thread(ix.svg, c)
            side = max(c["width"] or 300, c["height"] or 300)
            rs = await asyncio.to_thread(restyle, src, px_per_unit=DISPLAY_PX / side, accent=spec.get("accent", "blue"), prefix=f"{slug[-6:]}_")
            bad = lint_svg(rs["svg"], any_colour=rs.get("style") == "rich")
            if bad:
                raise ValueError(f"lint: {bad[:2]}")
        except Exception as e:
            entry.update(decision=f"code (restyle failed: {e})")
            out["missing"].append(o["name"])
            out["review"]["objects"].append(entry)
            continue
        vb = rs["viewBox"]
        meta = {"slug": slug, "name": c["title"], "viewBox": " ".join(f"{v:g}" for v in vb), "object": o["name"],
                "uid": c["uid"], "title": c["title"], "source": c["source"], "license": c["license"], "author": c["author"],
                "url": c["url"], "needs_credit": needs_credit(c["license"])}
        if slug not in out["assets"]:
            out["assets"][slug] = {"meta": meta, "svg": rs["svg"]}
        out["chosen"].append({"object": o["name"], "slug": slug, "aspect": round(vb[2] / vb[3], 2) if vb[3] else 1})
        entry.update(decision="library", slug=slug, chosen={"title": c["title"], "source": c["source"], "license": c["license"], "author": c["author"], "url": c["url"]})
        out["review"]["objects"].append(entry)
    out["prompt"] = prompt_block(out)
    return out


def prompt_block(lib: dict) -> str:
    if not lib["chosen"] and not lib["missing"]:
        return ""
    s = ["## LIBRARY-ONLY MODE (mandatory)",
         "Physical objects in this scene MUST be the library pictures below. Place each with `h.asset(root, {id, slug, box})`, "
         "which returns `{svg, g, w, h, toScreen(x, y)}`. Animate the whole picture with `h.fade(d.svg, p)` or "
         "`d.svg.style.transform`. Do NOT draw these objects yourself with SVG shapes, not even simplified. "
         "In code, draw ONLY abstract elements: arrows, flows/particles, wires, labels, callouts, highlight rings, graphs, equations.",
         "The pictures contain no text: label them with callouts or svgText. Point at a spot on a picture with "
         "`d.toScreen(x, y)` (viewBox units), or at the whole picture with `h.centerOf(d.svg)`. Choose a grid box with "
         "roughly the picture's aspect ratio (width/height). To put a picture INSIDE a diagram, pass the diagram's group as "
         "parent and a box in that diagram's units: `h.asset(D.g, {id, slug, box: {x, y, w, h}})`. "
         "To show several copies of an object (e.g. many mitochondria in a cell), call h.asset once per copy with different ids."]
    for c in lib["chosen"]:
        a = lib["assets"][c["slug"]]["meta"]
        s.append(f"- slug `{c['slug']}`: \"{a['title']}\" to show the {c['object']}; aspect {c['aspect']}, viewBox {a['viewBox']}")
    if lib["missing"]:
        s.append("Objects with NO library picture (draw these in code as usual): " + ", ".join(lib["missing"]))
    return "\n".join(s)


async def gate(code: str, lib: dict, sid: str, log) -> list[str]:
    """Issues for the repair loop: offered pictures not used, or library objects drawn by hand."""
    issues = []
    used = set(re.findall(r"['\"`]([a-z0-9][a-z0-9-]*)['\"`]", code))   # inline or via a constant
    for c in lib["chosen"]:
        if c["slug"] not in used:
            issues.append(f"LIBRARY_ONLY: the library picture `{c['slug']}` for the {c['object']} is not placed; "
                          f"use h.asset(root, {{id, slug: '{c['slug']}', box}}) instead of drawing the {c['object']} in code")
    if issues or not lib["chosen"]:
        return issues
    listing = "\n".join(f"- `{c['slug']}`: {c['object']}" for c in lib["chosen"])
    if lib["missing"]:   # these had no library picture: drawing them in code is correct, even as part of a pictured object
        listing += "\n\nAllowed to be drawn in code (no library picture exists), never report these: " + ", ".join(lib["missing"])
    try:
        r = await llm.chat_json(log, f"library.gate.{sid}", [{"role": "system", "content": _prompt("library_gate.md")},
                                                              {"role": "user", "content": f"Library pictures:\n{listing}\n\n```js\n{code}\n```"}],
                                config.MODEL_UPGRADE, max_tokens=800, temperature=0.0)
    except Exception:
        return []
    for h in r.get("hand_drawn", []) or []:
        if h.get("slug") in {c["slug"] for c in lib["chosen"]}:
            issues.append(f"LIBRARY_ONLY: the {h.get('object')} is drawn by hand (ids {', '.join(h.get('element_ids', [])[:6])}); "
                          f"remove those shapes and show the library picture `{h['slug']}` via h.asset instead")
    return issues


def credits_for(reports: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in reports:
        for slug, meta in (r.get("library") or {}).items():
            if meta["uid"] not in seen:
                seen.add(meta["uid"])
                out.append({k: meta[k] for k in ("uid", "title", "source", "license", "author", "url", "needs_credit")})
    return out


def write_review(job_dir, reviews: list[dict]):
    (job_dir / "qa").mkdir(exist_ok=True)
    (job_dir / "qa" / "library_assets.json").write_text(json.dumps(reviews, indent=1, ensure_ascii=False), encoding="utf-8")
