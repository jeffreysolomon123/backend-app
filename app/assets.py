"""Stage 5: self-growing SVG asset library (assets/<slug>.svg + <slug>.json)."""
import json
import re
import xml.etree.ElementTree as ET

from . import config
from .lint import lint_svg

TOKENS = {"bg": "#0b1226", "surface": "#141f3d", "surface2": "#1c2a52", "line": "#2d3d6b", "ink": "#eef2fb",
          "muted": "#9aa8c9", "faint": "#5b6a92", "blue": "#4f8cff", "cyan": "#2fd4f0", "green": "#34d399",
          "amber": "#ffb547", "red": "#ff5d6c", "pink": "#f472b6", "violet": "#a78bfa", "white": "#ffffff", "black": "#000000"}
STOP = set("the and for with from into that this are was its how what why when which who than then them they their "
           "your you our about over under between show shows showing simple diagram scene of a an to in on by is be".split())


def _tok(s: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9]+", (s or "").lower()):
        if len(w) < 3 or w in STOP:
            continue
        out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return out


def all_meta() -> list[dict]:
    config.ASSETS_DIR.mkdir(exist_ok=True)
    out = []
    for f in sorted(config.ASSETS_DIR.glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            pass
    return out


def search(query: str, k: int = 2) -> list[dict]:
    q = _tok(query)
    scored = []
    for m in all_meta():
        strong = _tok(m.get("name", "")) | _tok(" ".join(m.get("keywords", [])))
        weak = _tok(m.get("description", ""))
        s = 2 * len(q & strong) + len(q & weak)
        if s >= 3:
            scored.append((s, m))
    scored.sort(key=lambda x: -x[0])
    return [m for _, m in scored[:k]]


def load(slug: str) -> dict | None:
    f = config.ASSETS_DIR / f"{slug}.svg"
    j = config.ASSETS_DIR / f"{slug}.json"
    if not f.exists() or not j.exists():
        return None
    meta = json.loads(j.read_text(encoding="utf-8"))
    return {"meta": meta, "svg": f.read_text(encoding="utf-8")}


def prompt_block(found: list[dict]) -> str:
    if not found:
        return ""
    parts = ["## Library assets available for reuse (instantiate with h.asset(root, {slug, box}))"]
    for m in found:
        a = load(m["slug"])
        if not a:
            continue
        parts.append(f"- slug `{m['slug']}`: {m.get('description', '')}. viewBox {m.get('viewBox')}. "
                     f"Parts: {', '.join(p['name'] + ' (' + p.get('description', '') + ')' for p in m.get('parts', []))}. "
                     f"Anchors: {json.dumps(m.get('anchors', {}))}")
    return "\n".join(parts)


def normalise_svg(svg: str) -> str:
    svg = svg.strip()
    if "xmlns=" not in svg[:300]:
        svg = svg.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    def rep(m):
        v = m.group(3)
        return f'{m.group(1)}{m.group(2)}{TOKENS.get(v, v)}{m.group(2)}'
    svg = re.sub(r'((?:fill|stroke|stop-color)=)(["\'])([a-z0-9]+)\2', rep, svg)
    return svg


def parse_blocks(text: str) -> list[dict]:
    """Extract (asset meta, svg) pairs from an LLM response."""
    out = []
    metas = re.findall(r"```asset\s*(\{.*?\})\s*```", text, re.S)
    svgs = re.findall(r"```(?:svg|xml)\s*(<svg.*?</svg>)\s*```", text, re.S)
    for m, s in zip(metas, svgs):
        try:
            meta = json.loads(m)
        except Exception:
            continue
        meta["slug"] = re.sub(r"[^a-z0-9-]", "-", str(meta.get("slug", "")).lower()).strip("-")
        if not meta["slug"]:
            continue
        s = normalise_svg(s)
        vb = re.search(r'viewBox=["\']([^"\']+)', s)
        if vb:
            meta["viewBox"] = vb.group(1)
        out.append({"meta": meta, "svg": s})
    return out


def validate(a: dict) -> list[str]:
    issues = lint_svg(a["svg"])
    try:
        root = ET.fromstring(a["svg"])
    except ET.ParseError as e:
        return issues + [f"asset {a['meta']['slug']}: SVG does not parse ({e})"]
    if not any(el.get("data-part") for el in root.iter()):
        issues.append("asset has no data-part groups")
    if not a["meta"].get("viewBox"):
        issues.append("asset has no viewBox")
    return [f"ASSET {a['meta']['slug']}: {i}" for i in issues]


def save(a: dict, log=None) -> bool:
    """Add an asset to the library (keeps an existing asset with the same slug)."""
    slug = a["meta"]["slug"]
    f = config.ASSETS_DIR / f"{slug}.svg"
    if f.exists():
        return False
    config.ASSETS_DIR.mkdir(exist_ok=True)
    f.write_text(a["svg"], encoding="utf-8")
    (config.ASSETS_DIR / f"{slug}.json").write_text(json.dumps(a["meta"], indent=1, ensure_ascii=False), encoding="utf-8")
    if log:
        log(f"  asset library += {slug}")
    return True


def manifest_entry(a: dict) -> dict:
    return {"svg": a["svg"], "viewBox": a["meta"].get("viewBox", "0 0 400 400")}
