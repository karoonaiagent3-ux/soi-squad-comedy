"""Entry point for every workflow: python -m pipeline.cli <command>."""
from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import random
import shutil
import sys
import time
import zipfile
from pathlib import Path

from .common import (CONFIG, DATA_DIR, ROOT, STATE_DIR, WORK, at_local, dispatch_workflow, dry_run, env, event,
                     gh_api, git_commit, is_paused, load_state, log, mask_secrets_in_actions, now, save_state,
                     today, wait_until)

sys.path.insert(0, str(ROOT / "soi-squad-kit"))
ST = CONFIG["schedule"]
REPO = env("GITHUB_REPOSITORY", "OWNER/soi-squad-comedy")
OUT = WORK / "out"


def gh_output(**kw):
    p = env("GITHUB_OUTPUT")
    if p:
        with open(p, "a") as f:
            for k, v in kw.items():
                f.write(f"{k}={v}\n")
    log("outputs:", kw)


# ================================================================== health
FIX = {
    "gmail": ("Create a new App Password at https://myaccount.google.com/apppasswords (2-Step Verification must be on), then run:  "
              f"gh secret set GMAIL_APP_PASSWORD -R {REPO}"),
    "youtube": ("Open Google Cloud Shell, run  python tools/get_youtube_refresh_token.py  and then:  "
                f"gh secret set YT_REFRESH_TOKEN -R {REPO}"),
    "make": ("In Make.com open the 'Soi Squad – YouTube Shorts uploader' scenario, switch it on, copy its webhook "
             f"address, then run:  gh secret set MAKE_YT_WEBHOOK -R {REPO}"),
    "gemini": ("Create a new key at https://aistudio.google.com/apikey, then run:  "
               f"gh secret set GEMINI_API_KEY -R {REPO}  (without it, jokes come from the local bank)"),
    "facebook": ("Generate a new System User token (expiry: Never) in Meta Business Settings, check it with  "
                 f"python tools/verify_facebook_token.py  and then:  gh secret set FB_SYSTEM_USER_TOKEN -R {REPO}"),
}


def credential_checks() -> list[dict]:
    from . import facebook, mailer, youtube
    results = []

    def run(name, fn):
        try:
            detail = fn()
            results.append({"cred": name, "ok": True, "detail": detail or "ok"})
        except Exception as e:  # noqa: BLE001
            results.append({"cred": name, "ok": False, "detail": str(e)[:300], "fix": FIX[name.split()[0]]})

    run("gmail SMTP", lambda: (mailer.smtp_login_test(), "SMTP login ok")[1])
    run("gmail IMAP", lambda: (mailer.imap_login_test(), "IMAP login ok")[1])
    run("youtube", lambda: youtube.check_channel(youtube.access_token()))
    if str(CONFIG["youtube"].get("mode", "auto")).lower() == "make":
        # not called: any request to the webhook would run the uploader
        run("make webhook", lambda: "MAKE_YT_WEBHOOK set" if env("MAKE_YT_WEBHOOK").startswith("https://hook.")
            else (_ for _ in ()).throw(RuntimeError("MAKE_YT_WEBHOOK secret missing")))
    if env("GEMINI_API_KEY"):
        from . import jokes
        run("gemini", lambda: "models: " + ", ".join(jokes._gemini_models(env("GEMINI_API_KEY"))[:3]))
    run("facebook system token", facebook.check_system_token)
    run("facebook page token", lambda: (facebook.page_token(), "Page token ok, Page ID matches")[1])
    return results


def apply_health(results, notify=True) -> bool:
    from . import emails, mailer
    failed = [r for r in results if not r["ok"]]
    pr = STATE_DIR / "paused_reason"
    for r in results:
        log(("OK   " if r["ok"] else "FAIL ") + r["cred"] + ": " + r["detail"])
    if failed:
        reason = "; ".join(f"{r['cred']}: {r['detail']}" for r in failed)
        old = pr.read_text().strip() if pr.exists() else ""
        STATE_DIR.mkdir(exist_ok=True)
        pr.write_text(f"{now().isoformat(timespec='minutes')} {reason}\n")
        if notify and not any(r["cred"].startswith("gmail") for r in failed):
            lines = ["Production is <b>paused</b> until the next health check passes (it resumes automatically)."]
            for r in failed:
                lines.append(f"<b>{r['cred']}</b> failed: {r['detail']}<br><b>Fix:</b> <code>{r['fix']}</code>")
            txt, body = emails.simple("🔑 Credential problem", lines)
            try:
                mailer.send(f"🔑 Credential problem: {', '.join(r['cred'] for r in failed)}", txt, body)
            except Exception as e:  # noqa: BLE001
                log("could not send credential email:", e)
        elif notify:
            log("Gmail itself failed: no email possible; the failed workflow run notifies the owner via GitHub.")
        git_commit("state: paused (credential problem)", ["state"])
        return False
    if pr.exists():
        pr.unlink()
        log("all credentials healthy: production resumed")
        git_commit("state: resumed (credentials healthy)", ["state"])
    return True


