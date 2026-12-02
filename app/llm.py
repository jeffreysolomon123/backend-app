import asyncio
import json
import re

from openai import AsyncOpenAI

from . import config

_per_loop: dict = {}   # event loop -> (client, semaphore); each job runs in its own asyncio.run() loop


def _state():
    loop = asyncio.get_running_loop()
    st = _per_loop.get(loop)
    if st is None:
        if not config.DEEPSEEK_API_KEY:
            raise RuntimeError("DEEPSEEK_API_KEY is not set (put it in .env)")
        for l in [l for l in _per_loop if l.is_closed()]:
            _per_loop.pop(l, None)
        st = _per_loop[loop] = (AsyncOpenAI(api_key=config.DEEPSEEK_API_KEY, base_url=config.DEEPSEEK_BASE_URL, timeout=600),
                                asyncio.Semaphore(config.LLM_MAX_CONCURRENCY))
    return st


def client() -> AsyncOpenAI:
    return _state()[0]


async def chat(log, tag: str, messages: list[dict], model: str, json_mode: bool = False,
               max_tokens: int = 8000, temperature: float = 0.7) -> str:
    kw = dict(model=model, messages=messages, max_tokens=max_tokens)
    if model != "deepseek-reasoner":
        kw["temperature"] = temperature
    if json_mode:
        kw["response_format"] = {"type": "json_object"}
    client()  # fail fast if the key is missing
    last = None
    for attempt in range(4):
        try:
            async with _state()[1]:
                r = await client().chat.completions.create(**kw)
            log.add_usage(tag, model, r.usage)
            text = r.choices[0].message.content or ""
            if r.choices[0].finish_reason == "length":
                log(f"  llm[{tag}] warning: output hit max_tokens")
            if not text.strip():
                raise RuntimeError("empty completion")
            return text
        except Exception as e:  # network / rate limit / empty
            last = e
            log(f"  llm[{tag}] attempt {attempt + 1} failed: {e!r}")
            await asyncio.sleep(2 * (attempt + 1))
    raise RuntimeError(f"LLM call {tag} failed: {last}")


def parse_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    i, j = text.find("{"), text.rfind("}")
    return json.loads(text[i:j + 1])


async def chat_json(log, tag, messages, model, **kw) -> dict:
    """JSON-mode call with one self-repair retry on invalid JSON."""
    text = await chat(log, tag, messages, model, json_mode=(model != "deepseek-reasoner"), **kw)
    try:
        return parse_json(text)
    except Exception as e:
        msgs = messages + [{"role": "assistant", "content": text},
                           {"role": "user", "content": f"That was not valid JSON ({e}). Reply with the corrected JSON object only."}]
        return parse_json(await chat(log, tag + ".retry", msgs, model, json_mode=True, **kw))
