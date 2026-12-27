"""Joke engine: Gemini (free tier) -> local bank fallback. Scores, filters, picks 3, builds script.json."""
from __future__ import annotations

import datetime as dt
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
# "cheeky" jokes (light double meaning, PG) get this extra filter: nothing crude, explicit or anatomical
CHEEKY_BANNED = re.compile(
    r"\b(sexy|horny|nude|nudity|strip\w*|porn\w*|orgasm\w*|condom\w*|penis|vagina|boob\w*|breast\w*|nipple\w*|"
    r"dick|cock|pussy|balls|butt|ass|arse|booty|crotch|genital\w*|erect\w*|thong|lingerie|kinky|fetish\w*|"
    r"affair|cheat\w*|hooker|escort|virgin\w*|pregnan\w*|teen\w*|kid\w*|child\w*|girl|boy|student|teacher|"
    r"shit|fuck\w*|damn|hell|bitch\w*|whore|slut\w*|bastard|screw\w*|bang\w*|shag\w*|69|"
    r"tie\w*|tied|rope\w*|handcuff\w*|cuff\w*|chain\w*|whip\w*|spank\w*|kink\w*|dominat\w*|submissive|"
    r"on top|whatever you want|whatever i want|hard|wet|moan\w*|naughty|undress\w*|lick\w*|suck\w*|"
    r"blow\w*|ride|riding|position\w*|toy|toys|threesome|hot tub|stripper|pole)\b", re.I)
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
    why = reused_recently(setup, punch, history)
    if why:
        return why
    for h in taken:
        if _overlap(_content(setup), _content(h.get("setup", ""))) >= 0.6:
            return "same premise as another clip today"
    return None


# ------------------------------------------------------------------ 30-day no-repeat (premise and punch)
STOP = set("""a an the i im ive id my me you your youre we us our it its is are was were be been to of in on at
for with and or but so do does did dont didnt why what whats how who where when which that this get got
because just very really can cant will would could should have has had he she his her they them their there
call say said tell told one""".split())
GENERIC_OPENERS = {"why", "what", "whats", "how", "did", "do", "i", "my", "where", "when", "who", "which",
                   "knock", "a", "the", "ever", "have", "if", "you", "dont", "is", "can"}


def _content(s: str) -> set[str]:
    words = [w[:-1] if w.endswith("s") and len(w) > 3 else w for w in norm(s).split()]
    return {w for w in words if w not in STOP and len(w) > 2}


def _overlap(a: set, b: set) -> float:
    return len(a & b) / max(1, min(len(a), len(b))) if a and b else 0.0


def _recent_days(history: list[dict], days: int) -> list[dict]:
    if not history:
        return []
    last = max(h.get("date", "") for h in history)
    try:
        cut = (dt.date.fromisoformat(last) - dt.timedelta(days=days)).isoformat()
    except ValueError:
        return history[-days * 3:]
    return [h for h in history if h.get("date", "") >= cut]


def reused_recently(setup: str, punch: str, history: list[dict]) -> str | None:
    """No premise or punch reused within 30 days (config jokes.no_repeat_days), plus a list of worn-out
    phrases and templates (config jokes.avoid_phrases) and no repeated non-generic opener (e.g. "We spend...")."""
    days = int(JC.get("no_repeat_days", 30))
    recent = _recent_days(history, days)
    text = norm(f"{setup} {punch}")
    for pat in JC.get("avoid_phrases", []):
        if re.search(pat, text):
            return f"worn-out phrase: {pat}"
    s_c, p_c = _content(setup), _content(punch)
    op = norm(setup).split()[:2]
    for h in recent:
        hs, hp = h.get("setup", ""), h.get("punch", "")
        if similar(setup, hs) >= 0.75 or _overlap(s_c, _content(hs)) >= 0.6:
            return f"premise used in the last {days} days: {hs!r}"
        if similar(punch, hp) >= 0.8 or (len(p_c) >= 1 and _overlap(p_c, _content(hp)) >= 0.67):
            return f"punch used in the last {days} days: {hp!r}"
        hop = norm(hs).split()[:2]
        if op and op == hop and op[0] not in GENERIC_OPENERS:
            return f"same opener as a recent joke: {' '.join(op)!r}"
    return None