def cmd_healthcheck(a):
    mask_secrets_in_actions()
    ok = apply_health(credential_checks())
    sys.exit(0 if ok else 1)


# ================================================================== produce
def _render_set(date, slots, exclude, salt=""):
    from . import jokes, qa, render
    from soi_squad import SPEC_VERSION
    OUT.mkdir(parents=True, exist_ok=True)
    results = {}
    pending = list(slots)
    attempts = 0
    while pending and attempts < 4:
        attempts += 1
        picked = jokes.pick_jokes(date, len(pending), exclude=exclude, salt=f"{salt}{attempts}")
        scripts = jokes.build_scripts(date, picked, slots=pending, day_seed=f"{date}{salt}")
        still = []
        for s in scripts:
            try:
                r = render.render_clip(s, OUT)
                g = qa.run_gates(r["mp4"], r["qa"], SPEC_VERSION)
            except ValueError as e:  # could not retime into the target length
                log(f"clip {s['slot']} rejected: {e}")
                exclude.append(s["joke"])
                still.append(s["slot"])
                continue
            for c in g["checks"]:
                log(f"  clip {s['slot']} {'PASS' if c['ok'] else 'FAIL'} {c['gate']}: {c['detail']}")
            if not g["ok"]:
                exclude.append(s["joke"])
                still.append(s["slot"])
                continue
            final = OUT / f"clip{s['slot']}.mp4"
            shutil.move(r["mp4"], final)
            qa.contact_sheet(str(final), OUT / f"sheet{s['slot']}.jpg")
            thumb = OUT / f"{s['id']}-thumb.jpg"
            if thumb.exists():
                from PIL import Image
                im = Image.open(thumb)
                im.thumbnail((320, 568))
                im.save(OUT / f"thumb{s['slot']}.jpg", quality=85)
                thumb.unlink()
            (OUT / f"clip{s['slot']}.json").write_text(json.dumps(s, indent=1))
            results[s["slot"]] = {"script": s, "gates": g}
            exclude.append(s["joke"])
        pending = still
    if pending:
        raise RuntimeError(f"clips {pending} failed QA after {attempts} attempts")
    return results


def _download_artifact(name: str, dest: Path):
    arts = gh_api("GET", f"actions/artifacts?name={name}&per_page=10").get("artifacts", [])
    arts = [x for x in arts if not x.get("expired")]
    if not arts:
        raise RuntimeError(f"artifact {name} not found or expired")
    import requests
    r = requests.get(arts[0]["archive_download_url"], headers={"Authorization": f"Bearer {env('GITHUB_TOKEN')}"},
                     timeout=300)
    r.raise_for_status()
    dest.mkdir(parents=True, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(r.content)).extractall(dest)
    log(f"downloaded artifact {name} -> {dest}")


