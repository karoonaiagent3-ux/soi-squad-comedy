# SETUP — one-time owner steps (about 45 minutes, no laptop needed)

Everything below works from a phone/tablet browser plus **Google Cloud Shell**
(https://shell.cloud.google.com) or **GitHub Codespaces**. No credential used here expires on a timer.

> Secrets live **only** in GitHub → repo → Settings → Secrets and variables → Actions.
> Never paste them into code, issues, commits or chat. The repo is public.

## 0. The repo
* Repo: `karoonaiagent3-ux/soi-squad-comedy` (public → unlimited free Actions minutes).
* Actions tab → enable workflows if GitHub asks.
* Cron jobs in public repos stop after 60 days without commits; the pipeline commits `state/` daily, so it stays alive.

## 1. Gmail — sender account (App Password) + approver address
The pipeline **sends from** one Gmail account (SMTP) and **reads replies** in that same mailbox (IMAP).
The approval email goes **to** the approver address, and only replies from that address are obeyed.

1. Sign in to the sender Gmail → https://myaccount.google.com/security → **2-Step Verification** must be on.
2. https://myaccount.google.com/apppasswords → name it `soi-squad` → copy the 16-character password.
3. ⚠ **Changing the Google account password revokes every App Password.** After a password change, make a new one and update the secret (section 7).
4. Secrets (kept as secrets so the addresses aren't published in this public repo):
   * `GMAIL_ADDRESS` = the sender Gmail (the account with the App Password)
   * `GMAIL_APP_PASSWORD` = the 16 characters
   * `APPROVER_EMAIL` = the address that receives the approval email and replies APPROVE

## 2. YouTube — Google Cloud project + non-expiring refresh token
1. https://console.cloud.google.com → **New project** `soi-squad`.
2. APIs & Services → Library → enable **YouTube Data API v3** and **YouTube Analytics API**.
3. APIs & Services → **OAuth consent screen** (Google Auth Platform):
   * User type **External**, app name `Soi Squad Uploader`, your Gmail as support + developer contact.
   * Scopes: `.../auth/youtube.upload`, `.../auth/youtube.readonly`, `.../auth/yt-analytics.readonly` (nothing else).
   * **Audience → Publishing status → PUBLISH APP → "In production".** Never leave it in "Testing": testing tokens die after 7 days.
     (Google may show "unverified app" during sign-in: for your own channel click *Advanced → Go to Soi Squad Uploader*.)
4. Credentials → **Create credentials → OAuth client ID → Desktop app** → copy the client ID and secret.
   Secrets: `YT_CLIENT_ID`, `YT_CLIENT_SECRET`.
5. Refresh token (Cloud Shell):
   ```bash
   git clone https://github.com/karoonaiagent3-ux/soi-squad-comedy && cd soi-squad-comedy
   python3 tools/get_youtube_refresh_token.py
   ```
   Sign in with the account that owns **@soisquadcomedy**, pick that channel, allow, paste back the
   `http://localhost:8765/?...` address. Save the token as `YT_REFRESH_TOKEN`.
   * The pipeline uses it every day, so Google's 6-month inactivity revocation never triggers.
   * Don't run the helper repeatedly: Google keeps max 100 tokens per client per account and silently kills the oldest.

## 3. ⚠ YouTube API Services audit (required for public posts)
Videos uploaded through the API by an **unaudited** project are locked to **private** — scheduled Shorts would never go public.
1. Open the **YouTube API Services – Audit and Quota Extension Form**: https://support.google.com/youtube/contact/yt_api_form
2. Choose "I want an audit" (no quota increase needed: 3 uploads ≈ 4,800 of the free 10,000 units/day).
3. Describe the use: *"Internal tool that uploads 3 original animated videos per day to our own channel @soisquadcomedy,
   scheduled with publishAt. Only the channel owner authorises it. No third-party users."* Give the Cloud project number,
   the channel URL and this repo URL.
4. Until approval arrives (days to weeks), YouTube uploads still run but stay private; Facebook is not affected.

## 4. Facebook Page — System User token that never expires
1. https://business.facebook.com → create a **Business Portfolio** (if you don't have one) → Settings → **Accounts → Pages → Add** → *Soi Squad Comedy* (`https://www.facebook.com/soisquadcomedy/`).
2. https://developers.facebook.com/apps → **Create app** → use case *Other* → type **Business** → connect it to the portfolio.
   App settings → Basic: add a Privacy Policy URL (you can use `https://github.com/karoonaiagent3-ux/soi-squad-comedy/blob/main/PRIVACY.md`), then switch the app to **Live** (in Development mode posts are only visible to app roles).
3. Business Settings → **Users → System users → Add** → name `soi-squad-bot`, role **Admin**.
4. Select the system user → **Assign assets**:
   * Pages → *Soi Squad Comedy* → **Full control**.
   * Apps → your app → **Full control** (Manage app).
5. **Generate new token** → choose the app → **Token expiration: Never** → permissions:
   `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`, `read_insights` → Generate → copy. (Meta no longer lists `publish_video` for Pages; the Reels API needs only the first three.)
6. Page ID: Business Settings → Accounts → Pages → select the Page → the ID is shown under its name.
7. Check it (Cloud Shell): `python3 tools/verify_facebook_token.py` → all ✅.
8. Secrets: `FB_SYSTEM_USER_TOKEN` (replaces `FB_PAGE_TOKEN`), `FB_PAGE_ID`.
   At runtime the pipeline fetches the Page token with `GET /{page-id}?fields=access_token`.

## 5. Gemini (joke writer, free)
GitHub Models (the spec's first choice) was retired by GitHub on 30 July 2026, so Gemini's free tier is the primary LLM,
and the 300+ joke local bank (`data/joke_bank.jsonl`) is the fallback.
https://aistudio.google.com/apikey → **Create API key** → secret `GEMINI_API_KEY` (no expiry).

## 6. Add the secrets
**Easiest:** in Cloud Shell run `python3 tools/setup_secrets.py` — it asks for each value (hidden), saves it straight to
GitHub with the GitHub CLI, and runs the YouTube sign-in for you. Re-run one part any time, e.g. `python3 tools/setup_secrets.py facebook`.

Manual alternative:
Web: repo → Settings → Secrets and variables → Actions → **New repository secret**, one per name in the loop below.
Or in Cloud Shell / Codespaces with the GitHub CLI (`gh auth login` first; you're prompted for each value, nothing is echoed):
```bash
R=karoonaiagent3-ux/soi-squad-comedy
for s in GMAIL_ADDRESS APPROVER_EMAIL GMAIL_APP_PASSWORD YT_CLIENT_ID YT_CLIENT_SECRET YT_REFRESH_TOKEN FB_PAGE_ID FB_SYSTEM_USER_TOKEN GEMINI_API_KEY; do
  gh secret set $s -R $R
done
```

## 7. First runs (acceptance)
1. Actions → **healthcheck** → Run workflow → must be green.
2. Actions → **produce** → Run workflow with `dry_run = true` → you get an approval email marked [DRY RUN]; it then
   dispatches **publish** (dry run) which sends "Scheduled ✅ [DRY RUN]" without uploading, and deletes the artifacts.
3. Also run **approve-poll** and **weekly-report** once with `dry_run = true` (they must be green).
4. Live day: the 11:10 email arrives, reply `APPROVE <code>` from your phone; within 15 minutes you get "Scheduled ✅",
   the 6 posts show as scheduled for 18:35 / 18:58 / 19:21, and Actions → Artifacts is empty.

## 8. Rotating a credential (< 5 minutes each)
| Credential | When | Fix |
|---|---|---|
| Gmail App Password | Google password changed, or 🔑 email | new App Password (section 1) → `gh secret set GMAIL_APP_PASSWORD -R $R` |
| YouTube refresh token | 🔑 email says refresh failed (revoked / consent screen back to Testing) | check consent screen is *In production* → `python3 tools/get_youtube_refresh_token.py` → `gh secret set YT_REFRESH_TOKEN -R $R` |
| Facebook System User token | 🔑 email (token invalidated, permission removed) | Business Settings → System users → Generate new token (Never) → `python3 tools/verify_facebook_token.py` → `gh secret set FB_SYSTEM_USER_TOKEN -R $R` |
| Gemini key | key deleted | new key → `gh secret set GEMINI_API_KEY -R $R` (pipeline keeps working from the local bank meanwhile) |

After a fix, run **healthcheck** once (or wait for 09:00): it clears `state/paused_reason` and production resumes automatically.
