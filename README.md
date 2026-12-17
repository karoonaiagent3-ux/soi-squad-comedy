# Soi Squad Comedy — automated dad-joke Shorts & Reels

Zero-cost pipeline on GitHub Actions (public repo = unlimited minutes). Every day:

| Bangkok time | Workflow | What happens |
|---|---|---|
| 09:00 | `healthcheck.yml` | Gmail SMTP+IMAP, YouTube refresh token + channel, Facebook System User token. Any failure → "🔑 Credential problem" email + pause |
| ~10:30 | `produce.yml` | 3 jokes (Gemini → local bank) → kokoro TTS → render 3 clips → quality gates → artifact (1 day) |
| 11:10 sharp | `produce.yml` (same job) | approval email with previews, contact sheets, titles, captions; then checks the inbox every minute for 45 min |
| every 15 min 11:15–17:45 | `approve-poll.yml` | reads `APPROVE` / `REDO` / `REJECT` replies (owner address + DKIM + day code) |
| on approval | `publish.yml` | native scheduled posts at 18:35 / 18:58 / 19:21 on YouTube Shorts + Facebook Reels, verify, delete media |
| Sunday 20:00 | `weekly-report.yml` | views, average view duration, top clips, variety check |

* Characters come only from [`soi-squad-kit/`](soi-squad-kit/AGENT.md) (Uncle Sonny, Kit, Poppy, Boss Benny).
* No media is ever committed (`tools/check_no_media.sh` in CI); only text state in `state/` and `data/history.jsonl`.
* Setup: [SETUP.md](SETUP.md) · Operations: [RUNBOOK.md](RUNBOOK.md)

Run a local test render (no secrets needed):

```bash
pip install -r requirements.txt && bash tools/fetch_models.sh
python -m pipeline.cli render-test -n 1      # writes work/out/*.mp4 + QA results
```
