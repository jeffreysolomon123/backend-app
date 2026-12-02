"""restyle(): make a third-party SVG look native to the video's design system.
SVGO clean -> strip text/raster/scripts -> snap every colour to the theme palette -> normalise stroke widths
-> add the theme drop shadow -> prefix ids (no clashes inside the page). Returns the svg + part-id map."""
import colorsys
import math
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

from . import config

SVG_NS = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK)

TOK = {"bg": "#0b1226", "surface": "#141f3d", "surface2": "#1c2a52", "line": "#2d3d6b", "ink": "#eef2fb", "muted": "#9aa8c9",
       "faint": "#5b6a92", "blue": "#4f8cff", "cyan": "#2fd4f0", "green": "#34d399", "amber": "#ffb547", "red": "#ff5d6c",
       "pink": "#f472b6", "violet": "#a78bfa", "white": "#ffffff", "black": "#000000"}
ACCENTS = ["blue", "cyan", "green", "amber", "red", "pink", "violet"]
NAMED = {"black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000", "blue": "#0000ff", "yellow": "#ffff00",
         "orange": "#ffa500", "purple": "#800080", "gray": "#808080", "grey": "#808080", "silver": "#c0c0c0", "maroon": "#800000",
         "navy": "#000080", "teal": "#008080", "lime": "#00ff00", "aqua": "#00ffff", "cyan": "#00ffff", "magenta": "#ff00ff",
         "fuchsia": "#ff00ff", "olive": "#808000", "brown": "#a52a2a", "pink": "#ffc0cb", "gold": "#ffd700", "darkgray": "#a9a9a9",
         "lightgray": "#d3d3d3", "darkgrey": "#a9a9a9", "lightgrey": "#d3d3d3", "darkred": "#8b0000", "darkblue": "#00008b",
         "darkgreen": "#006400", "lightblue": "#add8e6", "skyblue": "#87ceeb", "tan": "#d2b48c", "beige": "#f5f5dc", "crimson": "#dc143c"}
DROP = {"text", "tspan", "textPath", "flowRoot", "flowPara", "flowRegion", "script", "foreignObject", "image", "metadata",
        "title", "desc", "style", "namedview", "a"}
PAINT = ("fill", "stroke", "stop-color", "flood-color", "lighting-color", "color")


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


# ---------------- colour maths ----------------
def parse_color(v: str):
    v = (v or "").strip().lower()
    if not v or v in ("none", "transparent", "inherit") or v.startswith("url("):
        return None
    if v == "currentcolor":
        return "current"
    if v in NAMED:
        v = NAMED[v]
    m = re.fullmatch(r"#([0-9a-f]{3,8})", v)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h[:3])
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    m = re.fullmatch(r"rgba?\(([^)]*)\)", v)
    if m:
        p = [x.strip() for x in m.group(1).replace("/", ",").split(",")]
        try:
            return tuple(int(round(float(x[:-1]) * 2.55)) if x.endswith("%") else int(float(x)) for x in p[:3])
        except ValueError:
            return None
    return None


