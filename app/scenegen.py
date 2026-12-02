"""Stage 3 + 4: generate each scene module with the LLM, lint + runtime-validate it, repair up to N rounds,
fall back to the safe archetype if it still fails."""
import asyncio
import json
import re
from pathlib import Path

from . import assets, config, fallback, lint, llm, qa

HINTS = {
    "TEXT_OVERLAP": "move one text to a free grid box, shorten it, or fade one out before the other appears",
    "TEXT_IN_CAPTION_ZONE": "keep every text box's bottom above y=630 (grid rows end at row 8 = y 622); reduce rowSpan or move it up",
    "OUT_OF_FRAME": "shrink the element, choose a smaller box, or reduce the camera zoom so it stays inside 1280x720",
    "TEXT_TOO_SMALL": "use font sizes >= 18 as rendered; inside diagrams keep default user units (w/h = box size) or raise font-size",
    "STATIC_FOR_TOO_LONG": "add motion tied to the narration in that window: highlight a part, draw an arrow, flow particles, nudge the camera, count up",
    "NONDETERMINISTIC": "render must set every property from t only; do not keep counters, push to arrays or toggle flags inside render",
    "JS_ERROR": "fix the exception; check for undefined elements, wrong helper names or argument shapes",
    "UNTAGGED_TEXT": "create text only with h.text / h.svgText / components (they set data-role=\"text\")",
    "UNTAGGED_ELEMENTS": "pass an id to every h.svg(...) element or put it inside a group that has one",
    "TOO_MUCH_TEXT": "show fewer labels at once; fade earlier labels out as later ones appear",
    "EMPTY_FRAME": "make sure the main visual is visible during the whole scene",
    "LINT": "follow the hard rules exactly",
    "SYNTAX": "return a syntactically valid ES module",
    "ASSET": "fix the asset SVG (theme hex colours only, data-part groups, parseable XML)",
    "PICTURE_OVERLAPS_TEXT": "move or shrink the picture (or the text) so they sit in separate grid areas; e.g. apparatus in columns 0-6, text in 7-11",
    "PICTURE_IN_CAPTION_ZONE": "make the picture shorter or move it up so its bottom stays above y=630 (grid row 8)",
    "LIBRARY_ONLY": "place the given library picture with h.asset(root, {id, slug, box}) and delete any hand-drawn shapes of that object",
}

_system = None


def system_prompt() -> str:
    global _system
    if _system is None:
        ex = []
        for f in sorted((config.RUNTIME_DIR / "examples").glob("*.js")):
            ex.append(f"### {f.name}\n```js\n{f.read_text(encoding='utf-8').strip()}\n```")
        _system = ((config.PROMPTS_DIR / "scene.md").read_text(encoding="utf-8")
                   .replace("{helpers_api}", (config.PROMPTS_DIR / "helpers_api.md").read_text(encoding="utf-8"))
                   .replace("{examples}", "\n\n".join(ex)))
    return _system


def rel_scene(sc: dict) -> dict:
    return {"id": sc["id"], "dur": round(sc["end"] - sc["start"], 3),
            "sentences": [{"start": round(s["start"] - sc["start"], 3), "end": round(s["end"] - sc["start"], 3)} for s in sc["sentences"]]}


def timing_table(sc: dict) -> str:
    r = rel_scene(sc)
    return "\n".join(f"  sentence {i}: {s['start']:.2f}s – {s['end']:.2f}s" for i, s in enumerate(r["sentences"])) + f"\n  scene ends at {r['dur']:.2f}s"


