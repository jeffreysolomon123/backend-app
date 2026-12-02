import threading

import numpy as np

from .base import TTS
from .. import config

_lock = threading.Lock()
_model = None


class KokoroTTS(TTS):
    sample_rate = 24000

    def __init__(self):
        global _model
        with _lock:
            if _model is None:
                from kokoro_onnx import Kokoro
                if not config.KOKORO_MODEL.exists():
                    raise FileNotFoundError(f"Kokoro model missing: {config.KOKORO_MODEL} (see README)")
                _model = Kokoro(str(config.KOKORO_MODEL), str(config.KOKORO_VOICES))
        self.k = _model

    def synth(self, text, voice, speed=1.0):
        with _lock:
            samples, sr = self.k.create(text, voice=voice, speed=speed, lang="en-us")
        samples = np.asarray(samples, dtype=np.float32)
        # trim leading/trailing near-silence so measured durations match speech
        nz = np.where(np.abs(samples) > 0.01)[0]
        if len(nz):
            pad = int(0.03 * sr)
            samples = samples[max(0, nz[0] - pad): min(len(samples), nz[-1] + pad)]
        return samples, sr