def cmd_produce_render(a):
    """Step 1: scripts -> render -> QA -> files in work/out (the workflow uploads them as an artifact)."""
    mask_secrets_in_actions()
    date = a.date or today()
    st = load_state(date)
    redo = [int(x) for x in (a.redo or "").replace(" ", "").split(",") if x]
    paused, why = is_paused()
    if CONFIG.get("paused"):
        log("paused in config.yaml: nothing to do")
        return gh_output(go="false")
    if not redo and not dry_run() and st["status"] not in ("new", "error_render"):
        log(f"{date} already {st['status']}: nothing to do (idempotent)")
        return gh_output(go="false")
    # credentials first, so a broken token never wastes a render; resumes automatically when healthy
    if not a.skip_health:
        if not apply_health(credential_checks()):
            log("credential problem: production paused, nothing rendered")
            return gh_output(go="false")
    elif paused:
        log(f"paused: {why}")
        return gh_output(go="false")
    if redo:
        if st["status"] not in ("redo_requested",):
            log("redo not requested in state; ignoring")
            return gh_output(go="false")
        version = st.get("redo_count", 0)
        _download_artifact(st["artifact"], OUT)
        for n in redo:
            for f in OUT.glob(f"*{n}.*"):
                f.unlink()
        exclude = [s["joke"] for s in st.get("scripts", [])]
        res = _render_set(date, redo, exclude, salt=f"redo{version}")
        for n, r in res.items():
            st["scripts"] = [s for s in st["scripts"] if s["slot"] != n] + [r["script"]]
            st["gates"][str(n)] = r["gates"]
        st["scripts"].sort(key=lambda s: s["slot"])
    else:
        version = 0
        res = _render_set(date, [1, 2, 3], [])
        st["scripts"] = [res[n]["script"] for n in (1, 2, 3)]
        st["gates"] = {str(n): res[n]["gates"] for n in (1, 2, 3)}
        st["code"] = st.get("code") or f"{random.SystemRandom().randint(1000, 9999)}"
    st["artifact"] = f"clips-{date}-v{version}{'-dry' if dry_run() else ''}"
    st["status"] = "rendered"
    st["run_id"] = env("GITHUB_RUN_ID")
    event(st, "rendered", version=version, artifact=st["artifact"])
    (OUT / "manifest.json").write_text(json.dumps({"date": date, "version": version, "code": st["code"]}))
    _save(st, f"state: {date} rendered v{version}")
    gh_output(go="true", artifact=st["artifact"], date=date)


def _save(st, msg):
    if dry_run():
        # dry runs never touch the real day's state
        st = dict(st)
        st["date"] = f"dry-{st['date']}"
        p = STATE_DIR / f"{st['date']}.json"
        p.write_text(json.dumps(st, indent=2))
        if OUT.exists():
            (OUT / "state.json").write_text(json.dumps(st, indent=2))
        return
    save_state(st)
    git_commit(msg, ["state", "data/history.jsonl"])


def _load(date):
    if dry_run():
        p = STATE_DIR / f"dry-{date}.json"
        if p.exists():
            st = json.loads(p.read_text())
            st["date"] = date
            return st
    return load_state(date)


def cmd_produce_email(a):
    """Step 2: wait until 11:10 sharp, send the approval email, then poll the inbox for a while."""
    from . import emails, mailer, qa
    mask_secrets_in_actions()
    date = a.date or today()
    st = _load(date)
    version = st.get("redo_count", 0) if a.redo else 0
    if not a.redo and not dry_run():
        wait_until(at_local(date, ST["approval_email"]), "(approval email)")
    attach, inline = [], {}
    for n in (1, 2, 3):
        mp4 = OUT / f"clip{n}.mp4"
        prev = qa.make_preview(str(mp4), OUT / f"preview{n}.mp4", CONFIG["video"]["preview_max_mb"])
        attach.append(prev)
        inline[f"sheet{n}"] = OUT / f"sheet{n}.jpg"
        if (OUT / f"thumb{n}.jpg").exists():
            inline[f"thumb{n}"] = OUT / f"thumb{n}.jpg"
    subject, txt, body = emails.approval(date, st["code"], st["scripts"], st["gates"], version, dry_run())
    sent_at = now()
    mid = mailer.send(subject, txt, body, inline=inline, attachments=attach)
    st.update(status="emailed", email_message_id=mid, email_sent_at=sent_at.isoformat(timespec="seconds"))
    st.setdefault("processed_replies", [])
    event(st, "approval email sent", version=version)
    _save(st, f"state: {date} approval email sent")
    if dry_run():
        log("DRY RUN: simulating APPROVE -> publish (uploads skipped)")
        dispatch_workflow("publish.yml", {"date": date, "dry_run": "true"})
        return
    end = time.time() + ST["inline_poll_minutes"] * 60
    while time.time() < end:
        time.sleep(60)
        if handle_replies(date):
            return