def user_prompt(tl: dict, sb: dict, sc: dict, lib_block: str) -> str:
    outline = "\n".join(f"  {i + 1}. {c['id']}: {c.get('title', '')} ({c.get('archetype')})" + ("  <- THIS SCENE" if c["id"] == sc["id"] else "")
                        for i, c in enumerate(tl["scenes"]))
    spec = {k: sc.get(k) for k in ("id", "title", "archetype", "accent", "visual_concept", "objects", "key_terms")}
    spec["sentences"] = [{"index": i, "text": s["text"], **({"speaker": s["speaker"]} if s.get("speaker") else {}),
                          "visual_beat": s.get("visual_beat", ""), "key_text": s.get("key_text", "")} for i, s in enumerate(sc["sentences"])]
    mode = ""
    if tl.get("mode") == "dialogue":
        names = ", ".join(f"{k} = {v['name']} ({v.get('role', '')})" for k, v in tl["speakers"].items())
        mode = (f"\nDialogue mode: {names}. The player draws speaker avatars bottom-left and the captions; "
                "show the *subject* being discussed, not the people.")
    return (f"Video: \"{sb.get('title') or sb['topic']}\" | topic: {sb['topic']} | audience: {sb.get('audience', 'high school')}\n"
            f"Learning goal: {sb.get('learning_goal', '')}{mode}\n\nScenes in this video:\n{outline}\n\n"
            f"Write scene `{sc['id']}`:\n```json\n{json.dumps(spec, indent=1, ensure_ascii=False)}\n```\n"
            f"Measured timing (from the real voiceover; always read it via h.at(i)):\n{timing_table(sc)}\n\n"
            f"{lib_block}\n\nReturn optional asset blocks then the complete ```js module.")


def extract_code(text: str) -> str:
    blocks = re.findall(r"```(?:js|javascript|mjs)\s*\n(.*?)```", text, re.S)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    if "export default" in text:
        return text.strip() + "\n"
    return ""


def hints_for(issues: list[str]) -> str:
    keys = []
    for i in issues:
        for k in HINTS:
            if i.startswith(k) and k not in keys:
                keys.append(k)
    return "\n".join(f"- {k}: {HINTS[k]}" for k in keys)


