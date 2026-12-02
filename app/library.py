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
        rows = await asyncio.to_thread(ix.search, f"{o.get('query') or o['name']} {o['name']}", 8)
        cands[o["name"]] = rows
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
    byname = {p.get("object"): p for p in pick.get("picks", [])}
    for o in objs:
        p = byname.get(o["name"], {})
        rows = cands[o["name"]]
        entry = {"object": o["name"], "query": o.get("query"), "view": o.get("view"),
                 "candidates": [{"rank": i + 1, "title": c["title"], "source": c["source"], "license": c["license"], "uid": c["uid"]} for i, c in enumerate(rows)],
                 "reason": p.get("reason", "")}
        ch = p.get("choice")
        if not isinstance(ch, int) or not 1 <= ch <= len(rows):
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
         "parent and a box in that diagram's units: `h.asset(D.g, {id, slug, box: {x, y, w, h}})`."]
    for c in lib["chosen"]:
        a = lib["assets"][c["slug"]]["meta"]
        s.append(f"- slug `{c['slug']}`: \"{a['title']}\" to show the {c['object']}; aspect {c['aspect']}, viewBox {a['viewBox']}")
    if lib["missing"]:
        s.append("Objects with NO library picture (draw these in code as usual): " + ", ".join(lib["missing"]))
    return "\n".join(s)


async def gate(code: str, lib: dict, sid: str, log) -> list[str]:
    """Issues for the repair loop: offered pictures not used, or library objects drawn by hand."""
    issues = []
    used = set(re.findall(r"slug\s*:\s*['\"]([a-z0-9-]+)['\"]", code))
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
