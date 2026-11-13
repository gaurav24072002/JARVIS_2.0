"""MCP client manager for JARVIS.

Launches and keeps alive the MCP servers JARVIS talks to (Playwright browser,
official filesystem server, our weather + Gmail servers) over stdio. The
client speaks the MCP wire protocol directly (app/services/mcp_rpc.py) — the
official `mcp` SDK client's anyio task-group layer is unstable in this
environment and tears the server process down mid-handshake, while the raw
JSON-RPC protocol works perfectly. One persistent asyncio loop on a daemon
thread holds the live sessions (Playwright's page state must survive across
calls); the sync chat generator calls in via asyncio.run_coroutine_threadsafe
with timeouts.

API (all sync):
    McpClientManager.from_config()      -> manager built from config.py
    status() -> dict[str, str]          -> name: "ready"|"offline"|"unconfigured"
    list_tools(name) -> list[str]
    call_tool(name, tool, args) -> str  -> concatenated text result (raises McpToolError)
    shutdown()
"""
import asyncio
import concurrent.futures
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("J.A.R.V.I.S")

DEFAULT_CALL_TIMEOUT = 30
DEFAULT_START_TIMEOUT = 20


class McpToolError(Exception):
    """A tool call failed (server offline, tool error, timeout). Message is user-facing."""


@dataclass
class McpServerSpec:
    name: str
    command: str
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)  # extra env (keys etc.)
    enabled: bool = True
    # "" marks a server that needs user credentials; status() reports "unconfigured"
    configured: bool = True
    # "stdio" (default) spawns the server process; "http" connects to a server
    # already running on another machine (e.g. the local Playwright browser).
    transport: str = "stdio"
    url: str = ""


def _truthy(v: Optional[str]) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def build_specs() -> List[McpServerSpec]:
    """Build the MCP server specs from config.py (never raises)."""
    try:
        import config as c
    except Exception:  # pragma: no cover
        return []

    base = c.BASE_DIR
    specs: List[McpServerSpec] = []
    if not _truthy(os.getenv("MCP_ENABLED", "1")):
        return specs

    python = c.BASE_DIR / "venv" / "bin" / "python"
    if not python.exists():
        python = os.environ.get("PYTHON", "python3")

    if _truthy(os.getenv("MCP_BROWSER_ENABLED", "1")):
        if os.getenv("MCP_BROWSER_MODE", "local").strip().lower() in ("remote", "http"):
            # The browser lives on the user's own machine; JARVIS drives it
            # over MCP streamable HTTP (mcp_rpc.HttpMcpSession).
            specs.append(McpServerSpec(
                name="browser",
                command="remote",  # not used for http transport
                transport="http",
                url=os.getenv("MCP_BROWSER_URL", "").strip(),
                configured=bool(os.getenv("MCP_BROWSER_URL", "").strip()),
            ))
        else:
            specs.append(McpServerSpec(
                name="browser",
                command=os.environ.get("MCP_BROWSER_COMMAND", "npx"),
                # Headed by default (--headless opts out). --browser chromium
                # uses the bundled build (installed via `npx playwright install
                # chromium`); drop the flag to use the installed Chrome channel.
                args=os.environ.get("MCP_BROWSER_ARGS",
                                    "-y @playwright/mcp@latest --browser chromium").split(),
            ))

    if _truthy(os.getenv("MCP_FILESYSTEM_ENABLED", "1")):
        dirs = (os.getenv("MCP_FILESYSTEM_DIRS") or str(base.parent.parent)).strip()
        dirs = os.path.expanduser(dirs)
        specs.append(McpServerSpec(
            name="filesystem",
            command=os.environ.get("MCP_FILESYSTEM_COMMAND", "npx"),
            args=(os.environ.get("MCP_FILESYSTEM_ARGS",
                                 "-y @modelcontextprotocol/server-filesystem").split()
                  + [dirs]),
        ))

    if _truthy(os.getenv("MCP_WEATHER_ENABLED", "1")):
        api_key = os.getenv("OPENWEATHER_API_KEY", "").strip()
        specs.append(McpServerSpec(
            name="weather",
            command=str(python),
            args=[str(base / "mcp-servers" / "weather" / "server.py")],
            env={
                "OPENWEATHER_API_KEY": api_key,
                "JARVIS_DEFAULT_CITY": os.getenv("JARVIS_DEFAULT_CITY", ""),
                "WEATHER_UNITS": os.getenv("WEATHER_UNITS", "metric"),
            },
            configured=bool(api_key),
        ))

    # Maps: no credentials needed (Nominatim + OSRM + Haversine) — always "configured".
    if _truthy(os.getenv("MCP_MAPS_ENABLED", "1")):
        specs.append(McpServerSpec(
            name="maps",
            command=str(python),
            args=[str(base / "mcp-servers" / "maps" / "server.py")],
        ))

    token_path = os.path.expanduser("~/.jarvis/mcp/gmail/token.json")
    if _truthy(os.getenv("MCP_GMAIL_ENABLED", "1")):
        specs.append(McpServerSpec(
            name="gmail",
            command=str(python),
            args=[str(base / "mcp-servers" / "gmail" / "server.py")],
            configured=os.path.exists(token_path),
        ))

    return specs