class SceneJob:
    def __init__(self, job_dir: Path, tl: dict, sb: dict, sc: dict, browser_ctx, log, index=None):
        self.dir, self.tl, self.sb, self.sc, self.ctx, self.log = job_dir, tl, sb, sc, browser_ctx, log
        self.id = sc["id"]
        self.assets: dict[str, dict] = {}     # slug -> {"meta","svg"} available to this scene
        self.new_assets: dict[str, dict] = {}
        self.report = {"id": self.id, "rounds": [], "status": None}
        self.index = index      # set only in ASSET_MODE=library_only
        self.lib = None

    def p(self, msg):
        self.log(f"  [{self.id}] {msg}")

    def _absorb_assets(self, text: str) -> list[str]:
        issues = []
        for a in assets.parse_blocks(text):
            v = assets.validate(a)
            if v:
                issues += v
                continue
            self.assets[a["meta"]["slug"]] = a
            self.new_assets[a["meta"]["slug"]] = a
        return issues

    def _used_slugs(self, code: str) -> list[str]:
        """Slugs passed to h.asset: written inline (slug: 'x'), or kept in a variable (const SLUG = 'lib-x')."""
        inline = re.findall(r"slug\s*:\s*['\"]([a-z0-9-]+)['\"]", code)
        quoted = [s for s in re.findall(r"['\"`]([a-z0-9][a-z0-9-]*)['\"`]", code) if s.startswith("lib-") or s in self.assets]
        return list(dict.fromkeys(inline + quoted))

    async def _validate(self, code: str, rnd: int, asset_issues: list[str]) -> list[str]:
        issues = list(asset_issues) + lint.lint(code)
        for slug in self._used_slugs(code):
            if slug not in self.assets:
                a = assets.load(slug)
                if a:
                    self.assets[slug] = a
                else:
                    issues.append(f"JS_ERROR: h.asset slug '{slug}' does not exist (define it in an asset block or use an offered library slug)")
        if any(i.startswith(("LINT", "SYNTAX")) for i in issues):
            return issues   # don't run the browser on code that breaks the rules
        man = f"qa/{self.id}.manifest.json"
        (self.dir / man).write_text(json.dumps({"timeline": self.tl, "modules": {}, "assets": {k: assets.manifest_entry(a) for k, a in self.assets.items()}}), encoding="utf-8")
        res = await qa.check_scene(self.ctx, self.dir.name, rel_scene(self.sc), f"scenes/{self.id}.v{rnd}.js", self.dir / "qa", tag=f".v{rnd}", manifest=man, check_assets=bool(self.lib))
        issues += res["issues"]
        if self.lib and not issues:          # library-only mode: last gate once everything else passes
            from . import library
            issues += await library.gate(code, self.lib, self.id, self.log)
        return issues

    async def run(self) -> dict:
        lib = assets.search(" ".join([self.sc.get("title", ""), self.sc.get("visual_concept", ""), *self.sc.get("objects", [])]))
        for m in lib:
            a = assets.load(m["slug"])
            if a:
                self.assets[m["slug"]] = a
        if lib:
            self.p(f"library assets offered: {[m['slug'] for m in lib]}")
        sys = system_prompt()
        spec = user_prompt(self.tl, self.sb, self.sc, assets.prompt_block(lib))
        if self.index is not None:
            from . import library
            self.lib = await library.prepare(self.sc, self.sb, self.index, self.log)
            self.assets.update(self.lib["assets"])
            if self.lib.get("prompt"):
                spec += chr(10) * 2 + self.lib["prompt"]
            self.p(f"library pictures: {[c['slug'] for c in self.lib['chosen']]}; drawn in code: {self.lib['missing']}")
        msgs = [{"role": "system", "content": sys}, {"role": "user", "content": spec}]
        text = await llm.chat(self.log, f"scene.{self.id}", msgs, config.MODEL_SCENE, max_tokens=8000, temperature=0.6)
        code = extract_code(text)
        asset_issues = self._absorb_assets(text)
        for rnd in range(config.MAX_REPAIR_ROUNDS + 1):
            f = self.dir / "scenes" / f"{self.id}.v{rnd}.js"
            f.write_text(code, encoding="utf-8")
            issues = await self._validate(code, rnd, asset_issues) if code else ["SYNTAX ERROR: no ```js module found in the reply"]
            self.report["rounds"].append({"round": rnd, "file": f.name, "issues": issues})
            if issues and rnd == config.MAX_REPAIR_ROUNDS and all(i.startswith("LIBRARY_ONLY") for i in issues):
                self.p(f"accepted with library-only violations (the scene is otherwise valid): {issues[:2]}")
                self.report["library_violations"] = issues
                issues = []
            if not issues:
                self.p(f"passed validation (round {rnd})")
                self.report.update(status="ok", module=f"scenes/{f.name}")
                self._save_assets(code)
                return self._finish()
            self.p(f"round {rnd}: {len(issues)} issues: " + " | ".join(i[:110] for i in issues[:4]))
            if rnd == config.MAX_REPAIR_ROUNDS:
                break
            fix = ("The automatic validator found these issues in your scene:\n- " + "\n- ".join(issues) +
                   f"\n\nHow to fix:\n{hints_for(issues)}\n\nSentence timing:\n{timing_table(self.sc)}\n\n"
                   "Fix ONLY these issues and keep everything else the same. Return the complete corrected module in one ```js block "
                   "(include asset blocks only if you changed an asset).")
            rmsgs = msgs + [{"role": "assistant", "content": f"```js\n{code}```"}, {"role": "user", "content": fix}]
            text = await llm.chat(self.log, f"repair.{self.id}", rmsgs, config.MODEL_REPAIR, max_tokens=8000, temperature=0.3)
            new = extract_code(text)
            asset_issues = self._absorb_assets(text) if "```asset" in text else [i for i in asset_issues if not i.startswith("ASSET")]
            code = new or code
        # fallback
        reason = self.report["rounds"][-1]["issues"]
        self.p(f"FALLBACK to safe archetype after {config.MAX_REPAIR_ROUNDS} repairs; remaining: {reason[:3]}")
        fb = fallback.build(self.sc, self.sb.get("title") or self.sb["topic"])
        f = self.dir / "scenes" / f"{self.id}.fallback.js"
        f.write_text(fb, encoding="utf-8")
        fb_issues = await self._validate_file(f)
        self.report.update(status="fallback", module=f"scenes/{f.name}", fallback_reason=reason, fallback_issues=fb_issues)
        if fb_issues:
            self.p(f"fallback issues: {fb_issues}")
        return self._finish()

    async def _validate_file(self, f: Path) -> list[str]:
        man = f"qa/{self.id}.manifest.json"
        (self.dir / man).write_text(json.dumps({"timeline": self.tl, "modules": {}, "assets": {}}), encoding="utf-8")
        res = await qa.check_scene(self.ctx, self.dir.name, rel_scene(self.sc), f"scenes/{f.name}", self.dir / "qa", tag=".fallback", manifest=man)
        return lint.lint(f.read_text(encoding="utf-8")) + res["issues"]

    def _save_assets(self, code: str):
        used = set(self._used_slugs(code))
        for slug, a in self.new_assets.items():
            if slug in used:
                assets.save(a, self.log)

    def _finish(self) -> dict:
        used = set(self._used_slugs((self.dir / self.report["module"]).read_text(encoding="utf-8")))
        self.report["assets"] = {s: assets.manifest_entry(self.assets[s]) for s in used if s in self.assets}
        if self.lib:
            self.report["library"] = {s: a["meta"] for s, a in self.lib["assets"].items() if s in used}
            for o in self.lib["review"]["objects"]:
                if o.get("slug"):
                    o["used_in_final_scene"] = o["slug"] in used
            self.report["library_review"] = self.lib["review"]
        (self.dir / "scenes" / f"{self.id}.report.json").write_text(json.dumps({k: v for k, v in self.report.items() if k != "assets"}, indent=1), encoding="utf-8")
        return self.report


