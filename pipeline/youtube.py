"""YouTube Data API v3 + Analytics with a non-expiring refresh token (consent screen In production)."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import requests

from .common import CONFIG, env, log, retry

YC = CONFIG["youtube"]
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"


def access_token() -> str:
    r = requests.post(TOKEN_URL, data={"client_id": env("YT_CLIENT_ID"), "client_secret": env("YT_CLIENT_SECRET"),
                                       "refresh_token": env("YT_REFRESH_TOKEN"), "grant_type": "refresh_token"},
                      timeout=30)
    if r.status_code != 200:
        err = r.json().get("error", r.status_code) if r.headers.get("content-type", "").startswith("application/json") else r.status_code
        raise RuntimeError(f"refresh token exchange failed: {err}")
    return r.json()["access_token"]


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def my_channel(tok: str) -> dict:
    r = requests.get(f"{API}/channels", params={"part": "id,snippet", "mine": "true"}, headers=_h(tok), timeout=30)
    r.raise_for_status()
    items = r.json().get("items", [])
    if not items:
        raise RuntimeError("token has no YouTube channel")
    return items[0]


def check_channel(tok: str) -> str:
    ch = my_channel(tok)
    cid, handle = ch["id"], (ch["snippet"].get("customUrl") or "").lower()
    if YC.get("expected_channel_id") and cid != YC["expected_channel_id"]:
        raise RuntimeError(f"token belongs to channel {cid}, expected {YC['expected_channel_id']}")
    if YC.get("expected_handle") and handle and handle != YC["expected_handle"].lower():
        raise RuntimeError(f"token belongs to {handle}, expected {YC['expected_handle']}")
    return f"{ch['snippet'].get('title')} ({cid}, {handle})"


def upload(tok: str, mp4: Path, script: dict, publish_at: dt.datetime) -> str:
    y = script["youtube"]
    body = {
        "snippet": {"title": y["title"][:100], "description": y["description"], "tags": y["tags"][:5],
                    "categoryId": YC["category_id"], "defaultLanguage": YC["default_language"],
                    "defaultAudioLanguage": YC["default_language"]},
        "status": {"privacyStatus": "private", "publishAt": publish_at.isoformat(timespec="seconds"),
                   "selfDeclaredMadeForKids": YC["made_for_kids"],
                   "containsSyntheticMedia": YC.get("contains_synthetic_media", False),
                   "embeddable": True, "license": "youtube"},
    }
    size = mp4.stat().st_size

    def init():
        r = requests.post("https://www.googleapis.com/upload/youtube/v3/videos",
                          params={"uploadType": "resumable", "part": "snippet,status"},
                          headers={**_h(tok), "X-Upload-Content-Type": "video/mp4",
                                   "X-Upload-Content-Length": str(size)}, json=body, timeout=60)
        r.raise_for_status()
        return r.headers["Location"]

    loc = retry(init, what="youtube upload init")

    def put():
        with open(mp4, "rb") as f:
            r = requests.put(loc, data=f, headers={**_h(tok), "Content-Type": "video/mp4"}, timeout=600)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"upload HTTP {r.status_code}: {r.text[:200]}")
        return r.json()["id"]

    vid = retry(put, what="youtube upload")
    log(f"youtube uploaded {vid} scheduled {publish_at.isoformat()}")
    return vid


def verify(tok: str, vid: str, publish_at: dt.datetime) -> dict:
    r = requests.get(f"{API}/videos", params={"part": "status", "id": vid}, headers=_h(tok), timeout=30)
    r.raise_for_status()
    items = r.json().get("items", [])
    if not items:
        raise RuntimeError(f"video {vid} not found after upload")
    st = items[0]["status"]
    pa = st.get("publishAt")
    if st.get("privacyStatus") != "private" or not pa:
        raise RuntimeError(f"video {vid} not scheduled: {st}")
    got = dt.datetime.fromisoformat(pa.replace("Z", "+00:00"))
    if abs((got - publish_at).total_seconds()) > 60:
        raise RuntimeError(f"video {vid} publishAt {pa} != {publish_at.isoformat()}")
    return st


def analytics(tok: str, start: str, end: str) -> dict:
    r = requests.get("https://youtubeanalytics.googleapis.com/v2/reports", headers=_h(tok), timeout=60, params={
        "ids": "channel==MINE", "startDate": start, "endDate": end,
        "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,shares,subscribersGained",
        "dimensions": "video", "sort": "-views", "maxResults": 10})
    r.raise_for_status()
    data = r.json()
    tot = requests.get("https://youtubeanalytics.googleapis.com/v2/reports", headers=_h(tok), timeout=60, params={
        "ids": "channel==MINE", "startDate": start, "endDate": end,
        "metrics": "views,estimatedMinutesWatched,averageViewDuration,subscribersGained"}).json()
    return {"top": data, "totals": tot}


def titles(tok: str, ids: list[str]) -> dict:
    if not ids:
        return {}
    r = requests.get(f"{API}/videos", params={"part": "snippet", "id": ",".join(ids[:50])}, headers=_h(tok), timeout=30)
    r.raise_for_status()
    return {i["id"]: i["snippet"]["title"] for i in r.json().get("items", [])}


# ---------------------------------------------------------------- via Make.com
# mode "make": the clip goes to a Make.com scenario (custom webhook -> YouTube "Upload a Video" -> webhook
# response). Make's own YouTube app is audited, so scheduled uploads are not locked private. The webhook URL
# is the MAKE_YT_WEBHOOK secret (anyone holding it could post to the channel, so it never goes in the repo).
def _make_safe(s: str) -> str:
    return s.replace("<", "").replace(">", "")


def upload_via_make(mp4: Path, script: dict, publish_at: dt.datetime, workdir: Path) -> str:
    from . import qa
    hook = env("MAKE_YT_WEBHOOK")
    if not hook:
        raise RuntimeError("MAKE_YT_WEBHOOK secret is not set")
    mk = CONFIG["youtube"].get("make", {})
    small = qa.fit_size(str(mp4), workdir / f"make-{mp4.name}", float(mk.get("max_mb", 2.7)))
    y = script["youtube"]
    tags = ",".join(t.replace(",", " ").strip() for t in y["tags"][:5])
    when = publish_at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(small, "rb") as f:
        # one attempt only: a retry after a timeout could post the same Short twice
        r = requests.post(hook, timeout=200,
                          data={"title": _make_safe(y["title"])[:100], "description": _make_safe(y["description"])[:5000],
                                "tags": tags, "publish_at": when, "privacy": "private", "file_name": mp4.name},
                          files={"file": (mp4.name, f, "video/mp4")})
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("application/json"):
        # "Accepted" = Make queued it (scenario off or busy): it may still upload later, so don't re-post blindly
        raise RuntimeError(f"Make webhook HTTP {r.status_code}: {r.text[:120]} (check the scenario in Make "
                           "before re-running publish, it may have been queued)")
    j = r.json()
    vid = j.get("video_id")
    if not vid:
        raise RuntimeError(f"Make returned no video id: {j}")
    if j.get("privacy") != "private" or not j.get("publish_at", "").startswith(when[:16]):
        raise RuntimeError(f"Make upload {vid} not scheduled as asked: {j}")
    log(f"youtube (via Make) uploaded {vid} scheduled {when} ({small.stat().st_size/1e6:.1f} MB sent)")
    return vid


def comment_via_make(video_id: str, text: str) -> str:
    """First comment from the channel (guess-the-punch question). The YouTube API has no way to pin a
    comment, so it is a plain comment by the channel. Goes through the same Make scenario (comment route)."""
    hook = env("MAKE_YT_WEBHOOK")
    if not hook:
        raise RuntimeError("MAKE_YT_WEBHOOK secret is not set")
    body = json.dumps({"snippet": {"videoId": video_id,
                                   "topLevelComment": {"snippet": {"textOriginal": text[:900]}}}})
    r = requests.post(hook, timeout=90, data={"action": "comment", "body": body})
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("application/json"):
        raise RuntimeError(f"Make webhook HTTP {r.status_code}: {r.text[:120]}")
    j = r.json()
    if not j.get("comment_id") or str(j.get("comment_status")) not in ("200", "201"):
        raise RuntimeError(f"YouTube comment not posted (video may not be public yet): {j}")
    return j["comment_id"]