# ================================================================== approval
def handle_replies(date) -> bool:
    """Returns True when the day's approval question is settled (approved, rejected, redo, skipped)."""
    from . import emails, mailer
    st = load_state(date)
    if st.get("status") != "emailed":
        return st.get("status") in ("approved", "publishing", "published", "rejected", "skipped", "redo_requested")
    try:
        cmds = mailer.fetch_commands(st["code"], st["email_sent_at"], st.get("processed_replies", []))
    except Exception as e:  # noqa: BLE001
        log("IMAP read failed:", e)
        return False
    for c in cmds:
        st.setdefault("processed_replies", []).append(c["msgid"])
        log(f"reply: {c['cmd']} {c['clips']} ({c['why']})")
        if c["cmd"] == "APPROVE":
            st["approved_clips"] = c["clips"] or [1, 2, 3]
            st["status"] = "approved"
            event(st, "approved", clips=st["approved_clips"])
            _save(st, f"state: {date} approved {st['approved_clips']}")
            dispatch_workflow("publish.yml", {"date": date, "dry_run": "false"})
            return True
        if c["cmd"] == "REJECT":
            st["status"] = "rejected"
            event(st, "rejected")
            _save(st, f"state: {date} rejected")
            txt, body = emails.simple("Skipped today", [f"REJECT received for {date}. Nothing will be posted."])
            mailer.send(f"[Soi Squad] Skipped today — {date}", txt, body)
            # clips are kept (7 days): media is only deleted after it has been posted
            return True
        if c["cmd"] == "REDO":
            late = now() > at_local(date, ST["redo_cutoff"])
            if st.get("redo_count", 0) >= ST["max_redos_per_day"] or late or not c["clips"]:
                why = "after the cut-off" if late else ("no clip number" if not c["clips"] else "redo limit reached")
                txt, body = emails.simple("REDO not possible", [
                    f"REDO ignored ({why}). Reply APPROVE {st['code']} or REJECT {st['code']}."])
                mailer.send(f"[Soi Squad] REDO not possible — {date} — code {st['code']}", txt, body)
                _save(st, f"state: {date} redo refused")
                continue
            st["redo_count"] = st.get("redo_count", 0) + 1
            st["status"] = "redo_requested"
            event(st, "redo", clips=c["clips"])
            _save(st, f"state: {date} redo {c['clips']}")
            dispatch_workflow("produce.yml", {"date": date, "redo": ",".join(map(str, c["clips"])), "dry_run": "false"})
            return True
    _save(st, f"state: {date} replies checked") if cmds else None
    if now() > at_local(date, ST["approval_deadline"]):
        st["status"] = "skipped"
        event(st, "deadline passed")
        _save(st, f"state: {date} skipped (no approval)")
        txt, body = emails.simple("Skipped today", [f"No approval for {date} by {ST['approval_deadline']}. "
                                                    "Nothing was posted. The clips are kept for 7 days: "
                                                    "ask Claude to post them late if you still want them."])
        mailer.send(f"[Soi Squad] Skipped today — {date}", txt, body)
        return True
    return False


def cmd_poll(a):
    mask_secrets_in_actions()
    date = a.date or today()
    if CONFIG.get("paused"):
        return log("paused")
    st = load_state(date)
    t = now()
    if st.get("status") != "emailed":
        return log(f"{date}: status {st.get('status')} (nothing to poll)")
    if t < at_local(date, ST["approval_email"]):
        return log("before the approval window")
    handle_replies(date)


