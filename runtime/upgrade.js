// Optional asset-upgrade layer. Loaded by the player ONLY when the manifest contains `upgrades`.
// install(): puts a restyled third-party SVG inside the scene's own group (same bbox), hides the original
//   drawing's paint (fill/stroke-opacity 0) while keeping every original element, id and geometry alive,
//   and mirrors the original's motion/opacity onto the asset each frame (pure: derived from the DOM state
//   that the scene's render(t) just produced).
// probe(): measures the original drawing over time so Python can decide whether an upgrade is safe.
const NS = 'http://www.w3.org/2000/svg';
const SHAPES = new Set(['path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon', 'use', 'image']);
const SKIP = new Set(['defs', 'clippath', 'mask', 'marker', 'pattern', 'lineargradient', 'radialgradient', 'symbol', 'filter', 'text', 'style']);
const GEOM = ['d', 'points', 'x', 'y', 'width', 'height', 'cx', 'cy', 'r', 'rx', 'ry', 'x1', 'y1', 'x2', 'y2', 'href', 'fill', 'stroke'];
const STYLE = ['fill', 'stroke', 'stroke-dasharray', 'stroke-dashoffset', 'clip-path', 'mask', 'filter'];

const SEP = String.fromCharCode(1);   // field separator for change signatures
const byId = (root, id) => root.querySelector(`[data-id="${CSS.escape(id)}"]`);
const ok = m => m && [m.a, m.b, m.c, m.d, m.e, m.f].every(Number.isFinite) && Math.abs(m.a * m.d - m.b * m.c) > 1e-9;
const M6 = m => [m.a, m.b, m.c, m.d, m.e, m.f];
const fromArr = a => new DOMMatrix(a);
const mstr = m => `matrix(${[m.a, m.b, m.c, m.d, m.e, m.f].map(v => +v.toFixed(5)).join(',')})`;

function relCTM(container, el) {
  const C = container.getCTM(), E = el.getCTM();
  if (!ok(C) || !E) return null;
  return DOMMatrix.fromMatrix(C).inverse().multiply(DOMMatrix.fromMatrix(E));
}
function effOpacity(el, stop) {
  let o = 1;
  for (let n = el; n && n !== stop; n = n.parentElement) {
    const cs = getComputedStyle(n);
    if (cs.display === 'none' || cs.visibility === 'hidden') return 0;
    o *= parseFloat(cs.opacity);
  }
  return o;
}
function commonAncestor(els) {
  let a = els[0].parentElement;
  while (a && !els.every(e => a.contains(e))) a = a.parentElement;
  return a;
}

export function resolve(root, targets, keep = []) {
  const els = targets.map(id => byId(root, id));
  const missing = targets.filter((id, i) => !els[i]);
  if (missing.length) return { error: `target not found: ${missing.join(', ')}` };
  if (els.some(e => !(e instanceof SVGGraphicsElement))) return { error: 'target is not an SVG element (HTML objects are not upgradable)' };
  let container, drawRoots, mode;
  const tag0 = els[0].tagName.toLowerCase();
  if (els.length === 1 && (tag0 === 'g' || tag0 === 'svg')) { container = els[0]; drawRoots = [...container.children]; mode = 'group'; }
  else {
    container = els.length === 1 ? els[0].parentElement : commonAncestor(els);
    if (!(container instanceof SVGGraphicsElement)) return { error: 'targets have no common SVG ancestor' };
    drawRoots = els; mode = 'siblings';
  }
  const keepSet = new Set(keep);
  const leaves = [];
  const walk = el => {
    const tag = el.tagName.toLowerCase();
    if (SKIP.has(tag) || el.dataset.upgrade) return;
    if (el.dataset.role === 'text' || (el.dataset.id && keepSet.has(el.dataset.id))) return;
    if (SHAPES.has(tag)) leaves.push(el);
    for (const c of el.children) walk(c);
  };
  drawRoots.forEach(walk);
  return { container, drawRoots, leaves, mode };
}

