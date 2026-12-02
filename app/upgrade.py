"""Optional stage (ASSET_UPGRADE=true): replace hand-coded drawings of REAL objects with better library assets.
Runs after scene generation, before compose. Never touches abstract items. Any doubt -> keep the original.

Per scene: DeepSeek lists objects (real_object | abstract) -> probe the drawing in the browser over time ->
decide what must be mirrored (uniform motion / independently animated parts / unmirrorable changes) ->
search the index (top 10) -> DeepSeek picks or says none_good -> restyle() -> install in the SAME group/bbox ->
re-run the scene validator; if anything got worse, revert. Writes qa/upgrades.json, qa/compare/*.png,
upgrades.json (accepted specs for compose) and credits.txt."""
import asyncio
import json
import re
from pathlib import Path

import numpy as np

from . import config, llm, qa, web
from .asset_index import Index, exists as index_exists, license_ok, needs_credit, render_thumbs
from .lint import lint_svg
from .restyle import restyle
from .scenegen import rel_scene

SEP = chr(1)           # must match SEP in runtime/upgrade.js
STEP = 0.25            # probe sampling (s)
PAGE_SLOTS = 3         # max browser pages open at once across all scenes (keeps page loads from starving each other)
PAGE_TIMEOUT = 90000   # ms
MIN_PX = 70            # objects smaller than this on screen are not worth upgrading
MAX_ASPECT = 1.8       # candidate vs target aspect-ratio tolerance
# must match GEOM / STYLE in runtime/upgrade.js (the probe's change signature)
GEOM = ["d", "points", "x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "href", "fill", "stroke"]
STYLE = ["fill", "stroke", "stroke-dasharray", "stroke-dashoffset", "clip-path", "mask", "filter"]


def _prompt(n):
    return (config.PROMPTS_DIR / n).read_text(encoding="utf-8")


def _norm_issue(s: str) -> str:
    s = re.sub(r"\s*\(at t=[^)]*\)", "", s)
    s = re.sub(r"\[x=[^\]]*\]", "[]", s)
    s = re.sub(r"\d+(\.\d+)?(px|s)\b", "#", s)
    return s.strip()


def _mat(a):
    return np.array([[a[0], a[2], a[4]], [a[1], a[3], a[5]], [0, 0, 1]], dtype=float)


def _arr(m):
    return [float(m[0, 0]), float(m[1, 0]), float(m[0, 1]), float(m[1, 1]), float(m[0, 2]), float(m[1, 2])]


def analyse(pr: dict, times: list[float]) -> dict:
    """Turn the browser probe into: reference time, bbox, mirror plan, or a reason to refuse."""
    L, cont = pr["leaves"], pr["container"]
    n = len(times)
    valid = [k for k in range(n) if cont["scale"][k] > 1e-6 and all(l["M"][k] is not None for l in L)]
    if not valid:
        return {"error": "object is never rendered with a valid transform"}
    area = lambda l, k: 0 if not l["bb"][k] else max(0, l["bb"][k][2] - l["bb"][k][0]) * max(0, l["bb"][k][3] - l["bb"][k][1])
    vis_score = [cont["op"][k] * sum(l["op"][k] * area(l, k) for l in L) if k in valid else -1 for k in range(n)]
    ref = int(np.argmax(vis_score))
    if vis_score[ref] <= 0:
        return {"error": "object is never visible"}
    opmax = [max(l["op"][k] for k in valid) for l in L]
    vis = [i for i, l in enumerate(L) if opmax[i] >= 0.03 and l["bb"][ref]]
    if not vis:
        return {"error": "no visible shapes at the reference time"}
    bb = [min(L[i]["bb"][ref][0] for i in vis), min(L[i]["bb"][ref][1] for i in vis),
          max(L[i]["bb"][ref][2] for i in vis), max(L[i]["bb"][ref][3] for i in vis)]
    bbox = [bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1]]
    structural, keyed = [], {}
    for i in vis:
        l = L[i]
        sigs = {l["sig"][k] for k in valid}
        if len(sigs) > 1:
            a, b = l["sig"][valid[0]], next(l["sig"][k] for k in valid if l["sig"][k] != l["sig"][valid[0]])
            structural.append(f"{l['id'] or l['tag']}: {_sig_diff(a, b)}")
            continue
        mref = _mat(l["M"][ref])
        if abs(np.linalg.det(mref)) < 1e-9:
            structural.append(f"{l['id'] or l['tag']}: degenerate transform at reference time")
            continue
        inv = np.linalg.inv(mref)
        D = [_mat(l["M"][k]) @ inv for k in valid]
        nop = [l["op"][k] / opmax[i] for k in valid]
        key = tuple(round(x, 2) for x in nop) + tuple(
            v for d in D for v in (round(d[0, 0], 3), round(d[1, 0], 3), round(d[0, 1], 3), round(d[1, 1], 3), round(d[0, 2], 1), round(d[1, 2], 1)))
        static = all(x > 0.98 for x in nop) and all(np.allclose(d[:2, :2], np.eye(2), atol=2e-3) and np.allclose(d[:2, 2], 0, atol=0.3) for d in D)
        keyed.setdefault(key, {"leaves": [], "static": static, "D": D, "nop": nop})["leaves"].append(i)
    clusters = list(keyed.values())
    plan = {"ref": ref, "bbox": bbox, "screen_scale": cont["scale"][ref], "structural": structural, "uniform": None, "parts": []}
    if structural:
        return plan
    moving = [c for c in clusters if not c["static"]]
    if len(clusters) == 1 and moving:
        r = moving[0]["leaves"][0]
        plan["uniform"] = {"rep": r, "opmax": opmax[r], "mref": L[r]["M"][ref]}
    elif moving:
        for j, c in enumerate(moving):
            r = c["leaves"][0]
            ids = list(dict.fromkeys(L[i]["id"] or L[i]["tag"] for i in c["leaves"]))
            plan["parts"].append({"key": f"part{j + 1}", "rep": r, "opmax": opmax[r], "mref": L[r]["M"][ref],
                                  "elements": ids[:8], "behaviour": _describe(c, [times[k] for k in valid])})
    return plan


