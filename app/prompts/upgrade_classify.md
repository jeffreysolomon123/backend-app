You audit the diagram of one scene of an animated STEM explainer. The scene is a JavaScript module that builds SVG elements; every element has a data-id (the `id` passed to `h.svg(...)`, `h.svgText(...)`, components, etc.).

List the OBJECTS drawn in the scene's diagram and classify each one:
- `real_object`: a physical thing someone could photograph or hold: battery, cell, heart, lung, engine, piston, flask, beaker, column, planet, sun, gear, wheel, bulb, magnet, leaf, cell organelle, tooth, car, bridge…
- `abstract`: anything diagrammatic: arrows, boxes, panels, graphs/axes/plots, equations, particles/dots/atoms/ions/electrons/molecules drawn as circles, flow paths, wires and connection lines, labels, highlight rings, callout lines, grids, arrays, progress indicators, numbers.

Return JSON:
{"objects": [{"name": string, "kind": "real_object" | "abstract",
              "element_ids": [string],      // the data-ids that DRAW this object, exactly as they exist at runtime (expand ids built in loops, e.g. 'e.anode.0','e.anode.1'). Never include text labels.
              "query": string,              // real_object only: 3-6 search words for an illustration of it, e.g. "zinc carbon battery cell cross section"
              "view": string}]}             // real_object only: how it is drawn: "cross-section", "outside view", "icon", "schematic"…
Rules:
- For a real object, prefer the id of ONE group (`g`) that contains exactly that object's shapes; otherwise list every shape id that draws it.
- Do not list callouts, headings or other HTML components; only things inside SVG diagrams.
- Be conservative: when unsure whether something is a real object, call it abstract.
