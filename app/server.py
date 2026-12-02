import asyncio
import json
import threading
import traceback

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import config, pipeline
from .log import JobLog

app = FastAPI(title="Explainer video generator")
RUNNING: dict[str, dict] = {}   # job_id -> {"log": JobLog, "status": str, "error": str|None}


class JobReq(BaseModel):
    topic: str
    dialogue: bool = False
    pictures: str | None = None   # default | code | library | bioicons | tech


def _worker(job_id: str, topic: str, dialogue: bool, pictures: str | None):
    st = RUNNING[job_id]
    try:
        asyncio.run(pipeline.run(topic, dialogue, job_id, log=st["log"], pictures=pictures))
        st["status"] = "done"
    except Exception as e:
        st["status"] = "error"
        st["error"] = repr(e)
        st["log"](f"ERROR: {e!r}\n{traceback.format_exc()}")


@app.post("/api/jobs")
def create_job(req: JobReq):
    if not req.topic.strip():
        raise HTTPException(400, "topic is empty")
    if req.pictures and req.pictures not in pipeline.PICTURES:
        raise HTTPException(400, f"pictures must be one of {pipeline.PICTURES}")
    job_id = pipeline.new_job_id(req.topic)
    d = pipeline.job_dir(job_id)
    RUNNING[job_id] = {"log": JobLog(d, echo=True), "status": "running", "error": None}
    threading.Thread(target=_worker, args=(job_id, req.topic.strip(), req.dialogue, req.pictures), daemon=True).start()
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str, since: int = 0):
    d = config.JOBS_DIR / job_id
    if job_id in RUNNING:
        st = RUNNING[job_id]
        lines, status, err = st["log"].lines, st["status"], st["error"]
    elif d.exists():
        lines = (d / "log.txt").read_text(encoding="utf-8").splitlines() if (d / "log.txt").exists() else []
        status, err = ("done" if (d / "video.mp4").exists() else "unknown"), None
    else:
        raise HTTPException(404)
    summary = json.loads((d / "summary.json").read_text(encoding="utf-8")) if status == "done" and (d / "summary.json").exists() else None
    return {"status": status, "error": err, "lines": lines[since:], "next": len(lines), "summary": summary}


@app.get("/api/jobs")
def list_jobs():
    out = []
    for d in sorted(config.JOBS_DIR.glob("*"), reverse=True):
        if d.is_dir() and (d / "request.json").exists():
            req = json.loads((d / "request.json").read_text(encoding="utf-8"))
            out.append({"job_id": d.name, **req, "done": (d / "video.mp4").exists()})
    return out[:50]


@app.get("/jobs/{job_id}/video.mp4")
def video(job_id: str, download: int = 0):
    f = config.JOBS_DIR / job_id / "video.mp4"
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="video/mp4", filename=f"{job_id}.mp4" if download else None)


@app.get("/")
def index():
    return FileResponse(config.ROOT / "web" / "index.html")
