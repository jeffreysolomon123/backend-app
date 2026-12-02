"""Run the five acceptance topics and print time, DeepSeek cost, remaining issues and fallbacks per video.
   python scripts/acceptance.py            (all five, sequentially)
   python scripts/acceptance.py 3          (just topic #3)"""
import asyncio, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from app import pipeline, config

TOPICS = [("Distillation of crude oil", False), ("How the heart pumps blood", False),
          ("How wheels work, as a conversation between two people", True),
          ("Pythagoras theorem, with a visual proof", False), ("Binary search on a sorted array", False)]

async def main(which):
    rows = []
    for i, (topic, dlg) in enumerate(TOPICS, 1):
        if which and i not in which:
            continue
        s = await pipeline.run(topic, dlg)
        d = config.JOBS_DIR / s["job"]
        remaining = []
        for r in json.loads((d / "scenes.json").read_text(encoding="utf-8")):
            if r.get("status") == "fallback" and r.get("fallback_issues"):
                remaining.append((r["id"], r["fallback_issues"]))
        rows.append((i, topic, s, remaining))
    print("\n================ ACCEPTANCE REPORT ================")
    for i, topic, s, remaining in rows:
        t = s["llm_total"]
        print(f"{i}. {topic}\n   video {s['duration_s']:.1f}s | built in {s['elapsed_s']}s | DeepSeek {t['calls']} calls, ${t['cost']:.4f}"
              f" | repair rounds {s['repair_rounds']}\n   fallbacks: {s['fallbacks'] or 'none'}\n   remaining issues: {remaining or 'none'}\n   {s['video']}")

asyncio.run(main([int(x) for x in sys.argv[1:]]))
