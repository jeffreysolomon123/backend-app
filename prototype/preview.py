import sys, asyncio
from playwright.async_api import async_playwright

times = [float(x) for x in sys.argv[1:]]
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
        pg = await b.new_page(viewport={'width': 1280, 'height': 720})
        pg.on('console', lambda m: print('console:', m.text))
        pg.on('pageerror', lambda e: print('PAGEERROR:', e))
        await pg.goto('file:///home/claude/video/scene.html')
        await pg.wait_for_function('window.READY===true')
        for t in times:
            await pg.evaluate(f'renderFrame({t})')
            await pg.screenshot(path=f'prev_{t:05.1f}.png')
        await b.close()
asyncio.run(main())
