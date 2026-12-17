#!/usr/bin/env python3
"""Get a NON-EXPIRING YouTube refresh token. Run ONCE (Google Cloud Shell or Codespaces is fine).

Needs: an OAuth client of type "Desktop app" in a Google Cloud project whose OAuth consent screen
Publishing status = "In production" (in "Testing" the token dies after 7 days).

    python3 tools/get_youtube_refresh_token.py
    # paste client id + secret, open the printed link, sign in as the channel owner, allow,
    # then copy the WHOLE address of the page you land on (it starts with http://localhost) and paste it here.

Do NOT run this in a loop: Google keeps at most 100 refresh tokens per client per account and silently
revokes the oldest. Each run replaces the previous token: update the GitHub secret right after.
Only standard-library modules are used.
"""
import base64
import getpass
import hashlib
import json
import os
import secrets
import urllib.parse
import urllib.request

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
REDIRECT = "http://localhost:8765/"


def main():
    cid = os.environ.get("YT_CLIENT_ID") or input("OAuth client ID: ").strip()
    csec = os.environ.get("YT_CLIENT_SECRET") or getpass.getpass("OAuth client secret (hidden): ").strip()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": REDIRECT, "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    print("\n1) Open this link, sign in with the Google account that owns @soisquadcomedy, choose the channel, allow:\n")
    print(url)
    print("\n2) The browser then shows an error page at http://localhost:8765/?... - that's expected.")
    back = input("   Paste that page's FULL address here: ").strip()
    q = urllib.parse.parse_qs(urllib.parse.urlparse(back).query)
    if q.get("state", [""])[0] != state:
        raise SystemExit("State mismatch: paste the address from THIS run.")
    code = q["code"][0]
    data = urllib.parse.urlencode({"code": code, "client_id": cid, "client_secret": csec, "redirect_uri": REDIRECT,
                                   "grant_type": "authorization_code", "code_verifier": verifier}).encode()
    tok = json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", data))
    rt = tok.get("refresh_token")
    if not rt:
        raise SystemExit("No refresh token returned. Remove the app's access at https://myaccount.google.com/permissions and retry.")
    req = urllib.request.Request("https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true",
                                 headers={"Authorization": "Bearer " + tok["access_token"]})
    ch = json.load(urllib.request.urlopen(req)).get("items", [{}])[0]
    print(f"\n✅ Channel: {ch.get('snippet', {}).get('title')} ({ch.get('id')}, {ch.get('snippet', {}).get('customUrl')})")
    print("Scopes:", tok.get("scope"))
    print("\n3) Save it as a GitHub secret (paste when asked, it is not shown):")
    print("   gh secret set YT_REFRESH_TOKEN -R <owner>/soi-squad-comedy")
    show = input("\nType SHOW to print the refresh token once (or press Enter to skip): ")
    if show.strip().upper() == "SHOW":
        print(rt)


if __name__ == "__main__":
    main()
