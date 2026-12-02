// Composes all scene modules + timeline into window.renderFrame(globalT).
// URL params: job=<id>  [qa=1&scene=<sceneId>&file=<module path>]  (QA = single scene, no bg/captions)
import { theme, W, H } from './theme.js';
import { grid } from './grid.js';
import { makeHelpers, clamp, lerp } from './helpers.js';
import { collect } from './qa.js';

const Q = new URLSearchParams(location.search);
const JOB = Q.get('job'), QA = Q.get('qa') === '1';
window.ERRORS = [];
const err = (where, e) => { window.ERRORS.push(`${where}: ${e && e.stack ? e.stack.split('\n').slice(0, 3).join(' | ') : e}`); };
window.addEventListener('error', e => err('window', e.error || e.message));

const stage = document.getElementById('stage');
if (QA) document.body.classList.add('qa');
const XF = 0.4; // crossfade seconds

const manifest = await (await fetch(`/jobs/${JOB}/${Q.get('manifest') || 'manifest.json'}`, { cache: 'no-store' })).json();
const TL = manifest.timeline;
window.ASSETS = manifest.assets || {};

// relative-time scene description handed to scene code
function sceneCtx(sc) {
  const rel = x => +(x - sc.start).toFixed(3);
  return {
    id: sc.id, title: sc.title, archetype: sc.archetype, accent: sc.accent, dur: rel(sc.end),
    sentences: sc.sentences.map(s => ({ text: s.text, speaker: s.speaker, visual_beat: s.visual_beat, key_text: s.key_text,
      start: rel(s.start), end: rel(s.end), words: (s.words || []).map(w => ({ w: w.w, start: rel(w.start), end: rel(w.end) })) })),
  };
}

const scenes = [];
const list = QA ? TL.scenes.filter(s => s.id === Q.get('scene')) : TL.scenes;
for (const sc of list) {
  const root = document.createElement('div'); root.className = 'scene'; root.dataset.scene = sc.id;
  stage.appendChild(root);
  const ctx = { W, H, theme, grid, timeline: TL, scene: sceneCtx(sc), root };
  ctx.helpers = makeHelpers(ctx);
  const file = QA ? Q.get('file') : manifest.modules[sc.id];
  let mod = null;
  try {
    mod = (await import(`/jobs/${JOB}/${file}`)).default;
    mod.setup(root, ctx);
  } catch (e) { err(`setup(${sc.id})`, e); mod = null; }
  scenes.push({ sc, root, ctx, mod });
}

