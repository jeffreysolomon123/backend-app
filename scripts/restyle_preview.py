"""Dev: before/after sheet for restyle(): original | flat (exact theme palette) | rich (harmonised + lighting).
    python scripts/restyle_preview.py out.png "query" ["query" ...]
    (prefix a query with uid= to pick an exact asset, e.g. uid=bioicons:cc-0/Chemistry/nUll/Beaker_water.svg)"""
import asyncio
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from playwright.async_api import async_playwright  # noqa: E402

from app.asset_index import Index  # noqa: E402
from app.restyle import restyle  # noqa: E402

PX = 240


async def main(out, queries):
    ix = Index([])
    rows = []
    for q in queries:
        if q.startswith("uid="):
            r = dict(ix.db.execute("SELECT * FROM assets WHERE uid=?", (q[4:],)).fetchone())
        else:
            r = ix.search(q, k=1)[0]
        src = ix.svg(r)
        side = max(r["width"] or 300, r["height"] or 300)
        cells = []
        for style in ("flat", "rich"):
            try:
                cells.append(restyle(src, px_per_unit=PX / side, accent="blue", prefix=f"{style[0]}{len(rows)}_", style=style)["svg"])
            except Exception as e:
                cells.append(None)
                print(q, style, "failed:", e)
        rows.append((q, r, src, cells))
    b64 = lambda s: base64.b64encode(s.encode()).decode()
    img = lambda s: f"<img style='width:{PX}px;height:{PX}px;object-fit:contain' src='data:image/svg+xml;base64,{b64(s)}'>" if s else "failed"
    head = ("<div style='display:flex;gap:16px;padding:10px 12px 0;font-weight:700;letter-spacing:.1em;color:#9aa8c9'>"
            f"<div style='width:{PX}px'>ORIGINAL</div><div style='width:{PX}px'>BEFORE (flat)</div><div style='width:{PX}px'>AFTER (rich)</div></div>")
    body = "".join(
        f"<div style='display:flex;gap:16px;align-items:center;padding:8px 12px'>"
        f"<div style='width:{PX}px;height:{PX}px;background:#f4f6fb;border-radius:10px'>{img(src)}</div>"
        f"<div style='width:{PX}px;height:{PX}px'>{img(c[0])}</div><div style='width:{PX}px;height:{PX}px'>{img(c[1])}</div>"
        f"<div style='font-size:14px;color:#eef2fb;width:230px'><b>{r['title']}</b><br><span style='color:#9aa8c9'>{r['source']} · {r['license']}</span></div></div>"
        for q, r, src, c in rows)
    html = ("<body style='margin:0;font:14px Inter,Segoe UI,sans-serif;background:radial-gradient(ellipse at 70% 30%,#16244f,#0b1226 55%,#060a18)'>"
            + head + body + "</body>")
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 3 * PX + 3 * 16 + 270, "height": 40 + (PX + 16) * len(rows)})
        await pg.set_content(html)
        await pg.wait_for_timeout(800)
        await pg.screenshot(path=out, full_page=True)
        await b.close()
    print("wrote", out)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2:]))
