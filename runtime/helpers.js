// Helper library handed to every scene as ctx.helpers (usually aliased `h`).
// Everything here is deterministic: components are built once in setup() and
// every component exposes set(...) methods that are pure functions of their args.
import { theme, alpha, W, H, CAPTION_H } from './theme.js';
import { grid } from './grid.js';

const NS = 'http://www.w3.org/2000/svg';
const C = theme.color;
export const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
export const lerp = (a, b, u) => a + (b - a) * u;
const easeCache = {};
export function ease(name = 'power2.inOut') {
  if (typeof name === 'function') return name;
  if (!easeCache[name]) easeCache[name] = (window.gsap && gsap.parseEase(name)) || (x => x);
  return easeCache[name];
}
export function col(c) {            // token name ('blue') or theme hex -> hex
  if (c == null) return C.ink;
  if (typeof c === 'string' && C[c]) return C[c];
  return c;
}
function hexToRgb(h) { const n = parseInt(col(h).slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
export function lerpColor(a, b, u) {
  const A = hexToRgb(a), B = hexToRgb(b); u = clamp(u);
  return '#' + A.map((v, i) => Math.round(lerp(v, B[i], u)).toString(16).padStart(2, '0')).join('');
}
const FS = s => typeof s === 'number' ? s : (theme.font[s] ?? theme.font.body);
const WT = w => typeof w === 'number' ? w : (theme.weight[w] ?? theme.weight.semibold);

export function makeHelpers(ctx) {
  const scene = ctx.scene;
  let autoId = 0;
  const nid = kind => `${scene.id}.${kind}${autoId++}`;

  // ---------------- timing ----------------
  function at(i) {
    const S = scene.sentences;
    if (!S.length) return { start: 0, end: scene.dur, dur: scene.dur, mid: scene.dur / 2 };
    const s = S[clamp(Math.round(i < 0 ? S.length + i : i), 0, S.length - 1)];
    return { start: s.start, end: s.end, dur: s.end - s.start, mid: (s.start + s.end) / 2, text: s.text, speaker: s.speaker };
  }
  const tween = (t, start, dur = 0.6, e = 'power2.out') => ease(e)(clamp((t - start) / Math.max(1e-3, dur)));
  const ramp = (t, a, b) => clamp((t - a) / Math.max(1e-3, b - a));
  // visible window: fades in at a, fades out at b
  const inOut = (t, a, b, fade = 0.4) => Math.min(tween(t, a, fade, 'power1.out'), 1 - tween(t, b - fade, fade, 'power1.in'));
  const pulse = (t, period = 1, phase = 0) => 0.5 - 0.5 * Math.cos(2 * Math.PI * (t / period + phase));
  function activeSentence(t) {
    let k = 0; scene.sentences.forEach((s, i) => { if (t >= s.start - 0.15) k = i; }); return k;
  }
  // keys(t, [[time, value], ...], ease): smooth interpolation between keyframes.
  // value may be a number, a theme colour, an array or an object of those.
  function keys(t, frames, e = 'power2.inOut') {
    if (!frames.length) return 0;
    if (t <= frames[0][0]) return frames[0][1];
    for (let i = 0; i < frames.length - 1; i++) {
      const [t0, a] = frames[i], [t1, b] = frames[i + 1];
      if (t < t1) return mixV(a, b, ease(e)(clamp((t - t0) / Math.max(1e-3, t1 - t0))));
    }
    return frames[frames.length - 1][1];
  }
  function mixV(a, b, u) {
    if (typeof a === 'number') return lerp(a, b, u);
    if (typeof a === 'string') return (a[0] === '#' || C[a]) ? lerpColor(a, b, u) : (u < 0.5 ? a : b);
    if (Array.isArray(a)) return a.map((x, i) => mixV(x, b[i], u));
    if (a && typeof a === 'object') { const o = {}; for (const k in a) o[k] = k in b ? mixV(a[k], b[k], u) : a[k]; return o; }
    return u < 0.5 ? a : b;
  }
  function rand(seed = 1) {          // deterministic PRNG: const r = h.rand(3); r() -> [0,1)
    let s = (Math.abs(Math.floor(seed)) % 2147483646) + 1;
    return () => ((s = (s * 16807) % 2147483647) - 1) / 2147483646;
  }

  // ---------------- DOM primitives ----------------
  function svg(tag, attrs = {}, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) if (attrs[k] != null) e.setAttribute(k === 'id' ? 'data-id' : k, k === 'fill' || k === 'stroke' ? (attrs[k] === 'none' ? 'none' : col(attrs[k])) : attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  const el = svg;
  function place(d, box) {
    Object.assign(d.style, { position: 'absolute', left: box.x + 'px', top: box.y + 'px', width: box.w + 'px', height: box.h + 'px' });
  }
  function div(parent, { id, box, style = {}, html } = {}) {
    const d = document.createElement('div');
    d.dataset.id = id || nid('div');
    if (box) place(d, box);
    Object.assign(d.style, style);
    if (html != null) d.innerHTML = html;
    parent.appendChild(d);
    return d;
  }
  // HTML text block inside a grid box. Returns the outer element; .textEl is the span.
  function text(parent, { id, box, text = '', size = 'body', weight = 'semibold', color = 'ink', align = 'left', valign = 'top', lineHeight = 1.22, italic = false, upper = false, spacing } = {}) {
    const d = div(parent, { id: id || nid('text'), box });
    Object.assign(d.style, { display: 'flex', flexDirection: 'column', justifyContent: { top: 'flex-start', middle: 'center', bottom: 'flex-end' }[valign], textAlign: align, pointerEvents: 'none' });
    const s = document.createElement('span');
    s.dataset.role = 'text';
    Object.assign(s.style, { fontSize: FS(size) + 'px', fontWeight: WT(weight), color: col(color), lineHeight, fontStyle: italic ? 'italic' : 'normal', textTransform: upper ? 'uppercase' : 'none', letterSpacing: spacing ?? (upper ? '.14em' : FS(size) >= 48 ? '-.02em' : '0') });
    s.textContent = text;
    d.appendChild(s); d.textEl = s;
    return d;
  }
  // SVG <text> (inside diagrams). size is in the diagram's user units.
  function svgText(parent, { id, x, y, text = '', size = 'label', weight = 'semibold', color = 'ink', anchor = 'middle', baseline = 'middle', halo = true } = {}) {
    const t = svg('text', { id: id || nid('svgtext'), x, y, 'text-anchor': anchor, 'dominant-baseline': baseline, 'font-size': FS(size), 'font-weight': WT(weight), fill: col(color), 'font-family': 'Inter, sans-serif' }, parent);
    if (halo) { t.setAttribute('paint-order', 'stroke'); t.setAttribute('stroke', C.bg); t.setAttribute('stroke-width', 5); t.setAttribute('stroke-linejoin', 'round'); }
    t.dataset.role = 'text';
    t.textContent = text;
    return t;
  }
  // full-stage SVG layer (stage pixel coordinates)
  function layer(parent, id) {
    const s = svg('svg', { id: id || nid('layer'), width: W, height: H, viewBox: `0 0 ${W} ${H}` }, parent);
    Object.assign(s.style, { position: 'absolute', left: 0, top: 0, overflow: 'visible', pointerEvents: 'none' });
    s.dataset.layer = '1';
    return s;
  }
  // SVG drawing surface placed in a grid box. Default user units == pixels (w=box.w, h=box.h).
  function diagram(parent, { id, box, w, h } = {}) {
    w = w || Math.round(box.w); h = h || Math.round(box.h);
    const s = svg('svg', { id: id || nid('diagram'), viewBox: `0 0 ${w} ${h}`, preserveAspectRatio: 'xMidYMid meet' }, parent);
    place(s, box); s.style.overflow = 'visible';
    const g = svg('g', { id: (id || 'diagram') + '.content' }, s);
    const k = Math.min(box.w / w, box.h / h), ox = box.x + (box.w - w * k) / 2, oy = box.y + (box.h - h * k) / 2;
    return { svg: s, g, w, h, box, scale: k, toScreen: (x, y) => ({ x: ox + x * k, y: oy + y * k }) };
  }
  // reusable SVG asset from the cache: parts are elements with data-part="name"
  function asset(parent, { id, slug, box }) {
    const A = (window.ASSETS || {})[slug];
    if (!A) throw new Error('asset not loaded: ' + slug);
    const vb = (A.viewBox || '0 0 400 400').split(/[ ,]+/).map(Number);
    let d;
    if (parent instanceof SVGElement) {
      // inside a diagram: nested <svg> positioned in the parent's own units (box = {x, y, w, h} in those units)
      const s = svg('svg', { id: id || nid('asset'), x: box.x, y: box.y, width: box.w, height: box.h, viewBox: vb.join(' '), preserveAspectRatio: 'xMidYMid meet' }, parent);
      s.style.overflow = 'visible';
      const g = svg('g', { id: (id || 'asset') + '.content' }, s);
      d = { svg: s, g, w: vb[2], h: vb[3], box,
        toScreen: (x, y) => { const p = new DOMPoint(x, y).matrixTransform(s.getScreenCTM()), R = ctx.root.getBoundingClientRect(); return { x: p.x - R.left, y: p.y - R.top }; } };
    } else {
      d = diagram(parent, { id: id || nid('asset'), box, w: vb[2], h: vb[3] });
      d.svg.setAttribute('viewBox', vb.join(' '));
    }
    const tmp = new DOMParser().parseFromString(A.svg, 'image/svg+xml').documentElement;
    // every placed copy gets its own ids: the same picture is often used in several scenes, and duplicate
    // ids would make url(#filter/gradient) resolve into another (hidden) scene, which renders nothing
    const uniq = `${scene.id}-${autoId++}`.replace(/[^\w-]/g, '_');
    const ren = {};
    tmp.querySelectorAll('[id]').forEach(e => { ren[e.id] = `${e.id}__${uniq}`; e.id = ren[e.id]; });
    if (Object.keys(ren).length) tmp.querySelectorAll('*').forEach(e => {
      for (const a of [...e.attributes]) {
        if (a.name === 'id' || !a.value.includes('#')) continue;
        const v = a.value.replace(/url\(\s*(['"]?)#([^)'"]+)\1\s*\)/g, (m, q, i) => `url(#${ren[i] || i})`)
          .replace(/^#(.+)$/, (m, i) => (a.name === 'href' || a.name === 'xlink:href') ? `#${ren[i] || i}` : m);
        if (v !== a.value) e.setAttribute(a.name, v);
      }
    });
    [...tmp.childNodes].forEach(n => d.g.appendChild(document.importNode(n, true)));
    d.g.querySelectorAll('[data-part]').forEach(p => { if (!p.dataset.id) p.dataset.id = `${d.svg.dataset.id}.${p.dataset.part}`; });
    d.g.querySelectorAll('text').forEach(t => { t.dataset.role = 'text'; });
    d.svg.dataset.asset = slug;
    d.part = name => d.g.querySelector(`[data-part="${name}"]`);
    return d;
  }
  // centre of any element in stage coordinates (works through zoom/transforms)
  function centerOf(e) {
    const r = e.getBoundingClientRect(), R = ctx.root.getBoundingClientRect();
    return { x: r.left - R.left + r.width / 2, y: r.top - R.top + r.height / 2 };
  }
  function fade(e, p, { dx = 0, dy = 0, scale = 1 } = {}) {
    p = clamp(p);
    e.style.opacity = p;
    const s = lerp(scale, 1, p);
    e.style.transform = `translate(${(1 - p) * dx}px, ${(1 - p) * dy}px) scale(${s})`;
    if (e instanceof SVGElement) { e.style.transformBox = 'fill-box'; e.style.transformOrigin = 'center'; }
    e.style.visibility = p <= 0.001 ? 'hidden' : 'visible';
  }
  function drawPath(p, u) {         // stroke reveal 0..1
    if (!p._len) p._len = p.getTotalLength() + 1;
    p.style.strokeDasharray = p._len; p.style.strokeDashoffset = p._len * (1 - clamp(u));
  }
  function typewriter(e, u) {
    const target = e.textEl || e;
    if (target.dataset.full == null) target.dataset.full = target.textContent;
    const full = target.dataset.full; target.textContent = full.slice(0, Math.round(full.length * clamp(u)));
  }

  // ---------------- components ----------------
  function title(parent, { id, kicker, text: txt, sub, box = grid.box(1, 2, 10, 4), accent = 'blue', align = 'left', size = 'display' }) {
    const root = div(parent, { id: id || nid('title'), box, style: { display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: align === 'center' ? 'center' : 'flex-start', textAlign: align, gap: '14px' } });
    const lines = [];
    const mk = (t, o) => { const s = document.createElement('div'); s.dataset.role = 'text'; s.dataset.id = root.dataset.id + '.' + lines.length; s.textContent = t; Object.assign(s.style, o); root.appendChild(s); lines.push(s); };
    if (kicker) mk(kicker, { fontSize: FS('label') + 'px', fontWeight: 700, letterSpacing: '.24em', textTransform: 'uppercase', color: col(accent) });
    mk(txt, { fontSize: FS(size) + 'px', fontWeight: 800, lineHeight: 1.05, letterSpacing: '-.02em', color: C.ink });
    if (sub) mk(sub, { fontSize: FS('body') + 'px', fontWeight: 500, color: C.muted, lineHeight: 1.3 });
    return { el: root, lines, set(p) { lines.forEach((l, i) => fade(l, clamp(p * 1.6 - i * 0.3), { dy: 24 })); root.style.opacity = p > 0 ? 1 : 0; } };
  }

  function bulletSteps(parent, { id, items, box, accent = 'blue', numbered = true, size = 'body' }) {
    const root = div(parent, { id: id || nid('steps'), box, style: { display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: '18px' } });
    const rows = items.map((it, i) => {
      const r = div(root, { id: root.dataset.id + '.row' + i, style: { display: 'flex', alignItems: 'center', gap: '16px' } });
      const chip = div(r, { id: root.dataset.id + '.chip' + i, style: { width: '44px', height: '44px', borderRadius: '50%', flex: 'none', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: '20px', background: C.surface2, color: C.muted } });
      chip.dataset.role = 'text'; chip.textContent = numbered ? String(i + 1) : '•';
      const lab = document.createElement('div'); lab.dataset.role = 'text'; lab.dataset.id = root.dataset.id + '.label' + i;
      Object.assign(lab.style, { fontSize: FS(size) + 'px', fontWeight: 600, color: C.ink, lineHeight: 1.2 }); lab.textContent = it; r.appendChild(lab);
      return { r, chip, lab };
    });
    return {
      el: root, rows,
      // p: overall visibility, active: float index of highlighted row (-1 = none), revealed: how many rows are shown (float)
      set(p, active = -1, revealed = items.length) {
        root.style.opacity = clamp(p);
        rows.forEach(({ r, chip, lab }, i) => {
          const rv = clamp(revealed - i), a = active < -0.5 ? 0 : clamp(1 - Math.abs(active - i));
          r.style.opacity = rv * (active < -0.5 ? 1 : lerp(0.42, 1, a));
          r.style.transform = `translateX(${(1 - rv) * -24 + a * 10}px)`;
          chip.style.background = lerpColor(C.surface2, accent, a);
          chip.style.color = lerpColor(C.muted, C.white, a);
          lab.style.color = lerpColor(C.muted, C.ink, Math.max(a, active < -0.5 ? 1 : 0));
        });
      },
    };
  }

  // label box with a leader line to a target ({x,y} stage coords, an element, or a function returning {x,y})
  function callout(parent, { id, text: txt, sub, box, target, accent = 'amber', dot = true }) {
    id = id || nid('callout');
    const lay = layer(parent, id + '.line');
    const line = svg('line', { id: id + '.leader', stroke: col(accent), 'stroke-width': 2.5, 'stroke-dasharray': '6 6', 'stroke-linecap': 'round' }, lay);
    const ring = svg('circle', { id: id + '.dot', r: 7, fill: col(accent), stroke: C.bg, 'stroke-width': 3 }, lay);
    const root = div(parent, { id, box, style: { display: 'flex', flexDirection: 'column', justifyContent: 'center', borderLeft: `4px solid ${col(accent)}`, paddingLeft: '14px', boxSizing: 'border-box' } });
    const a = document.createElement('div'); a.dataset.role = 'text'; a.dataset.id = id + '.text'; a.textContent = txt;
    Object.assign(a.style, { fontSize: FS('label') + 'px', fontWeight: 800, color: col(accent), letterSpacing: '.02em', lineHeight: 1.15 }); root.appendChild(a);
    if (sub) { const b = document.createElement('div'); b.dataset.role = 'text'; b.dataset.id = id + '.sub'; b.textContent = sub; Object.assign(b.style, { fontSize: FS('small') + 'px', fontWeight: 500, color: C.muted, marginTop: '4px', lineHeight: 1.2 }); root.appendChild(b); }
    const tgt = () => typeof target === 'function' ? target() : (target instanceof Element ? centerOf(target) : target);
    return {
      el: root,
      set(p) {
        p = clamp(p);
        fade(root, clamp(p * 2), { dx: -12 });
        const T = tgt();
        if (!T || p <= 0) { lay.style.opacity = 0; return; }
        lay.style.opacity = 1;
        const ax = T.x < box.x ? box.x : T.x > box.x + box.w ? box.x + box.w : box.x + box.w / 2;
        const ay = (T.x < box.x || T.x > box.x + box.w) ? box.y + box.h / 2 : (T.y < box.y ? box.y : box.y + box.h);
        const u = ease('power2.out')(clamp(p * 1.6 - 0.2));
        line.setAttribute('x1', ax); line.setAttribute('y1', ay);
        line.setAttribute('x2', lerp(ax, T.x, u)); line.setAttribute('y2', lerp(ay, T.y, u));
        ring.setAttribute('cx', T.x); ring.setAttribute('cy', T.y);
        ring.style.opacity = dot ? clamp(p * 2.5 - 1.5) : 0;
      },
    };
  }

  // arrow drawn in its parent's coordinate system (stage layer or diagram.g)
  function arrow(parent, { id, from, to, color = 'ink', width = 4, bend = 0, head = 16 }) {
    id = id || nid('arrow');
    const g = svg('g', { id }, parent);
    const [x1, y1] = from, [x2, y2] = to, mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
    const L = Math.hypot(x2 - x1, y2 - y1) || 1, nx = -(y2 - y1) / L, ny = (x2 - x1) / L;
    const p = svg('path', { id: id + '.shaft', d: `M${x1},${y1} Q${mx + nx * bend},${my + ny * bend} ${x2},${y2}`, fill: 'none', stroke: col(color), 'stroke-width': width, 'stroke-linecap': 'round' }, g);
    const hd = svg('path', { id: id + '.head', d: `M0,0 L${-head},${-head * 0.55} L${-head},${head * 0.55} Z`, fill: col(color) }, g);
    const len = p.getTotalLength();
    return {
      el: g, path: p,
      set(u, opacity = 1) {
        u = clamp(u); g.style.opacity = u > 0 ? opacity : 0;
        drawPath(p, u);
        const L2 = Math.max(0.01, len * u), a = p.getPointAtLength(L2), b = p.getPointAtLength(Math.max(0, L2 - 2));
        hd.setAttribute('transform', `translate(${a.x},${a.y}) rotate(${Math.atan2(a.y - b.y, a.x - b.x) * 180 / Math.PI})`);
      },
    };
  }

  // path with particles flowing along it. set(t, opacity)
  function flowPath(parent, { id, d, color = 'cyan', n = 10, speed = 120, r = 5, track = true, width = 6, trackOpacity = 0.3 }) {
    id = id || nid('flow');
    const g = svg('g', { id }, parent);
    const p = svg('path', { id: id + '.track', d, fill: 'none', stroke: col(color), 'stroke-width': width, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', opacity: track ? trackOpacity : 0 }, g);
    const L = p.getTotalLength();
    const dots = Array.from({ length: n }, (_, i) => svg('circle', { id: `${id}.p${i}`, r, fill: col(color) }, g));
    return {
      el: g, path: p,
      set(t, opacity = 1, reveal = 1) {
        g.style.opacity = clamp(opacity);
        drawPath(p, reveal);
        dots.forEach((c, i) => {
          const s = (((t * speed + i * L / n) % L) + L) % L, pt = p.getPointAtLength(s);
          c.setAttribute('cx', pt.x); c.setAttribute('cy', pt.y);
          c.style.opacity = Math.min(1, s / 30, (L - s) / 30) * (s <= L * clamp(reveal) ? 1 : 0);
        });
      },
    };
  }

  // KaTeX equation sequence. steps: ['a^2+b^2=c^2', ...] or [['a^2','+','b^2','=','c^2'], ...] (terms)
  function equationSteps(parent, { id, box, steps, size = 44, accent = 'amber', align = 'center', mode = 'replace' }) {
    id = id || nid('eq');
    const root = div(parent, { id, box, style: mode === 'stack' ? { display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: '14px', alignItems: align === 'center' ? 'center' : 'flex-start' } : {} });
    const norm = steps.map(s => Array.isArray(s) ? s : [s]);
    const rows = norm.map((terms, k) => {
      const r = div(root, { id: `${id}.row${k}`, style: mode === 'stack' ? { display: 'flex', alignItems: 'baseline', gap: '0.25em', fontSize: size + 'px', color: C.ink } : { position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: align === 'center' ? 'center' : 'flex-start', gap: '0.25em', fontSize: size + 'px', color: C.ink } });
      r.dataset.role = 'text'; r.dataset.label = terms.join(' ');
      const spans = terms.map((tm, j) => {
        const s = document.createElement('span');
        s.innerHTML = window.katex ? katex.renderToString(String(tm), { throwOnError: false, displayMode: false }) : tm;
        r.appendChild(s);
        const prev = norm[k - 1];
        return { s, isNew: !prev || prev[j] !== tm };
      });
      return { r, spans };
    });
    return {
      el: root,
      set(p, step = 0) {
        root.style.opacity = clamp(p);
        rows.forEach(({ r, spans }, k) => {
          if (mode === 'stack') {
            const v = clamp(step - k + 1);
            r.style.opacity = v * (Math.round(step) === k ? 1 : 0.55);
            r.style.transform = `translateY(${(1 - v) * 16}px)`;
            spans.forEach(({ s, isNew }) => { s.style.color = isNew && Math.round(step) === k && k > 0 ? col(accent) : C.ink; });
            return;
          }
          const u = clamp(step - (k - 1));          // 0..1 transition into row k
          const outU = k === rows.length - 1 ? 0 : clamp(step - k); // transition out of row k
          const outF = ease('power2.in')(clamp(outU / 0.45));         // old row leaves in the first 45%
          const inF = k === 0 ? 1 : clamp((u - 0.45) / 0.15);          // new row arrives after that
          r.style.opacity = Math.min(inF, 1 - outF);
          r.style.visibility = Math.min(inF, 1 - outF) <= 0 ? 'hidden' : 'visible';
          r.style.transform = `translateY(${-outF * 20}px)`;
          spans.forEach(({ s, isNew }, j) => {
            const o = k === 0 || !isNew ? 1 : ease('power2.out')(clamp((u - 0.5 - j * 0.07) / 0.3));
            s.style.opacity = o;
            s.style.display = 'inline-block';
            s.style.transform = `translateY(${(1 - o) * 14}px)`;
            s.style.color = isNew && k > 0 && Math.abs(step - k) < 0.5 ? col(accent) : C.ink;
          });
        });
      },
    };
  }

  // function plot. fns: [{f: x => Math.sin(x), color:'blue', label:'sin x'}]. Curves are evaluated, never drawn by hand.
  function plot(parent, { id, box, x: [x0, x1], y: [y0, y1], fns = [], xLabel = '', yLabel = '', xTicks = 5, yTicks = 4, gridLines = true, samples = 240 }) {
    id = id || nid('plot');
    const D = diagram(parent, { id, box });
    const m = { l: 64, r: 24, t: 20, b: 52 }, pw = D.w - m.l - m.r, ph = D.h - m.t - m.b;
    const X = x => m.l + (x - x0) / (x1 - x0) * pw, Y = y => m.t + ph - (y - y0) / (y1 - y0) * ph;
    const axes = svg('g', { id: id + '.axes' }, D.g);
    const fmt = v => Math.abs(v) >= 1000 ? v.toLocaleString('en-US') : +v.toFixed(2) + '';
    for (let i = 0; i <= xTicks; i++) {
      const v = x0 + (x1 - x0) * i / xTicks;
      if (gridLines) svg('line', { id: `${id}.gx${i}`, x1: X(v), x2: X(v), y1: m.t, y2: m.t + ph, stroke: C.line, 'stroke-width': 1, opacity: 0.5 }, axes);
      svgText(axes, { id: `${id}.tx${i}`, x: X(v), y: m.t + ph + 24, text: fmt(v), size: 18, color: 'muted', weight: 'regular', halo: false });
    }
    for (let i = 0; i <= yTicks; i++) {
      const v = y0 + (y1 - y0) * i / yTicks;
      if (gridLines) svg('line', { id: `${id}.gy${i}`, x1: m.l, x2: m.l + pw, y1: Y(v), y2: Y(v), stroke: C.line, 'stroke-width': 1, opacity: 0.5 }, axes);
      svgText(axes, { id: `${id}.ty${i}`, x: m.l - 12, y: Y(v), text: fmt(v), size: 18, color: 'muted', weight: 'regular', anchor: 'end', halo: false });
    }
    const zx = clamp(0, y0, y1) === 0 ? Y(0) : m.t + ph, zy = (0 >= x0 && 0 <= x1) ? X(0) : m.l;
    svg('line', { id: id + '.xaxis', x1: m.l, x2: m.l + pw, y1: zx, y2: zx, stroke: C.muted, 'stroke-width': 2 }, axes);
    svg('line', { id: id + '.yaxis', x1: zy, x2: zy, y1: m.t, y2: m.t + ph, stroke: C.muted, 'stroke-width': 2 }, axes);
    if (xLabel) svgText(axes, { id: id + '.xlabel', x: m.l + pw, y: m.t + ph + 24 + 26, text: xLabel, size: 20, anchor: 'end', color: 'ink' });
    if (yLabel) svgText(axes, { id: id + '.ylabel', x: m.l + 8, y: m.t + 2, text: yLabel, size: 20, anchor: 'start', color: 'ink' });
    const curves = fns.map((F, k) => {
      let d = '', pen = false;
      for (let i = 0; i <= samples; i++) {
        const xv = x0 + (x1 - x0) * i / samples, yv = F.f(xv);
        if (!Number.isFinite(yv) || yv < y0 - (y1 - y0) || yv > y1 + (y1 - y0)) { pen = false; continue; }
        d += (pen ? 'L' : 'M') + X(xv).toFixed(1) + ',' + Y(clamp(yv, y0 - (y1 - y0) * 0.02, y1 + (y1 - y0) * 0.02)).toFixed(1); pen = true;
      }
      const p = svg('path', { id: `${id}.curve${k}`, d: d || 'M0,0', fill: 'none', stroke: col(F.color || theme.accents[k]), 'stroke-width': F.width || 5, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, D.g);
      const dot = svg('circle', { id: `${id}.marker${k}`, r: 9, fill: col(F.color || theme.accents[k]), stroke: C.bg, 'stroke-width': 3 }, D.g);
      let lab = null;
      if (F.label) lab = svgText(D.g, { id: `${id}.flabel${k}`, x: 0, y: 0, text: F.label, size: 22, color: F.color || theme.accents[k], anchor: 'end' });
      return { F, p, dot, lab };
    });
    return {
      el: D.svg, D, X, Y,
      toScreen: (x, y) => D.toScreen(X(x), Y(y)),
      // p: overall opacity; draw: 0..1 (or array per curve); marker: x value to mark on every curve (or null)
      set(p, draw = 1, marker = null) {
        D.svg.style.opacity = clamp(p);
        curves.forEach(({ F, p: path, dot, lab }, k) => {
          const u = Array.isArray(draw) ? draw[k] ?? 0 : draw;
          drawPath(path, u);
          const xm = marker == null ? null : (typeof marker === 'number' ? marker : marker[k]);
          const yv = xm == null ? NaN : F.f(xm);
          const show = xm != null && Number.isFinite(yv) && u > 0;
          dot.style.opacity = show ? 1 : 0;
          if (show) { dot.setAttribute('cx', X(xm)); dot.setAttribute('cy', Y(clamp(yv, y0, y1))); }
          if (lab) { const xe = x0 + (x1 - x0) * clamp(u) * 0.98, ye = F.f(xe); lab.style.opacity = clamp(u * 3 - 2); if (Number.isFinite(ye)) { lab.setAttribute('x', X(xe) - 16); lab.setAttribute('y', Y(clamp(ye, y0, y1)) - 4); } }
        });
      },
    };
  }

  // split screen with two titled panels. Returns inner boxes for placing content.
  function compare(parent, { id, box = grid.full(), left, right, gap = 24 }) {
    id = id || nid('compare');
    const w = (box.w - gap) / 2, head = 64;
    const mk = (side, x, spec) => {
      const b = { x, y: box.y, w, h: box.h };
      const p = div(parent, { id: `${id}.${side}`, box: b, style: { background: C.surface, borderRadius: theme.radius.lg + 'px', borderTop: `5px solid ${col(spec.accent || 'blue')}`, boxSizing: 'border-box' } });
      const t = text(parent, { id: `${id}.${side}.title`, box: { x: x + 24, y: box.y + 12, w: w - 48, h: head - 12 }, text: spec.title, size: 'h2', weight: 'black', color: spec.accent || 'blue', valign: 'middle' });
      const inner = { x: x + 24, y: box.y + head + 12, w: w - 48, h: box.h - head - 36 };
      inner.cx = inner.x + inner.w / 2; inner.cy = inner.y + inner.h / 2; inner.right = inner.x + inner.w; inner.bottom = inner.y + inner.h;
      return { p, t, inner };
    };
    const L = mk('left', box.x, left), R = mk('right', box.x + w + gap, right);
    return {
      left: L.inner, right: R.inner, el: [L.p, R.p],
      // focus: -1 left, +1 right, 0 both
      set(p, focus = 0) {
        [[L, -1], [R, 1]].forEach(([P, s]) => {
          const dim = focus === 0 ? 1 : lerp(1, 0.45, clamp(-s * focus));
          P.p.style.opacity = clamp(p) * dim; P.t.style.opacity = clamp(p) * Math.max(dim, 0.6);
          P.p.style.transform = `translateY(${(1 - clamp(p)) * 20}px)`;
        });
      },
    };
  }

  // array of boxed values for algorithm scenes
  function arrayViz(parent, { id, box, values, accent = 'blue', showIndex = true }) {
    id = id || nid('array');
    const n = values.length, gap = 10;
    const cw = Math.min(96, (box.w - gap * (n - 1)) / n), total = cw * n + gap * (n - 1), x0 = box.x + (box.w - total) / 2;
    const y0 = box.y + Math.max(0, (box.h - cw - 110) / 2);
    const cells = values.map((v, i) => {
      const c = div(parent, { id: `${id}.cell${i}`, box: { x: x0 + i * (cw + gap), y: y0, w: cw, h: cw }, style: { borderRadius: '12px', display: 'flex', alignItems: 'center', justifyContent: 'center', boxSizing: 'border-box', border: `3px solid ${C.line}`, background: C.surface } });
      const s = document.createElement('span'); s.dataset.role = 'text'; s.textContent = v; Object.assign(s.style, { fontSize: Math.max(22, Math.min(36, cw * 0.42)) + 'px', fontWeight: 800, color: C.ink }); c.appendChild(s);
      let ix = null;
      if (showIndex) { ix = text(parent, { id: `${id}.idx${i}`, box: { x: x0 + i * (cw + gap), y: y0 + cw + 6, w: cw, h: 26 }, text: String(i), size: 18, color: 'faint', align: 'center', weight: 'semibold' }); }
      return { c, s, ix };
    });
    const ptrs = {};
    const cellCenter = i => ({ x: x0 + i * (cw + gap) + cw / 2, y: y0 + cw / 2, top: y0, bottom: y0 + cw });
    return {
      cells, cellCenter, el: cells.map(c => c.c),
      // state: {p, lo, hi, mid, found, pointers: {lo: 0, mid: 3.5, hi: 7}, marks: {i: 'red'|...}}
      set({ p = 1, lo = 0, hi = n - 1, mid = null, found = null, pointers = {}, marks = {} } = {}) {
        cells.forEach(({ c, s, ix }, i) => {
          const inR = clamp(Math.min(i - lo + 1, hi - i + 1));
          const isMid = mid != null ? clamp(1 - Math.abs(mid - i)) : 0, isF = found === i ? 1 : 0;
          let bg = lerpColor(C.surface, accent, isMid * 0.9), bd = lerpColor(C.line, accent, isMid);
          if (isF) { bg = C.green; bd = C.green; }
          if (marks[i]) { bg = lerpColor(C.surface, marks[i], 0.85); bd = col(marks[i]); }
          c.style.background = bg; c.style.borderColor = bd;
          c.style.opacity = clamp(p) * lerp(0.25, 1, inR);
          c.style.transform = `translateY(${(1 - clamp(p)) * 20 - (isMid || isF) * 6}px)`;
          if (ix) ix.style.opacity = clamp(p) * lerp(0.3, 1, inR);
        });
        Object.keys(ptrs).forEach(k => { if (!(k in pointers)) ptrs[k].style.opacity = 0; });
        Object.entries(pointers).forEach(([name, idx], k) => {
          if (!ptrs[name]) {
            ptrs[name] = text(parent, { id: `${id}.ptr.${name}`, box: { x: 0, y: y0 + cw + 38 + k * 30, w: 80, h: 28 }, text: '▲ ' + name, size: 20, weight: 'bold', color: theme.accents[(k + 1) % theme.accents.length], align: 'center' });
          }
          const e = ptrs[name];
          if (idx == null) { e.style.opacity = 0; return; }
          const cc = cellCenter(idx);
          e.style.left = (cc.x - 40) + 'px'; e.style.top = (y0 + cw + 38 + k * 30) + 'px'; e.style.opacity = clamp(p);
        });
      },
    };
  }

  function counter(parent, { id, box, from = 0, to = 100, decimals = 0, prefix = '', suffix = '', label, color = 'ink', size = 'display', align = 'left' }) {
    id = id || nid('counter');
    const root = div(parent, { id, box, style: { display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: align === 'center' ? 'center' : 'flex-start' } });
    const num = document.createElement('div'); num.dataset.role = 'text'; num.dataset.id = id + '.num';
    Object.assign(num.style, { fontSize: FS(size) + 'px', fontWeight: 800, color: col(color), fontVariantNumeric: 'tabular-nums', letterSpacing: '-.02em' }); root.appendChild(num);
    let lab = null;
    if (label) { lab = document.createElement('div'); lab.dataset.role = 'text'; lab.dataset.id = id + '.label'; lab.textContent = label; Object.assign(lab.style, { fontSize: FS('label') + 'px', fontWeight: 600, color: C.muted, marginTop: '4px' }); root.appendChild(lab); }
    return {
      el: root,
      set(p, progress = 1) {
        fade(root, p, { dy: 16 });
        const v = lerp(from, to, clamp(progress));
        num.textContent = prefix + v.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) + suffix;
      },
    };
  }

  // camera on a group: set({x, y, scale}) centres point (x,y) of the group's own coordinates.
  // For a diagram pass its size: h.cameraZoom(D.g, {w: D.w, h: D.h})
  function cameraZoom(target, { w = W, h = H } = {}) {
    const isSvg = target instanceof SVGElement;
    return {
      set({ x = w / 2, y = h / 2, scale = 1 } = {}) {
        const tr = `translate(${w / 2},${h / 2}) scale(${scale}) translate(${-x},${-y})`;
        if (isSvg) target.setAttribute('transform', tr);
        else { target.style.transformOrigin = '0 0'; target.style.transform = `translate(${w / 2}px,${h / 2}px) scale(${scale}) translate(${-x}px,${-y}px)`; }
      },
    };
  }

  // dialogue mode: two avatars (circle + initial), speaking one highlighted
  function speakerChips(parent, { id, speakers, box }) {
    id = id || nid('speakers');
    const root = div(parent, { id, box, style: { display: 'flex', alignItems: 'center', gap: '12px' } });
    const chips = speakers.map(sp => {
      const c = div(root, { id: `${id}.${sp.id}`, style: { width: '54px', height: '54px', borderRadius: '50%', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: '22px', border: `3px solid ${col(sp.color)}`, boxSizing: 'border-box', flex: 'none' } });
      c.dataset.role = 'text'; c.textContent = (sp.initial || sp.name || sp.id)[0].toUpperCase();
      return { sp, c };
    });
    return {
      el: root,
      set(p, active = null) {
        root.style.opacity = clamp(p);
        chips.forEach(({ sp, c }) => {
          const on = sp.id === active ? 1 : 0;
          c.style.background = on ? col(sp.color) : C.surface;
          c.style.color = on ? C.white : col(sp.color);
          c.style.transform = `scale(${on ? 1.12 : 0.92})`;
          c.style.opacity = on ? 1 : 0.6;
        });
      },
    };
  }

  return {
    W, H, CAPTION_H, theme, C, grid, clamp, lerp, ease, col, alpha, lerpColor,
    at, tween, ramp, inOut, pulse, keys, rand, activeSentence,
    svg, el, div, text, svgText, layer, diagram, asset, centerOf, fade, drawPath, typewriter,
    title, bulletSteps, callout, arrow, flowPath, equationSteps, plot, compare, arrayViz, counter, cameraZoom, speakerChips,
  };
}
