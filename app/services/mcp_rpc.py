"""Minimal MCP stdio client for JARVIS (no `mcp` SDK client dependencies).

The official `mcp` Python SDK client is built on anyio task groups whose cancel
scopes are bound to the task that entered them; in this environment the
stdio_client/session layer intermittently tears the server process down right
after `initialize` (BrokenResourceError / silent process death) even in a plain
`asyncio.run()` single-task program. The servers themselves are fine — a raw
JSON-RPC handshake against each one works perfectly — so instead of fighting
the SDK client we speak the stdio wire protocol directly:

    * one newline-delimited JSON-RPC message per line on stdout/stdin
    * `initialize` request → response → `notifications/initialized`
    * `tools/list`, `tools/call`

Everything here is plain asyncio (subprocess + futures), so it is safe to drive
from the manager's persistent loop thread via run_coroutine_threadsafe, and it
has no hidden cross-task lifecycle to break.

Protocol version: 2025-06-18 (supported by @playwright/mcp, the official
filesystem server, and the mcp 1.x FastMCP servers we ship).
"""
import asyncio
import json
import os
import signal
from typing import Any, Dict, List, Optional

PROTOCOL_VERSION = "2025-06-18"
_STDERR_TAIL_BYTES = 8 * 1024


class McpRpcError(Exception):
    """An MCP request failed (server died, JSON-RPC error, tool error, timeout)."""


class McpToolCallError(McpRpcError):
    """The tool EXECUTED and reported an error (isError) — the server is healthy.

    Kept distinct so the manager reports the message verbatim instead of
    tearing down and restarting a perfectly good session.
    """


