#!/usr/bin/env python3
"""One-stop secret setup. Run in Google Cloud Shell (or Codespaces):

    git clone https://github.com/karoonaiagent3-ux/soi-squad-comedy && cd soi-squad-comedy
    python3 tools/setup_secrets.py            # everything
    python3 tools/setup_secrets.py youtube    # only one part: gmail | youtube | facebook | gemini

You paste each value here (hidden input); it goes straight to GitHub Actions secrets with the GitHub CLI.
Nothing is printed or written to disk. Standard library only (+ the `gh` CLI, installed if missing).
"""
import base64
import getpass
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request

REPO = os.environ.get("SSC_REPO", "karoonaiagent3-ux/soi-squad-comedy")
SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
REDIRECT = "http://localhost:8765/"
GH = "gh"


def ensure_gh():
    global GH
    if shutil.which("gh"):
        GH = "gh"
    else:
        print("Installing the GitHub CLI locally...")
        rel = json.load(urllib.request.urlopen("https://api.github.com/repos/cli/cli/releases/latest"))
        asset = next(a for a in rel["assets"] if a["name"].endswith("linux_amd64.tar.gz"))
        d = tempfile.mkdtemp()
        p = os.path.join(d, "gh.tgz")
        urllib.request.urlretrieve(asset["browser_download_url"], p)
        with tarfile.open(p) as t:
            t.extractall(d, filter="data")
        GH = next(os.path.join(r, f) for r, _, fs in os.walk(d) for f in fs if f == "gh")
    if subprocess.run([GH, "auth", "status"], capture_output=True).returncode != 0:
        print("\nSign in to GitHub (choose GitHub.com > HTTPS > Login with a web browser):")
        subprocess.run([GH, "auth", "login", "-h", "github.com", "-p", "https", "-w"], check=True)


def put(name, value):
    if not value:
        print(f"  - {name}: skipped (empty)")
        return
    subprocess.run([GH, "secret", "set", name, "-R", REPO], input=value.encode(), check=True,
                   capture_output=True)
    print(f"  ✅ {name} saved")


def ask(label, hidden=True, default=""):
    v = (getpass.getpass if hidden else input)(f"{label}{f' [{default}]' if default else ''}: ").strip()
    return v or default


def gmail():
    print("\n== Gmail ==")
    put("GMAIL_ADDRESS", ask("Sender Gmail address (has the App Password)", hidden=False, default="karoontar@gmail.com"))
    put("APPROVER_EMAIL", ask("Approver address (gets the approval email)", hidden=False,
                              default="karoonaiagent@gmail.com"))
    put("GMAIL_APP_PASSWORD", ask("App Password, 16 letters (hidden)").replace(" ", ""))


def youtube():
    print("\n== YouTube ==")
    cid = ask("OAuth client ID", hidden=False)
    csec = ask("OAuth client secret (hidden)")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": REDIRECT, "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    print("\nOpen this link, sign in with the account that manages @soisquadcomedy, pick that channel, Allow:\n")
    print(url)
    print("\nThe browser then shows an error page at http://localhost:8765/... (expected).")
    for _ in range(5):
        back = input("Paste that page's FULL address (starts with http://localhost:8765/?state=...): ").strip()
        q = urllib.parse.parse_qs(urllib.parse.urlparse(back).query)
        if q.get("state", [""])[0] == state and q.get("code"):
            break
        print("  That is not the localhost address from this run. After you click Allow, copy the whole")
        print("  address bar of the page that fails to load (http://localhost:8765/?state=...&code=...).")
    else:
        sys.exit("Stopped. Run `python3 tools/setup_secrets.py youtube` again.")
    data = urllib.parse.urlencode({"code": q["code"][0], "client_id": cid, "client_secret": csec,
                                   "redirect_uri": REDIRECT, "grant_type": "authorization_code",
                                   "code_verifier": verifier}).encode()
    tok = json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", data))
    if not tok.get("refresh_token"):
        sys.exit("No refresh token returned; remove the app at https://myaccount.google.com/permissions and retry.")
    req = urllib.request.Request("https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true",
                                 headers={"Authorization": "Bearer " + tok["access_token"]})
    ch = json.load(urllib.request.urlopen(req)).get("items", [{}])[0]
    print(f"Channel: {ch.get('snippet', {}).get('title')} ({ch.get('id')})")
    if ch.get("id") != "UC_6dbscHcZgPoWuCj8RY-pw":
        print("⚠ This is NOT @soisquadcomedy. Run `python3 tools/setup_secrets.py youtube` again and pick the right channel.")
        if input("Save anyway? (y/N) ").strip().lower() != "y":
            return
    put("YT_CLIENT_ID", cid)
    put("YT_CLIENT_SECRET", csec)
    put("YT_REFRESH_TOKEN", tok["refresh_token"])


def facebook():
    print("\n== Facebook ==")
    pid = ask("Facebook Page ID (Enter = 1420230724516302 from config.yaml)", hidden=False)
    if pid:
        put("FB_PAGE_ID", pid)
    put("FB_SYSTEM_USER_TOKEN", ask("System User token, expiry Never (hidden)"))


def gemini():
    print("\n== Gemini (free key from https://aistudio.google.com/apikey) ==")
    put("GEMINI_API_KEY", ask("Gemini API key (hidden, Enter to skip)"))


def main():
    parts = sys.argv[1:] or ["gmail", "youtube", "gemini", "facebook"]
    ensure_gh()
    for p in parts:
        {"gmail": gmail, "youtube": youtube, "facebook": facebook, "gemini": gemini}[p]()
    print(f"\nDone. Next: GitHub > {REPO} > Actions > healthcheck > Run workflow.")


if __name__ == "__main__":
    main()
