"""One-time Gmail OAuth authorization for JARVIS (desktop app flow).

Built for headless machines: your browser is on ANOTHER machine, so there is
no local redirect — Google's consent screen simply shows an authorization
code, and you hand that code back to this script.

Two steps (the verifier is persisted between them, so the code is exchanged
safely with PKCE):

    Step 1:  venv/bin/python mcp-servers/gmail/authorize.py
             → prints an authorization URL. Open it in ANY browser, approve
               read-only access. Google shows an authorization code.

    Step 2:  venv/bin/python mcp-servers/gmail/authorize.py --finish <CODE>
             → exchanges the code, saves the token (incl. refresh token) to
               ~/.jarvis/mcp/gmail/token.json (chmod 600, NEVER in the repo).

Run this ONCE. The saved token refreshes itself — every future `run.py`
start just works. Re-run only if you delete token.json or revoke access.
"""
import json
import os
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

CRED_FILE = Path.home() / ".jarvis" / "mcp" / "gmail" / "client_secret.json"
TOKEN_FILE = Path.home() / ".jarvis" / "mcp" / "gmail" / "token.json"
STATE_FILE = Path.home() / ".jarvis" / "mcp" / "gmail" / "oauth_state.json"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def _load_flow() -> InstalledAppFlow:
    if not CRED_FILE.exists():
        print(f"Missing credentials file: {CRED_FILE}")
        print("Create an OAuth desktop client (Gmail API) and save its client_secret.json there.")
        raise SystemExit(1)
    return InstalledAppFlow.from_client_secrets_file(str(CRED_FILE), SCOPES)


def save_token(flow: InstalledAppFlow) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    # credentials.to_json() ALREADY returns a serialized JSON string — writing
    # it directly (json.dumps would double-encode it into a quoted string).
    TOKEN_FILE.write_text(flow.credentials.to_json(), encoding="utf-8")
    os.chmod(TOKEN_FILE, 0o600)
    print(f"Token saved to {TOKEN_FILE}. Gmail MCP server is ready — you only do this once.")


REDIRECT_URI = "http://localhost:8080/oauth2callback"


def main_prepare() -> int:
    flow = _load_flow()
    flow.redirect_uri = REDIRECT_URI  # required by Google since the 2025 API changes
    auth_url, state = flow.authorization_url(prompt="consent", access_type="offline")
    # flow.code_verifier was auto-generated during authorization_url(); persist
    # it so --finish (a fresh process) can complete the PKCE exchange.
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps({
        "code_verifier": flow.code_verifier,
        "state": state,
        "redirect_uri": REDIRECT_URI,
        "client_id": flow.client_config["client_id"],
    }, indent=2), encoding="utf-8")
    os.chmod(STATE_FILE, 0o600)

    print("STEP 1 OF 2 — authorization link (the code is single-use, valid ~10 min):")
    print()
    print(auth_url)
    print()
    print("Open it in any browser, sign in, approve JARVIS (read-only Gmail).")
    print("Google will then try to open http://localhost:8080/... — that page will")
    print("NOT load (nothing is listening on your machine): that is expected.")
    print("The authorization code is in the browser's ADDRESS BAR after '?code='.")
    print("Copy it (just the 4/... part is fine) and paste it back in the chat.")
    return 0


def main_finish(code: str) -> int:
    if not STATE_FILE.exists():
        print(f"No pending OAuth state at {STATE_FILE}.")
        print("Run the plain command first (no arguments) to get a fresh link.")
        return 1
    doc = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    flow = _load_flow()
    flow.code_verifier = doc["code_verifier"]
    flow.redirect_uri = doc.get("redirect_uri", REDIRECT_URI)
    flow.fetch_token(code=code)
    save_token(flow)
    try:
        STATE_FILE.unlink()  # one-shot: never leave the verifier around
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--finish":
        sys.exit(main_finish(sys.argv[2].strip()))
    if "--finish" in sys.argv:
        print("Usage: authorize.py --finish <CODE>")
        sys.exit(1)
    sys.exit(main_prepare())
