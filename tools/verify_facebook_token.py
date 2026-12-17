#!/usr/bin/env python3
"""Check a Meta System User token before saving it as FB_SYSTEM_USER_TOKEN. Never prints the token.

    python3 tools/verify_facebook_token.py
Checks: valid, expires_at = 0 (Never), required permissions, can fetch the Page token, Page ID matches.
"""
import getpass
import json
import os
import urllib.parse
import urllib.request

VERSION = "v27.0"
NEED = ["pages_manage_posts", "pages_read_engagement", "pages_show_list", "publish_video", "read_insights"]


def get(path, **params):
    url = f"https://graph.facebook.com/{VERSION}/{path}?" + urllib.parse.urlencode(params)
    try:
        return json.load(urllib.request.urlopen(url))
    except urllib.error.HTTPError as e:
        return json.load(e)


def main():
    tok = os.environ.get("FB_SYSTEM_USER_TOKEN") or getpass.getpass("System User token (hidden): ").strip()
    pid = os.environ.get("FB_PAGE_ID") or input("Facebook Page ID [61597402033259]: ").strip() or "61597402033259"
    ok = True
    d = get("debug_token", input_token=tok, access_token=tok).get("data", {})
    print("valid:", d.get("is_valid"), "| type:", d.get("type"), "| app:", d.get("application"))
    if not d.get("is_valid"):
        ok = False
        print("❌ token is not valid:", d.get("error", {}).get("message"))
    if d.get("expires_at", -1) != 0:
        ok = False
        print(f"❌ token expires (expires_at={d.get('expires_at')}). Generate it with Token expiration = Never.")
    else:
        print("✅ never expires")
    missing = [s for s in NEED if s not in d.get("scopes", [])]
    print("✅ all permissions present" if not missing else f"❌ missing permissions: {missing}")
    ok &= not missing
    p = get(pid, fields="id,name,access_token", access_token=tok)
    if p.get("id") == pid and p.get("access_token"):
        print(f"✅ Page token OK for '{p.get('name')}' ({pid})")
    else:
        ok = False
        print("❌ cannot get the Page token:", p.get("error", {}).get("message", p),
              "\n   Assign the Page to the System User with full control.")
    print("\nAll good. Save it:  gh secret set FB_SYSTEM_USER_TOKEN -R <owner>/soi-squad-comedy" if ok
          else "\nFix the ❌ items, then run this again.")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