def _lab(rgb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    L = 116 * f(y) - 16
    return L, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def lch(rgb):
    L, a, b = _lab(rgb)
    return L, math.hypot(a, b), (math.degrees(math.atan2(b, a)) + 360) % 360


TOK_LCH = {k: lch(parse_color(v)) for k, v in TOK.items()}


def snap(rgb, role: str, mono_accent: str | None):
    """-> (token hex, opacity multiplier). Neutrals map by lightness (dark-mode aware), colours by hue."""
    if mono_accent:
        return TOK[mono_accent], 1.0
    L, C, H = lch(rgb)
    if C < 14:                                    # neutral grey / black / white
        if role in ("stroke", "color"):
            return (TOK["ink"], 1.0) if L > 60 else (TOK["muted"], 1.0) if L > 25 else (TOK["faint"], 1.0)
        if L < 38:
            return TOK["line"], 1.0
        if L < 58:
            return TOK["faint"], 1.0
        if L < 82:
            return TOK["muted"], 1.0
        return TOK["ink"], 1.0
    if L > 86 and C < 32:                         # pale tints (paper, skin highlights) read as light ink
        return TOK["ink"], 1.0
    best = min(ACCENTS, key=lambda k: min(abs(TOK_LCH[k][2] - H), 360 - abs(TOK_LCH[k][2] - H)))
    tl = TOK_LCH[best][0]
    op = 0.6 if L < tl - 22 else 0.8 if L < tl - 10 else 1.0   # darker shades keep some depth via opacity
    return TOK[best], op


# ---------------- "rich" style: harmonise, keep the artwork's shading ----------------
def _lab_to_hex(L, a, b):
    fy = (L + 16) / 116
    fx, fz = fy + a / 500, fy - b / 200
    inv = lambda t: t ** 3 if t ** 3 > 0.008856 else (t - 16 / 116) / 7.787
    x, y, z = inv(fx) * 0.95047, inv(fy), inv(fz) * 1.08883
    r = 3.2406 * x - 1.5372 * y - 0.4986 * z
    g = -0.9689 * x + 1.8758 * y + 0.0415 * z
    bl = 0.0557 * x - 0.2040 * y + 1.0570 * z
    enc = lambda c: 12.92 * c if c <= 0.0031308 else 1.055 * max(c, 0) ** (1 / 2.4) - 0.055
    return "#" + "".join(f"{max(0, min(255, round(enc(c) * 255))):02x}" for c in (r, g, bl))


def harmonize(rgb, role: str, mono_accent: str | None, strength: float = 0.3) -> str:
    """Keep lightness + saturation (shading, highlights, gradients survive); nudge hue toward the nearest
    theme accent; tint neutrals very slightly toward the navy theme; lift pure blacks off the background."""
    if mono_accent:
        return TOK[mono_accent]
    L, C, H = lch(rgb)
    if C < 3:                                       # true grey: keep it exactly (metal, glass, outlines)
        H2, C2 = H, C
    else:
        # muted colours (beige, brown, skin) keep their own hue; saturated ones are pulled toward the theme
        target = min((TOK_LCH[k][2] for k in ACCENTS), key=lambda h: min(abs(h - H), 360 - abs(h - H)))
        d = ((target - H + 540) % 360) - 180
        H2, C2 = (H + d * strength * min(1.0, C / 40)) % 360, min(C * 1.08, 120)   # a touch more vivid on dark bg
    L2 = L
    if L < 32:      # darks would sink into the navy background: lift them, keeping their order (black stays darkest)
        L2 = (24 if role in ("stroke", "color") else 20) + L * 0.5
    rad = math.radians(H2)
    return _lab_to_hex(L2, C2 * math.cos(rad), C2 * math.sin(rad))


# ---------------- main ----------------
def svgo(svg: str) -> str:
    node = shutil.which("node")
    if not node:
        return svg
    r = subprocess.run([node, str(config.ROOT / "app" / "svgo_clean.mjs")], input=svg, capture_output=True, text=True,
                       encoding="utf-8", timeout=120, cwd=str(config.ROOT))
    if r.returncode != 0 or "<svg" not in r.stdout:
        raise ValueError("svgo failed: " + r.stderr[:300])
    return r.stdout


def restyle(svg: str, *, px_per_unit: float, accent: str = "blue", prefix: str = "u0_", style: str | None = None) -> dict:
    """style: "rich" (default; keeps shading, adds lighting/rim/shadow) or "flat" (snap to the exact theme palette)."""
    style = (style or config.RESTYLE_STYLE).lower()
    # keep Inkscape layer/part labels (svgo strips editor namespaces)
    svg = re.sub(r"\sinkscape:label=", " data-label=", svg)
    svg = re.sub(r"<!DOCTYPE[^>[]*(\[[^\]]*\])?\s*>", "", svg, flags=re.S)
    svg = svgo(svg)
    if len(svg) > 400_000:
        raise ValueError(f"asset too complex after cleaning ({len(svg) // 1000} KB)")
    root = ET.fromstring(svg)
    if local(root.tag) != "svg":
        raise ValueError("not an svg document")
    vb = root.get("viewBox")
    if not vb:
        w = float(re.sub(r"[^\d.]", "", root.get("width", "0")) or 0)
        h = float(re.sub(r"[^\d.]", "", root.get("height", "0")) or 0)
        if not w or not h:
            raise ValueError("no viewBox/size")
        vb = f"0 0 {w} {h}"
    vbn = [float(x) for x in re.split(r"[\s,]+", vb.strip())]

    # 1. drop text, rasters, scripts, editor junk; remove event handlers
    def prune(el):
        for ch in list(el):
            if local(ch.tag) in DROP or not ch.tag.startswith("{" + SVG_NS):
                el.remove(ch)
            else:
                prune(ch)
        for a in list(el.attrib):
            if a.lower().startswith("on") or (a.startswith("{") and not a.startswith("{" + XLINK)):
                del el.attrib[a]
    prune(root)

    # 1b. drop full-canvas background rectangles (white/light paper behind the drawing)
    def num(v):
        try:
            return float(re.sub(r"[^\d.eE+-]", "", v or "0") or 0)
        except ValueError:
            return 0.0
    for parent in list(root.iter()):
        for ch in list(parent):
            if local(ch.tag) != "rect" or ch.get("transform"):
                continue
            w = num(ch.get("width")) if not (ch.get("width") or "").endswith("%") else vbn[2]
            h = num(ch.get("height")) if not (ch.get("height") or "").endswith("%") else vbn[3]
            fill = parse_color(ch.get("fill") or "#000000")
            if w * h >= 0.85 * vbn[2] * vbn[3] and fill and fill != "current" and lch(fill)[0] > 80 and lch(fill)[1] < 14:
                parent.remove(ch)

    # 2. colour inventory (mono icons get the scene accent)
    found = set()
    for el in root.iter():
        for k in PAINT:
            c = parse_color(el.get(k))
            if c:
                found.add(c)
        for decl in (el.get("style") or "").split(";"):
            if ":" in decl:
                k, v = decl.split(":", 1)
                if k.strip() in PAINT:
                    c = parse_color(v)
                    if c:
                        found.add(c)
    real = {c for c in found if c != "current"}
    mono = accent if (len(real) <= 1) else None

    # 3. snap colours (attributes + style) and normalise strokes
    def fix(el, k, v):
        c = parse_color(v)
        if not c:
            return None
        if c == "current":
            c = (0, 0, 0)
        if style == "rich":
            return harmonize(c, "stroke" if k == "stroke" else k, mono)
        hexv, op = snap(c, "stroke" if k == "stroke" else k, mono)
        if op < 1:
            ok = {"fill": "fill-opacity", "stroke": "stroke-opacity", "stop-color": "stop-opacity"}.get(k)
            if ok:
                el.set(ok, f"{float(el.get(ok, '1') or 1) * op:.2f}")
        return hexv

    lo, hi = (0.75, 5.0) if style == "rich" else (1.5, 4.0)    # rich keeps fine detail lines
    target = lambda w: max(lo, min(hi, w * px_per_unit)) / px_per_unit
    for el in root.iter():
        for k in PAINT:
            if el.get(k) is not None:
                nv = fix(el, k, el.get(k))
                if nv:
                    el.set(k, nv)
        st = el.get("style")
        if st:
            out = []
            for decl in st.split(";"):
                if ":" not in decl:
                    continue
                k, v = (x.strip() for x in decl.split(":", 1))
                if k in PAINT:
                    nv = fix(el, k, v)
                    v = nv or v
                if k == "stroke-width":
                    try:
                        v = f"{target(float(re.sub(r'[^0-9.]', '', v))):.3g}"
                    except ValueError:
                        pass
                if k in ("font-family", "font-size", "font-weight"):
                    continue
                out.append(f"{k}:{v}")
            el.set("style", ";".join(out))
        if el.get("stroke") not in (None, "none") or el.get("stroke-width") is not None:
            try:
                w = float(re.sub(r"[^0-9.]", "", el.get("stroke-width", "1")) or 1)
                el.set("stroke-width", f"{target(w):.3g}")
            except ValueError:
                pass
            el.set("stroke-linejoin", el.get("stroke-linejoin", "round"))
            el.set("stroke-linecap", el.get("stroke-linecap", "round"))

    # 4. prefix ids + references; remember part ids for mapping
    ids = {}
    for el in root.iter():
        i = el.get("id")
        if i:
            ids[i] = prefix + re.sub(r"[^\w-]", "_", i)
            el.set("id", ids[i])
    labels = {}
    for el in root.iter():
        lab = el.get("data-label")
        if lab and el.get("id"):
            labels[lab] = el.get("id")
        for a, v in list(el.attrib.items()):
            if "#" in v and a != "id":
                el.set(a, re.sub(r"url\(\s*['\"]?#([^)'\"]+)['\"]?\s*\)", lambda m: f"url(#{ids.get(m.group(1), m.group(1))})", v))
                if a in ("href", f"{{{XLINK}}}href") and v.startswith("#"):
                    el.set(a, "#" + ids.get(v[1:], v[1:]))

    # 5. wrap: theme shadow + default fill (SVG's implicit black would vanish on navy)
    k = 1 / max(px_per_unit, 1e-6)
    fid = f"{prefix}shadow"
    if style == "rich":
        default_fill = TOK[mono] if mono else harmonize((20, 24, 32), "fill", None)
    else:
        default_fill = TOK[mono] if mono else TOK["line"]
    body = "".join(ET.tostring(ch, encoding="unicode") for ch in root)
    body = re.sub(r"\sxmlns(:\w+)?=\"[^\"]+\"", "", body)
    if style == "rich":
        # top-left key light (soft specular sheen) + faint rim light + soft contact shadow; all in screen px * k
        fx = (f'<filter id="{fid}" x="-15%" y="-15%" width="130%" height="140%" color-interpolation-filters="sRGB">'
              f'<feGaussianBlur in="SourceAlpha" stdDeviation="{2.5 * k:.3g}" result="bump"/>'
              f'<feSpecularLighting in="bump" surfaceScale="{4 * k:.3g}" specularConstant="0.55" specularExponent="24" lighting-color="#ffffff" result="spec">'
              f'<feDistantLight azimuth="225" elevation="52"/></feSpecularLighting>'
              f'<feComposite in="spec" in2="SourceAlpha" operator="in" result="sheen"/>'
              f'<feComposite in="SourceGraphic" in2="sheen" operator="arithmetic" k1="0" k2="1" k3="0.28" k4="0" result="lit"/>'
              f'<feMorphology in="SourceAlpha" operator="dilate" radius="{1.2 * k:.3g}" result="grow"/>'
              f'<feFlood flood-color="#cfe0ff" flood-opacity="0.22"/><feComposite in2="grow" operator="in" result="rim"/>'
              f'<feGaussianBlur in="SourceAlpha" stdDeviation="{9 * k:.3g}" result="sb"/><feOffset in="sb" dy="{8 * k:.3g}" result="so"/>'
              f'<feFlood flood-color="#000000" flood-opacity="0.55"/><feComposite in2="so" operator="in" result="shadow"/>'
              f'<feMerge><feMergeNode in="shadow"/><feMergeNode in="rim"/><feMergeNode in="lit"/></feMerge></filter>')
    else:
        fx = (f'<filter id="{fid}" x="-20%" y="-20%" width="140%" height="150%">'
              f'<feDropShadow dx="0" dy="{6 * k:.3g}" stdDeviation="{7 * k:.3g}" flood-color="#000000" flood-opacity="0.45"/></filter>')
    out = (f'<svg xmlns="{SVG_NS}" xmlns:xlink="{XLINK}" viewBox="{" ".join(f"{x:g}" for x in vbn)}">'
           f'<defs>{fx}</defs><g data-up-root="1" filter="url(#{fid})" fill="{default_fill}">{body}</g></svg>')
    return {"svg": out, "viewBox": vbn, "ids": ids, "labels": labels, "mono": bool(mono),
            "colors": len(real), "bytes": len(out), "style": style}
