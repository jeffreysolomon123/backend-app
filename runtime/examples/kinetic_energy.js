// EXAMPLE (equation + plot archetype): KaTeX equation built term by term, a computed plot with a moving
// marker, live counters, and a callout. Sentences:
// 0 "Kinetic energy is the energy of motion."
// 1 "It equals one half, times mass, times speed squared."
// 2 "Because speed is squared, doubling your speed quadruples the energy."
// 3 "That is why a fast car needs so much more distance to stop."
let S;
const MASS = 2;                         // kg — the plot is computed from the formula, never hand-drawn
const KE = v => 0.5 * MASS * v * v;

export default {
  setup(root, ctx) {
    const h = ctx.helpers, g = ctx.grid;
    S = {};
    S.title = h.title(root, { id: 'title', kicker: 'Energy of motion', text: 'Kinetic energy', box: g.box(0, 0, 6, 2), accent: 'amber', size: 'h1' });
    S.eq = h.equationSteps(root, {
      id: 'eq', box: g.box(0, 2, 6, 1.6), size: 46, accent: 'amber', align: 'left',
      steps: [['E_k', '=', '?'], ['E_k', '=', '\\tfrac{1}{2}', 'm', 'v^2']],
    });
    S.v = h.counter(root, { id: 'count.v', box: g.box(0, 4, 3, 1.6), from: 0, to: 10, decimals: 0, suffix: ' m/s', label: 'speed', color: 'cyan', size: 'h2' });
    S.e = h.counter(root, { id: 'count.e', box: g.box(3, 4, 3, 1.6), from: 0, to: 100, decimals: 0, suffix: ' J', label: 'energy (2 kg)', color: 'amber', size: 'h2' });
    S.plot = h.plot(root, { id: 'plot', box: g.box(6, 0.3, 6, 7.5), x: [0, 10], y: [0, 100], xTicks: 5, yTicks: 4, xLabel: 'speed v (m/s)', yLabel: 'energy (J)', fns: [{ f: KE, color: 'amber', label: '½mv²' }] });
    // callout points at the marker position for v = 10 (computed through the plot's own mapping)
    S.call = h.callout(root, { id: 'callout.4x', text: '2× speed → 4× energy', box: g.box(6.9, 1.1, 3.3, 1), target: () => S.plot.toScreen(10, KE(10)), accent: 'red' });
  },

  render(t, ctx) {
    const h = ctx.helpers;
    const s0 = h.at(0), s1 = h.at(1), s2 = h.at(2), s3 = h.at(3);
    S.title.set(h.tween(t, 0.1, 0.8));
    // equation: '?' first, then the formula assembles while sentence 1 is spoken
    S.eq.set(h.tween(t, s0.mid, 0.5), h.keys(t, [[s1.start + 0.2, 0], [s1.start + 1.6, 1]]));
    // plot appears with sentence 1, curve draws through sentence 2
    const draw = h.keys(t, [[s1.mid, 0], [s2.start + 0.4, 0.5], [s2.end, 1]]);
    // speed: 0 → 5 → 10 m/s (doubling), energy follows the formula exactly
    const v = h.keys(t, [[s2.start, 0], [s2.start + 1.0, 5], [s2.mid + 0.3, 5], [s2.end - 0.2, 10]]);
    S.plot.set(h.tween(t, s1.start, 0.6), draw, t > s2.start ? v : null);
    S.v.set(h.tween(t, s2.start - 0.3, 0.5), v / 10);
    S.e.set(h.tween(t, s2.start - 0.3, 0.5), KE(v) / 100);
    S.call.set(h.tween(t, s3.start, 0.8));
  },
};
