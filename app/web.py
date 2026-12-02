"""Serve project files to headless Chromium through Playwright request interception (no port needed).
ES modules need an http(s) origin, so pages load from http://edinsta.local/..."""
import json
import mimetypes
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import config

HOST = "http://edinsta.local"
ALLOWED = ("runtime/", "jobs/", "node_modules/", "assets/")
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".json": "application/json",
         ".html": "text/html", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".svg": "image/svg+xml"}


async def install_routes(context):
    root = config.ROOT.resolve()

    async def handler(route):
        p = unquote(urlparse(route.request.url).path).lstrip("/")
        f = (root / p).resolve()
        if not p.startswith(ALLOWED) or root not in f.parents or not f.is_file():
            await route.fulfill(status=404, body=f"not found: {p}")
            return
        ct = TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        await route.fulfill(status=200, body=f.read_bytes(), content_type=ct, headers={"cache-control": "no-store"})

    await context.route(HOST + "/**", handler)


def player_url(job_id: str, **params) -> str:
    q = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{HOST}/runtime/player.html?job={job_id}" + (f"&{q}" if q else "")


def write_manifest(job_dir: Path, timeline: dict, modules: dict, assets: dict, extra: dict | None = None):
    man = {"timeline": timeline, "modules": modules, "assets": assets}
    if extra:   # only the optional asset-upgrade layer adds keys (upgrades / credits / duration)
        man.update(extra)
    (job_dir / "manifest.json").write_text(json.dumps(man), encoding="utf-8")


LAUNCH_ARGS = ["--no-sandbox", "--disable-gpu", "--font-render-hinting=none", "--disable-lcd-text", "--hide-scrollbars"]
