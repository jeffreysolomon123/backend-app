"""Stage 1: topic -> storyboard.json (+ fact check)."""
import json
import re
from pathlib import Path

from . import config, llm

ARCHETYPES = {"hook", "diagram", "process", "equation", "plot", "algorithm", "compare", "recap"}
ACCENTS = ["blue", "amber", "green", "red", "violet", "cyan", "pink"]


def _prompt(name: str) -> str:
    return (config.PROMPTS_DIR / name).read_text(encoding="utf-8")


def words(s: str) -> int:
    return len(re.findall(r"[A-Za-z0-9'’-]+", s))


def problems(sb: dict, dialogue: bool) -> list[str]:
    out = []
    sc = sb.get("scenes") or []
    if not 5 <= len(sc) <= 7:
        out.append(f"there are {len(sc)} scenes; need 5-7")
    total = sum(words(s.get("text", "")) for c in sc for s in c.get("sentences", []))
    if not 138 <= total <= 165:
        out.append(f"total narration is {total} words; need 140-160")
    ids = set()
    for c in sc:
        if c.get("id") in ids:
            out.append(f"duplicate scene id {c.get('id')}")
        ids.add(c.get("id"))
        if not 1 <= len(c.get("sentences", [])) <= 5:
            out.append(f"scene {c.get('id')} has {len(c.get('sentences', []))} sentences; need 2-4")
        for i, s in enumerate(c.get("sentences", [])):
            n = words(s.get("text", ""))
            if n > 18:
                out.append(f"scene {c.get('id')} sentence {i} has {n} words (max 18): {s.get('text')!r}")
            if not s.get("visual_beat"):
                out.append(f"scene {c.get('id')} sentence {i} has no visual_beat")
            if dialogue and s.get("speaker") not in ("A", "B"):
                out.append(f"scene {c.get('id')} sentence {i} needs speaker A or B")
    return out


def normalise(sb: dict, topic: str, dialogue: bool) -> dict:
    sb["topic"] = sb.get("topic") or topic
    sb["mode"] = "dialogue" if dialogue else "narrator"
    sb.setdefault("audience", "high school")
    if not dialogue:
        sb["speakers"] = {}
    else:
        sp = sb.get("speakers") or {}
        sb["speakers"] = {"A": sp.get("A") or {"name": "Sam", "role": "learner"}, "B": sp.get("B") or {"name": "Maya", "role": "explainer"}}
    seen = set()
    for i, c in enumerate(sb["scenes"]):
        cid = re.sub(r"[^a-z0-9_]", "_", str(c.get("id") or f"scene{i + 1}").lower()).strip("_") or f"scene{i + 1}"
        if cid in seen or cid[0].isdigit():
            cid = f"s{i + 1}_{cid}"
        seen.add(cid)
        c["id"] = cid
        if c.get("archetype") not in ARCHETYPES:
            c["archetype"] = "diagram"
        if c.get("accent") not in ACCENTS:
            c["accent"] = ACCENTS[i % len(ACCENTS)]
        c.setdefault("objects", [])
        c.setdefault("key_terms", [])
        for s in c["sentences"]:
            s["text"] = s["text"].strip()
            s.setdefault("key_text", "")
            if not dialogue:
                s.pop("speaker", None)
    return sb


async def plan(job_dir: Path, topic: str, dialogue: bool, log) -> dict:
    sys = _prompt("planner.md")
    user = f"Topic: {topic}\nMode: {'dialogue (two people, A and B)' if dialogue else 'narrator'}\nAudience: high school unless the topic implies otherwise."
    msgs = [{"role": "system", "content": sys}, {"role": "user", "content": user}]
    sb = await llm.chat_json(log, "plan", msgs, config.MODEL_PLANNER, max_tokens=6000)
    probs = problems(sb, dialogue)
    if probs:
        log(f"  storyboard issues, asking for a fix: {probs}")
        msgs += [{"role": "assistant", "content": json.dumps(sb)},
                 {"role": "user", "content": "Fix these problems and return the full corrected JSON:\n- " + "\n- ".join(probs)}]
        sb = await llm.chat_json(log, "plan.fix", msgs, config.MODEL_PLANNER, max_tokens=6000)
        probs = problems(sb, dialogue)
        if probs:
            log(f"  storyboard still has minor issues (continuing): {probs}")
    sb = normalise(sb, topic, dialogue)
    (job_dir / "storyboard.draft.json").write_text(json.dumps(sb, indent=1, ensure_ascii=False), encoding="utf-8")
    sb = await fact_check(job_dir, sb, log)
    (job_dir / "storyboard.json").write_text(json.dumps(sb, indent=1, ensure_ascii=False), encoding="utf-8")
    total = sum(words(s["text"]) for c in sb["scenes"] for s in c["sentences"])
    log(f"  storyboard: {len(sb['scenes'])} scenes, {total} words: " + ", ".join(c["id"] for c in sb["scenes"]))
    return sb


async def fact_check(job_dir: Path, sb: dict, log) -> dict:
    lines = []
    for c in sb["scenes"]:
        lines.append(f"[scene {c['id']}] visual_concept: {c.get('visual_concept', '')}")
        for i, s in enumerate(c["sentences"]):
            lines.append(f"  {c['id']}#{i}{' (' + s['speaker'] + ')' if s.get('speaker') else ''}: {s['text']}")
    user = (f"Topic: {sb['topic']}\n\nClaims to verify:\n- " + "\n- ".join(sb.get("fact_check") or ["(none listed)"]) +
            "\n\nNarration and visuals:\n" + "\n".join(lines))
    msgs = [{"role": "system", "content": _prompt("factcheck.md").replace("{audience}", sb.get("audience", "high school"))},
            {"role": "user", "content": user}]
    fc = await llm.chat_json(log, "factcheck", msgs, config.MODEL_FACTCHECK, max_tokens=3000, temperature=0.2)
    (job_dir / "factcheck.json").write_text(json.dumps(fc, indent=1, ensure_ascii=False), encoding="utf-8")
    byid = {c["id"]: c for c in sb["scenes"]}
    bad = [c for c in fc.get("checks", []) if c.get("verdict") != "ok"]
    for c in bad:
        log(f"  fact-check {c.get('verdict')}: {c.get('claim')}: {c.get('note')}")
    for r in fc.get("rewrites", []) or []:
        sc = byid.get(r.get("scene_id"))
        try:
            s = sc["sentences"][int(r["index"])]
        except Exception:
            continue
        if r.get("text") and words(r["text"]) <= 20:
            log(f"  rewrite {sc['id']}#{r['index']}: {s['text']!r} -> {r['text']!r}")
            s["text"] = r["text"]
    for v in fc.get("visual_fixes", []) or []:
        if v.get("scene_id") in byid and v.get("visual_concept"):
            log(f"  visual fix {v['scene_id']}: {v['visual_concept']}")
            byid[v["scene_id"]]["visual_concept"] = v["visual_concept"]
    log(f"  fact-check: {len(fc.get('checks', []))} claims, {len(bad)} flagged, {len(fc.get('rewrites') or [])} rewrites")
    return sb
