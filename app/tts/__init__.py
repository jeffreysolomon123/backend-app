"""Text-to-speech engines. Every engine implements `TTS.synth(text, voice) -> (float32 mono samples, sample_rate)`.
To add Deepgram later: implement a class with the same method and register it in get_tts()."""
from .base import TTS


def get_tts(name: str = None) -> TTS:
    from .. import config
    name = name or config.TTS_ENGINE
    if name == "kokoro":
        from .kokoro import KokoroTTS
        return KokoroTTS()
    raise ValueError(f"unknown TTS engine {name!r}")
