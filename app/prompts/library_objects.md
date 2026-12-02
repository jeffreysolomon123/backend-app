You plan the visuals of one scene of an animated STEM explainer. List the PHYSICAL OBJECTS that should appear on screen: things someone could photograph or hold (flask, beaker, microscope, battery, heart, lung, cell, mitochondrion, mouse, plant, planet, gear, engine, wheel, bulb…).

Do NOT list abstract things: arrows, particles, electrons, ions, atoms drawn as dots, flows, wires, graphs, axes, equations, numbers, arrays, labels, boxes, highlight rings.

Return JSON: {"objects": [{"name": string, "query": string, "view": string}]}
- name: short noun phrase as it appears in the scene ("conical flask", "red blood cell")
- query: 3-6 search words for an illustration of it ("conical erlenmeyer flask laboratory glassware")
- view: "outside view", "cross-section", "cutaway"…, whichever the scene needs
List the COMPLETE apparatus a correct, realistic version of this scene needs, including supporting pieces that are easy to forget: stands, clamps, tiles, burners, tripods, gauze, tubing, holders, bases. A burette is always held by a stand and clamp; a flask being heated sits on a tripod or heating mantle. Reuse the same object names as other scenes of the video for the same apparatus.
At most 8 objects, most important first. Return {"objects": []} if the scene is purely abstract (maths, algorithms, graphs).
