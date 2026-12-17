# RUNBOOK

## Pause / resume
* **Pause everything:** edit `config.yaml` → `paused: true` → commit. Nothing renders, emails or posts.
* **Resume:** `paused: false` → commit.
* **Automatic pause:** a failed credential check writes `state/paused_reason` and emails "🔑 Credential problem".
  `produce` re-checks credentials before rendering, so it renders nothing while broken and resumes by itself once the check passes.

## Daily replies (to the 11:10 email, from the APPROVER_EMAIL address)
| Reply | Effect |
|---|---|
| `APPROVE 1234` (or `อนุมัติ 1234`) | publish all 3 |
| `APPROVE 1234 1,3` | publish only clips 1 and 3 |
| `REDO 1234 2` | new joke for clip 2 + new email (max 2 per day, before 16:30) |
| `REJECT 1234` | skip today |
No valid reply by 17:45 → nothing is posted, "Skipped today" email, media deleted.

## Change times
All times are Asia/Bangkok in `config.yaml → schedule`:
* `approval_email`, `publish_times` (clip 1/2/3), `approval_deadline`, `redo_cutoff`.
* GitHub cron is in **UTC (Bangkok − 7 h)**. If you move the approval email, move `produce.yml`'s cron so it starts
  ~40 minutes earlier (render takes ~5–10 min; the job waits in place until the exact minute), and keep
  `approve-poll.yml`'s cron hour range covering approval → deadline.
* Facebook needs each slot > 10 minutes after approval; YouTube accepts any future time.

## Re-run / recover
* **A post failed** ("Needs attention ⚠" email): fix the cause, then Actions → **publish** → Run with the date. Already-posted clips are skipped (`state/YYYY-MM-DD.json → posts`).
* **No email at 11:10:** Actions → produce → look at the run; Run workflow manually (it is idempotent per day).
* **See what happened today:** `state/YYYY-MM-DD.json` (`status`, `events`, post IDs). Statuses: rendered → emailed → approved → publishing → published (or rejected / skipped / error_publish).

## Rotate tokens
See [SETUP.md §8](SETUP.md#8-rotating-a-credential--5-minutes-each). After any rotation run **healthcheck** once.

## Storage
Media only ever lives in the runner and in 1-day Actions artifacts named `clips-*`, which are deleted after publishing,
rejecting or skipping. CI fails if any media file is committed. The TTS model sits in the Actions cache, not in git.

## Changing characters
Follow `soi-squad-kit/AGENT.md` (edit `parts.py` + `spec.json`, bump `spec_version`, compare contact sheets).
