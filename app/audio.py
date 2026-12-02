"""Stage 2: audio first. TTS each sentence, measure real durations, write audio.wav + timeline.json."""
import hashlib
import json
from pathlib import Path

import numpy as np
import soundfile as sf

from . import config
from .tts import get_tts

LEAD_FIRST, LEAD, GAP, TAIL, END_TAIL = 0.6, 0.45, 0.25, 0.45, 1.0
SPEAKER_COLORS = {"A": "blue", "B": "amber"}


def voice_for(sb: dict, speaker: str | None) -> str:
    if sb.get("mode") == "dialogue":
        return config.VOICE_B if speaker == "B" else config.VOICE_A
    return config.VOICE_NARRATOR


def build(job_dir: Path, sb: dict, log) -> dict:
    tts = get_tts()
    cache = job_dir / "tts"
    cache.mkdir(exist_ok=True)
    SR = tts.sample_rate
    chunks, cursor = [], 0.0

    def add(x):
        nonlocal cursor
        chunks.append(x)
        cursor += len(x) / SR

    def silence(s):
        return np.zeros(int(round(s * SR)), dtype=np.float32)

    scenes_out = []
    n = len(sb["scenes"])
    for si, sc in enumerate(sb["scenes"]):
        start = cursor
        add(silence(LEAD_FIRST if si == 0 else LEAD))
        sents = []
        for s in sc["sentences"]:
            voice = voice_for(sb, s.get("speaker"))
            key = hashlib.sha1(f"{config.TTS_ENGINE}|{voice}|{config.TTS_SPEED}|{s['text']}".encode()).hexdigest()[:16]
            f = cache / f"{key}.wav"
            if f.exists():
                samples, sr = sf.read(f, dtype="float32")
            else:
                samples, sr = tts.synth(s["text"], voice, config.TTS_SPEED)
                sf.write(f, samples, sr)
            assert sr == SR
            t0 = cursor
            add(samples)
            dur = len(samples) / SR
            words = [{"w": w["w"], "start": round(t0 + w["start"], 3), "end": round(t0 + w["end"], 3)}
                     for w in tts.word_times(s["text"], dur)]
            sents.append({**s, "start": round(t0, 3), "end": round(cursor, 3), "words": words})
            # dialogue: slightly longer pause on speaker change
            add(silence(GAP))
        add(silence(END_TAIL if si == n - 1 else TAIL))
        out = {k: v for k, v in sc.items() if k != "sentences"}
        out.update(start=round(start, 3), end=round(cursor, 3), sentences=sents)
        scenes_out.append(out)

    voice = np.concatenate(chunks)
    peak = float(np.abs(voice).max() or 1)
    voice = voice * min(1.0, 0.95 / peak)
    sf.write(job_dir / "audio.wav", voice, SR)
    total = round(len(voice) / SR, 3)
    speakers = {}
    if sb.get("mode") == "dialogue":
        for k, v in (sb.get("speakers") or {}).items():
            speakers[k] = {"name": v.get("name", k), "role": v.get("role", ""), "voice": voice_for(sb, k), "color": SPEAKER_COLORS.get(k, "green")}
    tl = {"topic": sb.get("topic"), "title": sb.get("title"), "mode": sb.get("mode", "narrator"), "speakers": speakers,
          "duration": total, "fps": config.FPS, "scenes": scenes_out}
    (job_dir / "timeline.json").write_text(json.dumps(tl, indent=1), encoding="utf-8")
    log(f"  audio {total:.1f}s, " + ", ".join(f"{s['id']} {s['end'] - s['start']:.1f}s" for s in scenes_out))
    return tl