// ---------- background (seeded, pure in t) ----------
const NS = 'http://www.w3.org/2000/svg';
const bg = document.getElementById('bg'), dots = [];
if (!QA) {
  let s = 11; const r = () => ((s = (s * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < 44; i++) {
    const c = document.createElementNS(NS, 'circle'); c.setAttribute('r', (1 + r() * 1.6).toFixed(2)); c.setAttribute('fill', theme.color.blue);
    bg.appendChild(c); dots.push({ c, x: r() * W, y: r() * H, sp: 5 + r() * 9, ph: r() * 6.28 });
  }
}

// ---------- captions ----------
const cap = document.createElement('div'); cap.id = 'cap';
const capbox = document.createElement('div'); capbox.id = 'capbox'; cap.appendChild(capbox);
let chips = null;
if (!QA) {
  stage.appendChild(cap);
  if (TL.mode === 'dialogue') {
    const hc = makeHelpers({ scene: { id: 'player', sentences: [], dur: TL.duration }, root: stage });
    const wrap = document.createElement('div'); wrap.id = 'chips'; stage.appendChild(wrap);
    chips = hc.speakerChips(wrap, { id: 'chips', speakers: Object.entries(TL.speakers).map(([id, v]) => ({ id, name: v.name, color: v.color })), box: { x: 0, y: 0, w: 140, h: 56 } });
    chips.el.style.position = 'relative';
    capbox.style.maxWidth = '940px';
  }
}
const allSent = TL.scenes.flatMap(sc => sc.sentences);
let capKey = null, capWords = [];
function renderCaptions(T) {
  let cur = null;
  for (const s of allSent) if (T >= s.start - 0.05 && T <= s.end + 0.25) cur = s;
  if (!cur) { cap.style.opacity = 0; if (chips) chips.set(1, null); return; }
  if (capKey !== cur) {
    capKey = cur; capbox.innerHTML = '';
    if (TL.mode === 'dialogue' && cur.speaker) {
      const who = document.createElement('span'); who.className = 'who';
      const spk = TL.speakers[cur.speaker]; who.textContent = spk.name + ':'; who.style.color = theme.color[spk.color] || theme.color.ink;
      capbox.appendChild(who);
    }
    capWords = (cur.words || []).map(w => { const e = document.createElement('span'); e.className = 'w'; e.textContent = w.w + ' '; capbox.appendChild(e); return { e, w }; });
  }
  cap.style.opacity = Math.min(clamp((T - cur.start + 0.05) / 0.2), clamp((cur.end + 0.25 - T) / 0.2));
  capWords.forEach(({ e, w }) => { e.className = 'w' + (T >= w.start && T < w.end ? ' now' : T < w.start ? ' future' : ''); });
  if (chips) chips.set(1, T <= cur.end + 0.1 ? cur.speaker : null);
}

// ---------- frame ----------
function renderScene(S, t) {
  if (!S.mod) return;
  try { S.mod.render(t, S.ctx); } catch (e) { err(`render(${S.sc.id}, t=${t.toFixed(2)})`, e); }
  if (S.up) { try { S.up.after(); } catch (e) { err(`upgrade(${S.sc.id}, t=${t.toFixed(2)})`, e); } }
}
// optional end credits (only present when retrieved assets were used)
const CREDITS = manifest.credits || null;
let creditsEl = null;
if (CREDITS && !QA) {
  creditsEl = document.createElement('div');
  Object.assign(creditsEl.style, { position: 'absolute', inset: '0', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
    gap: '14px', background: 'rgba(6,10,24,.86)', opacity: 0, padding: '0 120px', textAlign: 'center' });
  creditsEl.innerHTML = `<div style="font-size:22px;font-weight:700;letter-spacing:.2em;color:${theme.color.muted}">ILLUSTRATION CREDITS</div>` +
    CREDITS.lines.map(l => `<div style="font-size:20px;font-weight:500;color:${theme.color.ink};line-height:1.35">${l.replace(/[<>&]/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c]))}</div>`).join('');
  stage.appendChild(creditsEl);
}
window.renderFrame = function (T) {
  if (QA) { scenes.forEach(S => { S.root.style.opacity = 1; renderScene(S, T); }); return; }
  const Tv = T;
  if (CREDITS) { T = Math.min(T, CREDITS.start - 0.001); creditsEl.style.opacity = clamp((Tv - CREDITS.start) / 0.5); }
  scenes.forEach((S, i) => {
    const a = i === 0 ? 1 : clamp((T - (S.sc.start - XF / 2)) / XF);
    const b = i === scenes.length - 1 ? 1 : 1 - clamp((T - (S.sc.end - XF / 2)) / XF);
    const op = Math.min(a, b);
    S.root.style.display = op > 0 ? 'block' : 'none';
    S.root.style.opacity = op;
    if (op > 0) renderScene(S, T - S.sc.start);
  });
  dots.forEach(d => {
    d.c.setAttribute('cx', (d.x + Math.sin(Tv * 0.3 + d.ph) * 14).toFixed(1));
    d.c.setAttribute('cy', (((d.y - Tv * d.sp) % H) + H) % H);
    d.c.setAttribute('opacity', (0.1 + 0.08 * Math.sin(Tv * 0.8 + d.ph)).toFixed(3));
  });
  renderCaptions(T);
};
window.qaCollect = () => collect(scenes[0] ? scenes[0].root : stage, { assets: Q.get('assets') === '1' });
window.sceneInfo = () => scenes.map(S => S.ctx.scene);

// warm up: lay out every scene so all fonts (Inter weights, KaTeX) load before capture
scenes.forEach(S => { S.root.style.display = 'block'; S.root.style.opacity = 0.001; for (const s of S.ctx.scene.sentences) renderScene(S, s.end); });
await document.fonts.ready;
await Promise.all(['400', '500', '600', '700', '800'].map(w => document.fonts.load(`${w} 20px Inter`)));
if (manifest.upgrades) {
  const U = await import('./upgrade.js');
  for (const S of scenes) {
    const specs = manifest.upgrades[S.sc.id];
    if (specs && specs.length) S.up = U.install(S.root, specs, err);
  }
}
window.renderFrame(0);
window.READY = true;
