"""Joke engine: Gemini (free tier) -> local bank fallback. Scores, filters, picks 3, builds script.json."""
from __future__ import annotations

import difflib
import hashlib
import json
import random
import re
import time

import requests

from .common import CONFIG, DATA_DIR, env, log

JC = CONFIG["jokes"]
BANNED = re.compile(
    r"\b(god|jesus|allah|buddha|church|temple|pray|bible|politic\w*|president|election|vote|war|gun|kill|"
    r"die|dead|death|blood|sex\w*|naked|drunk|beer|wine|vodka|drug\w*|cancer|covid|virus|disease|surgery|"
    r"hospital|pill|vaccine|suicide|bomb|terror\w*|racis\w*|fat|stupid|idiot|hate|trump|biden|"
    r"apple|google|microsoft|samsung|nike|starbucks|mcdonald\w*|coca|pepsi|disney|marvel|netflix|"
    r"tiktok|youtube|facebook|instagram|amazon|tesla|windows|iphone|android|pokemon|mario|lego)\b", re.I)
# tolerated wordplay: "virus" in a computer joke is fine, so only block it outside tech
SOFT_OK = {"virus": "tech"}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def similar(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def load_history() -> list[dict]:
    p = DATA_DIR / "history.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def load_bank() -> list[dict]:
    p = DATA_DIR / "joke_bank.jsonl"
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def hard_filter(j: dict, history: list[dict], taken: list[dict]) -> str | None:
    setup, punch = j.get("setup", "").strip(), j.get("punch", "").strip()
    if not setup or not punch:
        return "empty"
    if len(setup.split()) > JC["max_setup_words"]:
        return "setup too long"
    if len(punch.split()) > JC["max_punch_words"]:
        return "punch too long"
    text = f"{setup} {punch} {j.get('double_tap') or ''}"
    m = BANNED.search(text)
    if m and SOFT_OK.get(m.group(0).lower()) != j.get("topic"):
        return f"banned word: {m.group(0)}"
    if not text.isascii():
        return "non-ASCII (English only)"
    joke = f"{setup} {punch}"
    for h in history + taken:
        if similar(joke, f"{h.get('setup', '')} {h.get('punch', '')}") >= JC["fuzzy_reject"]:
            return "near-duplicate of history"
    return None


# ------------------------------------------------------------------ LLM
GEN_PROMPT = """You write original dad jokes for "Soi Squad Comedy", a family-friendly cartoon channel with a GLOBAL audience.
Write {n} DIFFERENT original dad jokes (puns), English only, understandable with no cultural context.
Rules: setup <= 12 words, punchline <= 8 words, original wording (not a famous joke copied word-for-word),
no real people, no brands, no politics, religion, sex, slurs, tragedy, illness or medical topics, nothing mean.
Each joke must have a different topic. If a second "double-tap" punchline exists (an even worse follow-up pun,
<= 8 words), include it, else null. Also give a short deadpan reaction (<= 4 words, or "...").
Avoid these already-used setups: {avoid}
Return ONLY JSON: {{"jokes":[{{"topic":"...","setup":"...","punch":"...","double_tap":null,"reaction":"..."}}]}}"""

SCORE_PROMPT = """Score each dad joke 1-10 on: pun clarity for a global audience, groan-to-laugh ratio, short setup,
short punch, double-tap potential, family-friendliness. Give one overall score per joke (average).
Jokes: {jokes}
Return ONLY JSON: {{"scores":[{{"i":0,"score":7.5,"why":"..."}}]}}"""


def _json_from(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    s, e = text.find("{"), text.rfind("}")
    return json.loads(text[s:e + 1])


def gemini(prompt: str, temperature=1.0) -> dict:
    key = env("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY not set")
    last = None
    for model in [JC["gemini_model"], *JC.get("gemini_fallback_models", [])]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"}}
        for attempt in range(3):
            try:
                r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=90)
                if r.status_code in (429, 500, 503):
                    raise RuntimeError(f"{model} HTTP {r.status_code}")
                r.raise_for_status()
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                return _json_from(txt)
            except Exception as e:  # noqa: BLE001
                last = e
                log(f"gemini {model} try {attempt + 1} failed: {str(e)[:200]}")
                time.sleep(4 * (2 ** attempt))
    raise RuntimeError(f"Gemini unavailable: {last}")


def heuristic_score(j: dict) -> float:
    s = 6.0
    s += max(0, 12 - len(j["setup"].split())) * 0.12
    s += max(0, 8 - len(j["punch"].split())) * 0.15
    if j.get("double_tap"):
        s += 0.8
    if j["setup"].rstrip().endswith("?"):
        s += 0.3
    return round(min(s, 10), 2)


def candidates_llm(n: int, avoid: list[str]) -> tuple[list[dict], str]:
    data = gemini(GEN_PROMPT.format(n=n, avoid=json.dumps(avoid[-60:])))
    jokes = [j for j in data.get("jokes", []) if isinstance(j, dict)]
    try:
        sc = gemini(SCORE_PROMPT.format(jokes=json.dumps(
            [{"i": i, "setup": j.get("setup"), "punch": j.get("punch"), "double_tap": j.get("double_tap")}
             for i, j in enumerate(jokes)])), temperature=0.2)
        for row in sc.get("scores", []):
            if 0 <= int(row["i"]) < len(jokes):
                jokes[int(row["i"])]["score"] = float(row["score"])
    except Exception as e:  # noqa: BLE001
        log("scoring call failed, using heuristic:", str(e)[:200])
    for j in jokes:
        j.setdefault("score", heuristic_score(j) if j.get("setup") else 0)
        j["source"] = "gemini"
    return jokes, "gemini"


def candidates_bank(n: int, seed: str) -> tuple[list[dict], str]:
    bank = load_bank()
    rng = random.Random(seed)
    rng.shuffle(bank)
    out = []
    for j in bank[: n * 6]:
        j = dict(j)
        j["score"] = heuristic_score(j)
        j["source"] = "bank"
        out.append(j)
    return out, "bank"


def pick_jokes(date: str, n_pick: int, exclude: list[dict] | None = None, salt: str = "") -> list[dict]:
    history = load_history()
    taken = list(exclude or [])
    avoid = [h["setup"] for h in history]
    pools = []
    try:
        pools.append(candidates_llm(JC["candidates"], avoid + [t["setup"] for t in taken]))
    except Exception as e:  # noqa: BLE001
        log("LLM unavailable -> local joke bank:", str(e)[:200])
    pools.append(candidates_bank(JC["candidates"], date + salt))
    picked: list[dict] = []
    for cands, src in pools:
        good = []
        for j in cands:
            why = hard_filter(j, history, taken + picked)
            if why:
                log(f"  reject [{src}] {j.get('setup', '')[:50]!r}: {why}")
            else:
                good.append(j)
        good.sort(key=lambda j: -j.get("score", 0))
        for j in good:
            if len(picked) >= n_pick:
                break
            if any(j.get("topic") == p.get("topic") for p in picked) and src == "gemini":
                continue
            if any(similar(j["setup"], p["setup"]) > 0.6 for p in picked):
                continue
            picked.append(j)
        if len(picked) >= n_pick:
            break
    if len(picked) < n_pick:
        raise RuntimeError("not enough jokes passed the filters")
    return picked


# ------------------------------------------------------------------ scripts
SCENES = CONFIG["video"]["scenes"]
GAGS_BY_REACTOR = {
    "kit": ["collapse", "accessory_fly", "spit_take"],
    "ploy": ["collapse", "accessory_fly", "spit_take"],
    "boss_nui": ["collapse", "accessory_fly", "spit_take"],
    "somchai": ["collapse", "accessory_fly", "spit_take"],
}
HOOKS = ["Quick one for you...", "Okay, hear me out.", "I've got a good one.", "Ready for this?",
         "Fresh joke, still hot!", "Brace yourself.", "This one's a classic.", "Psst... listen."]
TITLE_HOOKS = ["You'll groan at this one", "Wait for the punchline", "This joke should be illegal",
               "Try not to groan", "Worst joke of the day?", "Kit was NOT ready", "The groan is real"]


def _recent(history, key, n):
    return [h.get(key) for h in history[-n:]]


def build_scripts(date: str, jokes: list[dict], slots: list[int] | None = None,
                  day_seed: str | None = None) -> list[dict]:
    from soi_squad import display_name  # kit import (path set by caller)
    history = load_history()
    seed = int(hashlib.sha256((day_seed or date).encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    slots = slots or list(range(1, len(jokes) + 1))
    # scenes: least recently used first, all different within a day
    recent_scenes = _recent(history, "scene", 9)
    scenes = sorted(SCENES, key=lambda s: (recent_scenes[::-1].index(s) * -1 if s in recent_scenes else -99,
                                           rng.random()))
    # pairing: default for most clips, rotated pairing for at most 1 clip in 3
    rot = CONFIG["pairings"]["rotation"]
    day_n = int(date.replace("-", "")) % 997
    alt_pair = rot[day_n % len(rot)]
    recent_gags = _recent(history, "gag", 6)
    scripts = []
    for k, (slot, j) in enumerate(zip(slots, jokes)):
        pair = alt_pair if slot == 3 else CONFIG["pairings"]["default"]
        teller, reactor = pair
        gags = [g for g in GAGS_BY_REACTOR[reactor]]
        today_gags = [x["gag"] for x in scripts]
        gags.sort(key=lambda g: (g in today_gags, recent_gags.count(g), rng.random()))
        gag = gags[0]
        recent_gags.append(gag)
        scene = scenes[k % len(scenes)]
        dt = (j.get("double_tap") or "").strip() or None
        if dt and len(dt.split()) > JC["max_punch_words"] + 1:
            dt = None  # too long for a snappy double-tap
        if dt and not dt.upper().startswith("WAIT"):
            dt = "WAIT! " + dt
        reaction = (j.get("reaction") or "...").strip() or "..."
        if len(reaction.split()) > 4:
            reaction = "..."
        lines = [
            {"speaker": teller, "kind": "setup", "text": j["setup"].strip(), "face": "talk"},
            {"speaker": reactor, "kind": "reaction", "text": reaction, "face": "deadpan"},
            {"speaker": teller, "kind": "punch", "text": j["punch"].strip(), "face": "smug"},
        ]
        if dt:
            lines.append({"speaker": teller, "kind": "double_tap", "text": dt, "face": "shout"})
        tname, rname = display_name(teller), display_name(reactor)
        hook = rng.choice(TITLE_HOOKS)
        setup_short = j["setup"].strip()
        title = f"{hook}: {setup_short} #Shorts"
        if len(title) > 100:
            title = f"{setup_short[:88]} #Shorts"
        tags = CONFIG["hashtags"][:4]
        desc = (f"{setup_short} {tname} has the answer. {rname} has regrets.\n\n"
                f"A brand-new dad joke from the Soi Squad every day.\n"
                f"Original animation and original music. Voices are synthetic (text-to-speech).\n\n"
                + " ".join(tags))
        scripts.append({
            "date": date, "slot": slot, "id": f"{date}-c{slot}",
            "characters": {"teller": teller, "reactor": reactor},
            "names": {"teller": tname, "reactor": rname},
            "scene": scene, "gag": gag, "hook": rng.choice(HOOKS),
            "lines": lines,
            "joke": {"setup": j["setup"].strip(), "punch": j["punch"].strip(), "double_tap": dt,
                     "topic": j.get("topic", ""), "source": j.get("source", ""), "score": j.get("score")},
            "youtube": {"title": title, "description": desc,
                        "tags": ["dad jokes", "puns", "comedy", "cartoon", "soi squad"]},
            "facebook": {"caption": f"{setup_short} 😏 Wait for it...\n\n" + " ".join(tags)},
            "seed": seed + slot,
        })
    return scripts
