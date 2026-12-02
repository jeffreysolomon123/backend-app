## Runtime reference

`ctx = { W:1280, H:720, theme, grid, timeline, scene, helpers, root }`. Write `const h = ctx.helpers, g = ctx.grid;`.
`ctx.scene = { id, dur, sentences:[{text, start, end, visual_beat, key_text, speaker}] }`: times in seconds, relative to scene start.
Stage is 1280×720. **Captions own y ≥ 630**: keep all text above it. The grid already excludes that band.

### Layout
- `g.box(col, row, colSpan=1, rowSpan=1, pad=8)` → `{x,y,w,h,cx,cy,right,bottom}`. Grid is 12 cols × 8 rows over the safe area (x 40..1240, y 32..622). Fractions are allowed (`g.box(6.5, 1.2, 5, 3)`). **Every top-level element is placed with g.box.**
- `g.point(col,row)` → `{x,y}`; `g.full()` → the whole safe area.

### Timing (all pure)
- `h.at(i)` → `{start,end,dur,mid,text}` for sentence i (negative i counts from the end). Drive every change from these: no hard-coded seconds except small offsets like `s.start + 0.3`.
- `h.tween(t, start, dur=0.6, ease='power2.out')` → 0..1 eased. GSAP ease names: `power1-4.in/out/inOut`, `back.out(1.7)`, `elastic.out(1,0.5)`, `sine.inOut`, `none`.
- `h.ramp(t,a,b)` linear 0..1 · `h.inOut(t, a, b, fade=0.4)` (in at a, out at b) · `h.pulse(t, period, phase)` 0..1 · `h.activeSentence(t)` → int
- `h.keys(t, [[time, value], ...], ease)` interpolates numbers, theme colours, arrays and objects between keyframes (holds the first and last value). Best tool for camera moves and multi-step states.
- `h.rand(seed)` → deterministic `r()` in [0,1). `h.clamp, h.lerp, h.ease(name)(x), h.lerpColor(a,b,u)`

### Colours and type (theme tokens only)
`h.C` = `{bg, bg2, surface, surface2, line, ink, muted, faint, blue, cyan, green, amber, red, pink, violet, white, black}`. Anywhere a colour is expected you can pass the token name (`'blue'`) or `h.C.blue`. Transparency: `h.alpha(h.C.blue, 0.3)`. No other colour literals.
Font sizes (px): `display 64, h1 48, h2 36, body 28, label 22, small 18` (18 is the absolute minimum *as rendered*). Pass a token name or a number.

### Primitives
- `h.text(parent, {id, box, text, size='body', weight='semibold'|'bold'|'black'|'regular', color='ink', align='left'|'center'|'right', valign='top'|'middle'|'bottom', upper})` → div (`.textEl` is the span). Wraps inside box.w.
- `h.div(parent, {id, box, style, html})`, plus `h.fade(el, p, {dx, dy, scale})`: opacity + slide/scale-in (0 = hidden).
- `h.diagram(parent, {id, box, w?, h?})` → `{svg, g, w, h, toScreen(x,y)}`. SVG surface placed in a grid box. **Default user units = box pixels**, so a font size of 22 inside renders at 22px. Draw inside `D.g` with coordinates 0..D.w, 0..D.h. If you set a custom w/h, text scales by `box.w/w`.
- `h.svg(tag, attrs, parent)`: create an SVG element; `id` becomes data-id; `fill`/`stroke` accept token names.
- `h.svgText(parent, {id, x, y, text, size='label', weight, color, anchor='middle', halo=true})`: SVG label (font size in user units).
- `h.layer(parent)`: full-stage SVG in stage pixel coordinates (for arrows between HTML elements).
- `h.drawPath(pathEl, u)`: stroke-draw reveal 0..1. `h.typewriter(textEl, u)`: reveal characters.
- `h.centerOf(el)` → stage `{x,y}` of any element (follows camera/transforms).
- `h.asset(parent, {id, slug, box})` → diagram with a cached SVG asset inside; `d.part('name')` returns the `[data-part=name]` group to animate.

### Components (build in setup, drive in render via .set(...))
- `h.title(parent, {id, kicker, text, sub, box, accent, align, size='display'})` → `.set(p)`
- `h.bulletSteps(parent, {id, items, box, accent, numbered=true, size='body'})` → `.set(p, active=-1, revealed=items.length)`: `active` is a float row index to highlight, `revealed` a float count of rows shown. `.rows[i].chip` / `.rows[i].lab` are elements.
- `h.callout(parent, {id, text, sub, box, target, accent, dot=true})` → `.set(p)`. Label in `box`, dashed leader line to `target`: `{x,y}` stage point, an element, or `() => ({x,y})` (re-evaluated each frame, so it can follow motion). Put callout boxes in empty grid areas away from other text.
- `h.arrow(parentSvgOrG, {id, from:[x,y], to:[x,y], color, width=4, bend=0, head=16})` → `.set(u, opacity)` draws progressively. Coordinates are in the parent's system.
- `h.flowPath(parentSvgOrG, {id, d, color, n=10, speed=120, r=5, width=6, track=true})` → `.set(t, opacity, reveal=1)`: particles flowing along an SVG path (pass the scene t for motion).
- `h.equationSteps(parent, {id, box, steps, size=44, accent, align='center', mode='replace'|'stack'})` → `.set(p, step)`. `steps` are KaTeX strings, or arrays of KaTeX terms (`[['a^2','+','b^2','=','c^2'], ...]`). Changing terms animate in one by one and are tinted with the accent. `step` is a float, so animate it with h.keys. In 'stack' mode, lines accumulate vertically. Escape backslashes in JS strings (`'\\frac{1}{2}'`).
- `h.plot(parent, {id, box, x:[x0,x1], y:[y0,y1], fns:[{f: x => ..., color, label}], xLabel, yLabel, xTicks=5, yTicks=4})` → `.set(p, draw=1, markerX=null)` (draw may be an array per curve). `.toScreen(x,y)` gives the stage point of a data coordinate. **Curves are computed from real formulas.**
- `h.compare(parent, {id, box, left:{title, accent}, right:{title, accent}})` → `{left, right}` inner boxes (stage coords) for content, plus `.set(p, focus)` (focus −1 left, 0 both, +1 right).
- `h.arrayViz(parent, {id, box, values, accent, showIndex=true})` → `.set({p, lo, hi, mid, found, pointers:{name: index}, marks:{index: 'red'}})`; `.cellCenter(i)`. Cells outside [lo,hi] dim; mid is highlighted; found turns green; pointer labels sit under the cells (float indices slide smoothly).
- `h.counter(parent, {id, box, from, to, decimals=0, prefix, suffix, label, color, size='display'})` → `.set(p, progress)`.
- `h.cameraZoom(groupEl, {w, h})` → `.set({x, y, scale})` centres group point (x,y) at the given scale. For diagrams use `h.cameraZoom(innerGroup, {w: D.w, h: D.h})` on a `<g>` *inside* `D.g`.
- `h.speakerChips(...)`: dialogue avatars. **The player already draws these and the captions; do not draw them in scenes.**
