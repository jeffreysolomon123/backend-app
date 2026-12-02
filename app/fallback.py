"""Safe archetype: title + bulletSteps + callout, built deterministically from the storyboard.
Used when a generated scene still fails validation after the repair rounds."""
import json

TEMPLATE = r"""// SAFE FALLBACK SCENE (title + bulletSteps + callout), generated without the LLM.
let S;
const DATA = __DATA__;

export default {
  setup(root, ctx) {
    const h = ctx.helpers, g = ctx.grid;
    S = {};
    S.title = h.title(root, { id: 'fb.title', kicker: DATA.kicker, text: DATA.title, box: g.box(0, 0, 12, 2), accent: DATA.accent, size: 'h1' });
    S.steps = h.bulletSteps(root, { id: 'fb.steps', items: DATA.items, box: g.box(0, 2.2, 7, 5.6), accent: DATA.accent, size: DATA.items.length > 4 ? 'label' : 'body' });
    // right side: progress ring that advances with each beat
    S.D = h.diagram(root, { id: 'fb.ring', box: g.box(8, 2.2, 4, 4.2) });
    const cx = S.D.w / 2, cy = S.D.h / 2, r = Math.min(cx, cy) - 16;
    S.track = h.svg('circle', { id: 'fb.ring.track', cx, cy, r, fill: 'none', stroke: 'surface2', 'stroke-width': 14 }, S.D.g);
    S.arc = h.svg('circle', { id: 'fb.ring.arc', cx, cy, r, fill: 'none', stroke: DATA.accent, 'stroke-width': 14, 'stroke-linecap': 'round', transform: `rotate(-90 ${cx} ${cy})` }, S.D.g);
    S.spin = h.svg('circle', { id: 'fb.ring.spin', cx, cy, r: r - 26, fill: 'none', stroke: 'line', 'stroke-width': 3, 'stroke-dasharray': '6 14' }, S.D.g);
    S.num = h.svgText(S.D.g, { id: 'fb.ring.num', x: cx, y: cy, text: '1', size: 72, weight: 'black', color: 'ink', halo: false });
    S.cx = cx; S.cy = cy;
    S.call = h.callout(root, { id: 'fb.callout', text: DATA.items[0], box: g.box(8, 6.6, 4, 1.3), target: () => S.steps.rows[S.active || 0] ? h.centerOf(S.steps.rows[S.active || 0].chip) : null, accent: DATA.accent, dot: false });
  },

  render(t, ctx) {
    const h = ctx.helpers;
    const n = DATA.items.length;
    S.title.set(h.tween(t, 0.1, 0.8));
    const k = h.activeSentence(t);
    S.active = Math.min(k, n - 1);
    const kf = []; for (let i = 0; i < n; i++) { const s = h.at(i); kf.push([s.start - 0.1, i], [s.start + 0.35, i]); }
    const active = h.keys(t, kf);
    const revealed = h.keys(t, kf.map(([tt, v]) => [tt, v + 1]));
    S.steps.set(h.tween(t, 0.4, 0.6), active, revealed);
    S.D.svg.style.opacity = h.tween(t, 0.5, 0.6);
    const len = 2 * Math.PI * (Math.min(S.cx, S.cy) - 16);
    S.arc.style.strokeDasharray = len; S.arc.style.strokeDashoffset = len * (1 - (active + 1) / n);
    S.spin.setAttribute('transform', `rotate(${t * 20} ${S.cx} ${S.cy})`);
    S.num.textContent = String(S.active + 1);
    S.num.setAttribute('font-size', 72 * (1 + 0.08 * Math.max(0, 1 - Math.abs(t - h.at(S.active).start - 0.2) * 3)));
    // callout text = the current key phrase (the last beat's callout stays)
    const tx = S.call.el.querySelector('[data-role="text"]');
    tx.textContent = DATA.callouts[S.active] || '';
    S.call.set(DATA.callouts[S.active] ? h.inOut(t, h.at(S.active).start + 0.3, h.at(S.active).end + 0.2) : 0);
  },
};
"""


def short(s: str, n: int = 7) -> str:
    w = s.replace("\n", " ").split()
    return " ".join(w[:n]) + ("…" if len(w) > n else "")


def build(scene: dict, topic: str = "") -> str:
    sents = scene["sentences"]
    items = [short(s.get("key_text") or s["text"], 6) for s in sents]
    terms = [short(x, 4) for x in (scene.get("key_terms") or []) if x]
    callouts = [terms[i] if i < len(terms) else "" for i in range(len(sents))]
    data = {"title": short(scene.get("title") or scene["id"], 7), "kicker": short(topic or "Key idea", 5),
            "accent": scene.get("accent") or "blue", "items": items, "callouts": callouts}
    return TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False))
