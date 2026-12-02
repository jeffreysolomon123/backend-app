// EXAMPLE (algorithm archetype): arrayViz with a moving pointer, per-cell marks, a counter and a step list.
// Sentences:
// 0 "Linear search checks each item, one by one, from the start."
// 1 "Here we are looking for the number forty-two."
// 2 "Each check compares one item with the target."
// 3 "We find it at index five, after six comparisons."
let S;
const VALUES = [17, 8, 23, 4, 31, 42, 15, 9];
const TARGET = 42, FOUND = VALUES.indexOf(TARGET);   // computed, not assumed

export default {
  setup(root, ctx) {
    const h = ctx.helpers, g = ctx.grid;
    S = {};
    S.heading = h.text(root, { id: 'heading', box: g.box(0, 0, 8, 1), text: 'Linear search', size: 'h1', weight: 'black' });
    S.target = h.text(root, { id: 'target', box: g.box(8, 0, 4, 1), text: `target = ${TARGET}`, size: 'h2', weight: 'black', color: 'amber', align: 'right', valign: 'middle' });
    S.arr = h.arrayViz(root, { id: 'arr', box: g.box(0, 1.5, 12, 3), values: VALUES, accent: 'blue' });
    S.count = h.counter(root, { id: 'count', box: g.box(0, 5, 4, 2), from: 0, to: FOUND + 1, label: 'comparisons', color: 'cyan', size: 'h1' });
    S.steps = h.bulletSteps(root, { id: 'steps', box: g.box(5, 5, 7, 2.6), items: ['Check the next item', 'Stop if it matches'], accent: 'blue' });
  },

  render(t, ctx) {
    const h = ctx.helpers;
    const s0 = h.at(0), s1 = h.at(1), s2 = h.at(2), s3 = h.at(3);
    h.fade(S.heading, h.tween(t, 0.1, 0.6), { dy: 16 });
    h.fade(S.target, h.tween(t, s1.start + 0.3, 0.6), { dx: 20 });

    // pointer hops cell to cell: one hop every `hop` seconds from sentence 2 until found
    const hop = (s3.start + 0.6 - s2.start) / FOUND;
    const raw = h.clamp((t - s2.start) / hop, 0, FOUND);
    const i = Math.floor(raw) + h.ease('power2.inOut')(h.clamp((raw - Math.floor(raw)) * 2.5));   // quick hop, then hold
    const checked = t < s2.start ? -1 : Math.min(FOUND, Math.floor(raw + 0.4));
    const marks = {};
    for (let k = 0; k < checked && k < FOUND; k++) marks[k] = 'red';            // rejected items
    const found = t > s3.start + 0.8 ? FOUND : null;
    S.arr.set({ p: h.tween(t, s0.start + 0.3, 0.7), mid: found == null && t >= s2.start ? i : null, found, marks, pointers: t >= s2.start ? { i } : {} });

    S.count.set(h.tween(t, s2.start, 0.4), (checked + 1) / (FOUND + 1));
    const active = t < s2.start ? -1 : (found != null ? 1 : 0);
    S.steps.set(h.tween(t, s0.mid, 0.6), active);
  },
};
