"""CLI:  python -m app.cli "How wheels work" --dialogue
       python -m app.cli --job <id> --from scenes [--scenes hook,recap]   (re-run stages of an existing job)"""
import argparse
import asyncio
import sys

from . import pipeline


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Topic -> 1-minute explainer video")
    ap.add_argument("topic", nargs="?", help="any STEM topic")
    ap.add_argument("--dialogue", action="store_true", help="conversation between two people")
    ap.add_argument("--job", help="existing job id to resume / re-run")
    ap.add_argument("--from", dest="from_stage", choices=pipeline.STAGES, help="stage to (re)start from")
    ap.add_argument("--scenes", help="comma-separated scene ids to regenerate (with --from scenes)")
    a = ap.parse_args()
    if not a.topic and not a.job:
        ap.error("give a topic or --job")
    summ = asyncio.run(pipeline.run(a.topic, a.dialogue, a.job, a.from_stage, a.scenes.split(",") if a.scenes else None))
    print(summ["video"])


if __name__ == "__main__":
    main()
