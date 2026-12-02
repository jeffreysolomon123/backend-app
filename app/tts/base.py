from abc import ABC, abstractmethod

import numpy as np


class TTS(ABC):
    sample_rate: int = 24000

    @abstractmethod
    def synth(self, text: str, voice: str, speed: float = 1.0) -> tuple[np.ndarray, int]:
        """Return (mono float32 samples in [-1,1], sample_rate)."""

    def word_times(self, text: str, duration: float) -> list[dict]:
        """Per-word timing relative to the clip start. Default: estimate by character weight.
        Engines with real alignments (e.g. Deepgram) can override this."""
        words = text.split()
        weights = [len(w.strip(".,;:!?\"'()")) + 1.5 + (2.5 if w[-1] in ".,;:!?" else 0) for w in words]
        tot = sum(weights) or 1
        out, t = [], 0.0
        for w, k in zip(words, weights):
            d = duration * k / tot
            out.append({"w": w, "start": round(t, 3), "end": round(t + d, 3)})
            t += d
        return out
