// EXAMPLE (diagram archetype): flat SVG schematic with named parts, a camera, callouts tied to sentences,
// a looping heartbeat, and particles flowing along paths. Sentences:
// 0 "It has four chambers."  1 "The two on top, called atria, receive blood."
// 2 "The two below, called ventricles, pump it out."  3 "Valves between them keep blood flowing one way."
let S;

export default {
  setup(root, ctx) {
    const h = ctx.helpers, g = ctx.grid;
    S = {};
    S.heading = h.text(root, { id: 'heading', box: g.box(0, 0, 7, 1), text: 'Four chambers', size: 'h1', weight: 'black' });

    // diagram fills the left 7 columns; user units == pixels of the box
    S.D = h.diagram(root, { id: 'heart', box: g.box(0, 1, 7, 7) });
    const body = h.svg('g', { id: 'heart.body' }, S.D.g);
    S.cam = h.cameraZoom(body, { w: S.D.w, h: S.D.h });

    // blood paths drawn first so chambers sit on top
    S.blue = h.flowPath(body, { id: 'flow.blue', d: 'M450,170 L450,300 L540,312 L566,440 L520,472 L420,472', color: 'blue', n: 9, speed: 110, r: 6, width: 16, trackOpacity: 0.35 });
    S.red = h.flowPath(body, { id: 'flow.red', d: 'M840,300 L740,312 L714,440 L664,404 L640,190', color: 'red', n: 9, speed: 110, r: 6, width: 16, trackOpacity: 0.35 });

    const CH = {
      RA: { d: 'M480,335 C480,275 512,238 556,238 C590,238 612,258 616,290 L616,366 L500,366 C488,366 480,352 480,335 Z', c: 'blue', x: 548, y: 305, atrium: true },
      LA: { d: 'M800,335 C800,275 768,238 724,238 C690,238 668,258 664,290 L664,366 L780,366 C792,366 800,352 800,335 Z', c: 'red', x: 732, y: 305, atrium: true },
      RV: { d: 'M498,378 L634,378 L634,532 C570,505 505,450 490,410 C486,396 490,384 498,378 Z', c: 'blue', x: 570, y: 440 },
      LV: { d: 'M646,378 L782,378 C790,384 794,396 790,410 C775,450 710,505 646,532 Z', c: 'red', x: 710, y: 440 },
    };
    S.ch = {};
    for (const k in CH) {
      const c = CH[k];
      const grp = h.svg('g', { id: 'chamber.' + k }, body);
      const shape = h.svg('path', { id: 'chamber.' + k + '.shape', d: c.d, fill: c.c, stroke: 'ink', 'stroke-width': 3, 'stroke-linejoin': 'round' }, grp);
      const lab = h.svgText(grp, { id: 'chamber.' + k + '.label', x: c.x, y: c.y, text: k, size: 16, weight: 'black' });
      S.ch[k] = { ...c, grp, shape, lab };
    }
    // valves: short amber bars between atria and ventricles
    S.valves = [
      h.svg('path', { id: 'valve.tricuspid', d: 'M506,372 L610,372', stroke: 'amber', 'stroke-width': 7, 'stroke-linecap': 'round', fill: 'none' }, body),
      h.svg('path', { id: 'valve.mitral', d: 'M670,372 L774,372', stroke: 'amber', 'stroke-width': 7, 'stroke-linecap': 'round', fill: 'none' }, body),
    ];

    // callouts on the right, pointing at named parts. Function targets are re-evaluated every frame,
    // so they follow the camera; offset from the centre so the dot does not cover the part's label.
    const near = (el, dx, dy) => () => { const c = h.centerOf(el); return { x: c.x + dx, y: c.y + dy }; };
    S.cAtria = h.callout(root, { id: 'callout.atria', text: 'ATRIA', sub: 'receive blood', box: g.box(8, 1.2, 4, 1.3), target: near(S.ch.LA.shape, 40, -30), accent: 'blue' });
    S.cVent = h.callout(root, { id: 'callout.ventricles', text: 'VENTRICLES', sub: 'pump blood out', box: g.box(8, 3.4, 4, 1.3), target: near(S.ch.LV.shape, 30, -45), accent: 'red' });
    S.cValve = h.callout(root, { id: 'callout.valves', text: 'VALVES', sub: 'one-way doors', box: g.box(8, 5.6, 4, 1.3), target: S.valves[1], accent: 'amber' });
  },

  render(t, ctx) {
    const h = ctx.helpers;
    const s0 = h.at(0), s1 = h.at(1), s2 = h.at(2), s3 = h.at(3);
    h.fade(S.heading, h.tween(t, 0.1, 0.6), { dy: 16 });

    // camera: gentle push-in, then pull back slightly for the valves
    S.cam.set(h.keys(t, [[0, { x: 640, y: 385, scale: 1.2 }], [s1.start, { x: 640, y: 385, scale: 1.35 }], [s3.start, { x: 640, y: 385, scale: 1.35 }], [s3.start + 1, { x: 640, y: 380, scale: 1.25 }]]));

    // heartbeat: atria squeeze in phase 0-.16, ventricles .16-.46 of a 0.9 s cycle
    const c = (t / 0.9) % 1;
    const bump = (a, b) => (c <= a || c >= b ? 0 : Math.sin(Math.PI * (c - a) / (b - a)));
    let i = 0;
    for (const k in S.ch) {
      const ch = S.ch[k];
      const appear = h.tween(t, s0.start + i++ * 0.18, 0.5, 'back.out(1.6)');
      // emphasis follows the narration: atria on sentence 1, ventricles on sentence 2
      const emph = h.keys(t, [[s1.start - 0.1, 1], [s1.start + 0.3, ch.atrium ? 1 : 0.3], [s2.start - 0.1, ch.atrium ? 1 : 0.3], [s2.start + 0.3, ch.atrium ? 0.3 : 1], [s3.start - 0.1, ch.atrium ? 0.3 : 1], [s3.start + 0.3, 0.75]]);
      const squeeze = 1 - 0.06 * (ch.atrium ? bump(0, 0.16) : bump(0.16, 0.46));
      ch.grp.setAttribute('transform', `translate(${ch.x},${ch.y}) scale(${appear * squeeze}) translate(${-ch.x},${-ch.y})`);
      ch.grp.style.opacity = appear * h.lerp(0.3, 1, emph);
      ch.shape.setAttribute('stroke-width', 3 + 3 * Math.max(0, emph - 0.75) * 4);
    }

    S.valves.forEach((v, k) => { h.drawPath(v, h.tween(t, s3.start + 0.2 + k * 0.2, 0.5)); v.style.opacity = h.tween(t, s3.start, 0.2); });
    const flow = h.tween(t, s3.start + 0.4, 0.8);
    S.blue.set(t, flow, flow);
    S.red.set(t, flow, flow);

    S.cAtria.set(h.tween(t, s1.start + 0.2, 0.7));
    S.cVent.set(h.tween(t, s2.start + 0.2, 0.7));
    S.cValve.set(h.tween(t, s3.start + 0.2, 0.7));
  },
};
