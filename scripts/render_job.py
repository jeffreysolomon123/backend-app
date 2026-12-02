"""Dev: re-render an existing job's frames + mp4 from its manifest."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from app import config, render
from app.log import JobLog
if __name__ == "__main__":
    d = config.JOBS_DIR / sys.argv[1]; log = JobLog(d)
    render.capture(d, log); render.encode(d, log)
