import json, numpy as np, soundfile as sf
from kokoro_onnx import Kokoro

SR = 24000
sb = json.load(open('storyboard.json'))
k = Kokoro('/home/claude/tts/kokoro.onnx', '/home/claude/tts/voices.bin')

def silence(sec): return np.zeros(int(sec * SR), dtype=np.float32)

voice_chunks, cursor = [], 0.0
scenes_out = []
LEAD, GAP, TAIL = 0.5, 0.22, 0.5

def add(chunk):
    global cursor
    voice_chunks.append(chunk); cursor += len(chunk) / SR

for si, sc in enumerate(sb['scenes']):
    start = cursor
    add(silence(0.7 if si == 0 else LEAD))
    sents = []
    for s in sc['sentences']:
        samples, sr = k.create(s['text'], voice=sb['voice'], speed=sb['speed'], lang='en-us')
        assert sr == SR
        t0 = cursor
        add(samples.astype(np.float32))
        sents.append({**s, 'start': round(t0, 3), 'end': round(cursor, 3)})
        add(silence(GAP))
    add(silence(1.0 if si == len(sb['scenes']) - 1 else TAIL))
    out = {k_: v for k_, v in sc.items() if k_ != 'sentences'}
    out.update(start=round(start, 3), end=round(cursor, 3), sentences=sents)
    scenes_out.append(out)

voice = np.concatenate(voice_chunks)
total = len(voice) / SR

# ---- heartbeat SFX (synthesised, kept very quiet) ----
def thump(freq, dur, amp):
    t = np.arange(int(dur * SR)) / SR
    env = np.exp(-t * 28) * (1 - np.exp(-t * 400))
    return (amp * env * (np.sin(2*np.pi*freq*t) + 0.4*np.sin(2*np.pi*freq*2*t))).astype(np.float32)

LUB, DUB = thump(52, 0.35, 1.0), thump(64, 0.30, 0.7)
sfx = np.zeros_like(voice)
def put(sound, at):
    i = int(at * SR)
    if 0 <= i < len(sfx):
        j = min(len(sfx), i + len(sound)); sfx[i:j] += sound[:j - i]

for sc in scenes_out:
    if sc.get('beatLoop'):
        T, n = sc['T'], 0
        while sc['start'] + n * T < sc['end']:
            put(LUB, sc['start'] + (n + 0.16) * T); put(DUB, sc['start'] + (n + 0.46) * T); n += 1
    for e in sc.get('sfx', []):
        s = sc['sentences'][e['sentence']]
        put(LUB if e['type'] == 'lub' else DUB, s['start'] + e['at'])

mix = voice + 0.16 * sfx
mix = mix / max(1.0, np.abs(mix).max() / 0.95)
sf.write('audio.wav', mix, SR)

json.dump({'duration': round(total, 3), 'fps': 30, 'scenes': scenes_out}, open('timeline.json', 'w'), indent=1)
open('timeline.js', 'w').write('window.TL = ' + json.dumps({'duration': round(total, 3), 'fps': 30, 'scenes': scenes_out}) + ';')
print('total seconds:', round(total, 2))
for sc in scenes_out: print(sc['id'], sc['start'], '->', sc['end'])