// ---------------- probe ----------------
export function probe(root, targets, keep, times) {
  const R = resolve(root, targets, keep);
  if (R.error) return { error: R.error };
  if (!R.leaves.length) return { error: 'no drawable shapes in target' };
  if (R.leaves.length > 600) return { error: `too many shapes (${R.leaves.length})` };
  const L = R.leaves.map(el => ({
    tag: el.tagName.toLowerCase(),
    id: el.dataset.id || (el.closest('[data-id]') || {}).dataset?.id || '',
    M: [], op: [], sig: [], bb: [],
  }));
  const cont = { scale: [], op: [], rect: [] };
  for (const t of times) {
    window.renderFrame(t);
    const sc = R.container.getScreenCTM();
    cont.scale.push(sc ? Math.hypot(sc.a, sc.b) : 0);
    cont.op.push(effOpacity(R.container, root.parentElement));
    const cr = R.container.getBoundingClientRect(); cont.rect.push([cr.left, cr.top, cr.width, cr.height]);
    R.leaves.forEach((el, i) => {
      const M = relCTM(R.container, el);
      L[i].M.push(M ? M6(M) : null);
      L[i].op.push(+effOpacity(el, R.container).toFixed(4));
      L[i].sig.push([...GEOM.map(a => el.getAttribute(a) ?? ''), ...STYLE.map(p => el.style.getPropertyValue(p))].join(SEP));
      let bb = null;
      try {
        const b = el.getBBox();
        if (M) {
          const pts = [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]].map(([x, y]) => new DOMPoint(x, y).matrixTransform(M));
          const xs = pts.map(p => p.x), ys = pts.map(p => p.y);
          bb = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
        }
      } catch (e) { /* not rendered */ }
      L[i].bb.push(bb);
    });
  }
  return { mode: R.mode, leaves: L, container: cont };
}

// ---------------- install + per-frame mirroring ----------------
export function install(root, specs, report) {
  // resolve every spec against the untouched DOM first (insertions would shift structure)
  const items = specs.map(spec => ({ spec, R: resolve(root, spec.targets, spec.keep || []) }));
  const live = [];
  for (const { spec, R } of items) {
    if (R.error) { report(`upgrade ${spec.id}`, R.error); continue; }
    try {
      R.leaves.forEach(el => {
        el.style.setProperty('fill-opacity', '0', 'important');
        el.style.setProperty('stroke-opacity', '0', 'important');
        if (el.tagName.toLowerCase() === 'image') el.style.setProperty('opacity', '0', 'important');
      });
      const doc = new DOMParser().parseFromString(spec.svg, 'image/svg+xml').documentElement;
      const wrap = document.createElementNS(NS, 'g');
      wrap.dataset.id = `upgrade.${spec.id}`; wrap.dataset.upgrade = spec.id;
      for (const n of [...doc.childNodes]) wrap.appendChild(document.importNode(n, true));
      const F = fromArr(spec.fit);
      wrap.setAttribute('transform', mstr(F));
      if (R.mode === 'group') R.container.insertBefore(wrap, R.container.firstChild);
      else {
        const first = R.drawRoots.slice().sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))[0];
        let anchor = first; while (anchor.parentElement !== R.container) anchor = anchor.parentElement;
        R.container.insertBefore(wrap, anchor);
      }
      const parts = (spec.parts || []).map(p => {
        const el = wrap.querySelector('#' + CSS.escape(p.el));
        if (!el) throw new Error(`asset part #${p.el} missing`);
        const base = el.transform.baseVal.consolidate();
        const T = base ? DOMMatrix.fromMatrix(base.matrix) : new DOMMatrix();
        const A = DOMMatrix.fromMatrix(wrap.getCTM()).inverse().multiply(DOMMatrix.fromMatrix(el.parentNode.getCTM()));
        return { ...p, node: el, T, A, mref: fromArr(p.mref).inverse() };
      });
      const uni = spec.uniform ? { ...spec.uniform, mrefInv: fromArr(spec.uniform.mref).inverse() } : null;
      live.push({ spec, R, wrap, F, parts, uni });
    } catch (e) { report(`upgrade ${spec.id}`, e); }
  }
  return {
    after() {
      for (const U of live) {
        const C = U.R.container.getCTM();
        if (!ok(C)) { U.wrap.style.opacity = 0; continue; }
        let W = U.F;
        if (U.uni) {
          const leaf = U.R.leaves[U.uni.rep], M = relCTM(U.R.container, leaf);
          const D = M ? M.multiply(U.uni.mrefInv) : new DOMMatrix();
          W = D.multiply(U.F);
          U.wrap.setAttribute('transform', mstr(W));
          U.wrap.style.opacity = Math.min(1, effOpacity(leaf, U.R.container) / U.uni.opmax);
        }
        for (const p of U.parts) {
          const leaf = U.R.leaves[p.rep], M = relCTM(U.R.container, leaf);
          const D = M ? M.multiply(p.mref) : new DOMMatrix();
          const WA = W.multiply(p.A);
          p.node.setAttribute('transform', mstr(WA.inverse().multiply(D).multiply(WA).multiply(p.T)));
          p.node.style.opacity = Math.min(1, effOpacity(leaf, U.R.container) / p.opmax);
        }
      }
    },
  };
}
