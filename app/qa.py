"""Stage 4b: runtime validation of one scene module in headless Chromium."""
import io
from pathlib import Path

import numpy as np
from PIL import Image

from . import web

BLANK_STD = 2.0          # frame std-dev below this == nothing drawn
STILL_LIMIT = 4.0        # seconds without visible change


def sample_times(sc: dict) -> list[float]:
    """~8-12 times: shortly after each beat starts, mid-beat, between beats, scene end."""
    dur = sc["dur"]
    S = sc["sentences"]
    ts = []
    for i, s in enumerate(S):
        ts += [s["start"] + 0.75, (s["start"] + s["end"]) / 2]
        if i + 1 < len(S):
            ts.append((s["end"] + S[i + 1]["start"]) / 2)
    ts.append(dur - 0.25)
    out = []
    for t in sorted(ts):
        t = round(min(max(t, 0.1), dur - 0.05), 2)
        if not out or t - out[-1] > 0.35:
            out.append(t)
    while len(out) > 12:  # thin evenly
        out = out[::2] + ([out[-1]] if out[-1] not in out[::2] else [])
    return out


def _img(png: bytes, size=None) -> np.ndarray:
    im = Image.open(io.BytesIO(png)).convert("L")
    if size:
        im = im.resize(size, Image.BILINEAR)
    return np.asarray(im, dtype=np.int16)


async def check_scene(context, job_id: str, scene: dict, module_rel: str, shots_dir: Path | None = None, tag: str = "", check_assets: bool = False,
                      manifest: str = "manifest.json") -> dict:
    """scene: relative-time scene dict (id, dur, sentences[start,end]). Returns {'issues': [...], 'shots': [...]}"""
    page = await context.new_page()
    await page.set_viewport_size({"width": 1280, "height": 720})
    errors = []
    page.on("pageerror", lambda e: errors.append(f"JS_ERROR: {e}"))
    page.on("console", lambda m: errors.append(f"JS_CONSOLE_ERROR: {m.text}") if m.type == "error" else None)
    issues: dict[str, list[float]] = {}
    shots = []

    def add(msg, t=None):
        issues.setdefault(msg, [])
        if t is not None:
            issues[msg].append(t)

    try:
        url = web.player_url(job_id, qa=1, scene=scene["id"], file=module_rel, manifest=manifest, **({"assets": 1} if check_assets else {}))
        await page.goto(url)
        try:
            await page.wait_for_function("window.READY === true", timeout=30000)
        except Exception:
            errs = await page.evaluate("window.ERRORS || []")
            for e in errs + errors:
                add(e)
            add("JS_ERROR: page never became ready (setup crashed or hung)")
            return _result(issues, shots)
        for e in await page.evaluate("window.ERRORS.splice(0)"):
            add(f"JS_ERROR in {e}")

        # crossfades call render slightly outside [0, dur]; it must not throw there
        for t in (-0.2, scene["dur"] + 0.2):
            await page.evaluate(f"renderFrame({t})")
        for e in await page.evaluate("window.ERRORS.splice(0)"):
            add(f"JS_ERROR in {e}")
        times = sample_times(scene)
        first = {}
        for t in times:
            await page.evaluate(f"renderFrame({t})")
            res = await page.evaluate("qaCollect()")
            for msg in res["issues"]:
                add(msg, t)
            png = await page.screenshot(type="png")
            first[t] = png
            if shots_dir:
                p = shots_dir / f"{scene['id']}{tag}_t{t:05.2f}.jpg"
                Image.open(io.BytesIO(png)).convert("RGB").save(p, quality=85)
                shots.append(str(p))
            if t > 1.0 and _img(png, (320, 180)).std() < BLANK_STD:
                add("EMPTY_FRAME: nothing is visible on screen", t)
        for e in await page.evaluate("window.ERRORS.splice(0)"):
            add(f"JS_ERROR in {e}")

        # determinism: render the same times in reverse order and compare pixels
        for t in reversed(times):
            await page.evaluate(f"renderFrame({t})")
            a, b = _img(first[t]), _img(await page.screenshot(type="png"))
            diff = np.abs(a - b)
            if (diff > 24).mean() > 0.0015:
                add("NONDETERMINISTIC: render(t) gives a different picture when frames are rendered in a different order "
                    "(render must be a pure function of t: no state carried between calls, no accumulation)", t)

        # motion: something visible must change at least every STILL_LIMIT seconds
        step = 0.5
        prev, still_from, worst = None, 0.0, (0, 0, 0)
        t = 0.0
        while t <= scene["dur"]:
            await page.evaluate(f"renderFrame({t:.3f})")
            cur = _img(await page.screenshot(type="png"), (320, 180))
            if prev is not None:
                changed = (np.abs(cur - prev) > 10).mean() > 0.0004
                if changed:
                    still_from = t
                elif t - still_from > worst[0]:
                    worst = (t - still_from, still_from, t)
            prev = cur
            t += step
        if worst[0] > STILL_LIMIT:
            add(f"STATIC_FOR_TOO_LONG: nothing visibly changes from t={worst[1]:.1f}s to t={worst[2]:.1f}s "
                f"({worst[0]:.1f}s); something meaningful must move every 2-3 seconds, tied to the narration")
        for e in errors:
            add(e)
    finally:
        await page.close()
    return _result(issues, shots)


def _result(issues, shots):
    out = []
    for msg, ts in issues.items():
        ts = sorted(set(ts))
        out.append(msg if not ts else f"{msg}  (at t={', '.join(f'{x:.2f}' for x in ts[:6])}{'…' if len(ts) > 6 else ''})")
    return {"issues": out[:30], "shots": shots}
