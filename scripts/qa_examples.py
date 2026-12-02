"""Dev check: run the three few-shot example scenes through audio + QA (and optionally render)."""
import asyncio, json, re, shutil, sys
sys.stdout.reconfigure(encoding="utf-8")
from pathlib import Path
from playwright.async_api import async_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import audio, config, qa, web, lint
from app.log import JobLog

EX = config.RUNTIME_DIR / "examples"
JOB = "_examples"

def sentences_of(code):
    return [m for m in re.findall(r'^//\s*(?:\d\s*"(.+?)"\s*)+', code, re.M)]

def parse(code):
    return re.findall(r'\d\s+"([^"]+)"', code.split("let S")[0])

async def main():
    d = config.JOBS_DIR / JOB; (d / "scenes").mkdir(parents=True, exist_ok=True); (d / "qa").mkdir(exist_ok=True)
    log = JobLog(d)
    names = ["heart_structure", "kinetic_energy", "linear_search"]
    sb = {"topic": "examples", "mode": "narrator", "scenes": []}
    for n in names:
        code = (EX / f"{n}.js").read_text(encoding="utf-8")
        print(n, "lint:", lint.lint(code))
        shutil.copy(EX / f"{n}.js", d / "scenes" / f"{n}.js")
        sb["scenes"].append({"id": n, "title": n, "archetype": "x", "accent": "blue", "sentences": [{"text": s} for s in parse(code)]})
    tl = audio.build(d, sb, log)
    web.write_manifest(d, tl, {n: f"scenes/{n}.js" for n in names}, {})
    async with async_playwright() as p:
        b = await p.chromium.launch(args=web.LAUNCH_ARGS); c = await b.new_context(); await web.install_routes(c)
        for sc in tl["scenes"]:
            rel = {"id": sc["id"], "dur": sc["end"] - sc["start"], "sentences": [{"start": s["start"] - sc["start"], "end": s["end"] - sc["start"]} for s in sc["sentences"]]}
            r = await qa.check_scene(c, JOB, rel, f"scenes/{sc['id']}.js", d / "qa")
            print(f"== {sc['id']}: {len(r['issues'])} issues"); [print("  ", i) for i in r["issues"]]
        await b.close()

asyncio.run(main())
