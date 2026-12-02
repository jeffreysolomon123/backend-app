"""Acceptance test for the optional asset-upgrade layer.
For each topic: (1) generate with ASSET_UPGRADE=false and hash every frame, (2) re-run from the upgrade stage
with ASSET_UPGRADE=true (kept as video.upgraded.mp4), (3) re-render with ASSET_UPGRADE=false and verify every
frame is byte-identical to (1).
    python scripts/upgrade_test.py                    # the three default topics
    python scripts/upgrade_test.py --job <id> ...     # reuse existing jobs instead of generating"""
import argparse
import asyncio
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from app import config, pipeline  # noqa: E402

TOPICS = ["How a battery works", "How the heart pumps blood", "Distillation of crude oil"]


def frame_hashes(d: Path) -> list[str]:
    return [hashlib.sha1(f.read_bytes()).hexdigest() for f in sorted((d / "frames").glob("*.jpg"))]


async def one(topic: str | None, job: str | None) -> dict:
    config.ASSET_UPGRADE = False
    if job is None:
        s = await pipeline.run(topic, False)
        job = s["job"]
    d = config.JOBS_DIR / job
    if not (d / "video.mp4").exists():
        await pipeline.run(job_id=job)
    ref = frame_hashes(d)
    shutil.copy(d / "video.mp4", d / "video.off.mp4")
    ref_cost = json.loads((d / "summary.json").read_text(encoding="utf-8"))["llm_total"]["cost"]

    config.ASSET_UPGRADE = True
    s_up = await pipeline.run(job_id=job, from_stage="upgrade")
    shutil.copy(d / "video.mp4", d / "video.upgraded.mp4")
    review = json.loads((d / "qa" / "upgrades.json").read_text(encoding="utf-8")) if (d / "qa" / "upgrades.json").exists() else []

    config.ASSET_UPGRADE = False
    await pipeline.run(job_id=job, from_stage="compose")
    again = frame_hashes(d)
    same = sum(a == b for a, b in zip(ref, again))
    return {"job": job, "topic": topic or job, "frames": len(ref), "identical_frames_flag_off": same, "identical": same == len(ref) == len(again),
            "upgrade_stage_s": s_up["stages_s"].get("5b asset upgrade (optional)"), "upgrade_cost": round(s_up["llm_total"]["cost"], 4),
            "generation_cost": round(ref_cost, 4),
            "upgraded": [(e["scene"], e["object"], e["chosen"]["title"], e["chosen"]["license"]) for e in review if e.get("decision") == "upgraded"],
            "kept": [(e["scene"], e["object"], e["reason"][:110]) for e in review if e.get("kind") == "real_object" and e.get("decision") != "upgraded"],
            "credits": (d / "credits.txt").read_text(encoding="utf-8") if (d / "credits.txt").exists() else ""}


async def main(a):
    targets = [(None, j) for j in a.job] if a.job else [(t, None) for t in TOPICS]
    res = []
    for topic, job in targets:
        res.append(await one(topic, job))
    print("\n================ ASSET UPGRADE TEST ================")
    for r in res:
        print(f"\n{r['topic']}  [{r['job']}]")
        print(f"  flag off re-render identical: {r['identical']} ({r['identical_frames_flag_off']}/{r['frames']} frames)")
        print(f"  upgrade stage {r['upgrade_stage_s']}s, DeepSeek ${r['upgrade_cost']} (generation ${r['generation_cost']})")
        for u in r["upgraded"]:
            print(f"  UPGRADED {u[0]} / {u[1]} -> {u[2]} ({u[3]})")
        for k in r["kept"]:
            print(f"  kept     {k[0]} / {k[1]}: {k[2]}")
    (config.JOBS_DIR / "upgrade_test_report.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", nargs="*")
    asyncio.run(main(ap.parse_args()))
