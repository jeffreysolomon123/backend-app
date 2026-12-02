"""Orchestrates the stages. Every stage writes into jobs/<id>/ so any stage can be re-run on its own."""
import asyncio
import datetime as dt
import json
import re
from pathlib import Path

from . import audio, config, planner, render, scenegen, web
from .log import JobLog

STAGES = ["plan", "audio", "scenes", "upgrade", "compose", "render"]   # "upgrade" only does work when ASSET_UPGRADE=true

# per-video picture options (web UI / API / --pictures). None or "default" = use the .env settings.
PICTURES = ("default", "code", "library", "bioicons", "tech")
# "tech": one consistent multicolour icon style for devices/gadgets (Fluent Emoji Flat, MIT), programming logos if the
# Devicon set is indexed (ICONIFY_CATEGORIES must include "Programming"), then Wikimedia diagrams and your manual sources.
TECH_SOURCES = ["iconify:fluent-emoji-flat", "iconify:devicon", "wikimedia", "manual"]


def picture_settings(pictures: str | None) -> tuple[str, list[str] | None]:
    """-> (asset_mode, sources). sources None = config.ASSET_SOURCES."""
    if pictures == "code":
        return "code", None
    if pictures == "library":
        return "library_only", None
    if pictures == "bioicons":
        return "library_only", ["bioicons"]
    if pictures == "tech":
        return "library_only", TECH_SOURCES
    return config.ASSET_MODE, None


def new_job_id(topic: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:40] or "video"
    return f"{dt.datetime.now():%Y%m%d-%H%M%S}-{slug}"


def job_dir(job_id: str) -> Path:
    d = config.JOBS_DIR / job_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(d: Path, name: str):
    return json.loads((d / name).read_text(encoding="utf-8"))


def first_missing(d: Path) -> str:
    need = {"plan": "storyboard.json", "audio": "timeline.json", "scenes": "scenes.json", "upgrade": "upgrades.json",
            "compose": "manifest.json", "render": "video.mp4"}
    for s in STAGES:
        if s == "upgrade" and not config.ASSET_UPGRADE:
            continue
        if not (d / need[s]).exists():
            return s
    return "render"


async def run(topic: str | None = None, dialogue: bool = False, job_id: str | None = None, from_stage: str | None = None,
              only_scenes: list[str] | None = None, log: JobLog | None = None, pictures: str | None = None) -> dict:
    if job_id is None:
        job_id = new_job_id(topic)
    d = job_dir(job_id)
    if (d / "request.json").exists():
        req = _read(d, "request.json")
        topic = topic or req["topic"]
        dialogue = dialogue or req.get("dialogue", False)
        if pictures and pictures != req.get("pictures"):     # re-running a job with a different picture option
            (d / "request.json").write_text(json.dumps({**req, "pictures": pictures}), encoding="utf-8")
        pictures = pictures or req.get("pictures")
    else:
        (d / "request.json").write_text(json.dumps({"topic": topic, "dialogue": dialogue, "pictures": pictures}), encoding="utf-8")
    asset_mode, sources = picture_settings(pictures)
    log = log or JobLog(d)
    start = STAGES.index(from_stage or first_missing(d))
    log(f"job {job_id} | topic: {topic!r} | dialogue={dialogue} | pictures={pictures or 'default'} "
        f"(mode {asset_mode}, sources {', '.join(sources or config.ASSET_SOURCES) or 'all'}) | starting at stage '{STAGES[start]}'")

    if start <= 0:
        with log.stage("1 plan + fact-check"):
            await planner.plan(d, topic, dialogue, log)
    sb = _read(d, "storyboard.json")

    if start <= 1:
        with log.stage("2 audio (TTS + timeline)"):
            await asyncio.to_thread(audio.build, d, sb, log)
    tl = _read(d, "timeline.json")

    if start <= 2:
        with log.stage("3-5 scenes (generate, validate, repair, assets)"):
            res = await scenegen.generate_all(d, tl, sb, log, only=only_scenes, asset_mode=asset_mode, sources=sources)
            if only_scenes and (d / "scenes.json").exists():
                prev = {r["id"]: r for r in _read(d, "scenes.json")}
                prev.update({r["id"]: r for r in res})
                res = [prev[s["id"]] for s in tl["scenes"] if s["id"] in prev]
            (d / "scenes.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    scenes = _read(d, "scenes.json")

    if start <= 3:
        if config.ASSET_UPGRADE:
            from . import upgrade
            with log.stage("5b asset upgrade (optional)"):
                await upgrade.run(d, tl, sb, scenes, log, sources=sources)
        else:
            log("  asset upgrade: off (ASSET_UPGRADE=false)")

    if start <= 4:
        with log.stage("6a compose"):
            mods = {r["id"]: r["module"] for r in scenes}
            all_assets = {}
            for r in scenes:
                all_assets.update(r.get("assets") or {})
            extra = None
            credits = []
            if config.ASSET_UPGRADE and (d / "upgrades.json").exists():
                up = _read(d, "upgrades.json")
                if up.get("upgrades"):
                    extra = {"upgrades": up["upgrades"]}
                    credits += up.get("credits", [])
                    log(f"  compose: {sum(len(v) for v in up['upgrades'].values())} asset upgrade(s)")
            if any(r.get("library_review") for r in scenes):           # ASSET_MODE=library_only
                from . import library
                library.write_review(d, [r["library_review"] for r in scenes if r.get("library_review")])
                lib_credits = library.credits_for(scenes)
                credits += [c for c in lib_credits if c["uid"] not in {x["uid"] for x in credits}]
                log(f"  compose: {sum(len(r.get('library') or {}) for r in scenes)} library picture(s) placed")
            from .upgrade import credit_line
            lines = list(dict.fromkeys(credit_line(c) for c in credits if c.get("needs_credit", True)))
            if lines:
                extra = extra or {}
                extra["credits"] = {"lines": lines, "start": tl["duration"]}
                extra["duration"] = round(tl["duration"] + config.CREDITS_SECONDS, 3)
                nl = chr(10)
                cred_txt = nl.join(f"- {c['title']} — {c.get('author') or 'unknown author'} — {c['license']} — {c['source']} — {c['url']}" for c in credits)
                (d / "credits.txt").write_text("Illustration credits" + nl + nl + cred_txt + nl, encoding="utf-8")
                log(f"  compose: {len(lines)} credit line(s)")
            web.write_manifest(d, tl, mods, all_assets, extra)

    if start <= 5:
        with log.stage("6b render frames"):
            await asyncio.to_thread(render.capture, d, log)
        with log.stage("6c encode mp4"):
            await asyncio.to_thread(render.encode, d, log)

    fallbacks = [{"scene": r["id"], "reason": (r.get("fallback_reason") or [])[:5]} for r in scenes if r.get("status") == "fallback"]
    rounds = {r["id"]: len(r.get("rounds", [])) - 1 for r in scenes if r.get("rounds")}
    summ = log.write_summary({"job": job_id, "topic": topic, "dialogue": dialogue, "duration_s": tl["duration"], "asset_upgrade": config.ASSET_UPGRADE,
                              "video": str(d / "video.mp4"), "fallbacks": fallbacks, "repair_rounds": rounds})
    t = summ["llm_total"]
    log(f"DONE {job_id}: video {tl['duration']:.1f}s | wall {summ['elapsed_s']}s | stages {summ['stages_s']} | "
        f"DeepSeek {t['calls']} calls, in {t['hit'] + t['miss']} (cached {t['hit']}), out {t['out']}, ${t['cost']:.4f} | "
        f"fallbacks: {[f['scene'] for f in fallbacks] or 'none'}")
    return summ
