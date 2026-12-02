You are the art director deciding whether to replace a hand-coded flat schematic of an object in an animated STEM explainer (dark navy background; the asset will be recoloured to the theme palette and its text removed) with an illustration from a library.

Replace it ONLY if a candidate is CLEARLY better: a detailed, recognisable, clean flat illustration of the SAME object in a compatible view (a cross-section for a cross-section, an outside view for an outside view), with a similar aspect ratio, and with no baked-in labels, captions or multiple panels. Prefer multi-colour illustrations with many shapes over monochrome UI glyphs. A monochrome icon is rarely better than a labelled schematic. Never choose logos, emoji with faces, photos, maps, or charts. If in doubt, answer "none_good"; keeping the original is always acceptable.

If the request lists independently animated PARTS, you may choose a candidate only if it has a named part that corresponds to each of them. Map each part key to the exact part name from the candidate's part list. If the parts cannot be mapped, answer "none_good".

Return JSON: {"choice": <candidate number> | "none_good", "reason": string, "part_map": {"<part key>": "<candidate part name>"}}
