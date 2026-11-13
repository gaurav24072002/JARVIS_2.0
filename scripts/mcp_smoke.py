"""Standalone MCP smoke test — does NOT start the JARVIS core server.

Run:  venv/bin/python scripts/mcp_smoke.py

Prints per-server status(), tool lists, and one real tool call each.
Servers that are unconfigured/disabled are reported, not crashed on —
that is the point: you should see clean text either way.
"""
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

# Generous first-run timeouts (npx package download / chromium launch).
os.environ.setdefault("MCP_SERVER_START_TIMEOUT", "120")
os.environ.setdefault("MCP_TOOL_TIMEOUT", "90")

from app.services.mcp_client import McpClientManager, McpToolError  # noqa: E402


def section(title: str) -> None:
    print(f"\n=== {title} " + "=" * max(0, 60 - len(title)))


def try_call(manager, name: str, tool: str, args: dict) -> None:
    out = manager.call_tool(name, tool, args)
    first = (out or "").strip().replace("\n", " | ")
    print(f"  {tool}:", first[:240])


def main() -> None:
    manager = McpClientManager()
    exercised = 0
    status = manager.status()

    section("status()")
    for name, st in status.items():
        print(f"  {name:12s} {st}")

    # --- weather -----------------------------------------------------------
    section("weather")
    st = status.get("weather")
    if st in ("unconfigured", "disabled"):
        print(f"  skipped ({st}) — set OPENWEATHER_API_KEY in .env")
    else:
        try:
            try_call(manager, "weather", "get_current_weather", {"city": "London"})
            try_call(manager, "weather", "get_forecast", {"city": "London", "days": 1})
            exercised += 1
        except McpToolError as e:
            print("  FAIL:", e)

    # --- filesystem ---------------------------------------------------------
    section("filesystem")
    st = status.get("filesystem")
    if st in ("unconfigured", "disabled"):
        print(f"  skipped ({st})")
    else:
        try:
            tools = manager.list_tools("filesystem")
            print("  tools:", ", ".join(tools))
            # Under $HOME: the filesystem server sandboxes paths to the allowed
            # dirs (default ~), and /tmp is (correctly) outside it.
            tmpdir = Path(tempfile.mkdtemp(prefix="jarvis_mcp_", dir=str(Path.home())))
            target = tmpdir / "smoke.txt"
            try_call(manager, "filesystem", "write_file",
                     {"path": str(target), "content": "Hello from the smoke test, sir.\n"})
            try_call(manager, "filesystem", "read_file", {"path": str(target)})
            try_call(manager, "filesystem", "search_files", {"path": str(tmpdir), "pattern": "*smoke*"})
            exercised += 1
        except McpToolError as e:
            print("  FAIL:", e)

    # --- gmail (read-only) ----------------------------------------------------
    section("gmail (read-only)")
    st = status.get("gmail")
    if st in ("unconfigured", "disabled"):
        print(f"  skipped ({st}) — run mcp-servers/gmail/authorize.py once")
    else:
        try:
            try_call(manager, "gmail", "list_recent_emails", {"n": 2})
            exercised += 1
        except McpToolError as e:
            print("  FAIL:", e)

    # --- browser (Playwright) ---------------------------------------------------
    section("browser (Playwright)")
    st = status.get("browser")
    if st in ("unconfigured", "disabled"):
        spec = manager.specs.get("browser")
        hint = ("start it on your machine (npx -y @playwright/mcp@latest "
                "--host 0.0.0.0 --port 8931) and set MCP_BROWSER_URL in .env"
                if getattr(spec, "transport", "") == "http"
                else "this host has no display — use MCP_BROWSER_MODE=remote")
        print(f"  skipped ({st}) — {hint}")
    else:
        try:
            tools = manager.list_tools("browser")
            print("  tools:", ", ".join(tools[:14]) + (" …" if len(tools) > 14 else ""))
            if "browser_navigate" not in tools:
                raise McpToolError("browser_navigate not exposed — is this @playwright/mcp?")
            try_call(manager, "browser", "browser_navigate", {"url": "https://example.com"})
            if "browser_snapshot" in tools:
                try_call(manager, "browser", "browser_snapshot", {})
            exercised += 1
        except McpToolError as e:
            print("  FAIL:", e)

    manager.shutdown()
    section(f"done — {exercised} server(s) exercised")


if __name__ == "__main__":
    main()
