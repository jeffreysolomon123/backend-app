# manual_sources

Put SVGs you have the rights to use here (SciDraw, Servier Medical Art, NIH BioArt, your own drawings).
Each `name.svg` needs a sidecar `name.json`:

```json
{
  "title": "Human heart, frontal view",
  "tags": ["heart", "cardiology", "anatomy", "organ"],
  "license": "CC-BY-4.0",
  "author": "Servier Medical Art",
  "url": "https://smart.servier.com/"
}
```

Then run `python -m app.build_index --sources manual`. Licences outside the permissive list are skipped
unless you add `"license_override": true` (only if you hold the rights). Labelled groups (`id="left_ventricle"`
or an Inkscape layer label) become animatable parts that scenes can be mapped onto.