def _sig_diff(a, b):
    va, vb = a.split(SEP), b.split(SEP)
    names = GEOM + STYLE
    diff = [names[i] for i in range(min(len(va), len(vb), len(names))) if va[i] != vb[i]]
    return "animates " + ", ".join(dict.fromkeys(diff)) + " (cannot be mirrored onto an illustration)"


def _describe(c, ts):
    nop, D = c["nop"], c["D"]
    out = []
    if max(nop) - min(nop) > 0.05:
        k_on = next((k for k, v in enumerate(nop) if v > 0.5), None)
        out.append(f"opacity varies {min(nop):.2f}-{max(nop):.2f}" + (f", visible from ~{ts[k_on]:.1f}s" if k_on else ""))
    tx = [abs(d[0, 2]) + abs(d[1, 2]) for d in D]
    sc = [np.sqrt(abs(np.linalg.det(d[:2, :2]))) for d in D]
    rot = [np.degrees(np.arctan2(d[1, 0], d[0, 0])) for d in D]
    if max(tx) > 1:
        out.append(f"moves up to {max(tx):.0f} units")
    if max(sc) - min(sc) > 0.01:
        out.append(f"scales {min(sc):.2f}-{max(sc):.2f}")
    if max(rot) - min(rot) > 1:
        out.append(f"rotates {min(rot):.0f}..{max(rot):.0f} deg")
    return "; ".join(out) or "changes slightly"