# ================================================================== publish
def cmd_publish(a):
    from . import emails, facebook, mailer, youtube
    mask_secrets_in_actions()
    date = a.date or today()
    st = _load(date)
    src = WORK / "dl"
    if dry_run() and not st.get("scripts"):
        # standalone dry run: use the newest dry-run artifact (it carries its own state.json)
        arts = [x for x in gh_api("GET", "actions/artifacts?per_page=50").get("artifacts", [])
                if x["name"].startswith("clips-") and x["name"].endswith("-dry") and not x.get("expired")]
        if not arts:
            log("DRY RUN publish: no dry-run clips available; run produce with dry_run=true first")
            return
        _download_artifact(arts[0]["name"], src)
        st = json.loads((src / "state.json").read_text())
        date = st["date"].replace("dry-", "")
        st["date"] = date
    if not dry_run() and st.get("status") not in ("approved", "publishing", "error_publish"):
        return log(f"{date}: status {st.get('status')}; nothing to publish (idempotent)")
    clips = st.get("approved_clips") or [1, 2, 3]
    st["status"] = "publishing"
    st.setdefault("posts", {"youtube": {}, "facebook": {}})
    _save(st, f"state: {date} publishing")
    if (OUT / "clip1.mp4").exists() and (dry_run() or env("SSC_CATCHUP") == "1"):
        src = OUT
    elif not (src / "clip1.mp4").exists():
        _download_artifact(st["artifact"], src)
    lines, errors = [], []
    yt_mode = str(CONFIG["youtube"].get("mode", "auto")).lower()
    yt_manual = []   # (slot, when, mp4, script) for the "upload these yourself" email
    try:
        if not dry_run():
            if yt_mode in ("auto", "make"):
                ytok = youtube.access_token()   # reads (channel check, verify) work without the audit
                youtube.check_channel(ytok)
            ptok = facebook.page_token()
        for n in clips:
            s = next(x for x in st["scripts"] if x["slot"] == n)
            mp4 = src / f"clip{n}.mp4"
            when = at_local(date, ST["publish_times"][n - 1])
            if when < now() + dt.timedelta(minutes=12) and not dry_run():
                done_fb = str(n) in st["posts"]["facebook"]
                if done_fb and yt_mode in ("auto", "make") and str(n) not in st["posts"]["youtube"]:
                    # re-run after a failure: Facebook already went out, so put the YouTube copy up soon
                    when = now() + dt.timedelta(minutes=15 + 5 * n)
                    log(f"clip {n}: slot passed, YouTube rescheduled to {when:%H:%M}")
                elif not done_fb and env("SSC_CATCHUP") == "1":
                    # owner approved late (rescue run): new times tonight, 25 min apart
                    when = now() + dt.timedelta(minutes=15 + 25 * clips.index(n))
                    log(f"clip {n}: slot passed, catch-up time {when:%H:%M}")
                elif not done_fb:
                    errors.append(f"clip {n}: slot {when:%H:%M} too close or past")
                    continue
            if yt_mode == "manual":
                yt_manual.append((n, when, mp4, s))
            if dry_run():
                lines.append(f"Clip {n}: would schedule Facebook{' + YouTube' if yt_mode in ('auto', 'make') else ''} "
                             f"at {when:%H:%M} ({mp4.stat().st_size/1e6:.1f} MB)")
                continue
            if yt_mode in ("auto", "make") and str(n) not in st["posts"]["youtube"]:
                try:
                    vid = (youtube.upload_via_make(mp4, s, when, WORK) if yt_mode == "make"
                           else youtube.upload(ytok, mp4, s, when))
                    youtube.verify(ytok, vid, when)
                    st["posts"]["youtube"][str(n)] = vid
                    _save(st, f"state: {date} youtube clip {n}")
                except Exception as e:  # noqa: BLE001
                    errors.append(f"YouTube clip {n}: {e}")
            if str(n) not in st["posts"]["facebook"]:
                try:
                    fid = facebook.upload_reel(ptok, mp4, s["facebook"]["caption"], when)
                    facebook.verify(ptok, fid)
                    st["posts"]["facebook"][str(n)] = fid
                    _save(st, f"state: {date} facebook clip {n}")
                except Exception as e:  # noqa: BLE001
                    errors.append(f"Facebook clip {n}: {e}")
            st.setdefault("scheduled_at", {})[str(n)] = when.isoformat()
            yt, fb = st["posts"]["youtube"].get(str(n)), st["posts"]["facebook"].get(str(n))
            yt_txt = ("https://youtu.be/" + yt) if yt else ("❌" if yt_mode in ("auto", "make") else f"({yt_mode}: not uploaded by the bot)")
            lines.append(f"Clip {n} at {when:%H:%M}: YouTube {yt_txt} · "
                         f"Facebook {('https://www.facebook.com/reel/' + fb) if fb else '❌'}")
    except Exception as e:  # noqa: BLE001
        errors.append(f"setup: {e}")
    if errors:
        st["status"] = "error_publish"
        event(st, "publish errors", errors=errors)
        _save(st, f"state: {date} publish errors")
        txt, body = emails.simple("Needs attention ⚠", ["Some posts failed. What was and wasn't scheduled:"]
                                  + lines + [f"<b>Error:</b> {e}" for e in errors]
                                  + ["Re-run the <b>publish</b> workflow (Actions tab) after fixing; posted clips are skipped."])
        mailer.send(f"[Soi Squad] Needs attention ⚠ — {date}", txt, body)
        sys.exit(1)
    st["status"] = "published"
    event(st, "published", clips=clips)
    if not dry_run():
        with open(DATA_DIR / "history.jsonl", "a") as f:
            for s in st["scripts"]:
                if s["slot"] in clips:
                    f.write(json.dumps({"date": date, "slot": s["slot"], "setup": s["joke"]["setup"],
                                        "punch": s["joke"]["punch"], "topic": s["joke"]["topic"],
                                        "scene": s["scene"], "gag": s["gag"],
                                        "pair": [s["characters"]["teller"], s["characters"]["reactor"]],
                                        "youtube": st["posts"]["youtube"].get(str(s["slot"])),
                                        "facebook": st["posts"]["facebook"].get(str(s["slot"]))}) + "\n")
    _save(st, f"state: {date} published {clips}")
    txt, body = emails.simple("Scheduled ✅", [f"{len(clips)} clip(s) for {date} are scheduled on both platforms:"]
                              + lines + ["Storage cleaned: no media kept."])
    mailer.send(f"[Soi Squad] Scheduled ✅ — {date}", txt, body)
    if yt_manual:
        _email_youtube_manual(date, yt_manual)
    cleanup(date)


