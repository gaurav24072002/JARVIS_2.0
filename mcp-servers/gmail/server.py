"""JARVIS Gmail MCP server — READ-ONLY (scope: gmail.readonly).

Tools:
    list_recent_emails(n=5)          — newest N messages (sender, subject, date)
    search_emails(query, n=5)        — Gmail search query, e.g. "from:Mom"
    read_latest_matching(query)      — newest match for a query, body included
    read_email(message_id)           — trimmed body + headers for one message

Read-only by construction: no send/compose/delete tools exist, and the OAuth
scope is gmail.readonly, so even a confused brain cannot write or delete mail.

Setup: run mcp-servers/gmail/authorize.py once (needs client_secret.json in
~/.jarvis/mcp/gmail/). Token with refresh lives in ~/.jarvis/mcp/gmail/token.json.
"""
import base64
import email as email_lib
import json
import os
import re
import sys
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

import httpx
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from mcp.server.fastmcp import FastMCP

CRED_FILE = Path.home() / ".jarvis" / "mcp" / "gmail" / "client_secret.json"
TOKEN_FILE = Path.home() / ".jarvis" / "mcp" / "gmail" / "token.json"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"

mcp = FastMCP("jarvis-gmail")


class GmailNotConfigured(Exception):
    pass


def _creds() -> Credentials:
    if not TOKEN_FILE.exists():
        raise GmailNotConfigured(
            "Gmail is not authorized yet. Run mcp-servers/gmail/authorize.py first, sir."
        )
    token = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    # Legacy self-correction: an earlier version of this file double-encoded
    # the token (json.dumps of creds.to_json()) — a str, not a dict.
    if isinstance(token, str):
        token = json.loads(token)
    creds = Credentials.from_authorized_user_info(token, [SCOPE])
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            # to_json() ALREADY returns a serialized string — do NOT json.dumps it
            # again or the next load gets a str where it expects a dict.
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        except Exception:
            pass
    return creds


def _get(url: str, params: dict | None = None) -> dict:
    creds = _creds()
    try:
        r = httpx.get(url, params=params or {},
                      headers={"Authorization": f"Bearer {creds.token}"}, timeout=15)
    except httpx.HTTPError as e:
        raise ValueError("The Gmail service could not be reached (network problem).") from e
    if r.status_code == 401:
        raise GmailNotConfigured("The Gmail token was rejected. Re-run mcp-servers/gmail/authorize.py, sir.")
    if r.status_code >= 400:
        raise ValueError(f"Gmail returned an error (code {r.status_code}).")
    return r.json()


def _body_text(message: dict) -> str:
    """Decode the message body to plain text (first text/plain part, else first part)."""
    parts = message.get("payload", {}).get("parts") or []
    chosen = None
    for p in parts:
        if p.get("mimeType", "").startswith("text/plain"):
            chosen = p
            break
    if chosen is None and parts:
        chosen = parts[0]

    if chosen is None:
        body = message.get("payload", {}).get("body", {})
        data = body.get("data", "")
        mime = message.get("payload", {}).get("mimeType", "text/plain")
    else:
        data = chosen.get("body", {}).get("data", "")
        mime = chosen.get("mimeType", "text/plain")

    if not data:
        return "(no body — likely an empty or quoted-only message)"
    raw = base64.urlsafe_b64decode(data.encode("ascii"))
    text = raw.decode("utf-8", errors="replace")

    # Strip html leftovers / quoted replies / signature noise — keep it speakable.
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s*\n\s*\n\s*\n+", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    joined = " ".join(lines)
    return joined[:1500] + ("…" if len(joined) > 1500 else "")


@mcp.tool()
def list_recent_emails(n: int = 5) -> str:
    """List the most recent Gmail messages: sender, subject, date."""
    n = max(1, min(int(n or 5), 25))
    data = _get("https://gmail.googleapis.com/gmail/v1/users/me/messages",
                {"maxResults": n, "orderBy": "newest"})
    msgs = data.get("messages", [])
    if not msgs:
        return "Inbox is empty, sir. A rare and peaceful state."
    lines = [f"Your {len(msgs)} most recent emails:"]
    for i, entry in enumerate(msgs, 1):
        detail = _get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{entry['id']}",
                      {"format": "metadata"})
        hdrs = {h["name"].lower(): h["value"] for h in detail.get("payload", {}).get("headers", [])}
        sender = parseaddr(hdrs.get("from", ""))[1] or hdrs.get("from", "unknown")
        date = hdrs.get("date", "")
        lines.append(f"{i}. From {sender}: “{hdrs.get('subject', '(no subject)')}” — {date}")
    return "\n".join(lines)


@mcp.tool()
def search_emails(query: str, n: int = 5) -> str:
    """Search Gmail (e.g. 'from:Mom', 'subject:invoice newer_than:7d') and list matches."""
    n = max(1, min(int(n or 5), 25))
    data = _get("https://gmail.googleapis.com/gmail/v1/users/me/messages",
                {"q": query, "maxResults": n, "orderBy": "newest"})
    msgs = data.get("messages", [])
    if not msgs:
        return f"No emails matched that, sir. Not even one — a small mystery."
    lines = [f"Found {len(msgs)} email(s) for “{query}”."]
    for i, entry in enumerate(msgs, 1):
        detail = _get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{entry['id']}",
                      {"format": "metadata"})
        hdrs = {h["name"].lower(): h["value"] for h in detail.get("payload", {}).get("headers", [])}
        sender = parseaddr(hdrs.get("from", ""))[1] or hdrs.get("from", "unknown")
        lines.append(f"{i}. From {sender}: “{hdrs.get('subject', '(no subject)')}” — {hdrs.get('date', '')}")
    return "\n".join(lines)


@mcp.tool()
def read_latest_matching(query: str) -> str:
    """Find the newest email matching a query (e.g. 'from:Mom') and read its body."""
    q = (query or "").strip() or "newer_than:7d"
    data = _get("https://gmail.googleapis.com/gmail/v1/users/me/messages",
                {"q": q, "maxResults": 1, "orderBy": "newest"})
    msgs = data.get("messages", [])
    if not msgs:
        return f"No email matched “{query}”, sir. I cannot read what does not exist."
    detail = _get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msgs[0]['id']}",
                  {"format": "full"})
    hdrs = {h["name"].lower(): h["value"] for h in detail.get("payload", {}).get("headers", [])}
    sender = parseaddr(hdrs.get("from", ""))[1] or hdrs.get("from", "unknown")
    body = _body_text(detail)
    return (f"From {sender} — {hdrs.get('subject', '(no subject)')} ({hdrs.get('date', 'unknown date')}):\n{body}")


@mcp.tool()
def read_email(message_id: str) -> str:
    """Read one Gmail message by its id: sender, subject, date, and body text."""
    detail = _get(f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}",
                  {"format": "full"})
    hdrs = {h["name"].lower(): h["value"] for h in detail.get("payload", {}).get("headers", [])}
    sender = parseaddr(hdrs.get("from", ""))[1] or hdrs.get("from", "unknown")
    body = _body_text(detail)
    return (f"From {sender} — {hdrs.get('subject', '(no subject)')} ({hdrs.get('date', 'unknown date')}):\n{body}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--self-test":
        # Standalone self-test: python mcp-servers/gmail/server.py --self-test
        print(list_recent_emails(3))
    else:
        # No args = JARVIS core launched this: serve MCP over stdio.
        mcp.run()
