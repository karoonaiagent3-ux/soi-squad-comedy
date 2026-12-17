"""Shared helpers: config, Bangkok time, logging without secrets, state files, git."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = yaml.safe_load((ROOT / "config.yaml").read_text())
TZ = dt.timezone(dt.timedelta(hours=7), "Asia/Bangkok")  # Thailand has no DST
STATE_DIR = ROOT / "state"
DATA_DIR = ROOT / "data"
WORK = Path(os.environ.get("SSC_WORK", ROOT / "work"))

SECRET_NAMES = ["GMAIL_APP_PASSWORD", "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN",
                "FB_PAGE_ID", "FB_PAGE_TOKEN", "FB_SYSTEM_USER_TOKEN", "GEMINI_API_KEY",
                "MAKE_YT_WEBHOOK", "OWNER_EMAIL", "GMAIL_ADDRESS", "APPROVER_EMAIL", "GITHUB_TOKEN"]


def env(name: str, default: str = "") -> str:
    v = os.environ.get(name, default) or default
    return v.strip()


def dry_run() -> bool:
    return env("DRY_RUN", "false").lower() in ("1", "true", "yes")


def _redact(msg: str) -> str:
    for n in SECRET_NAMES:
        v = os.environ.get(n)
        if v and len(v) >= 6:
            msg = msg.replace(v, f"***{n}***")
    return msg


def log(*parts):
    msg = " ".join(str(p) for p in parts)
    print(f"[{now().strftime('%H:%M:%S')}] {_redact(msg)}", flush=True)


def mask_secrets_in_actions():
    """Belt and braces: ask the Actions runner to mask every secret value."""
    if env("GITHUB_ACTIONS") != "true":
        return
    for n in SECRET_NAMES:
        v = os.environ.get(n)
        if v:
            print(f"::add-mask::{v}", flush=True)


def owner_email() -> str:
    """The Gmail account that SENDS (SMTP) and READS replies (IMAP) with the App Password."""
    return env("GMAIL_ADDRESS") or env("OWNER_EMAIL")


def approver_email() -> str:
    """Where approval emails go, and the only address whose replies are obeyed."""
    return env("APPROVER_EMAIL") or owner_email()


def now() -> dt.datetime:
    fake = env("SSC_FAKE_NOW")  # for tests: ISO time in Bangkok
    if fake:
        return dt.datetime.fromisoformat(fake).replace(tzinfo=TZ)
    return dt.datetime.now(TZ)


def today() -> str:
    return env("SSC_DATE") or now().strftime("%Y-%m-%d")


def at_local(date: str, hhmm: str) -> dt.datetime:
    h, m = map(int, hhmm.split(":"))
    y, mo, d = map(int, date.split("-"))
    return dt.datetime(y, mo, d, h, m, tzinfo=TZ)


def wait_until(target: dt.datetime, label: str = ""):
    while True:
        left = (target - now()).total_seconds()
        if left <= 0:
            return
        log(f"waiting {int(left)} s until {target.strftime('%H:%M')} {label}")
        time.sleep(min(left, 60))


def is_paused() -> tuple[bool, str]:
    if CONFIG.get("paused"):
        return True, "config.yaml: paused: true"
    pr = STATE_DIR / "paused_reason"
    if pr.exists() and pr.read_text().strip():
        return True, pr.read_text().strip()
    return False, ""


# ------------------------------------------------------------------ state
def state_path(date: str) -> Path:
    return STATE_DIR / f"{date}.json"


def load_state(date: str) -> dict:
    p = state_path(date)
    if p.exists():
        return json.loads(p.read_text())
    return {"date": date, "status": "new", "redo_count": 0, "events": []}


def save_state(st: dict):
    STATE_DIR.mkdir(exist_ok=True)
    st.setdefault("events", [])
    state_path(st["date"]).write_text(json.dumps(st, indent=2, ensure_ascii=False) + "\n")


def event(st: dict, what: str, **kw):
    st.setdefault("events", []).append({"t": now().isoformat(timespec="seconds"), "what": what, **kw})


# ------------------------------------------------------------------ git
def git_commit(message: str, paths: list[str]):
    """Commit text-only state back to the repo (keeps cron alive in public repos)."""
    if env("GITHUB_ACTIONS") != "true" or dry_run():
        log("git commit skipped (local or dry run):", message)
        return
    def run(*a, check=True):
        return subprocess.run(["git", *a], cwd=ROOT, check=check, capture_output=True, text=True)
    run("config", "user.name", "soi-squad-bot")
    run("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    run("add", "--", *paths)
    if run("diff", "--cached", "--quiet", check=False).returncode == 0:
        log("nothing to commit")
        return
    run("commit", "-m", message)
    for attempt in range(5):
        r = run("pull", "--rebase", "-X", "theirs", "origin", "HEAD", check=False)
        p = run("push", "origin", "HEAD", check=False)
        if p.returncode == 0:
            log("state committed:", message)
            return
        log("push retry", attempt + 1, (r.stderr + p.stderr)[-300:])
        time.sleep(3 + attempt * 3)
    raise RuntimeError("could not push state after 5 tries")


def gh_api(method: str, path: str, **kw):
    import requests
    token = env("GITHUB_TOKEN")
    repo = env("GITHUB_REPOSITORY")
    url = f"https://api.github.com/repos/{repo}/{path.lstrip('/')}"
    r = requests.request(method, url, headers={"Authorization": f"Bearer {token}",
                                               "Accept": "application/vnd.github+json",
                                               "X-GitHub-Api-Version": "2022-11-28"}, timeout=60, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"GitHub API {method} {path} -> {r.status_code}: {r.text[:300]}")
    return r.json() if r.text else {}


def dispatch_workflow(workflow: str, inputs: dict):
    if env("GITHUB_ACTIONS") != "true":
        log("would dispatch", workflow, inputs)
        return
    gh_api("POST", f"actions/workflows/{workflow}/dispatches",
           json={"ref": env("GITHUB_REF_NAME", "main"), "inputs": {k: str(v) for k, v in inputs.items()}})
    log("dispatched", workflow, inputs)


def retry(fn, tries=3, base=4.0, what="call"):
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"{what} failed (try {i + 1}/{tries}): {str(e)[:300]}")
            if i < tries - 1:
                time.sleep(base * (2 ** i))
    raise last


def die(msg: str, code: int = 1):
    log("ERROR:", msg)
    sys.exit(code)