def _email_youtube_manual(date, items):
    """YouTube 'manual' mode: send the files and the exact metadata to schedule in the YouTube Studio app."""
    from . import emails, mailer, qa
    lines, files = ["วิธีตั้งเวลาในแอป YouTube Studio (คลิปละ ~1 นาที): กด + → อัปโหลดวิดีโอ → เลือกไฟล์ → "
                    "วางชื่อเรื่องและคำอธิบายด้านล่าง → ผู้ชม: ไม่ได้สร้างมาเพื่อเด็ก → ระดับการมองเห็น: "
                    "ตั้งเวลา ตามเวลาที่ระบุ"], []
    for n, when, mp4, s in items:
        prev = qa.make_preview(str(mp4), mp4.with_name(f"youtube{n}.mp4"), CONFIG["video"]["preview_max_mb"])
        files.append(prev)
        y = s["youtube"]
        lines += [f"<hr><b>Clip {n} — schedule {when:%Y-%m-%d %H:%M} (Bangkok)</b> · file: {prev.name}",
                  f"<b>Title:</b> {y['title']}",
                  "<b>Description:</b><br>" + y["description"].replace("\n", "<br>"),
                  f"<b>Tags:</b> {', '.join(y.get('tags', []))}"]
    txt, body = emails.simple("YouTube: upload these yourself 📲", lines)
    mailer.send(f"[Soi Squad] YouTube files to schedule — {date}", txt, body, attachments=files)


# ================================================================== cleanup
def cleanup(date):
    """Only after a successful publish: deletes THAT day's clip artifacts. Other days' clips (not yet posted,
    skipped, rejected) are never touched here; they expire on their own after 7 days."""
    shutil.rmtree(WORK, ignore_errors=True)
    if env("GITHUB_ACTIONS") != "true":
        return
    removed = 0
    page = 1
    while True:
        arts = gh_api("GET", f"actions/artifacts?per_page=100&page={page}").get("artifacts", [])
        if not arts:
            break
        for x in arts:
            if x["name"].startswith(f"clips-{date}-") and not x["name"].endswith("-dry"):
                gh_api("DELETE", f"actions/artifacts/{x['id']}")
                removed += 1
        page += 1
    try:
        caches = gh_api("GET", "actions/caches?per_page=100").get("actions_caches", [])
        for c in caches:
            if "media" in c["key"]:
                gh_api("DELETE", f"actions/caches/{c['id']}")
    except Exception as e:  # noqa: BLE001
        log("cache cleanup skipped:", e)
    left = [x["name"] for x in gh_api("GET", "actions/artifacts?per_page=100").get("artifacts", [])
            if x["name"].startswith("clips-")]
    log(f"cleanup: removed {removed} media artifacts, {len(left)} left")


