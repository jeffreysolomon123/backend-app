"""Stage 6: capture frames with N parallel headless Chromium workers, then mux with ffmpeg."""
import asyncio
import json
import multiprocessing as mp
import shutil
import subprocess
import time
from pathlib import Path

from . import config, web


async def _worker(job_id: str, frames_dir: str, idx: int, n_workers: int, n_frames: int, fps: int) -> list[str]:
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(args=web.LAUNCH_ARGS)
        ctx = await b.new_context(viewport={"width": config.W, "height": config.H}, device_scale_factor=1)
        await web.install_routes(ctx)
        pg = await ctx.new_page()
        await pg.goto(web.player_url(job_id))
        await pg.wait_for_function("window.READY === true", timeout=60000)
        for f in range(idx, n_frames, n_workers):
            await pg.evaluate(f"renderFrame({f / fps})")
            await pg.screenshot(path=f"{frames_dir}/{f:05d}.jpg", type="jpeg", quality=config.JPEG_QUALITY)
        errs = await pg.evaluate("window.ERRORS")
        await b.close()
        return errs


def _run(args, q):
    try:
        q.put(("ok", asyncio.run(_worker(*args))))
    except Exception as e:
        q.put(("err", [repr(e)]))


def capture(job_dir: Path, log) -> int:
    man = json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))
    tl = man["timeline"]
    fps = tl["fps"]
    n_frames = int(man.get("duration", tl["duration"]) * fps)   # "duration" only present with end credits
    frames = job_dir / "frames"
    shutil.rmtree(frames, ignore_errors=True)
    frames.mkdir()
    n = max(1, min(config.RENDER_WORKERS, n_frames))
    t0 = time.time()
    q = mp.get_context("spawn").Queue()
    procs = [mp.get_context("spawn").Process(target=_run, args=((job_dir.name, str(frames), i, n, n_frames, fps), q)) for i in range(n)]
    for p in procs:
        p.start()
    results = [q.get() for _ in procs]
    for p in procs:
        p.join()
    errs = sorted({e for _, es in results for e in es})
    for e in errs[:10]:
        log(f"  render warning: {e}")
    got = len(list(frames.glob("*.jpg")))
    log(f"  captured {got}/{n_frames} frames with {n} workers in {time.time() - t0:.1f}s")
    if got < n_frames:
        raise RuntimeError(f"frame capture incomplete ({got}/{n_frames})")
    return n_frames


def encode(job_dir: Path, log) -> Path:
    out = job_dir / "video.mp4"
    credits = "credits" in json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))
    cmd = [config.ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", str(config.FPS), "-i", str(job_dir / "frames" / "%05d.jpg"),
           "-i", str(job_dir / "audio.wav"), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)]
    if credits:   # pad audio with silence under the end-credits card
        cmd[cmd.index("-c:a"):cmd.index("-c:a")] = ["-af", "apad"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + r.stderr[-800:])
    log(f"  wrote {out.name} ({out.stat().st_size / 1e6:.1f} MB)")
    return out
