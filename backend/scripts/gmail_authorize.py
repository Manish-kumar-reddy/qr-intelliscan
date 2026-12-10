"""Authorise QR IntelliScan to send e-mail through your Gmail / Google Workspace account (Gmail API, free).

Run once on your Mac (it opens Google's consent page in your browser):

    cd ~/Downloads/qr-intelliscan/backend
    .venv/bin/python -m scripts.gmail_authorize --client-file ~/Downloads/client_secret_XXXX.json --write-env

What it does
- Uses Google's "installed app" flow with PKCE on 127.0.0.1 - nothing is exposed to the internet.
- Asks only for the gmail.send scope (send as you; it cannot read your mail) plus your e-mail address (to confirm
  which account was authorised).
- Saves the client ID, client secret, refresh token and sender address in the macOS Keychain
  (qr-intelliscan-gmail-*). With --write-env it also updates backend/.env for the local app.
- Never prints a secret. Delete the downloaded client_secret JSON afterwards or keep it outside the project.

See docs/EMAIL_SETUP.md for the Google Cloud steps that come first.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import http.server
import json
import re
import secrets
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = "https://www.googleapis.com/auth/gmail.send openid email"
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
KEYCHAIN = {"client_id": "qr-intelliscan-gmail-client-id", "client_secret": "qr-intelliscan-gmail-client-secret",
            "refresh_token": "qr-intelliscan-gmail-refresh-token", "sender": "qr-intelliscan-gmail-sender"}


def keychain_set(service: str, value: str) -> None:
    subprocess.run(["security", "add-generic-password", "-U", "-a", "qr-intelliscan", "-s", service, "-w", value],
                   check=True, capture_output=True)


def write_env(values: dict[str, str]) -> None:
    lines = ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []
    keys = set(values)
    out = [l for l in lines if l.split("=", 1)[0].strip() not in keys]
    out += [f"{k}={v}" for k, v in values.items()]
    ENV_FILE.write_text("\n".join(out) + "\n")
    ENV_FILE.chmod(0o600)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--client-file", help="OAuth client JSON downloaded from Google Cloud (Desktop app)")
    ap.add_argument("--write-env", action="store_true", help="also update backend/.env for the local app")
    ap.add_argument("--no-browser", action="store_true", help="print the URL instead of opening a browser")
    ap.add_argument("--test-recipients", default=None,
                    help="with --write-env: comma-separated addresses allowed while testing (default: the sender "
                         "only). Pass an empty string to allow everyone.")
    a = ap.parse_args()

    if a.client_file:
        data = json.loads(Path(a.client_file).expanduser().read_text())
        c = data.get("installed") or data.get("web") or {}
        client_id, client_secret = c.get("client_id", ""), c.get("client_secret", "")
        if "installed" not in data:
            print("Warning: this is not a 'Desktop app' client. Create a Desktop app OAuth client for this step.")
    else:
        client_id = input("OAuth client ID: ").strip()
        client_secret = getpass.getpass("OAuth client secret (hidden): ").strip()
    if not client_id.endswith(".apps.googleusercontent.com") or not client_secret:
        print("That does not look like a Google OAuth client ID / secret.")
        return 1

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] != state:
                self.send_response(400)
                self.end_headers()
                return
            result.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = "Authorised. You can close this tab and return to the terminal." if "code" in q else \
                "Authorisation was not completed. Return to the terminal."
            self.wfile.write(f"<p style='font-family:sans-serif'>{msg}</p>".encode())

        def log_message(self, *args):     # keep the code out of the terminal
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{srv.server_port}"
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    t = threading.Thread(target=srv.handle_request, daemon=True)
    t.start()
    print("Opening Google's consent page. Sign in with the Gmail account that should SEND the welcome e-mails.")
    if a.no_browser or not webbrowser.open(url):
        print("Open this address in your browser:\n" + url)
    t.join(timeout=600)
    srv.server_close()
    if "code" not in result:
        print(f"Not authorised ({result.get('error', 'timed out')}).")
        return 1
    r = httpx.post(TOKEN_URL, data={"client_id": client_id, "client_secret": client_secret, "code": result["code"],
                                    "code_verifier": verifier, "grant_type": "authorization_code",
                                    "redirect_uri": redirect}, timeout=30)
    if r.status_code != 200:
        print(f"Google refused the code exchange (HTTP {r.status_code}: {r.json().get('error', '')}).")
        return 1
    tok = r.json()
    refresh = tok.get("refresh_token")
    if not refresh:
        print("Google returned no refresh token. Remove the app's access at https://myaccount.google.com/permissions "
              "and run this again.")
        return 1
    if "gmail.send" not in tok.get("scope", ""):
        print("The gmail.send permission was not granted (tick the box on the consent page). Run this again.")
        return 1
    sender = ""
    if tok.get("id_token"):
        payload = tok["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        sender = claims.get("email", "") if claims.get("email_verified", True) else ""
    if not re.match(r"^[^@\s]+@[^@\s]+$", sender):
        sender = input("Sender e-mail address (the account you just authorised): ").strip()

    for k, v in (("client_id", client_id), ("client_secret", client_secret), ("refresh_token", refresh),
                 ("sender", sender)):
        keychain_set(KEYCHAIN[k], v)
    print(f"Saved to the macOS Keychain: {', '.join(KEYCHAIN.values())}")
    if a.write_env:
        allowed = sender if a.test_recipients is None else a.test_recipients
        write_env({"MAIL_PROVIDER": "gmail_api", "MAIL_FROM": sender, "GMAIL_CLIENT_ID": client_id,
                   "GMAIL_CLIENT_SECRET": client_secret, "GMAIL_REFRESH_TOKEN": refresh,
                   "MAIL_ALLOWED_RECIPIENTS": allowed})
        if allowed:
            print(f"Test mode: e-mail is sent only to {allowed} until MAIL_ALLOWED_RECIPIENTS is cleared.")
        print(f"Updated {ENV_FILE} (local app). Restart the backend to use it.")
    print(f"Done. Welcome e-mails will be sent from {sender}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