async def generate_all(job_dir: Path, tl: dict, sb: dict, log, only: list[str] | None = None,
                       asset_mode: str | None = None, sources: list[str] | None = None) -> list[dict]:
    asset_mode = asset_mode or config.ASSET_MODE
    from playwright.async_api import async_playwright
    from . import web
    (job_dir / "scenes").mkdir(exist_ok=True)
    (job_dir / "qa").mkdir(exist_ok=True)
    sbmap = {c["id"]: c for c in sb["scenes"]}
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=web.LAUNCH_ARGS)
        ctx = await browser.new_context(viewport={"width": 1280, "height": 720})
        await web.install_routes(ctx)
        index = None
        if asset_mode == "library_only":
            from .asset_index import Index, exists
            if exists():
                index = await asyncio.to_thread(Index, sources)
                log(f"  library-only mode: sources {', '.join(index.sources) if index.sources else 'all'}")
            else:
                log("  library-only mode requested but no asset index found (run `python -m app.build_index`); drawing in code")
        jobs = []
        for sc in tl["scenes"]:
            if only and sc["id"] not in only:
                continue
            merged = {**sbmap.get(sc["id"], {}), **sc}
            jobs.append(SceneJob(job_dir, tl, sb, merged, ctx, log, index).run())
        results = await asyncio.gather(*jobs, return_exceptions=True)
        await browser.close()
    out = []
    for sc, r in zip([s for s in tl["scenes"] if not only or s["id"] in only], results):
        if isinstance(r, Exception):
            log(f"  [{sc['id']}] generation crashed: {r!r}; using fallback")
            fb = fallback.build(sc, sb.get("title") or sb["topic"])
            f = job_dir / "scenes" / f"{sc['id']}.fallback.js"
            f.write_text(fb, encoding="utf-8")
            r = {"id": sc["id"], "status": "fallback", "module": f"scenes/{f.name}", "fallback_reason": [repr(r)], "assets": {}}
        out.append(r)
    return out