# ------------------------------------------------------------------ LLM
GEN_PROMPT = """You write original dad jokes for "Soi Squad Comedy", a family-friendly cartoon channel with a GLOBAL audience.
Write {n} DIFFERENT original dad jokes (puns), English only, understandable with no cultural context.
Rules: setup <= 12 words, punchline <= 6 words (short and snappy), original wording (not a famous joke copied
word-for-word), natural everyday English the way a real person talks (no stiff or textbook phrasing),
no real people, no brands, no politics, religion, sex, slurs, tragedy, illness or medical topics, nothing mean.
Each joke must have a different topic. If a second "double-tap" punchline exists (an even worse follow-up pun,
<= 6 words), include it, else null. Also give a short deadpan reaction (<= 4 words, or "...").
Do not use these worn-out jokes: "outstanding in his field", "why did X get a promotion", electric blankets.
Avoid these already-used setups and their premises: {avoid}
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


_MODELS: list[str] = []


def _gemini_models(key: str) -> list[str]:
    """Configured models first, then whatever Flash models the API lists right now (model names get retired,
    and a 404 for a retired name should not knock the channel back to the local bank)."""
    if _MODELS:
        return _MODELS
    want = [JC["gemini_model"], *JC.get("gemini_fallback_models", [])]
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 200},
                         headers={"x-goog-api-key": key}, timeout=30)
        r.raise_for_status()
        live = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])]
        flash = [m for m in live if "flash" in m and not any(x in m for x in ("image", "tts", "audio", "live", "exp"))]

        def ver(m):
            nums = re.findall(r"\d+(?:\.\d+)?", m)
            return (float(nums[0]) if nums else 0.0, "lite" not in m, "preview" not in m)
        flash.sort(key=ver, reverse=True)
        _MODELS.extend([m for m in want if m in live] + [m for m in flash if m not in want][:3])
        log("gemini models:", ", ".join(_MODELS) or "none listed")
    except Exception as e:  # noqa: BLE001
        log("gemini model list failed:", str(e)[:150])
    if not _MODELS:
        _MODELS.extend(want)
    return _MODELS


def gemini(prompt: str, temperature=1.0) -> dict:
    key = env("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY not set")
    last = None
    for model in _gemini_models(key):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"}}
        for attempt in range(3):
            try:
                r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=45)
                if r.status_code == 404:
                    last = RuntimeError(f"{model} not found")
                    break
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


CHEEKY_PROMPT = """You write original, lightly cheeky jokes for "Soi Squad Comedy", a cartoon channel for adults with a GLOBAL
audience. Style: innocent double meaning about dating, marriage, romance or "the bedroom", where the punchline turns out
to be totally innocent (pillows, chores, food, naps). PG only: no explicit sex, no body parts, no nudity, no swearing,
no cheating, no minors, no bondage or kink references, nothing mean, advertiser-friendly on YouTube and Facebook.
The SETUP on its own must be fine to read aloud at a family dinner; only the overall idea may wink.
Write {n} DIFFERENT jokes, English only, setup <= 12 words, punchline <= 6 words, natural everyday wording,
original, optional "double_tap" follow-up (<= 6 words) else null, and a deadpan reaction (<= 4 words, or "...").
Vary the openings: do not start with "We spend".
Avoid these already-used setups: {avoid}
Return ONLY JSON: {{"jokes":[{{"topic":"...","setup":"...","punch":"...","double_tap":null,"reaction":"..."}}]}}"""


def cheeky_day(date: str) -> bool:
    """Deterministic per date, so a re-run picks the same way. Share of days set in config (jokes.cheeky)."""
    ck = JC.get("cheeky", {})
    if not ck.get("enabled"):
        return False
    if "per_week" in ck:
        # 1-2 days per ISO week (Mon-Sun), picked deterministically per week
        d = dt.date.fromisoformat(date)
        y, w, wd = d.isocalendar()
        r = random.Random(f"cheeky-week:{y}-{w}")
        lo, hi = ck["per_week"]
        days = r.sample(range(1, 8), r.randint(int(lo), int(hi)))
        return wd in days
    h = int(hashlib.sha256(f"cheeky:{date}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return h < float(ck.get("day_share", 0.5))


RATE_PROMPT = """Rate each joke's content for a general audience on YouTube/Facebook ads: G, PG, PG-13 or R.
Be strict: any bondage/kink, explicit act, body part or crude word is at least PG-13.
Jokes: {jokes}
Return ONLY JSON: {{"ratings":[{{"i":0,"rating":"PG"}}]}}"""


def _rate_ok(cands: list[dict]) -> list[dict]:
    """Second, independent check for model-written cheeky jokes: keep only G/PG. On any error keep none."""
    try:
        r = gemini(RATE_PROMPT.format(jokes=json.dumps(
            [{"i": i, "setup": j["setup"], "punch": j["punch"], "double_tap": j.get("double_tap")}
             for i, j in enumerate(cands)])), temperature=0.0)
        ok = {int(x["i"]) for x in r.get("ratings", []) if str(x.get("rating", "")).upper() in ("G", "PG")}
        return [j for i, j in enumerate(cands) if i in ok]
    except Exception as e:  # noqa: BLE001
        log("cheeky rating failed, using the bank only:", str(e)[:150])
        return []


def pick_cheeky(date: str, history: list[dict], taken: list[dict], salt: str = "") -> dict | None:
    pools = []
    avoid = [h["setup"] for h in history]
    if env("GEMINI_API_KEY"):
        try:
            data = gemini(CHEEKY_PROMPT.format(n=6, avoid=json.dumps(avoid[-60:])))
            gen = [dict(j, source="gemini", score=heuristic_score(j)) for j in data.get("jokes", [])
                   if isinstance(j, dict) and j.get("setup") and j.get("punch")]
            gen = [j for j in gen if not CHEEKY_BANNED.search(f"{j['setup']} {j['punch']} {j.get('double_tap') or ''}")]
            pools.append(_rate_ok(gen) if gen else [])
        except Exception as e:  # noqa: BLE001
            log("cheeky LLM unavailable -> cheeky bank:", str(e)[:200])
    p = DATA_DIR / "cheeky_bank.jsonl"
    bank = [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []
    random.Random(f"cheeky:{date}{salt}").shuffle(bank)
    pools.append([dict(j, source="cheeky_bank", score=heuristic_score(j)) for j in bank])
    for cands in pools:
        if cands and cands[0]["source"] == "gemini":
            cands = sorted(cands, key=lambda j: -j["score"])   # the bank stays in its per-date shuffled order
        for j in cands:
            why = hard_filter(j, history, taken)
            text = f"{j.get('setup', '')} {j.get('punch', '')} {j.get('double_tap') or ''}"
            if not why and CHEEKY_BANNED.search(text):
                why = f"cheeky filter: {CHEEKY_BANNED.search(text).group(0)}"
            if why:
                log(f"  reject [cheeky] {j.get('setup', '')[:50]!r}: {why}")
                continue
            j["style"] = "cheeky"
            return j
    return None


def pick_jokes(date: str, n_pick: int, exclude: list[dict] | None = None, salt: str = "") -> list[dict]:
    """Dad jokes; on cheeky days (about half, see config) the evening slot (the last one) is a light,
    PG double-meaning joke instead. Only for a full day's pick, not for a single-clip redo."""
    history = load_history()
    cheeky = None
    if n_pick >= int(CONFIG["jokes"]["pick"]) and cheeky_day(date):
        cheeky = pick_cheeky(date, history, list(exclude or []), salt)
        if cheeky:
            log(f"cheeky day: evening slot gets {cheeky['setup']!r}")
            return _pick_dad(date, n_pick - 1, exclude, salt, history, also=[cheeky]) + [cheeky]
    return _pick_dad(date, n_pick, exclude, salt, history)