class SceneUpgrader:
    def __init__(self, job_dir: Path, tl, sb, rep: dict, ctx, index: Index, log, counter: list, slots: asyncio.Semaphore):
        self.dir, self.tl, self.sb, self.rep, self.ctx, self.ix, self.log = job_dir, tl, sb, rep, ctx, index, log
        self.slots = slots
        self.sc = next(s for s in tl["scenes"] if s["id"] == rep["id"])
        self.spec = next((c for c in sb["scenes"] if c["id"] == rep["id"]), {})
        self.rel = rel_scene(self.sc)
        self.counter = counter
        self.accepted: list[dict] = []
        self.review: list[dict] = []
        self.code = (job_dir / rep["module"]).read_text(encoding="utf-8")

    def p(self, m):
        self.log(f"  [upgrade {self.rep['id']}] {m}")

    def _manifest(self, name: str, specs: list[dict] | None) -> str:
        man = {"timeline": self.tl, "modules": {}, "assets": self.rep.get("assets") or {}}
        if specs:
            man["upgrades"] = {self.rep["id"]: specs}
        rel = f"qa/{self.rep['id']}.{name}.manifest.json"
        (self.dir / rel).write_text(json.dumps(man), encoding="utf-8")
        return rel

    async def _page(self, manifest_rel: str):
        """Caller must hold self.slots."""
        pg = await self.ctx.new_page()
        try:
            await pg.goto(web.player_url(self.dir.name, qa=1, scene=self.rep["id"], file=self.rep["module"], manifest=manifest_rel),
                          timeout=PAGE_TIMEOUT)
            await pg.wait_for_function("window.READY === true", timeout=PAGE_TIMEOUT)
        except Exception:
            await pg.close()
            raise
        return pg

    async def _qa(self, manifest_rel, tag) -> list[str]:
        async with self.slots:
            r = await qa.check_scene(self.ctx, self.dir.name, self.rel, self.rep["module"], None, tag=tag, manifest=manifest_rel)
        return r["issues"]

    async def _shot(self, manifest_rel, t, path: Path):
        async with self.slots:
            pg = await self._page(manifest_rel)
            try:
                await pg.evaluate(f"renderFrame({t})")
                await pg.screenshot(path=str(path))
            finally:
                await pg.close()

    async def run(self):
        if self.rep.get("status") != "ok":
            self.review.append({"scene": self.rep["id"], "decision": "skipped", "reason": "fallback scene (no generated diagram)"})
            return
        msgs = [{"role": "system", "content": _prompt("upgrade_classify.md")},
                {"role": "user", "content": f"Scene `{self.rep['id']}`: {self.spec.get('title', '')}\nVisual concept: {self.spec.get('visual_concept', '')}\n"
                                            f"Objects named by the planner: {self.spec.get('objects', [])}\n\n```js\n{self.code}\n```"}]
        try:
            cls = await llm.chat_json(self.log, f"upgrade.classify.{self.rep['id']}", msgs, config.MODEL_UPGRADE, max_tokens=2500, temperature=0.1)
        except Exception as e:
            self.review.append({"scene": self.rep["id"], "decision": "skipped", "reason": f"classification failed: {e}"})
            return
        objs = [o for o in cls.get("objects", []) if o.get("element_ids")]
        for o in objs:
            if o.get("kind") != "real_object":
                self.review.append({"scene": self.rep["id"], "object": o.get("name"), "kind": "abstract", "element_ids": o["element_ids"],
                                    "decision": "untouched", "reason": "abstract item (never upgraded)"})
        reals = [o for o in objs if o.get("kind") == "real_object"]
        if not reals:
            return
        base_man = self._manifest("base", None)
        self.base_issues = {_norm_issue(i) for i in await self._qa(base_man, ".upbase")}
        for o in reals:
            keep = sorted({i for x in objs if x is not o for i in x["element_ids"]} - set(o["element_ids"]))
            entry = {"scene": self.rep["id"], "object": o.get("name"), "kind": "real_object", "element_ids": o["element_ids"],
                     "query": o.get("query") or o.get("name"), "view": o.get("view", "")}
            try:
                await self._one(o, keep, entry)
            except Exception as e:
                entry.update(decision="kept_original", reason=f"error: {e!r}")
            self.review.append(entry)
            self.p(f"{entry['object']}: {entry['decision']} — {entry['reason'][:140]}")

    async def _one(self, o, keep, entry):
        times = [round(x, 3) for x in np.arange(0.05, self.rel["dur"], STEP)]
        async with self.slots:
            pg = await self._page(f"qa/{self.rep['id']}.base.manifest.json")
            try:
                await pg.evaluate("async () => { window.__U = await import('/runtime/upgrade.js'); }")
                pr = await pg.evaluate("([ids, keep, ts]) => window.__U.probe(document.querySelector('.scene'), ids, keep, ts)", [o["element_ids"], keep, times])
            finally:
                await pg.close()
        if pr.get("error"):
            entry.update(decision="kept_original", reason=f"probe: {pr['error']}")
            return
        plan = await asyncio.to_thread(analyse, pr, times)
        if plan.get("error"):
            entry.update(decision="kept_original", reason=plan["error"])
            return
        entry["reference_t"] = times[plan["ref"]]
        entry["bbox"] = [round(v, 1) for v in plan["bbox"]]
        px = max(plan["bbox"][2], plan["bbox"][3]) * plan["screen_scale"]
        entry["size_px"] = round(px)
        if plan["structural"]:
            entry.update(decision="kept_original", reason="parts change geometry/paint: " + "; ".join(plan["structural"][:3]))
            return
        if px < MIN_PX:
            entry.update(decision="kept_original", reason=f"too small on screen ({px:.0f}px)")
            return
        entry["mirror"] = "uniform" if plan["uniform"] else ("parts" if plan["parts"] else "static")
        # ---- search ----
        cands = await asyncio.to_thread(self.ix.search, entry["query"] + " " + (o.get("name") or ""), 10)
        tw, th = plan["bbox"][2], plan["bbox"][3]
        shortlist = []
        for c in cands:
            ar = (c["width"] / c["height"]) if c["width"] and c["height"] else None
            r = max(ar / (tw / th), (tw / th) / ar) if ar else 99
            c["aspect_ratio_vs_target"] = round(r, 2)
            c["_parts"] = json.loads(c.get("parts") or "[]")
            shortlist.append(c)
        async with self.slots:
            tpage = await self.ctx.new_page()
            try:
                await render_thumbs(tpage, self.ix, shortlist)
            finally:
                await tpage.close()
        entry["candidates"] = [{"rank": i + 1, "uid": c["uid"], "title": c["title"], "source": c["source"], "license": c["license"],
                                "author": c["author"], "colors": c["colors"], "shapes": c["shapes"], "aspect_vs_target": c["aspect_ratio_vs_target"],
                                "thumb": c.get("thumb"), "score": c["score"]} for i, c in enumerate(shortlist)]
        usable = [c for c in shortlist if c["aspect_ratio_vs_target"] <= MAX_ASPECT and license_ok(c["license"])]
        if not usable:
            entry.update(decision="kept_original", reason="no candidate with a compatible aspect ratio/licence")
            return
        # ---- pick ----
        lines = []
        for i, c in enumerate(usable, 1):
            lines.append(f"[{i}] \"{c['title']}\" ({c['source']}, {c['license']}) tags: {(c['tags'] or '')[:120]} | colours {c['colors']}, shapes {c['shapes']}, "
                         f"aspect vs target {c['aspect_ratio_vs_target']}" + (f" | parts: {', '.join(c['_parts'][:20])}" if c["_parts"] else " | parts: none"))
        parts_txt = ("\n".join(f"- {p['key']}: elements {p['elements']} — {p['behaviour']}" for p in plan["parts"])
                     if plan["parts"] else "none (the object only moves/fades as a whole, or is static)")
        user = (f"Object: {o.get('name')} (drawn as: {o.get('view', 'schematic')})\nScene: {self.spec.get('title', '')}: {self.spec.get('visual_concept', '')}\n"
                f"Target box: {tw:.0f}x{th:.0f} (aspect {tw / th:.2f}), about {px:.0f}px on screen.\nIndependently animated parts:\n{parts_txt}\n\nCandidates:\n" + "\n".join(lines))
        pick = await llm.chat_json(self.log, f"upgrade.pick.{self.rep['id']}", [{"role": "system", "content": _prompt("upgrade_pick.md")},
                                                                               {"role": "user", "content": user}], config.MODEL_UPGRADE, max_tokens=800, temperature=0.1)
        entry["llm_pick"] = pick
        ch = pick.get("choice")
        if not isinstance(ch, int) or not 1 <= ch <= len(usable):
            entry.update(decision="kept_original", reason=f"none_good: {pick.get('reason', '')}")
            return
        c = usable[ch - 1]
        entry["chosen"] = {"uid": c["uid"], "title": c["title"], "source": c["source"], "license": c["license"], "author": c["author"], "url": c["url"]}
        # ---- restyle + fit ----
        n = self.counter[0]; self.counter[0] += 1
        prefix = f"u{n}_"
        svg_src = await asyncio.to_thread(self.ix.svg, c)
        vw0 = c["width"] or 100
        vh0 = c["height"] or 100
        s_fit = min(tw / vw0, th / vh0)
        rs = await asyncio.to_thread(restyle, svg_src, px_per_unit=s_fit * plan["screen_scale"], accent=self.spec.get("accent", "blue"), prefix=prefix)
        vx, vy, vw, vh = rs["viewBox"]
        if abs(vw - vw0) > 1e-3 or abs(vh - vh0) > 1e-3:
            s_fit = min(tw / vw, th / vh)
            rs = await asyncio.to_thread(restyle, svg_src, px_per_unit=s_fit * plan["screen_scale"], accent=self.spec.get("accent", "blue"), prefix=prefix)
        bad = await asyncio.to_thread(lint_svg, rs["svg"], rs.get("style") == "rich")
        if bad:
            entry.update(decision="kept_original", reason=f"restyled asset fails lint: {bad[:2]}")
            return
        bx, by = plan["bbox"][0], plan["bbox"][1]
        fit = [s_fit, 0, 0, s_fit, bx + (tw - vw * s_fit) / 2 - vx * s_fit, by + (th - vh * s_fit) / 2 - vy * s_fit]
        parts = []
        for p in plan["parts"]:
            name = (pick.get("part_map") or {}).get(p["key"])
            el = rs["labels"].get(name) or rs["ids"].get(name) if name else None
            if not el:
                entry.update(decision="kept_original", reason=f"animated part {p['key']} ({', '.join(p['elements'][:3])}: {p['behaviour']}) could not be mapped to the asset")
                return
            parts.append({"rep": p["rep"], "opmax": p["opmax"], "mref": p["mref"], "el": el, "maps": p["elements"]})
        spec = {"id": f"u{n}", "object": o.get("name"), "targets": o["element_ids"], "keep": keep, "svg": rs["svg"], "fit": fit,
                "uniform": plan["uniform"], "parts": parts}
        # ---- validate: same checks as the scene; anything worse -> revert ----
        up_man = self._manifest(f"up{n}", self.accepted + [spec])
        after = await self._qa(up_man, f".up{n}")
        new = sorted({_norm_issue(i) for i in after} - self.base_issues)
        cmp_dir = self.dir / "qa" / "compare"
        cmp_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", (o.get("name") or "object").lower()).strip("-")
        t = times[plan["ref"]]
        before_png, after_png = cmp_dir / f"{self.rep['id']}__{slug}__before.png", cmp_dir / f"{self.rep['id']}__{slug}__after.png"
        prev_man = self._manifest("prev", self.accepted) if self.accepted else f"qa/{self.rep['id']}.base.manifest.json"
        await self._shot(prev_man, t, before_png)
        await self._shot(up_man, t, after_png)
        entry["compare"] = {"before": str(before_png.relative_to(self.dir)), "after": str(after_png.relative_to(self.dir))}
        entry["qa_new_issues"] = new
        if new:
            entry.update(decision="kept_original", reason="validation got worse after the swap: " + "; ".join(new[:3]))
            return
        (self.dir / "qa" / "upgrades").mkdir(exist_ok=True)
        (self.dir / "qa" / "upgrades" / f"{spec['id']}.svg").write_text(rs["svg"], encoding="utf-8")
        spec["credit"] = {**entry["chosen"], "needs_credit": needs_credit(c["license"])}
        self.accepted.append(spec)
        entry.update(decision="upgraded", reason=pick.get("reason", ""), spec_id=spec["id"])