class StdioMcpSession:
    """A live MCP server process + JSON-RPC conversation over its stdio pipes."""

    def __init__(self, name: str, command: str, args: List[str], env: Dict[str, str]):
        self.name = name
        self.command = command
        self.args = list(args)
        self.env = env
        self.tools: List[str] = []
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._pending: Dict[int, asyncio.Future] = {}
        self._next_id = 0
        self._stderr_tail = b""
        self._reader_task: Optional[asyncio.Task] = None
        self._stderr_task: Optional[asyncio.Task] = None
        self._closed = False

    # ------------------------------------------------------------------ setup
    async def start(self, timeout: float) -> "StdioMcpSession":
        """Spawn the server, complete the MCP handshake, cache the tool list."""
        env = dict(os.environ)
        env.update(self.env)
        try:
            self._proc = await asyncio.wait_for(
                asyncio.create_subprocess_exec(
                    self.command, *self.args, env=env,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    # Own process group: `npx` servers are actually
                    # npx -> npm -> node, and killing only the npx pid (or
                    # just closing stdin) orphans the node server.
                    start_new_session=True,
                ),
                timeout=timeout,
            )
        except FileNotFoundError as e:
            raise McpRpcError(f"command not found: {self.command}") from e

        self._reader_task = asyncio.create_task(self._read_loop(), name=f"mcp-{self.name}-read")
        self._stderr_task = asyncio.create_task(self._stderr_loop(), name=f"mcp-{self.name}-err")

        try:
            init = await self._request("initialize", {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "jarvis-core", "version": "1.0.0"},
            }, timeout=timeout)
        except Exception:
            await self.close()
            raise
        # Handshake notification (no response expected).
        self._notify("notifications/initialized", {})
        tools = await self._request("tools/list", {}, timeout=timeout)
        self.tools = [t["name"] for t in tools.get("tools", [])]
        self.server_info = init.get("serverInfo", {})
        return self

    # ------------------------------------------------------------------- API
    async def call_tool(self, tool: str, args: Dict[str, Any], timeout: float) -> str:
        result = await self._request("tools/call", {"name": tool, "arguments": args or {}},
                                    timeout=timeout)
        parts: List[str] = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                parts.append(str(item["text"]))
        text = "\n".join(p for p in parts if p).strip()
        if result.get("isError"):
            raise McpToolCallError(text or f"the {tool} tool reported an error")
        return text or "(no output)"

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        proc = self._proc
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(McpRpcError(f"server '{self.name}' went away"))
        self._pending.clear()
        if proc and proc.returncode is None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except (OSError, RuntimeError):
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=2)
            except (asyncio.TimeoutError, ProcessLookupError):
                pass
            if proc.returncode is None:
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    self._kill_group(sig)
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=2)
                    except (asyncio.TimeoutError, ProcessLookupError):
                        continue
                    break
        for t in (self._reader_task, self._stderr_task):
            if t and not t.done():
                t.cancel()

    def _kill_group(self, sig: int) -> None:
        """Signal the whole server process group (npx + npm + node)."""
        proc = self._proc
        if proc is None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.send_signal(sig)
            except (ProcessLookupError, BrokenPipeError, OSError):
                pass

    # ------------------------------------------------------------ internals
    def _stderr(self) -> str:
        return self._stderr_tail.decode("utf-8", "replace").strip()

    def _death_reason(self) -> str:
        proc = self._proc
        code = proc.returncode if proc else None
        extra = self._stderr()
        bits = [f"server '{self.name}' exited (code={code})"]
        if extra:
            bits.append("server said: " + extra[-500:])
        return "; ".join(bits)

    async def _read_loop(self) -> None:
        assert self._proc and self._proc.stdout
        buf = b""
        while True:
            try:
                chunk = await self._proc.stdout.read(65536)
            except (asyncio.IncompleteReadError, ConnectionResetError):
                chunk = b""
            if not chunk:
                break
            buf += chunk
            while True:
                nl = buf.find(b"\n")
                if nl == -1:
                    break
                line, buf = buf[:nl].strip(), buf[nl + 1:]
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue  # non-JSON chatter on stdout
                mid = msg.get("id")
                if mid is None or "id" not in msg or ("result" not in msg and "error" not in msg):
                    continue  # notification or server→client request: ignore
                fut = self._pending.pop(mid, None)
                if fut is None or fut.done():
                    continue
                if "error" in msg:
                    err = msg["error"] or {}
                    fut.set_exception(McpRpcError(
                        f"JSON-RPC error {err.get('code')}: {str(err.get('message'))[:200]}"))
                else:
                    fut.set_result(msg.get("result") or {})
        # EOF on stdout: the server is gone — fail anything still waiting.
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(McpRpcError(self._death_reason()))
        self._pending.clear()

    async def _stderr_loop(self) -> None:
        assert self._proc and self._proc.stderr
        while True:
            chunk = await self._proc.stderr.read(4096)
            if not chunk:
                break
            self._stderr_tail = (self._stderr_tail + chunk)[-_STDERR_TAIL_BYTES:]

    def _send(self, obj: dict) -> None:
        if self._closed or self._proc is None or self._proc.stdin is None:
            raise McpRpcError(f"server '{self.name}' is not running")
        try:
            self._proc.stdin.write((json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8"))
        except (BrokenPipeError, ConnectionResetError) as e:
            raise McpRpcError(self._death_reason()) from e

    def _notify(self, method: str, params: dict) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _request(self, method: str, params: dict, timeout: float) -> dict:
        loop = asyncio.get_running_loop()
        self._next_id += 1
        mid = self._next_id
        fut: asyncio.Future = loop.create_future()
        self._pending[mid] = fut
        try:
            self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(mid, None)
            raise McpRpcError(
                f"timeout after {timeout:.0f}s waiting for '{method}' from '{self.name}'"
            ) from None
        except McpRpcError:
            self._pending.pop(mid, None)
            raise


class HttpMcpSession:
    """MCP session over Streamable HTTP — the server runs on ANOTHER machine.

    Same public surface as StdioMcpSession (start / call_tool / close / tools /
    server_info), so McpClientManager treats both interchangeably. Used for the
    Playwright browser: the server (and the real browser window) lives on the
    user's local machine; JARVIS on the VM drives it over the network.

    Transport (protocol 2025-06-18, streamable HTTP):
        * every JSON-RPC message is a POST to the endpoint
        * the answer comes back as application/json OR a text/event-stream (SSE)
        * the server may issue an Mcp-Session-Id header, replayed on each call
        * DELETE with the session id ends the session (best effort)
    """

    def __init__(self, name: str, url: str, headers: Optional[Dict[str, str]] = None):
        self.name = name
        self.url = url
        self.extra_headers = headers or {}
        self.tools: List[str] = []
        self.server_info: Dict[str, Any] = {}
        self._client = None          # httpx.AsyncClient (created in start())
        self._httpx = None           # the httpx module (lazy import)
        self._session_id: Optional[str] = None
        self._closed = False
        self._next_id = 0

    # ------------------------------------------------------------------ setup
    async def start(self, timeout: float) -> "HttpMcpSession":
        import httpx
        self._httpx = httpx
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(10.0, timeout)),
            headers={"Accept": "application/json, text/event-stream"},
        )
        try:
            init = await self._request("initialize", {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "jarvis-core", "version": "1.0.0"},
            }, timeout=timeout)
        except Exception:
            await self.close()
            raise
        await self._notify("notifications/initialized", {}, timeout=min(10.0, timeout))
        tools = await self._request("tools/list", {}, timeout=timeout)
        self.tools = [t["name"] for t in tools.get("tools", [])]
        self.server_info = init.get("serverInfo", {})
        return self

    # ------------------------------------------------------------------- API
    async def call_tool(self, tool: str, args: Dict[str, Any], timeout: float) -> str:
        result = await self._request("tools/call", {"name": tool, "arguments": args or {}},
                                    timeout=timeout)
        parts: List[str] = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                parts.append(str(item["text"]))
        text = "\n".join(p for p in parts if p).strip()
        if result.get("isError"):
            raise McpToolCallError(text or f"the {tool} tool reported an error")
        return text or "(no output)"

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        client, session_id = self._client, self._session_id
        self._client = None
        if client is not None:
            if session_id:
                try:
                    await client.delete(self.url, headers={"Mcp-Session-Id": session_id},
                                       timeout=5)
                except Exception:
                    pass
            try:
                await client.aclose()
            except Exception:
                pass

    # ------------------------------------------------------------ internals
    @staticmethod
    def _sse_response(body: bytes) -> Optional[dict]:
        """Extract the JSON-RPC response from an SSE stream (if any)."""
        found: Optional[dict] = None
        data_lines: List[str] = []

        def flush() -> None:
            nonlocal found
            if data_lines:
                try:
                    candidate = json.loads("\n".join(data_lines))
                    if (isinstance(candidate, dict) and "id" in candidate
                            and ("result" in candidate or "error" in candidate)):
                        found = candidate
                except json.JSONDecodeError:
                    pass
                data_lines.clear()

        for line in body.decode("utf-8", "replace").splitlines():
            if line.startswith("data:"):
                data_lines.append(line[5:].strip())
            elif line == "":
                flush()
        flush()
        return found

    async def _post(self, obj: dict, timeout: float) -> Optional[dict]:
        """POST one JSON-RPC message; return its response (dict) if any."""
        if self._client is None:
            raise McpRpcError(f"server '{self.name}' is not connected")
        headers = dict(self.extra_headers)
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        try:
            resp = await self._client.post(self.url, json=obj, headers=headers,
                                           timeout=timeout)
        except self._httpx.HTTPError as e:
            raise McpRpcError(
                f"could not reach MCP server '{self.name}' at {self.url} "
                f"({type(e).__name__}: {e})") from e
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
        body = await resp.aread()
        if resp.status_code >= 400:
            snippet = body.decode("utf-8", "replace").strip()[:300]
            raise McpRpcError(f"HTTP {resp.status_code} from '{self.name}': {snippet}")
        if not body.strip():
            return None
        ct = resp.headers.get("content-type", "")
        if "text/event-stream" in ct:
            return self._sse_response(body)
        try:
            msg = json.loads(body)
        except json.JSONDecodeError:
            return None
        if isinstance(msg, dict) and "id" in msg and ("result" in msg or "error" in msg):
            return msg
        return None

    async def _notify(self, method: str, params: dict, timeout: float) -> None:
        await self._post({"jsonrpc": "2.0", "method": method, "params": params}, timeout)

    async def _request(self, method: str, params: dict, timeout: float) -> dict:
        self._next_id += 1
        msg = await self._post(
            {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params},
            timeout)
        if msg is None:
            raise McpRpcError(
                f"no response to '{method}' from '{self.name}' at {self.url}")
        if "error" in msg:
            err = msg["error"] or {}
            raise McpRpcError(
                f"JSON-RPC error {err.get('code')}: {str(err.get('message'))[:200]}")
        return msg.get("result") or {}
