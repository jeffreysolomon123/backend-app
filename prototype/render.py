import json, os, sys, asyncio, time
from multiprocessing import Process
from playwright.async_api import async_playwright

TL = json.load(open('timeline.json'))
FPS = TL['fps']; N = int(TL['duration'] * FPS) + 1
WORKERS = 2
os.makedirs('frames', exist_ok=True)

async def work(idx):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
        pg = await b.new_page(viewport={'width': 1280, 'height': 720})
        await pg.goto('file:///home/claude/video/scene.html')
        await pg.wait_for_function('window.READY===true')
        for f in range(idx, N, WORKERS):
            await pg.evaluate(f'renderFrame({f / FPS})')
            await pg.screenshot(path=f'frames/{f:05d}.jpg', type='jpeg', quality=92)
        await b.close()

def run(i): asyncio.run(work(i))

if __name__ == '__main__':
    t0 = time.time()
    ps = [Process(target=run, args=(i,)) for i in range(WORKERS)]
    [p.start() for p in ps]; [p.join() for p in ps]
    print('frames:', len(os.listdir('frames')), 'of', N, 'in', round(time.time() - t0), 's')
