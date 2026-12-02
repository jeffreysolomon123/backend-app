import json
import time
import threading
from contextlib import contextmanager
from pathlib import Path

from . import config


class JobLog:
    """Per-job log: prints, appends to jobs/<id>/log.txt, keeps lines for the UI, tracks stage timings + LLM usage."""

    def __init__(self, job_dir: Path, echo: bool = True):
        self.dir = job_dir
        self.lines: list[str] = []
        self.stages: dict[str, float] = {}
        self.usage: dict[str, dict] = {}   # tag -> {calls, hit, miss, out, cost}
        self.echo = echo
        self._lock = threading.Lock()
        self.t0 = time.time()

    def __call__(self, msg: str):
        line = f"[{time.time() - self.t0:7.1f}s] {msg}"
        with self._lock:
            self.lines.append(line)
            with open(self.dir / "log.txt", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        if self.echo:
            print(line, flush=True)

    @contextmanager
    def stage(self, name: str):
        self(f"▶ {name}")
        t = time.time()
        try:
            yield
        finally:
            dt = time.time() - t
            self.stages[name] = self.stages.get(name, 0) + dt
            self(f"✔ {name} ({dt:.1f}s)")

    def add_usage(self, tag: str, model: str, usage):
        hit = getattr(usage, "prompt_cache_hit_tokens", None) or 0
        prompt = getattr(usage, "prompt_tokens", 0) or 0
        miss = getattr(usage, "prompt_cache_miss_tokens", None)
        if miss is None:
            miss = prompt - hit
        out = getattr(usage, "completion_tokens", 0) or 0
        ph, pm, po = config.PRICES.get(model, config.PRICES["deepseek-chat"])
        cost = (hit * ph + miss * pm + out * po) / 1e6
        with self._lock:
            u = self.usage.setdefault(tag, {"calls": 0, "hit": 0, "miss": 0, "out": 0, "cost": 0.0})
            u["calls"] += 1; u["hit"] += hit; u["miss"] += miss; u["out"] += out; u["cost"] += cost
        self(f"  llm[{tag}] {model}: in={prompt} (cached {hit}) out={out} ${cost:.4f}")

    def totals(self) -> dict:
        t = {"calls": 0, "hit": 0, "miss": 0, "out": 0, "cost": 0.0}
        for u in self.usage.values():
            for k in t:
                t[k] += u[k]
        return t

    def summary(self) -> dict:
        return {"elapsed_s": round(time.time() - self.t0, 1),
                "stages_s": {k: round(v, 1) for k, v in self.stages.items()},
                "llm": self.usage, "llm_total": self.totals()}

    def write_summary(self, extra: dict | None = None):
        s = self.summary()
        if extra:
            s.update(extra)
        (self.dir / "summary.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
        return s