def _pick_dad(date, n_pick, exclude, salt, history, also=()):
    taken = list(exclude or []) + list(also)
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
    # pairing: every second clip (counted across days) gets a rotated pair, least recently used first,
    # so Poppy and Benny show up as often as the regulars
    rot = [tuple(x) for x in CONFIG["pairings"]["rotation"]]
    day_ord = dt.date.fromisoformat(date).toordinal()
    recent_pairs = [tuple(h.get("pair") or ()) for h in history[-30:]]
    rot_queue = sorted(rot, key=lambda pr: (recent_pairs.count(pr), -(("ploy" in pr) + ("boss_nui" in pr)),
                                             rng.random()))
    recent_gags = _recent(history, "gag", 6)
    scripts = []
    for k, (slot, j) in enumerate(zip(slots, jokes)):
        rotate = (day_ord * len(slots) + k) % 2 == 1
        pair = rot_queue.pop(0) if rotate and rot_queue else CONFIG["pairings"]["default"]
        teller, reactor = pair
        gags = [g for g in GAGS_BY_REACTOR[reactor]]
        today_gags = [x["gag"] for x in scripts]
        gags.sort(key=lambda g: (g in today_gags, recent_gags.count(g), rng.random()))
        gag = gags[0]
        recent_gags.append(gag)
        scene = scenes[k % len(scenes)]
        dtap = (j.get("double_tap") or "").strip() or None
        if dtap and len(dtap.split()) > JC["max_punch_words"] + 1:
            dtap = None  # too long for a snappy double-tap
        if dtap and not dtap.upper().startswith("WAIT"):
            dtap = "WAIT! " + dtap
        reaction = (j.get("reaction") or "...").strip() or "..."
        if len(reaction.split()) > 4:
            reaction = "..."
        lines = [
            {"speaker": teller, "kind": "setup", "text": j["setup"].strip(), "face": "talk"},
            {"speaker": reactor, "kind": "reaction", "text": reaction, "face": "deadpan"},
            {"speaker": teller, "kind": "punch", "text": j["punch"].strip(), "face": "smug"},
        ]
        if dtap:
            lines.append({"speaker": teller, "kind": "double_tap", "text": dtap, "face": "shout"})
        tname, rname = display_name(teller), display_name(reactor)
        hook = rng.choice(TITLE_HOOKS).replace("Kit", rname)
        setup_short = j["setup"].strip()
        title = f"{hook}: {setup_short} #Shorts"
        if len(title) > 100:
            title = f"{setup_short[:88]} #Shorts"
        tags = CONFIG["hashtags"][:4]
        desc = (f"{setup_short} {tname} has the answer. {rname} has regrets.\n\n"
                f"Send this to a friend who loves a bad joke 😄\n"
                f"A brand-new dad joke from the Soi Squad every day.\n"
                f"Original animation and original music. Voices are synthetic (text-to-speech).\n\n"
                + " ".join(tags))
        scripts.append({
            "date": date, "slot": slot, "id": f"{date}-c{slot}",
            "characters": {"teller": teller, "reactor": reactor},
            "names": {"teller": tname, "reactor": rname},
            "scene": scene, "gag": gag, "hook": rng.choice(HOOKS),
            "lines": lines,
            "joke": {"setup": j["setup"].strip(), "punch": j["punch"].strip(), "double_tap": dtap,
                     "topic": j.get("topic", ""), "source": j.get("source", ""), "score": j.get("score")},
            "youtube": {"title": title, "description": desc,
                        "tags": ["dad jokes", "puns", "comedy", "cartoon", "soi squad"]},
            "facebook": {"caption": f"{setup_short} 😏 Wait for it...\nSend this to a friend who loves a bad joke!\n\n"
                         + " ".join(tags)},
            "comment": f"Be honest, did you guess it before {tname} said it? 😏 "
                       f"Reply with your own punchline for: \"{setup_short}\"",
            "seed": seed + slot,
        })
    return scripts
