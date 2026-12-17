"""Email bodies (HTML + plain text)."""
from __future__ import annotations

import html

from .common import CONFIG

ST = CONFIG["schedule"]
E = html.escape

WRAP = """<div style="font-family:Arial,Helvetica,sans-serif;max-width:680px;margin:auto;color:#1b1d33">
<div style="background:#14162e;color:#c6ff3d;padding:14px 18px;border-radius:12px 12px 0 0;font-size:20px;font-weight:bold">
Soi Squad Comedy</div><div style="border:1px solid #ddd;border-top:0;padding:16px 18px;border-radius:0 0 12px 12px">
{body}</div><p style="color:#888;font-size:12px">Automated by the soi-squad-comedy GitHub Actions pipeline.</p></div>"""


def approval(date, code, scripts, gates, version, dry):
    rows, text = [], []
    for s in scripts:
        n = s["slot"]
        g = gates[str(n)]
        when = ST["publish_times"][n - 1]
        dt_line = f"<br><b>Double-tap:</b> {E(s['joke']['double_tap'])}" if s["joke"]["double_tap"] else ""
        checks = "".join(f"<li>{'✅' if c['ok'] else '❌'} {E(c['gate'])}: {E(c['detail'])}</li>" for c in g["checks"])
        rows.append(f"""
<h3 style="margin:18px 0 6px">Clip {n} · {when} (YouTube + Facebook) · {g['duration']:.1f}s</h3>
<img src="cid:thumb{n}" width="160" style="float:right;margin-left:10px;border-radius:8px">
<b>{E(s['names']['teller'])}:</b> {E(s['joke']['setup'])}<br>
<b>{E(s['names']['reactor'])}:</b> {E(s['lines'][1]['text'])}<br>
<b>{E(s['names']['teller'])}:</b> {E(s['joke']['punch'])}{dt_line}<br>
<small>Scene: {E(s['scene'])} · Gag: {E(s['gag'])} · Joke source: {E(s['joke']['source'])}</small>
<p style="clear:both"><img src="cid:sheet{n}" width="640" style="max-width:100%;border-radius:6px"></p>
<b>YouTube title:</b> {E(s['youtube']['title'])}<br>
<b>YouTube description:</b><pre style="white-space:pre-wrap;font-family:inherit;background:#f5f5f7;padding:8px;border-radius:6px">{E(s['youtube']['description'])}</pre>
<b>Facebook caption:</b><pre style="white-space:pre-wrap;font-family:inherit;background:#f5f5f7;padding:8px;border-radius:6px">{E(s['facebook']['caption'])}</pre>
<details><summary>Quality gates</summary><ul>{checks}</ul></details>""")
        text.append(f"Clip {n} ({when}): {s['joke']['setup']} / {s['lines'][1]['text']} / {s['joke']['punch']}"
                    + (f" / {s['joke']['double_tap']}" if s['joke']['double_tap'] else "")
                    + f"\n  YouTube: {s['youtube']['title']}\n  Facebook: {s['facebook']['caption'].splitlines()[0]}\n")
    cmds = (f"<div style='background:#f0ffe0;padding:12px;border-radius:8px;font-size:15px'>"
            f"<b>Reply to this email with one line:</b><br>"
            f"<code>APPROVE {code}</code> → publish all 3<br>"
            f"<code>APPROVE {code} 1,3</code> → publish only those clips<br>"
            f"<code>REDO {code} 2</code> → new joke for clip 2 and a new email (max {ST['max_redos_per_day']}/day, before {ST['redo_cutoff']})<br>"
            f"<code>REJECT {code}</code> → skip today<br>"
            f"ภาษาไทย (ตอบกลับอีเมลนี้ ไม่ต้องใส่รหัส): <code>อนุมัติทั้งหมด</code>, <code>อนุมัติ 1,3</code>, "
            f"<code>ทำใหม่ 2</code>, <code>ไม่อนุมัติ</code>. Deadline {ST['approval_deadline']} (Bangkok).</div>")
    dry_note = "<p style='color:#c00'><b>DRY RUN:</b> nothing will be uploaded.</p>" if dry else ""
    body = (f"{dry_note}<p>Today's 3 clips are ready{' (version ' + str(version) + ')' if version > 0 else ''}. "
            f"The MP4 previews are attached.</p>{cmds}{''.join(rows)}")
    subject = f"[Soi Squad] Approve today's 3 clips — {date} — code {code}"
    txt = (f"Reply APPROVE {code} (all), APPROVE {code} 1,3, REDO {code} 2, or REJECT {code}. "
           f"Thai replies to this email work without the code: อนุมัติทั้งหมด / อนุมัติ 1,3 / ทำใหม่ 2 / ไม่อนุมัติ. "
           f"Deadline {ST['approval_deadline']} Bangkok.\n\n" + "\n".join(text))
    return subject, txt, WRAP.format(body=body)


def simple(title, lines: list[str]):
    body = "".join(f"<p>{l}</p>" for l in lines)
    txt = "\n".join(__import__("re").sub("<[^>]+>", "", l) for l in lines)
    return txt, WRAP.format(body=f"<h2>{E(title)}</h2>{body}")