class McpClientManager:

    def __init__(self, specs: Optional[List[McpServerSpec]] = None):
        self.specs = {s.name: s for s in (specs if specs is not None else build_specs())}
        self._sessions: Dict[str, Any] = {}        # name -> mcp ClientSession
        self._tools: Dict[str, List[str]] = {}     # name -> tool names
        self._lock = threading.Lock()              # guards session creation
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None
        self._restart_used: Dict[str, bool] = {}
        self._loop_ready = threading.Event()

    # ------------------------------------------------------------------ loop
    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is not None and self._loop.is_running():
            return self._loop
        self._loop_ready.clear()

        def _runner():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            # CRITICAL: store it so every later call reuses the SAME loop.
            # Sessions (reader tasks, subprocess transports) are bound to the
            # loop they were created on; a fresh loop per call strands their
            # futures (wakeups scheduled on the wrong loop) and breaks teardown.
            self._loop = loop
            self._loop_ready.set()
            loop.run_forever()
            try:
                pending = asyncio.all_tasks(loop)
                if pending:
                    for t in pending:
                        t.cancel()
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            finally:
                loop.close()

        t = threading.Thread(target=_runner, name="mcp-loop", daemon=True)
        self._loop_thread = t
        t.start()
        self._loop_ready.wait(timeout=5)
        return self._loop

    def _run(self, coro, timeout: float) -> Any:
        """Drive a coroutine on the persistent loop and block until done/timeout."""
        loop = self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return fut.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            # We gave up waiting, but the coroutine may still finish (and carry
            # an exception) on the loop — drain it so it is never "unretrieved".
            fut.cancel()
            fut.add_done_callback(lambda f: f.exception() if f.done() and not f.cancelled() else None)
            raise

    # ------------------------------------------------------------- lifecycle
    def _start_timeout(self) -> float:
        try:
            return float(os.getenv("MCP_SERVER_START_TIMEOUT", str(DEFAULT_START_TIMEOUT)))
        except (TypeError, ValueError):
            return float(DEFAULT_START_TIMEOUT)

    def _call_timeout(self) -> float:
        try:
            return float(os.getenv("MCP_TOOL_TIMEOUT", str(DEFAULT_CALL_TIMEOUT)))
        except (TypeError, ValueError):
            return float(DEFAULT_CALL_TIMEOUT)

    async def _start_server(self, spec: McpServerSpec) -> Any:
        from .mcp_rpc import HttpMcpSession, McpRpcError, StdioMcpSession

        if spec.transport == "http":
            if not spec.url:
                raise McpRpcError("MCP_BROWSER_URL is empty — no browser endpoint configured")
            session = HttpMcpSession(spec.name, spec.url)
        else:
            session = StdioMcpSession(spec.name, spec.command, spec.args, spec.env)
        try:
            await session.start(timeout=self._start_timeout())
        except Exception as e:
            await session.close()
            if isinstance(e, McpRpcError):
                raise
            raise McpRpcError(str(e)) from e
        self._tools[spec.name] = list(session.tools)
        logger.info("[MCP] %s ready (tools: %s)", spec.name, self._tools[spec.name])
        return session

    def _teardown(self, name: str) -> None:
        session = self._sessions.pop(name, None)
        if session is None:
            return
        try:
            if self._loop is not None and self._loop.is_running():
                fut = asyncio.run_coroutine_threadsafe(session.close(), self._loop)
                fut.result(timeout=5)
            else:
                loop = asyncio.new_event_loop()
                try:
                    loop.run_until_complete(asyncio.wait_for(session.close(), timeout=5))
                finally:
                    loop.close()
        except Exception as e:
            logger.warning("[MCP] %s teardown: %s", name, e)

    def _ensure_session(self, spec: McpServerSpec) -> Any:
        with self._lock:
            if spec.name in self._sessions:
                return self._sessions[spec.name]
            if not spec.enabled:
                raise McpToolError(f"The {spec.name} service is disabled, sir.")
            if not spec.configured:
                if spec.name == "gmail":
                    raise McpToolError(
                        "Gmail isn't authorized yet, sir. Run mcp-servers/gmail/authorize.py first."
                    )
                if spec.transport == "http":
                    raise McpToolError(
                        "The remote browser isn't wired up yet, sir. Start the Playwright "
                        "MCP server on your computer and set MCP_BROWSER_URL in .env."
                    )
                raise McpToolError(
                    f"The {spec.name} service isn't configured yet (missing API key), sir."
                )
            self._restart_used[spec.name] = False
            return self._start(spec)

    def _start(self, spec: McpServerSpec) -> Any:
        try:
            t0 = time.perf_counter()
            session = self._run(self._start_server(spec), self._start_timeout() + 5)
            self._sessions[spec.name] = session
            logger.info("[MCP] %s started in %.2fs", spec.name, time.perf_counter() - t0)
            return session
        except Exception as e:
            logger.warning("[MCP] %s failed to start: %s", spec.name, e)
            raise McpToolError(f"The {spec.name} service could not be reached, sir. ({type(e).__name__})")

    # ------------------------------------------------------------------ API
    def status(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for name, spec in self.specs.items():
            if not spec.enabled:
                out[name] = "disabled"
            elif not spec.configured:
                out[name] = "unconfigured"
            elif name in self._sessions:
                out[name] = "ready"
            else:
                out[name] = "offline"
        return out

    def list_tools(self, name: str) -> List[str]:
        spec = self.specs.get(name)
        if not spec:
            raise McpToolError(f"Unknown MCP server '{name}'.")
        if name not in self._tools:
            self._ensure_session(spec)
        return self._tools.get(name, [])

    def call_tool(self, name: str, tool: str, args: Optional[dict] = None) -> str:
        spec = self.specs.get(name)
        if not spec:
            raise McpToolError(f"Unknown MCP server '{name}'.")
        args = args or {}
        t0 = time.perf_counter()

        from .mcp_rpc import McpToolCallError

        for attempt in (1, 2):
            session = self._ensure_session(spec)
            try:
                # +5s headroom over the session's own timeout so the session
                # raises its descriptive McpRpcError before we give up here.
                result = self._run(self._invoke(session, tool, args), self._call_timeout() + 5)
            except McpToolCallError as e:
                # The tool ran and reported a failure — the server is healthy.
                # Report it verbatim; do NOT tear down / restart the session.
                logger.warning("[MCP] %s.%s tool error: %s", name, tool, e)
                raise McpToolError(f"The {name} tool said: {str(e)[:160]}")
            except McpToolError:
                raise
            except concurrent.futures.TimeoutError:
                # Slow, not dead — keep the session alive for the next call.
                logger.warning("[MCP] %s.%s timed out after %ds", name, tool, self._call_timeout())
                raise McpToolError(f"The {name} tool took too long, sir. Try again in a moment.")
            except Exception as e:
                # Pipe likely died (server crashed / OOM / auth error). Tear down,
                # restart ONCE, then report honestly.
                logger.warning("[MCP] %s.%s failed (attempt %d): %s", name, tool, attempt, e)
                self._teardown(name)
                if attempt == 1 and not self._restart_used.get(name):
                    self._restart_used[name] = True
                    continue
                raise McpToolError(f"The {name} tool failed: {str(e)[:140]}")

            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            logger.info("[MCP] %s.%s args=%s -> %d chars in %d ms",
                        name, tool, {k: str(v)[:60] for k, v in args.items()},
                        len(result), elapsed_ms)
            return result

        raise McpToolError(f"The {name} service is being stubborn, sir. Try again shortly.")

    async def _invoke(self, session, tool: str, args: dict) -> str:
        from .mcp_rpc import McpRpcError

        text = await session.call_tool(tool, args, timeout=self._call_timeout())
        return text

    def shutdown(self) -> None:
        for name in list(self._sessions):
            self._teardown(name)
        if self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except RuntimeError:
                pass
