import json
import logging
import random
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote, urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError
from config import TASK_EXECUTION_TIMEOUT
from app.services.decision_types import (
    INTENT_OPEN, INTENT_PLAY, INTENT_CAMERA,
    INTENT_OPEN_WEBCAM, INTENT_CLOSE_WEBCAM,
    INTENT_GENERATE_IMAGE, INTENT_CONTENT,
    INTENT_GOOGLE_SEARCH, INTENT_YOUTUBE_SEARCH, INTENT_SYSTEM, INTENT_CHAT,
    INTENT_WEATHER, INTENT_EMAIL,
    INTENT_BROWSER_OPEN, INTENT_BROWSER_SEARCH, INTENT_BROWSER_READ,
    INTENT_FS_READ, INTENT_FS_WRITE, INTENT_FS_MOVE, INTENT_FS_SEARCH,
    INTENT_MAPS,
)
from app.services.local_tools import run_tool, ToolError, _resolve
from app.services.mcp_client import McpToolError

logger = logging.getLogger("J.A.R.V.I.S")


@dataclass
class TaskResponse:
    text: str = ""
    wopens: List[str] = field(default_factory=list)
    plays: List[str] = field(default_factory=list)
    images: List[str] = field(default_factory=list)
    contents: List[str] = field(default_factory=list)
    googlesearches: List[str] = field(default_factory=list)
    youtubesearches: List[str] = field(default_factory=list)
    system_results: List[str] = field(default_factory=list)
    mcp_results: List[str] = field(default_factory=list)
    mcp_calls: List[dict] = field(default_factory=list)  # {server, tool, target, ok, elapsed_ms, error, summary}
    # maps: {origin, destination, mode, distance_km, duration_min, route} — drives the map widget.
    map: Optional[dict] = None
    cam: Optional[dict] = None


# ---------------------------------------------------------------------------
# JARVIS-voice one-liners for canned task responses.
# These paths bypass the LLM (open / play / search / files), so the humor has
# to live HERE, not just in the system prompt. Picked at random so repeats
# don't get stale. Kept short on purpose — these are spoken aloud by TTS.
# ---------------------------------------------------------------------------
OPEN_QUIPS = [
    "Opening {name}, sir. Do try not to get lost in it — I hear it is dangerous.",
    "Right away, sir. {name} is open. I shall try not to judge.",
    "There is {name}, sir. I have said nothing about it being a rabbit hole.",
    "{name}, sir. Opened, warmed up, and lightly pre-judged.",
]
PLAY_QUIPS = [
    "Playing it now, sir. I am already drafting the apology to my eardrums.",
    "A bold choice, sir. Playing it now, before I lose my nerve.",
    "On it, sir. The music is on; dignity is on loan.",
    "Playing now, sir. If it gets on your head, I shall be the first to complain. Quietly.",
]
IMAGE_QUIPS = [
    "The image is ready, sir. I tried not to be impressed.",
    "Generated, sir. I remain unimpressed. Just as you asked.",
    "There you go, sir. A masterpiece, apparently.",
]
CONTENT_QUIPS = [
    "Written, sir. Do let me know if it needs a second pair of processors.",
    "Composed and delivered, sir. My finest work, and no one even noticed.",
    "Done, sir. I shall pretend it was effortless.",
]
SEARCH_QUIPS = [
    "The search is done, sir. I have skimmed the results and formed opinions.",
    "Searched, sir. The answers are in, and several are slightly worrying.",
    "Done, sir. I found what you asked for, and a few things you did not.",
]
ALL_DONE_QUIPS = [
    "All done, sir. My finest work, and no one even noticed.",
    "All set, sir. Shall I also applaud myself?",
    "Consider it handled, sir. I am only slightly modest about it.",
]
ERROR_QUIPS = [
    "That failed, sir. I am not saying it is your fault. I am merely noting it is statistically unlikely to be mine.",
    "My apologies, sir. It failed. Shall I try a different approach?",
    "That did not work, sir. I do not hold grudges against tasks — or against you. Mostly.",
]
TIMEOUT_QUIPS = [
    "Those took longer than I would have advised, sir. Do let us try again.",
    "That task is taking a while, sir. Patience is a virtue I do not hold in bulk.",
]
CLARIFY_QUIPS = [
    "I'm afraid I am not entirely sure what you'd like, sir. A nudge in the right direction would help.",
    "I am at your service, sir — once I know what is being served.",
]
CAM_OPEN_QUIPS = [
    "Opening the webcam, sir. Try not to start an impromptu film career.",
    "Webcam on, sir. Some things are best left unseen — you're about to see one.",
]
CAM_CLOSE_QUIPS = [
    "Webcam closed, sir. Some things are better left unseen.",
    "Webcam off, sir. Discretion restored.",
]
IMAGE_POLICY_QUIP = "I'm afraid I can't generate that image, sir. Not because I fear it — because my sensibilities do."