def cmd_rescue(a):
    """Owner approved after the deadline (in chat): re-render the day's SAME scripts from state, then publish
    straight away at catch-up times tonight. Run via the rescue workflow only on the owner's say-so."""
    from . import qa, render
    from soi_squad import SPEC_VERSION
    mask_secrets_in_actions()
    date = a.date or today()
    st = _load(date)
    if st.get("status") not in ("skipped", "error_publish", "approved", "publishing"):
        return log(f"{date}: status {st.get('status')}; rescue not needed")
    OUT.mkdir(parents=True, exist_ok=True)
    for s in st["scripts"]:
        r = render.render_clip(s, OUT)
        g = qa.run_gates(r["mp4"], r["qa"], SPEC_VERSION)
        for c in g["checks"]:
            log(f"  clip {s['slot']} {'PASS' if c['ok'] else 'FAIL'} {c['gate']}: {c['detail']}")
        if not g["ok"]:
            raise RuntimeError(f"clip {s['slot']} failed QA on re-render")
        shutil.move(r["mp4"], OUT / f"clip{s['slot']}.mp4")
    st["approved_clips"] = st.get("approved_clips") or sorted(s["slot"] for s in st["scripts"])
    st["status"] = "approved"
    event(st, "approved late by owner (rescue)", clips=st["approved_clips"])
    _save(st, f"state: {date} approved late (rescue)")
    os.environ["SSC_CATCHUP"] = "1"
    cmd_publish(a)


def cmd_engage(a):
    """After each clip goes live: the Page / channel posts a guess-the-punch first comment (once per clip).
    Neither API can pin a comment. Failures are logged and retried by the next run; they never email."""
    from . import facebook, youtube
    mask_secrets_in_actions()
    date = a.date or today()
    st = _load(date)
    if dry_run() or not st.get("posts"):
        return log(f"{date}: nothing to comment on")
    if not CONFIG.get("engage", {}).get("first_comment", True):
        return log("first comments are off (config engage.first_comment)")
    done = st.setdefault("comments", {"youtube": {}, "facebook": {}})
    todo = []
    for s in st.get("scripts", []):
        n = str(s["slot"])
        when = st.get("scheduled_at", {}).get(n)
        when = dt.datetime.fromisoformat(when) if when else at_local(date, ST["publish_times"][s["slot"] - 1])
        if now() < when + dt.timedelta(minutes=3):
            continue
        text = s.get("comment") or (f"Be honest, did you guess it? 😏 Reply with your own punchline for: "
                                    f"\"{s['joke']['setup']}\"")
        for plat in ("facebook", "youtube"):
            vid = st["posts"].get(plat, {}).get(n)
            if vid and n not in done[plat]:
                todo.append((plat, n, vid, text))
    if not todo:
        return log(f"{date}: no comments due")
    ptok = facebook.page_token() if any(t[0] == "facebook" for t in todo) else None
    changed, fails = False, []
    for plat, n, vid, text in todo:
        try:
            cid = facebook.comment(ptok, vid, text) if plat == "facebook" else youtube.comment_via_make(vid, text)
            done[plat][n] = cid
            changed = True
            log(f"clip {n}: {plat} first comment posted")
        except Exception as e:  # noqa: BLE001
            fails.append(f"{plat} clip {n}: {e}")
            log(f"clip {n}: {plat} comment not posted yet: {e}")
    if changed:
        _save(st, f"state: {date} first comments")
    if fails:
        event(st, "comment attempts failed", errors=fails)


def cmd_cleanup(a):
    cleanup(a.date or today())


