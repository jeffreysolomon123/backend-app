"""Static lint for generated scene modules (stage 4a)."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

THEME_HEX = {"#0b1226", "#060a18", "#141f3d", "#1c2a52", "#2d3d6b", "#eef2fb", "#9aa8c9", "#5b6a92", "#4f8cff",
             "#2fd4f0", "#34d399", "#ffb547", "#ff5d6c", "#f472b6", "#a78bfa", "#ffffff", "#000000", "#fff", "#000"}

FORBIDDEN = [
    (r"\bsetTimeout\b|\bsetInterval\b", "timers (setTimeout/setInterval) are forbidden; derive everything from t"),
    (r"\brequestAnimationFrame\b", "requestAnimationFrame is forbidden; render(t) is called per frame"),
    (r"\bDate\b|performance\s*\.\s*now", "wall-clock time (Date/performance.now) is forbidden; use t"),
    (r"Math\s*\.\s*random", "Math.random is forbidden; use ctx.helpers.rand(seed)"),
    (r"\btransition\s*[:=]|\btransition['\"]\s*:|['\"]transition", "CSS transitions are forbidden"),
    (r"\banimation(Name|Duration)?\s*[:=]|@keyframes|\.animate\s*\(", "CSS/Web animations are forbidden"),
    (r"\bfetch\s*\(|XMLHttpRequest|\bimport\s*\(|^\s*import\s", "network access and imports are forbidden; everything comes from ctx"),
    (r"\beval\s*\(|new\s+Function\b", "eval/new Function are forbidden"),
    (r"document\s*\.\s*(body|getElementById|write)\b", "only build inside the given root element"),
    (r"\brgba?\s*\(|\bhsla?\s*\(", "raw rgb()/hsl() colours are forbidden; use theme tokens (h.alpha(h.C.blue, .3) for transparency)"),
    (r"\bbox\s*:\s*\{\s*x\s*:\s*-?\d","raw pixel boxes are forbidden for top-level elements; use ctx.grid.box(col,row,colSpan,rowSpan)"),
    (r"\bawait\b|\basync\b|\.then\s*\(", "setup/render must be synchronous"),
]
CSS_NAMES = ("orange|yellow|purple|gray|grey|navy|teal|lime|magenta|gold|crimson|maroon|olive|silver|aqua|fuchsia|"
             "indigo|coral|salmon|tomato|orchid|khaki|beige|brown|tan|turquoise|skyblue|lightblue|darkblue|lightgray|darkgray|"
             "lightgrey|darkgrey|steelblue|royalblue|dodgerblue|limegreen|darkgreen|lightgreen|hotpink|deeppink|violetred")


def strip_comments(code: str) -> str:
    out, i, n, q = [], 0, len(code), None
    while i < n:
        c = code[i]
        if q:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(code[i + 1]); i += 2; continue
            if c == q:
                q = None
            i += 1; continue
        if c in "'\"`":
            q = c; out.append(c); i += 1; continue
        if code.startswith("//", i):
            j = code.find("\n", i); i = n if j < 0 else j; continue
        if code.startswith("/*", i):
            j = code.find("*/", i + 2); i = n if j < 0 else j + 2; continue
        out.append(c); i += 1
    return "".join(out)


def lint(code: str) -> list[str]:
    issues = []
    src = strip_comments(code)
    lines = src.split("\n")
    for pat, msg in FORBIDDEN:
        for ln, line in enumerate(lines, 1):
            if re.search(pat, line):
                # a picture placed INSIDE a diagram group uses that diagram's own units (not top-level pixels)
                if "raw pixel boxes" in msg and re.search(r"h\.asset\(\s*(?!root\b)[\w.\[\]]+\s*,", line):
                    continue
                issues.append(f"LINT line {ln}: {msg}: `{line.strip()[:90]}`")
                break
    for ln, line in enumerate(lines, 1):
        for m in re.finditer(r"#[0-9a-fA-F]{3,8}\b", line):
            if m.group(0).lower() not in THEME_HEX:
                issues.append(f"LINT line {ln}: colour {m.group(0)} is not a theme token; use h.C.<token> or a token name like 'blue'")
        for m in re.finditer(rf"['\"`]({CSS_NAMES})['\"`]", line, re.I):
            issues.append(f"LINT line {ln}: CSS colour name '{m.group(1)}' is not a theme token")
    if not re.search(r"export\s+default", src):
        issues.append("LINT: module must `export default { setup(root, ctx) {...}, render(t, ctx) {...} }`")
    if not re.search(r"\bsetup\s*\(", src) or not re.search(r"\brender\s*\(", src):
        issues.append("LINT: module must define setup(root, ctx) and render(t, ctx)")
    issues += syntax_check(code)
    return list(dict.fromkeys(issues))


def syntax_check(code: str) -> list[str]:
    node = shutil.which("node")
    if not node:
        return []
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "scene.mjs"
        f.write_text(code, encoding="utf-8")
        r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            msg = "\n".join(l for l in r.stderr.splitlines() if l.strip() and not l.startswith("Node.js"))[:600]
            return [f"SYNTAX ERROR: {msg.replace(str(f), 'scene.js')}"]
    return []


def lint_svg(svg: str, any_colour: bool = False) -> list[str]:
    """any_colour: library pictures in the "rich" style keep their own (harmonised) shading colours."""
    issues = []
    for m in ([] if any_colour else re.finditer(r"#[0-9a-fA-F]{3,8}\b", svg)):
        if m.group(0).lower() not in THEME_HEX:
            issues.append(f"colour {m.group(0)} is not a theme token")
    # attribute must start with "on" (onclick=, onload=...); a bare `on\w+=` also matched e.g. specularConstant=
    if re.search(r"<script|\son[a-z]+\s*=", svg, re.I):
        issues.append("scripts/event handlers are not allowed in assets")
    return issues