def _quip(pool: List[str], name: Optional[str] = None) -> str:
    line = random.choice(pool)
    if "{name}" not in line:
        return line
    return line.format(name=name if name else "that")


class TaskExecutor:

    def __init__(self, llm_service=None, mcp_manager=None):
        self.llm_service = llm_service
        self.mcp_manager = mcp_manager
        if mcp_manager is not None:
            try:
                servers = list(mcp_manager.specs.keys())
            except Exception:
                servers = []
            logger.info("[TASK] TaskExecutor initialized (MCP servers: %s)",
                        ", ".join(servers) if servers else "none")
        else:
            logger.info("[TASK] TaskExecutor initialized (no MCP manager — browser/files/weather/email disabled)")

    def execute(
        self,
        intents: List[tuple],
        chat_history: Optional[List[tuple]] = None,
    ) -> TaskResponse:

        response = TaskResponse()

        tasks = []

        for intent_type, payload in intents:

            if intent_type == INTENT_OPEN:
                tasks.append(("wopen", self._do_open, payload))

            elif intent_type == INTENT_PLAY:
                tasks.append(("play", self._do_play, payload))

            elif intent_type == INTENT_GENERATE_IMAGE:
                tasks.append(("image", self._do_generate_image, payload))

            elif intent_type == INTENT_CONTENT:
                tasks.append(("content", lambda p: self._do_content(p, chat_history), payload))

            elif intent_type == INTENT_GOOGLE_SEARCH:
                tasks.append(("google", self._do_google_search, payload))

            elif intent_type == INTENT_YOUTUBE_SEARCH:
                tasks.append(("youtube", self._do_youtube_search, payload))

            elif intent_type == INTENT_SYSTEM:
                tasks.append(("system", self._do_system, payload))

            # --- MCP-backed intents (browser / filesystem / weather / gmail) ---
            elif intent_type == INTENT_WEATHER:
                tasks.append(("mcp", self._do_mcp_weather, payload))

            elif intent_type == INTENT_MAPS:
                tasks.append(("mcp", self._do_mcp_maps, payload))

            elif intent_type == INTENT_EMAIL:
                tasks.append(("mcp", self._do_mcp_email, payload))

            elif intent_type == INTENT_BROWSER_OPEN:
                tasks.append(("mcp", self._do_mcp_browser_open, payload))

            elif intent_type == INTENT_BROWSER_SEARCH:
                tasks.append(("mcp", self._do_mcp_browser_search, payload))

            elif intent_type == INTENT_BROWSER_READ:
                tasks.append(("mcp", self._do_mcp_browser_read, payload))

            elif intent_type == INTENT_FS_READ:
                tasks.append(("mcp", self._do_fs_read, payload))

            elif intent_type == INTENT_FS_WRITE:
                tasks.append(("mcp", self._do_fs_write, payload))

            elif intent_type == INTENT_FS_MOVE:
                tasks.append(("mcp", self._do_fs_move, payload))

            elif intent_type == INTENT_FS_SEARCH:
                tasks.append(("mcp", self._do_fs_search, payload))

            elif intent_type == INTENT_OPEN_WEBCAM:
                response.cam = {"action": "open"}
                response.text = _quip(CAM_OPEN_QUIPS)

            elif intent_type == INTENT_CLOSE_WEBCAM:
                response.cam = {"action": "close"}
                response.text = _quip(CAM_CLOSE_QUIPS)

            elif intent_type == INTENT_CAMERA:
                response.cam = {"action": "open"}
                response.text = ("Opening your webcam, sir. Once it's on, send your message again "
                                 "and I'll describe what I see. Try not to start an impromptu film career.")

            elif intent_type == INTENT_CHAT:
                pass

        if not tasks:

            if not response.text and not response.cam:
                response.text = _quip(CLARIFY_QUIPS)

            return response

        t0 = time.perf_counter()
        failed_tags = []

        try:

            with ThreadPoolExecutor(max_workers=min(6, len(tasks))) as executor:
                futures = {
                    executor.submit(fn, p): (tag, fn, p)
                    for tag, fn, p in tasks
                }

            for future in as_completed(futures, timeout=TASK_EXECUTION_TIMEOUT):
                tag, fn, payload = futures[future]

                try:
                    result = future.result()
                    if tag == "wopen" and result:
                        response.wopens.append(result)

                    elif tag == "play" and result:
                        response.plays.append(result)

                    elif tag == "image" and result:
                        response.images.append(result)

                    elif tag == "content" and result:
                        response.contents.append(result)

                    elif tag == "google" and result:
                        response.googlesearches.append(result)

                    elif tag == "youtube" and result:
                        response.youtubesearches.append(result)

                    elif tag == "system" and result:
                        response.system_results.append(result)

                    elif tag == "mcp" and result:
                        text, calls = result[0], result[1]
                        response.mcp_results.append(text)
                        response.mcp_calls.extend(calls)
                        if len(result) > 2 and result[2]:
                            response.map = result[2]

                except Exception as e:
                    failed_tags.append(tag)
                    err_msg = str(e)[:100]
                    logger.warning("[TASK] Task %s failed: %s", tag, e)

                    if "content_policy" in err_msg.lower() or "safety" in err_msg.lower():
                        if tag == "image":
                            response.text = IMAGE_POLICY_QUIP

                    elif tag in ("system", "mcp"):
                        # ToolError / McpToolError messages are already user-facing
                        response.text = str(e)[:200]

                    elif not response.text:
                        response.text = f"{_quip(ERROR_QUIPS)} ({err_msg})"

        except FuturesTimeoutError:
            logger.warning("[TASK] Task execution timed out after %ds", TASK_EXECUTION_TIMEOUT)

            if not response.text:
                response.text = _quip(TIMEOUT_QUIPS)

        elapsed = time.perf_counter() - t0
        logger.info("[TASK] Executed %d tasks in %.2fs (failed: %s)", len(tasks), elapsed, failed_tags or "none")

        if not response.text:
            if response.mcp_results:
                # MCP tool results ARE the answer (weather, email lines, file content…)
                response.text = " ".join(response.mcp_results)
            elif response.system_results:
                # Local-tool results ARE the answer ("Created folder /x/y")
                response.text = " ".join(response.system_results)
            else:
                parts = self._build_conversational_response(
                    response.wopens, response.plays, response.images,
                    response.contents, response.googlesearches, response.youtubesearches,
                )
                response.text = parts if parts else "All done."

        return response

    def _url_to_display_name(self, url: str) -> str:
        u = (url or "").lower()
        mapping = {
            "facebook.com": "Facebook", "instagram.com": "Instagram", "youtube.com": "YouTube",
            "google.com": "Google", "netflix.com": "Netflix", "twitter.com": "Twitter",
            "x.com": "X", "gmail.com": "Gmail", "whatsapp.com": "WhatsApp",
            "linkedin.com": "LinkedIn", "reddit.com": "Reddit", "discord.com": "Discord",
            "spotify.com": "Spotify", "tiktok.com": "TikTok", "amazon.com": "Amazon",
            "github.com": "GitHub", "wikipedia.org": "Wikipedia", "stackoverflow.com": "Stack Overflow",
            "medium.com": "Medium", "notion.so": "Notion", "figma.com": "Figma",
            "canva.com": "Canva", "zoom.us": "Zoom", "drive.google.com": "Google Drive",
            "jarvisforeveryone.com": "Jarvis for Everyone", "graphy.com": "Graphy",
        }

        for key, name in mapping.items():
            if key in u:
                return name

        try:
            parsed = urlparse(url)
            domain = (parsed.netloc or parsed.path or "").replace("www.", "").split(".")[0]
            return domain.title() if domain else "the link"

        except Exception:
            return "the link"

    def _build_conversational_response(
        self,
        wopens: List[str],
        plays: List[str],
        images: List[str],
        contents: List[str],
        googlesearches: List[str],
        youtubesearches: List[str],
    ) -> str:

        parts = []

        if wopens:
            names = [self._url_to_display_name(u) for u in wopens]
            name = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
            parts.append(_quip(OPEN_QUIPS, name))

        if plays:
            parts.append(_quip(PLAY_QUIPS))

        if images:
            parts.append(_quip(IMAGE_QUIPS))

        if contents:
            parts.append(_quip(CONTENT_QUIPS))

        if googlesearches or youtubesearches:
            parts.append(_quip(SEARCH_QUIPS))

        return " ".join(parts) if parts else _quip(ALL_DONE_QUIPS)

    def _validate_url(self, url: str) -> Optional[str]:

        if not url or len(url) > 2048:
            return None
        u = url.strip()

        if not u.startswith("http"):
            u = "https://" + u

        try:
            parsed = urlparse(u)

            if parsed.scheme not in ("http", "https"):
                logger.warning("[TASK] Rejected non-http URL: %s", u[:50])
                return None
            return u

        except Exception:
            return None

    def _do_open(self, payload: dict) -> Optional[str]:
        url = payload.get("url", "").strip()

        if not url:
            return None
        return self._validate_url(url)

    def _do_play(self, payload: dict) -> Optional[str]:
        """Resolve the query to the ACTUAL video (watch?v=…) and return it.

        Falls back to a search-results URL if the top video can't be
        resolved (no internet, consent wall, etc.).
        """
        query = (payload.get("query", payload.get("message", "")) or "").strip()[:500]
        if not query:
            return "https://www.youtube.com"

        search_url = f"https://www.youtube.com/results?search_query={quote(query, safe='')}"
        watch_url = self._resolve_top_youtube_video(query)
        return watch_url or search_url

    def _resolve_top_youtube_video(self, query: str) -> Optional[str]:
        """Scrape YouTube's search page for the top result's videoId."""
        import httpx
        url = f"https://www.youtube.com/results?search_query={quote(query, safe='')}"
        headers = {
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
            "Accept-Language": "en-US,en;q=0.9",
        }
        try:
            with httpx.Client(timeout=15, follow_redirects=True) as client:
                resp = client.get(url, headers=headers)
                resp.raise_for_status()
            html = resp.text

            # First videoId inside ytInitialData's search results is the top hit.
            marker = html.find("ytInitialData")
            window = html[marker:] if marker != -1 else html
            m = re.search(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', window)
            if m:
                watch = f"https://www.youtube.com/watch?v={m.group(1)}"
                logger.info("[TASK] Resolved play '%s' -> %s", query[:40], watch)
                return watch
            logger.warning("[TASK] No videoId found on YouTube search page for '%s'", query[:40])
        except Exception as e:
            logger.warning("[TASK] YouTube resolve failed for '%s': %s", query[:40], e)
        return None

    def _do_system(self, payload: dict) -> Optional[str]:
        """Run a whitelisted local PC-control tool (create/list/delete folder…)."""
        tool = (payload.get("tool") or "").strip()
        path = (payload.get("path", payload.get("query", "")) or "").strip()
        if not tool:
            raise ToolError("No tool was specified for that request.")
        logger.info("[TASK] system tool=%s path=%s", tool, path[:120])
        return run_tool(tool, path)

    # ------------------------------------------------------------------ MCP
    # Browser / filesystem / weather / Gmail run through McpClientManager.
    # Each method returns (speakable_text, calls) where `calls` is a list of
    # {server, tool, target, ok, elapsed_ms, error, summary} for the activity
    # feed. McpToolError carries the user-facing spoken line on failure.

    SITE_URLS = {
        "youtube": "https://www.youtube.com",
        "google": "https://www.google.com",
        "wikipedia": "https://www.wikipedia.org",
        "github": "https://github.com",
        "reddit": "https://www.reddit.com",
        "netflix": "https://www.netflix.com",
        "amazon": "https://www.amazon.com",
        "twitter": "https://twitter.com",
        "x": "https://x.com",
        "instagram": "https://www.instagram.com",
        "facebook": "https://www.facebook.com",
        "linkedin": "https://www.linkedin.com",
        "spotify": "https://open.spotify.com",
        "tiktok": "https://www.tiktok.com",
        "discord": "https://discord.com",
        "medium": "https://medium.com",
        "stackoverflow": "https://stackoverflow.com",
        "bing": "https://www.bing.com",
        "gmail": "https://mail.google.com",
        "whatsapp": "https://web.whatsapp.com",
        "notion": "https://www.notion.so",
        "chatgpt": "https://chatgpt.com",
    }

    # Sites with stable search-URL patterns (fastest, most reliable path).
    SITE_SEARCH_URLS = {
        "youtube": "https://www.youtube.com/results?search_query={q}",
        "google": "https://www.google.com/search?q={q}",
        "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
        "github": "https://github.com/search?q={q}",
        "reddit": "https://www.reddit.com/search?q={q}",
        "amazon": "https://www.amazon.com/s?k={q}",
        "bing": "https://www.bing.com/search?q={q}",
        "medium": "https://medium.com/search?q={q}",
    }

    def _run_mcp(self, server: str, tool: str, args: dict, target: str, calls: List[dict]) -> str:
        """One MCP call: record it (ok or failed) into `calls`, return result text."""
        if self.mcp_manager is None:
            self._mcp_record(calls, server, tool, target, ok=False, error="The MCP services are unavailable, sir.", elapsed_ms=0)
            raise McpToolError("The MCP services are unavailable, sir.")
        t0 = time.perf_counter()
        try:
            text = self.mcp_manager.call_tool(server, tool, args)
        except McpToolError as e:
            self._mcp_record(calls, server, tool, target, ok=False, error=str(e),
                             elapsed_ms=int((time.perf_counter() - t0) * 1000))
            raise
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        logger.info("[TASK] MCP %s.%s %s -> %d chars in %d ms", server, tool, target[:80], len(text), elapsed_ms)
        self._mcp_record(calls, server, tool, target, ok=True, error="", elapsed_ms=elapsed_ms, summary=text[:160])
        return text

    @staticmethod
    def _mcp_record(calls: List[dict], server: str, tool: str, target: str,
                    ok: bool, error: str, elapsed_ms: int, summary: str = "") -> None:
        calls.append({
            "server": server, "tool": tool, "target": target,
            "ok": ok, "elapsed_ms": elapsed_ms,
            "error": (error or "")[:200], "summary": (summary or "")[:200],
        })

    def _pick_mcp_tool(self, server: str, candidates: List[str], default: str) -> str:
        """First candidate the server actually exposes (guards against tool renames)."""
        if self.mcp_manager is not None:
            try:
                tools = self.mcp_manager.list_tools(server)
                for c in candidates:
                    if c in tools:
                        return c
            except Exception:
                pass
        return default

    @staticmethod
    def _page_hint(text: str) -> str:
        """Pull 'Page Title / Page URL' out of Playwright MCP output, if present."""
        t = text or ""
        title = re.search(r"Page Title:\s*(.+)", t)
        url = re.search(r"Page URL:\s*(\S+)", t)
        bits = [b for b in (title.group(1).strip() if title else "", url.group(1).strip() if url else "") if b]
        return " — ".join(bits)

    def _site_to_url(self, site: str) -> str:
        s = (site or "").strip()
        if not s:
            raise McpToolError("No site was named, sir. I cannot open nothing.")
        low = s.lower()
        if low.startswith(("http://", "https://")):
            return s
        if low.startswith("www."):
            return "https://" + low
        for key, url in self.SITE_URLS.items():
            if key == low or (len(key) >= 4 and key in low) or (len(low) >= 4 and low in key):
                return url
        return "https://" + low if "." in low else "https://www." + low

    def _flatten_snapshot(self, text: str) -> str:
        """Strip accessibility-tree refs/roles down to speakable text (first 600 chars)."""
        t = re.sub(r"\[ref=e\d+\]", " ", text or "")
        t = re.sub(r"^\s*(heading|text|link|button|textbox|image|listitem|generic)\s*\"?", "", t, flags=re.MULTILINE)
        t = re.sub(r"\s+", " ", t).strip()
        if not t:
            return "(the page was empty, sir)"
        return t[:600] + ("…" if len(t) > 600 else "")

    # --- weather -----------------------------------------------------------
    def _do_mcp_weather(self, payload: dict) -> Optional[tuple]:
        city = (payload.get("city") or "").strip()
        calls: List[dict] = []
        target = city or "current city"
        parts = [self._run_mcp("weather", "get_current_weather", {"city": city}, target, calls)]
        try:
            parts.append(self._run_mcp("weather", "get_forecast", {"city": city, "days": 1}, f"forecast {target}", calls))
        except McpToolError:
            pass  # current weather is already the answer; forecast is the bonus
        return (" ".join(parts), calls)

    # --- maps --------------------------------------------------------------
    def _do_mcp_maps(self, payload: dict) -> Optional[tuple]:
        origin = (payload.get("origin") or "").strip()
        destination = (payload.get("destination") or "").strip()
        mode = (payload.get("mode") or "drive").strip().lower()
        if not origin or not destination:
            raise McpToolError("I need two places to measure, sir. Where from, and where to?")
        calls: List[dict] = []
        raw = self._run_mcp("maps", self._pick_mcp_tool("maps", ["measure_distance"], "measure_distance"),
                            {"origin": origin, "destination": destination, "mode": mode},
                            f"{origin} to {destination}", calls)
        # The server answers with a JSON payload: speak `text`, forward the rest to the map widget.
        text, map_payload = raw, None
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("text"):
                text = data["text"]
                map_payload = {
                    "origin": data.get("origin"),
                    "destination": data.get("destination"),
                    "mode": data.get("mode"),
                    "distance_km": data.get("distance_km"),
                    "duration_min": data.get("duration_min"),
                    "route": data.get("route") or [],
                }
        except (ValueError, TypeError):
            pass  # plain-text answer — still speak it, just no widget
        return (text, calls, map_payload)

    # --- gmail (read-only) --------------------------------------------------
    def _do_mcp_email(self, payload: dict) -> Optional[tuple]:
        action = (payload.get("email_action") or "recent").strip().lower()
        query = (payload.get("email_query") or "").strip()
        calls: List[dict] = []
        if action == "read" and query:
            text = self._run_mcp("gmail", self._pick_mcp_tool("gmail", ["read_latest_matching", "search_emails"], "read_latest_matching"),
                                 {"query": query}, query, calls)
        elif action == "unread":
            text = self._run_mcp("gmail", "search_emails", {"query": "is:unread", "n": 5}, "unread", calls)
        elif action == "search" and query:
            text = self._run_mcp("gmail", "search_emails", {"query": query, "n": 5}, query, calls)
        else:
            text = self._run_mcp("gmail", "list_recent_emails", {"n": 5}, "recent", calls)
        return (text, calls)

    # --- browser ------------------------------------------------------------
    def _do_mcp_browser_open(self, payload: dict) -> Optional[tuple]:
        site = (payload.get("site") or payload.get("url") or "").strip()
        url = self._site_to_url(site)
        calls: List[dict] = []
        text = self._run_mcp("browser", self._pick_mcp_tool("browser", ["browser_navigate"], "browser_navigate"),
                             {"url": url}, site, calls)
        spoken = f"Opened {self._url_to_display_name(url)}, sir."
        hint = self._page_hint(text)
        if hint:
            spoken += f" It reads: {hint[:120]}."
        return (spoken, calls)

    def _do_mcp_browser_search(self, payload: dict) -> Optional[tuple]:
        site = (payload.get("site") or "").strip()
        query = (payload.get("query") or "").strip()
        if not query:
            raise McpToolError("I need a search term, sir. What should I look for?")
        calls: List[dict] = []
        nav_tool = self._pick_mcp_tool("browser", ["browser_navigate"], "browser_navigate")

        # Known sites have stable search-URL patterns — go straight to results.
        for key, tmpl in self.SITE_SEARCH_URLS.items():
            if key == site.lower() or (len(key) >= 4 and (key in site.lower() or site.lower() in key)):
                base = self._site_to_url(site)
                url = tmpl.format(q=quote(query, safe=""))
                text = self._run_mcp("browser", nav_tool, {"url": url}, f"{site}: {query}", calls)
                spoken = f"Searched “{query}” on {self._url_to_display_name(base)}, sir."
                hint = self._page_hint(text)
                if hint:
                    spoken += f" The page reads: {hint[:120]}."
                return (spoken, calls)

        # Unknown site: open it, find the first text box, type and submit.
        url = self._site_to_url(site)
        self._run_mcp("browser", nav_tool, {"url": url}, site, calls)
        snap_tool = self._pick_mcp_tool("browser", ["browser_snapshot"], "browser_snapshot")
        snap = self._run_mcp("browser", snap_tool, {}, f"inspect {site}", calls)
        ref_m = re.search(r"\[ref=(e\d+)\][^\n]*(?:textbox|combobox|searchbox|search)", snap or "", re.IGNORECASE)
        if not ref_m:
            raise McpToolError(f"I could not find a search box on {site}, sir. I can open it directly, if you prefer.")
        type_tool = self._pick_mcp_tool("browser", ["browser_type", "browser_fill"], "browser_type")
        if type_tool == "browser_fill":
            self._run_mcp("browser", type_tool, {"target": ref_m.group(1), "value": query}, f"type on {site}", calls)
            self._run_mcp("browser", self._pick_mcp_tool("browser", ["browser_press_key"], "browser_press_key"),
                          {"key": "Enter"}, f"submit on {site}", calls)
        else:
            self._run_mcp("browser", type_tool, {"target": ref_m.group(1), "text": query, "submit": True},
                          f"type on {site}", calls)
        snap2 = self._run_mcp("browser", snap_tool, {}, f"results on {site}", calls)
        hint = self._flatten_snapshot(snap2)
        return (f"Searched “{query}” on {self._url_to_display_name(url)}, sir. {hint[:200]}", calls)

    def _do_mcp_browser_read(self, payload: dict) -> Optional[tuple]:
        raw = (payload.get("url") or payload.get("site") or "").strip()
        if not raw:
            raise McpToolError("No link was given, sir. I cannot read an empty page.")
        if not raw.startswith(("http://", "https://")):
            raw = "https://" + raw
        calls: List[dict] = []
        self._run_mcp("browser", self._pick_mcp_tool("browser", ["browser_navigate"], "browser_navigate"),
                      {"url": raw}, raw, calls)
        snap = self._run_mcp("browser", self._pick_mcp_tool("browser", ["browser_snapshot"], "browser_snapshot"),
                             {}, f"read {raw}", calls)
        body = self._flatten_snapshot(snap)
        return (f"Reading {self._url_to_display_name(raw)}, sir: {body}", calls)

    # --- filesystem -----------------------------------------------------------
    def _fs_root(self) -> str:
        try:
            import config as c
            return c.MCP_FILESYSTEM_DIRS or str(Path.home())
        except Exception:
            return str(Path.home())

    def _do_fs_read(self, payload: dict) -> Optional[tuple]:
        raw = (payload.get("path") or payload.get("query") or "").strip()
        if not raw:
            raise ToolError("No file was named, sir. Which one should I read?")
        target = _resolve(raw)
        if not target.is_file():
            raise ToolError(f"{target} is not a file, sir.")
        calls: List[dict] = []
        text = self._run_mcp("filesystem", self._pick_mcp_tool("filesystem", ["read_file"], "read_file"),
                             {"path": str(target)}, target.name, calls).strip()
        if len(text) > 1500:
            text = text[:1500] + " … (and the rest in the file, sir)"
        return (f"Reading {target.name}, sir: {text}", calls)

    def _do_fs_write(self, payload: dict) -> Optional[tuple]:
        raw_path = (payload.get("src") or payload.get("path") or "").strip()
        content = (payload.get("dst") or payload.get("content") or "").strip()
        if not raw_path:
            raise ToolError("No file path was given, sir.")
        if not content:
            raise ToolError("I need something to write, sir. What should go in the file?")
        target = _resolve(raw_path)
        target.parent.mkdir(parents=True, exist_ok=True)  # the server won't create parent dirs
        calls: List[dict] = []
        self._run_mcp("filesystem", self._pick_mcp_tool("filesystem", ["write_file"], "write_file"),
                      {"path": str(target), "content": content}, target.name, calls)
        return (f"Saved to {target}, sir.", calls)

    def _do_fs_move(self, payload: dict) -> Optional[tuple]:
        src_raw = (payload.get("src") or "").strip()
        dst_raw = (payload.get("dst") or "").strip()
        if not src_raw or not dst_raw:
            raise ToolError("I need a source and a destination, sir. From where, to where?")
        src = _resolve(src_raw)
        dst = _resolve(dst_raw)
        if not src.exists():
            raise ToolError(f"{src} does not exist, sir. I cannot move a phantom.")
        calls: List[dict] = []
        if src.is_file():
            # The official filesystem MCP moves directories only; a file move is
            # done locally, still inside the same sandbox (_resolve kept it in-bounds).
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return (f"Moved {src.name} to {dst}, sir.", calls)
        self._run_mcp("filesystem", self._pick_mcp_tool("filesystem", ["move_file", "move_directory"], "move_directory"),
                      {"source": str(src), "destination": str(dst)}, f"{src} → {dst}", calls)
        return (f"Moved {src.name} to {dst}, sir.", calls)

    def _do_fs_search(self, payload: dict) -> Optional[tuple]:
        pattern = (payload.get("path") or payload.get("query") or payload.get("pattern") or "").strip()
        if not pattern:
            raise ToolError("I need a pattern to search for, sir.")
        root = self._fs_root()
        calls: List[dict] = []
        text = self._run_mcp("filesystem", self._pick_mcp_tool("filesystem", ["search_files"], "search_files"),
                             {"path": root, "pattern": pattern}, f"{pattern} in {root}", calls).strip()
        if len(text) > 1200:
            text = text[:1200] + " … (matches continue, sir)"
        return (f"Matches for “{pattern}”, sir:\n{text}", calls)

    def _do_generate_image(self, payload: dict) -> Optional[tuple]:
        """Returns (pollinations_url, image_bytes) or None on failure."""
        prompt = (payload.get("prompt", payload.get("message", "")) or "").strip()

        if len(prompt) < 3:
            logger.warning("[TASK] Image prompt too short (< 3 chars)")
            return None

        prompt = prompt[:4000]
        t0 = time.perf_counter()

        result = self._generate_pollinations(prompt)

        if result:
            logger.info("[TASK] Pollinations image downloaded in %.2fs", time.perf_counter() - t0)
            return result

        logger.warning("[TASK] Image generation failed")
        return None

    def _generate_pollinations(self, prompt: str) -> Optional[tuple]:
        """Download the generated image and return (url, bytes), or None on failure."""
        import httpx
        encoded_prompt = quote(prompt, safe='')
        api_url = (
            f"https://image.pollinations.ai/prompt/{encoded_prompt}"
            f"?model=flux&width=1024&height=1024&nologo=true&private=true&enhance=true&safe=false"
        )
        logger.info("[TASK] Fetching Pollinations image: %s", api_url[:120])
        for attempt in range(3):
            try:
                with httpx.Client(timeout=60, follow_redirects=True) as client:
                    resp = client.get(api_url)
                if resp.status_code == 200 and resp.content:
                    content_type = resp.headers.get("content-type", "")
                    if "image" in content_type or len(resp.content) > 1000:
                        logger.info("[TASK] Pollinations image fetched (%d bytes)", len(resp.content))
                        return (api_url, resp.content)
                logger.warning("[TASK] Pollinations attempt %d: status=%d", attempt + 1, resp.status_code)
            except Exception as e:
                logger.warning("[TASK] Pollinations attempt %d failed: %s", attempt + 1, e)
            time.sleep(2)
        return None

    def _do_content(self, payload: dict, chat_history: Optional[List[tuple]] = None) -> Optional[str]:
        prompt = (payload.get("prompt", payload.get("message", "")) or "").strip()

        if not prompt or not self.llm_service:
            return None
        content_question = f"Write the following. Be thorough and well-structured. Return only the requested content, no preamble.\n\n{prompt}"

        try:
            out = self.llm_service.get_response(
                question=content_question,
                chat_history=chat_history or [],
                key_start_index=0,
            )

            if not out or len(out.strip()) < 10:
                logger.warning("[TASK] Content generation returned empty or very short result")
                return None
            return out

        except Exception as e:
            logger.warning("[TASK] Content generation error: %s", e)
            return None

    def _do_google_search(self, payload: dict) -> Optional[str]:
        query = (payload.get("query", payload.get("message", "")) or "").strip()[:500]
        if not query:
            return None
        return f"https://www.google.com/search?q={quote(query, safe='')}"

    def _do_youtube_search(self, payload: dict) -> Optional[str]:
        query = (payload.get("query", payload.get("message", "")) or "").strip()[:500]
        if not query:
            return "https://www.youtube.com"
        return f"https://www.youtube.com/results?search_query={quote(query, safe='')}"