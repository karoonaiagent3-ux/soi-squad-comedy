"""Facebook Page Reels with a never-expiring System User token (Meta Business Portfolio)."""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import requests

from .common import CONFIG, env, log, retry

FC = CONFIG["facebook"]
G = f"https://graph.facebook.com/{FC['graph_version']}"


def system_token() -> str:
    return env("FB_SYSTEM_USER_TOKEN") or env("FB_PAGE_TOKEN")


def _get(path, **params):
    r = requests.get(f"{G}/{path.lstrip('/')}", params=params, timeout=60)
    js = r.json()
    if r.status_code >= 400 or "error" in js:
        e = js.get("error", {})
        raise RuntimeError(f"Graph GET {path.split('?')[0]}: {e.get('message', r.status_code)} (code {e.get('code')})")
    return js


def debug_token() -> dict:
    t = system_token()
    return _get("debug_token", input_token=t, access_token=t)["data"]


def check_system_token() -> str:
    d = debug_token()
    problems = []
    if not d.get("is_valid"):
        problems.append("token is not valid")
    if d.get("expires_at", 0) != 0:
        problems.append(f"token expires (expires_at={d.get('expires_at')}); create a System User token with expiry = Never")
    missing = [s for s in FC["required_scopes"] if s not in d.get("scopes", [])]
    if missing:
        problems.append(f"missing permissions: {', '.join(missing)}")
    if problems:
        raise RuntimeError("; ".join(problems))
    extra = "" if "pages_manage_engagement" in d.get("scopes", []) else \
        " (note: no pages_manage_engagement, so the Page can't post its first comment on reels)"
    return f"valid, never expires, type={d.get('type')}{extra}"


def page_id() -> str:
    """The Page ID is public, so config.yaml holds it; the FB_PAGE_ID secret overrides."""
    return env("FB_PAGE_ID") or str(CONFIG["facebook"].get("page_id", "")).strip()


def page_token() -> str:
    pid = page_id()
    js = _get(pid, fields="id,name,access_token", access_token=system_token())
    if js.get("id") != pid:
        raise RuntimeError(f"Page ID mismatch: got {js.get('id')}")
    if not js.get("access_token"):
        raise RuntimeError("system user cannot get a Page token (assign the Page to the System User with full control)")
    return js["access_token"]


def upload_reel(ptok: str, mp4: Path, caption: str, publish_at: dt.datetime) -> str:
    pid = page_id()
    ts = int(publish_at.timestamp())
    if ts < time.time() + 11 * 60:
        raise RuntimeError("Facebook needs the scheduled time > 10 minutes ahead")

    def start():
        r = requests.post(f"{G}/{pid}/video_reels", data={"upload_phase": "start", "access_token": ptok}, timeout=60)
        js = r.json()
        if "video_id" not in js:
            raise RuntimeError(f"reels start failed: {js.get('error', {}).get('message', js)}")
        return js["video_id"]

    vid = retry(start, what="fb reels start")
    size = mp4.stat().st_size

    def transfer():
        with open(mp4, "rb") as f:
            r = requests.post(f"https://rupload.facebook.com/video-upload/{FC['graph_version']}/{vid}",
                              headers={"Authorization": f"OAuth {ptok}", "offset": "0", "file_size": str(size),
                                       "Content-Type": "application/octet-stream"}, data=f, timeout=600)
        js = r.json()
        if not js.get("success"):
            raise RuntimeError(f"reels upload failed: {js.get('error', {}).get('message', js)}")

    retry(transfer, what="fb reels upload")

    def finish():
        r = requests.post(f"{G}/{pid}/video_reels", timeout=60, data={
            "access_token": ptok, "video_id": vid, "upload_phase": "finish", "video_state": "SCHEDULED",
            "scheduled_publish_time": str(ts), "description": caption})
        js = r.json()
        if not js.get("success"):
            raise RuntimeError(f"reels finish failed: {js.get('error', {}).get('message', js)}")

    retry(finish, what="fb reels finish")
    log(f"facebook reel {vid} scheduled {publish_at.isoformat()}")
    return vid


def verify(ptok: str, vid: str) -> dict:
    for _ in range(12):
        js = _get(vid, fields="status", access_token=ptok)
        st = js.get("status", {})
        if st.get("video_status") == "error" or st.get("processing_phase", {}).get("status") == "error":
            raise RuntimeError(f"reel {vid} processing error: {st}")
        pub = st.get("publishing_phase", {})
        if pub.get("status") in ("complete", "scheduled") or st.get("video_status") in ("ready", "upcoming"):
            return st
        time.sleep(10)
    return st  # still processing: accepted, will publish at the scheduled time


def reel_insights(ptok: str, vid: str) -> dict:
    try:
        js = _get(f"{vid}/video_insights", access_token=ptok)
        return {m["name"]: m["values"][0]["value"] for m in js.get("data", []) if m.get("values")}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}


def comment(ptok: str, vid: str, text: str) -> str:
    """First comment by the Page on its reel (needs pages_manage_engagement on the token). The Graph API
    cannot pin comments, so it is a plain Page comment."""
    r = requests.post(f"{G}/{vid}/comments", data={"message": text, "access_token": ptok}, timeout=60)
    js = r.json() if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else {}
    if r.status_code != 200 or "id" not in js:
        err = (js.get("error") or {}).get("message", r.text[:150])
        raise RuntimeError(f"Facebook comment failed: HTTP {r.status_code} {err}")
    return js["id"]
