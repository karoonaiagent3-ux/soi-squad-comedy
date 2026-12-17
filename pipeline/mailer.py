"""Gmail SMTP (send) + IMAP (read replies) with an App Password. DKIM-checked approval parsing."""
from __future__ import annotations

import email
import email.policy
import html
import imaplib
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr, parsedate_to_datetime
from pathlib import Path

from .common import approver_email, dry_run, env, log, owner_email

SMTP_HOST, IMAP_HOST = "smtp.gmail.com", "imap.gmail.com"


def _pw() -> str:
    return env("GMAIL_APP_PASSWORD").replace(" ", "")


def send(subject: str, text: str, html_body: str | None = None, inline: dict[str, Path] | None = None,
         attachments: list[Path] | None = None, headers: dict | None = None) -> str:
    me = owner_email()
    if not me or not _pw():
        raise RuntimeError("GMAIL_ADDRESS / GMAIL_APP_PASSWORD not configured")
    if dry_run() and not subject.startswith("[DRY RUN]"):
        subject = "[DRY RUN] " + subject
    msg = EmailMessage()
    msg["From"] = f"Soi Squad Bot <{me}>"
    msg["To"] = approver_email()
    msg["Subject"] = subject
    mid = make_msgid(domain="soisquad.local")
    msg["Message-ID"] = mid
    msg["X-SoiSquad"] = "bot"
    for k, v in (headers or {}).items():
        msg[k] = v
    msg.set_content(text)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
        if inline:
            htmlpart = msg.get_payload()[-1]
            for cid, path in inline.items():
                htmlpart.add_related(Path(path).read_bytes(), maintype="image", subtype="jpeg", cid=f"<{cid}>")
    for a in attachments or []:
        a = Path(a)
        msg.add_attachment(a.read_bytes(), maintype="video", subtype="mp4", filename=a.name)
    ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL(SMTP_HOST, 465, context=ctx, timeout=120) as s:
        s.login(me, _pw())
        s.send_message(msg)
    log(f"email sent: {subject}")
    return mid


def smtp_login_test():
    with smtplib.SMTP_SSL(SMTP_HOST, 465, context=ssl.create_default_context(), timeout=60) as s:
        s.login(owner_email(), _pw())


def imap_login_test():
    m = imaplib.IMAP4_SSL(IMAP_HOST, 993, ssl_context=ssl.create_default_context(), timeout=60)
    m.login(owner_email(), _pw())
    m.logout()


# ------------------------------------------------------------------ replies
CMD_RE = re.compile(r"(?<![A-Za-z])(APPROVE|REDO|REJECT|ไม่อนุมัติ|อนุมัติ|ทำใหม่)(?![A-Za-z])[ \t:]*(\d{4})?[ \t]*([\d][\d, \t]*)?", re.I)


def _all_mail(m) -> str:
    typ, data = m.list()
    for raw in data or []:
        line = raw.decode(errors="ignore")
        if "\\All" in line:
            return line.split(' "/" ')[-1].strip()
    return '"[Gmail]/All Mail"'


def _body_text(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    txt = part.get_content()
    if part.get_content_type() == "text/html":
        txt = re.sub(r"(?is)<blockquote.*", "", txt)
        txt = re.sub(r"(?is)<div class=\"gmail_quote.*", "", txt)
        txt = html.unescape(re.sub(r"<[^>]+>", " ", txt))
    out = []
    for line in txt.splitlines():
        s = line.strip()
        if s.startswith(">") or re.match(r"^On .+wrote:?$", s) or s.startswith("-----Original") \
                or re.match(r"^เมื่อ .+เขียนว่า", s):
            break
        out.append(s)
    return "\n".join(out).strip()


def _dkim_ok(raw: bytes, msg) -> tuple[bool, str]:
    ar = " ".join(msg.get_all("Authentication-Results", []) or [])
    if re.search(r"dkim=pass[^;]*header\.(?:i|d)=@?gmail\.com", ar, re.I):
        return True, "Authentication-Results dkim=pass (gmail.com)"
    try:
        import dkim
        d = dkim.DKIM(raw)
        if d.verify() and (d.domain or b"").decode().lower() == "gmail.com":
            return True, "DKIM signature verified (d=gmail.com)"
    except Exception as e:  # noqa: BLE001
        return False, f"DKIM check error: {e}"
    return False, "no valid gmail.com DKIM"


def fetch_commands(code: str, since_iso: str, processed: list[str]) -> list[dict]:
    """Owner replies containing today's code. Returns [{cmd, clips, msgid, why}] oldest first."""
    me = approver_email().lower()
    m = imaplib.IMAP4_SSL(IMAP_HOST, 993, ssl_context=ssl.create_default_context(), timeout=60)
    m.login(owner_email(), _pw())
    m.select(_all_mail(m), readonly=True)
    typ, data = m.search(None, "X-GM-RAW", f'"code {code} newer_than:2d"')
    ids = (data[0] or b"").split()
    out = []
    from datetime import datetime
    since = datetime.fromisoformat(since_iso)
    for i in ids:
        typ, d = m.fetch(i, "(RFC822)")
        raw = d[0][1]
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        mid = (msg.get("Message-ID") or "").strip()
        if mid in processed or msg.get("X-SoiSquad"):
            continue
        frm = parseaddr(msg.get("From", ""))[1].lower()
        if frm != me:
            log(f"ignored reply from another address")
            continue
        try:
            if parsedate_to_datetime(msg["Date"]) < since:
                continue
        except Exception:  # noqa: BLE001
            continue
        ok, why = _dkim_ok(raw, msg)
        if not ok:
            log(f"ignored reply {mid}: {why}")
            continue
        body = _body_text(msg)
        mt = CMD_RE.search(body)
        if not mt:
            continue
        verb, c, nums = mt.group(1).upper(), mt.group(2), mt.group(3) or ""
        verb = {"อนุมัติ": "APPROVE", "ไม่อนุมัติ": "REJECT", "ทำใหม่": "REDO"}.get(verb, verb)
        # The code may be typed in the reply, or come from the subject of the reply to our email
        # ("Re: [Soi Squad] ... code 1234"), so a plain "อนุมัติทั้งหมด" works too.
        subj_code = re.search(r"code (\d{4})", str(msg.get("Subject", "")))
        if c is None and subj_code:
            c = subj_code.group(1)
        if c != code:
            log(f"ignored reply {mid}: code missing or wrong")
            continue
        clips = sorted({int(x) for x in re.findall(r"\d", nums) if 1 <= int(x) <= 3})
        out.append({"cmd": verb, "clips": clips, "msgid": mid, "why": why,
                    "date": parsedate_to_datetime(msg["Date"]).isoformat()})
    m.logout()
    out.sort(key=lambda r: r["date"])
    return out
