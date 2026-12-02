// Deterministic layout probe used by the validator. Returns a list of issue strings for the current frame
// plus a little telemetry. Runs inside the page after renderFrame(t).
const W = 1280, H = 720, CAP_TOP = 630, MIN_FONT = 18, TOL = 3;

function effOpacity(e, stop) {
  let o = 1;
  for (let n = e; n && n !== stop.parentElement; n = n.parentElement) {
    const cs = getComputedStyle(n);
    if (cs.display === 'none' || cs.visibility === 'hidden') return 0;
    o *= parseFloat(cs.opacity);
    if (o < 0.02) return 0;
  }
  return o;
}
function fontPx(e) {
  const cs = getComputedStyle(e), fs = parseFloat(cs.fontSize);
  if (e instanceof SVGElement) {
    const m = e.getScreenCTM(); return m ? fs * Math.hypot(m.a, m.b) : fs;
  }
  const r = e.getBoundingClientRect();
  const k = e.offsetWidth > 0 ? r.width / e.offsetWidth : 1;
  return fs * k;
}
const label = e => {
  const id = e.dataset.id || (e.closest('[data-id]') || {}).dataset?.id || e.tagName;
  const txt = (e.dataset.label || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40);
  return txt ? `${id} "${txt}"` : id;
};
const R = r => `[x=${Math.round(r.left)},y=${Math.round(r.top)},w=${Math.round(r.width)},h=${Math.round(r.height)}]`;

export function collect(root, opts = {}) {
  const issues = [];
  const all = [...root.querySelectorAll('[data-id]')];
  const vis = [];
  for (const e of all) {
    const r = e.getBoundingClientRect();
    if (r.width * r.height <= 0) continue;
    const o = effOpacity(e, root);
    if (o < 0.05) continue;
    vis.push({ e, r, o });
  }
  // out of frame
  for (const { e, r } of vis) {
    if (e.dataset.layer) continue;
    if (r.left < -TOL || r.top < -TOL || r.right > W + TOL || r.bottom > H + TOL)
      issues.push(`OUT_OF_FRAME: ${label(e)} at ${R(r)} extends outside the 1280x720 frame`);
  }
  // text checks
  const texts = [...root.querySelectorAll('[data-role="text"]')].map(e => {
    // use the tight box of the text content (Range) so big containers don't count
    const rg = document.createRange(); rg.selectNodeContents(e);
    let r = rg.getBoundingClientRect();
    if (r.width * r.height <= 0) r = e.getBoundingClientRect();
    return { e, r, o: effOpacity(e, root) };
  }).filter(x => x.o >= 0.15 && x.r.width * x.r.height > 0 && (x.e.textContent || '').trim());
  let words = 0;
  for (const { e, r, o } of texts) {
    const fp = fontPx(e);
    if (fp < MIN_FONT - 0.5 && o > 0.9) issues.push(`TEXT_TOO_SMALL: ${label(e)} renders at ${fp.toFixed(1)}px (minimum ${MIN_FONT}px)`);
    if (r.bottom > CAP_TOP + TOL) issues.push(`TEXT_IN_CAPTION_ZONE: ${label(e)} at ${R(r)} reaches y=${Math.round(r.bottom)}; text must stay above y=${CAP_TOP}`);
    if (!e.parentElement.closest('[data-role="text"]'))
      words += ((e.textContent || '').match(/[A-Za-z]{2,}/g) || []).length;
  }
  for (let i = 0; i < texts.length; i++) for (let j = i + 1; j < texts.length; j++) {
    const a = texts[i], b = texts[j];
    if (a.e.contains(b.e) || b.e.contains(a.e)) continue;
    if (a.o < 0.5 || b.o < 0.5) continue;   // crossfades are fine
    const ix = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
    const iy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
    if (ix > 4 && iy > 4) issues.push(`TEXT_OVERLAP: ${label(a.e)} ${R(a.r)} overlaps ${label(b.e)} ${R(b.r)}`);
  }
  if (words > 28) issues.push(`TOO_MUCH_TEXT: ${words} words of text visible at once (keep it under ~20; narration carries detail)`);
  // visible text that is not tagged data-role="text"
  const tw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    const p = n.parentElement;
    if (!n.textContent.trim() || !p || seen.has(p)) continue;
    if (p.closest('[data-role="text"]') || p.closest('.katex-mathml') || ['STYLE', 'SCRIPT', 'TITLE', 'DESC'].includes(p.tagName)) continue;
    const r = p.getBoundingClientRect();
    if (r.width * r.height <= 0 || effOpacity(p, root) < 0.05) continue;
    seen.add(p);
    issues.push(`UNTAGGED_TEXT: visible text "${n.textContent.trim().slice(0, 30)}" in <${p.tagName.toLowerCase()}> lacks data-role="text"`);
  }
  // visible graphics outside any data-id
  const shapes = root.querySelectorAll('path,circle,rect,ellipse,line,polyline,polygon,text,img,div');
  let untagged = 0;
  for (const s of shapes) {
    if (s.closest('[data-id]')) continue;
    const r = s.getBoundingClientRect();
    if (r.width * r.height > 0 && effOpacity(s, root) >= 0.05) untagged++;
  }
  if (untagged) issues.push(`UNTAGGED_ELEMENTS: ${untagged} visible elements have no data-id (on themselves or an ancestor)`);
  if (opts.assets) {   // library-only mode: placed pictures must not cover text or reach the caption band
    for (const a of root.querySelectorAll('[data-asset]')) {
      if (effOpacity(a, root) < 0.3) continue;
      const content = a.querySelector('g') || a;
      const r = content.getBoundingClientRect();
      if (r.width * r.height <= 0) continue;
      if (r.bottom > CAP_TOP + 6) issues.push(`PICTURE_IN_CAPTION_ZONE: picture ${a.dataset.id} (${a.dataset.asset}) at ${R(r)} reaches y=${Math.round(r.bottom)}; keep pictures above y=${CAP_TOP}`);
      const ownSvg = a.parentElement && a.parentElement.closest('svg');
      for (const t of texts) {
        if (t.o < 0.5) continue;
        if (ownSvg && ownSvg.contains(t.e)) continue;        // labels drawn on the same diagram are intended
        const ix = Math.min(r.right, t.r.right) - Math.max(r.left, t.r.left), iy = Math.min(r.bottom, t.r.bottom) - Math.max(r.top, t.r.top);
        if (ix > 6 && iy > 6 && ix * iy > 0.15 * t.r.width * t.r.height)
          issues.push(`PICTURE_OVERLAPS_TEXT: picture ${a.dataset.id} (${a.dataset.asset}) ${R(r)} covers ${label(t.e)} ${R(t.r)}`);
      }
    }
  }
  return { issues: [...new Set(issues)], visible: vis.length, words };
}