# ================================================================== weekly
def cmd_weekly(a):
    from . import emails, facebook, mailer, youtube
    from .jokes import load_history
    mask_secrets_in_actions()
    end = now().date()
    start = end - dt.timedelta(days=6)
    hist = [h for h in load_history() if start.isoformat() <= h["date"] <= end.isoformat()]
    lines = [f"Week {start} → {end}: {len(hist)} clips published."]
    try:
        tok = youtube.access_token()
        an = youtube.analytics(tok, start.isoformat(), end.isoformat())
        tot = an["totals"].get("rows", [[0, 0, 0, 0]])[0]
        lines.append(f"<b>YouTube:</b> {tot[0]} views, {tot[1]} minutes watched, average view duration {tot[2]} s, "
                     f"+{tot[3]} subscribers.")
        rows = an["top"].get("rows", [])[:5]
        names = youtube.titles(tok, [r[0] for r in rows])
        for r in rows:
            lines.append(f"• {names.get(r[0], r[0])}: {r[1]} views, avg {r[3]} s ({r[4]:.0f}% watched), {r[6]} shares")
    except Exception as e:  # noqa: BLE001
        lines.append(f"YouTube analytics unavailable: {e}")
    try:
        ptok = facebook.page_token()
        fb = []
        for h in hist:
            if h.get("facebook"):
                ins = facebook.reel_insights(ptok, h["facebook"])
                plays = ins.get("blue_reels_play_count") or ins.get("fb_reels_total_plays") or "?"
                avg = ins.get("post_video_avg_time_watched", "?")
                fb.append((plays if isinstance(plays, int) else -1, f"• {h['setup']}: {plays} plays, avg {avg} ms"))
        fb.sort(reverse=True)
        lines.append("<b>Facebook Reels (top):</b>")
        lines += [x[1] for x in fb[:5]] or ["no data yet"]
    except Exception as e:  # noqa: BLE001
        lines.append(f"Facebook insights unavailable: {e}")
    # variety check (anti "repetitive / mass-produced" content)
    from collections import Counter
    if hist:
        sc, gg = Counter(h["scene"] for h in hist), Counter(h["gag"] for h in hist)
        pr = Counter(" + ".join(h["pair"]) for h in hist)
        tp = Counter(h.get("topic", "?") for h in hist)
        alt = sum(1 for h in hist if h["pair"] != CONFIG["pairings"]["default"])
        warn = []
        if max(sc.values()) > 0.5 * len(hist):
            warn.append("one background used in over half the clips")
        if max(gg.values()) > 0.5 * len(hist):
            warn.append("one reaction gag used in over half the clips")
        if max(tp.values()) > 0.4 * len(hist):
            warn.append("topics too repetitive")
        if alt > len(hist) / 3 + 1:
            warn.append("too many non-default pairings")
        lines.append("<b>Variety check:</b> " + ("✅ looks varied" if not warn else "⚠ " + "; ".join(warn)))
        lines.append(f"Scenes {dict(sc)} · Gags {dict(gg)} · Pairings {dict(pr)} · Topics {dict(tp)}")
    txt, body = emails.simple("Weekly report", lines)
    mailer.send(f"[Soi Squad] Weekly report — {start} to {end}", txt, body)


# ================================================================== local test
def cmd_render_test(a):
    """Render N clips offline (no secrets) and run the QA gates: used by CI."""
    from . import qa, render, jokes
    from soi_squad import SPEC_VERSION
    date = a.date or today()
    picked = jokes.pick_jokes(date, a.n)
    scripts = jokes.build_scripts(date, picked)
    ok = True
    for s in scripts[: a.n]:
        r = render.render_clip(s, OUT)
        g = qa.run_gates(r["mp4"], r["qa"], SPEC_VERSION)
        for c in g["checks"]:
            log(f"clip {s['slot']} {'PASS' if c['ok'] else 'FAIL'} {c['gate']}: {c['detail']}")
        qa.contact_sheet(r["mp4"], OUT / f"sheet{s['slot']}.jpg")
        ok &= g["ok"]
    sys.exit(0 if ok else 1)


def cmd_check_replies(a):
    """Diagnostic: show which owner replies for a code would be accepted. Acts on nothing."""
    from . import mailer
    mask_secrets_in_actions()
    since = at_local(a.date or today(), "00:00").isoformat()
    cmds = mailer.fetch_commands(a.code, since, [])
    log(f"code {a.code}: {len(cmds)} accepted repl{'y' if len(cmds) == 1 else 'ies'}")
    for c in cmds:
        log(f"  {c['cmd']} clips={c['clips'] or 'all'} at {c['date']} ({c['why']})")


def main():
    ap = argparse.ArgumentParser(prog="pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("healthcheck", "produce-render", "produce-email", "poll", "publish", "cleanup", "weekly",
                 "render-test", "check-replies", "rescue", "engage"):
        p = sub.add_parser(name)
        p.add_argument("--date", default="")
        p.add_argument("--redo", default="")
        p.add_argument("--skip-health", action="store_true")
        p.add_argument("-n", type=int, default=1)
        p.add_argument("--code", default="")
    a = ap.parse_args()
    {"healthcheck": cmd_healthcheck, "produce-render": cmd_produce_render, "produce-email": cmd_produce_email,
     "poll": cmd_poll, "publish": cmd_publish, "cleanup": cmd_cleanup, "weekly": cmd_weekly,
     "render-test": cmd_render_test, "check-replies": cmd_check_replies,
     "rescue": cmd_rescue, "engage": cmd_engage}[a.cmd](a)


if __name__ == "__main__":
    main()