def credit_line(c: dict) -> str:
    if c["source"] == "togotv":   # DBCLS asks for this exact attribution
        return f"“{c['title']}” — © 2016 DBCLS TogoTV / CC-BY-4.0"
    src = {"iconify": "Iconify", "bioicons": "Bioicons", "wikimedia": "Wikimedia Commons", "manual": "manual source"}.get(c["source"], c["source"])
    who = f" by {c['author']}" if c.get("author") else ""
    return f"“{c['title']}”{who} ({src}, {c['license']})"


async def run(job_dir: Path, tl: dict, sb: dict, scenes: list[dict], log, sources: list[str] | None = None) -> dict:
    """Returns {"upgrades": {scene: [spec]}, "credits": [...]} and writes the review files."""
    out = {"upgrades": {}, "credits": []}
    if not index_exists():
        log("  asset index not found; run `python -m app.build_index` first. Keeping all original drawings.")
        (job_dir / "upgrades.json").write_text(json.dumps(out), encoding="utf-8")
        return out
    from playwright.async_api import async_playwright
    ix = Index(sources)
    log(f"  asset sources: {', '.join(ix.sources) if ix.sources else 'all'} ({len(ix.allowed_ids) if ix.allowed_ids is not None else sum(ix.count().values())} assets)")
    counter = [0]
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=web.LAUNCH_ARGS)
        ctx = await browser.new_context(viewport={"width": 1280, "height": 720})
        await web.install_routes(ctx)
        slots = asyncio.Semaphore(PAGE_SLOTS)
        ups = [SceneUpgrader(job_dir, tl, sb, r, ctx, ix, log, counter, slots) for r in scenes]
        res = await asyncio.gather(*(u.run() for u in ups), return_exceptions=True)
        await browser.close()
    review = []
    for u, r in zip(ups, res):
        if isinstance(r, Exception):
            u.review.append({"scene": u.rep["id"], "decision": "skipped", "reason": f"error: {r!r}"})
        review += u.review
        if u.accepted:
            out["upgrades"][u.rep["id"]] = u.accepted
    seen = set()
    for specs in out["upgrades"].values():
        for s in specs:
            c = s["credit"]
            if c["uid"] not in seen:
                seen.add(c["uid"])
                out["credits"].append(c)
    (job_dir / "qa").mkdir(exist_ok=True)
    (job_dir / "qa" / "upgrades.json").write_text(json.dumps(review, indent=1, ensure_ascii=False), encoding="utf-8")
    (job_dir / "upgrades.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    if out["credits"]:
        txt = "Illustration credits\n\n" + "\n".join(f"- {c['title']} — {c.get('author') or 'unknown author'} — {c['license']} — {c['source']} — {c['url']}"
                                                     for c in out["credits"])
        (job_dir / "credits.txt").write_text(txt + "\n", encoding="utf-8")
    n_up = sum(len(v) for v in out["upgrades"].values())
    n_c = sum(1 for e in review if e.get("kind") == "real_object")
    log(f"  asset upgrade: {n_c} real-object candidates, {n_up} upgraded, {n_c - n_up} kept original")
    return out
