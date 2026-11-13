import truststore
truststore.inject_into_ssl()

from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, RedirectResponse, Response, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from contextlib import asynccontextmanager
import uvicorn
import logging
import json
import os
import time
import re
import base64
import asyncio
import platform
import shutil
import subprocess
import psutil
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import edge_tts
import requests
import threading
from app.models import ChatRequest, ChatResponse, TTSRequest

RATE_LIMIT_MESSAGE = (
    "You've reached your daily API limit for this assistant. "
    "Your credits will reset in a few hours, or you can upgrade your plan for more. "
    "Please try again later."
)

def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "429" in str(exc) or "rate limit" in msg or "tokens per day" in msg

from app.services.vector_store import VectorStoreService
from app.services.llm_service import LlmService, LlmUnavailableError
from app.services.realtime_service import RealtimeLlmService
from app.services.chat_service import ChatService
from app.services.brain_service import BrainService
from app.services.task_executor import TaskExecutor
from app.services.mcp_client import McpClientManager
from app.services.vision_service import VisionService
from app.services.task_manager import TaskManager

from config import (
    VECTOR_STORE_DIR, OLLAMA_BASE_URL, OLLAMA_MODEL, TAVILY_API_KEY,
    EMBEDDING_MODEL, CHUNK_SIZE, CHUNK_OVERLAP, MAX_CHAT_HISTORY_TURNS,
    ASSISTANT_NAME, TTS_VOICE, TTS_RATE, TTS_PITCH,
    TTS_ENGINE, VOICESTUDIO_URL, VOICESTUDIO_MODEL, VOICESTUDIO_VOICE,
    VOICESTUDIO_SPEED, VOICESTUDIO_TIMEOUT,
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

# Quiet the noisy HTTP-client loggers — they print a "200 OK" line for every
# Ollama / upstream call and were drowning the log. Errors/warnings still show.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger("J.A.R.V.I.S")
vector_store_service: VectorStoreService = None
llm_service: LlmService = None
realtime_service: RealtimeLlmService = None
brain_service: BrainService = None
mcp_manager: McpClientManager = None
task_executor: TaskExecutor = None
task_manager: TaskManager = None
vision_service: VisionService = None
chat_service: ChatService = None

def print_title():
    title = """
   ╔══════════════════════════════════════════════════════════╗
   ║                                                          ║
   ║         ██╗ █████╗ ██████╗ ██╗   ██╗██╗███████╗          ║
   ║         ██║██╔══██╗██╔══██╗██║   ██║██║██╔════╝          ║
   ║         ██║███████║██████╔╝██║   ██║██║███████╗          ║
   ║    ██   ██║██╔══██║██╔══██╗╚██╗ ██╔╝██║╚════██║          ║
   ║    ╚█████╔╝██║  ██║██║  ██║ ╚████╔╝ ██║███████║          ║
   ║     ╚════╝ ╚═╝  ╚═╝╚═╝  ╚═╝  ╚═══╝  ╚═╝╚══════╝          ║
   ║                                                          ║
   ║          Just A Rather Very Intelligent System           ║
   ║                                                          ║
   ╚══════════════════════════════════════════════════════════╝
    """
    print(title)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global vector_store_service, llm_service, realtime_service, brain_service
    global mcp_manager, task_executor, task_manager, vision_service, chat_service

    print_title()
    logger.info("=" * 60)
    logger.info("J.A.R.V.I.S - Starting Up...")
    logger.info("=" * 60)
    logger.info("[CONFIG] Assistant name: %s", ASSISTANT_NAME)
    logger.info("[CONFIG] Local LLM (Ollama): %s at %s (no API keys)", OLLAMA_MODEL, OLLAMA_BASE_URL)
    logger.info("[CONFIG] Tavily API key: %s", "configured" if TAVILY_API_KEY else "Not configured")
    logger.info("[CONFIG] Image generation: Pollinations.ai (free, no API key)")
    logger.info("[CONFIG] Embedding model: %s", EMBEDDING_MODEL)
    logger.info("[CONFIG] Chunk size: %d | Overlap: %d | Max history turns: %d",
            CHUNK_SIZE, CHUNK_OVERLAP, MAX_CHAT_HISTORY_TURNS)

    try:
        logger.info("Initializing vector store service...")
        t0 = time.perf_counter()
        vector_store_service = VectorStoreService()
        vector_store_service.create_vector_store()
        logger.info("[TIMING] startup_vector_store: %.3fs", time.perf_counter() - t0)
        logger.info("Initializing LLM service (local Ollama, general queries)...")
        llm_service = LlmService(vector_store_service)
        logger.info("LLM service initialized successfully")
        logger.info("Initializing Realtime LLM service (with optional web search)...")
        realtime_service = RealtimeLlmService(vector_store_service)
        logger.info("Realtime LLM service initialized successfully")
        logger.info("Initializing Brain service (local LLM query classification)...")
        brain_service = BrainService(llm_service=llm_service)
        logger.info("Brain service initialized successfully")
        logger.info("Initializing MCP client manager (browser / filesystem / weather / gmail)...")
        try:
            mcp_manager = McpClientManager()
        except Exception as exc:  # core must boot even if MCP wiring fails
            mcp_manager = None
            logger.warning("[MCP] Client manager unavailable: %s", exc)
        for name, st in (mcp_manager.status() if mcp_manager else {}).items():
            if st in ("ready", "offline"):
                logger.info("[MCP] %-11s available (starts on first use)", name)
            else:
                logger.info("[MCP] %-11s %s", name, st)
        logger.info("Initializing Task executor...")
        task_executor = TaskExecutor(llm_service=llm_service, mcp_manager=mcp_manager)
        logger.info("Task executor initialized successfully")
        logger.info("Initializing Background task manager...")
        task_manager = TaskManager(task_executor=task_executor)
        logger.info("Background task manager initialized successfully")
        logger.info("Initializing Vision service (local Ollama)...")
        vision_service = VisionService()
        logger.info("Vision service initialized successfully")
        logger.info("Initializing chat service...")

        chat_service = ChatService(
            llm_service, realtime_service, brain_service,
            task_executor=task_executor,
            vision_service=vision_service,
            task_manager=task_manager,
        )

        logger.info("Chat service initialized successfully")

        # TTS engine check
        if TTS_ENGINE == "voicestudio":
            try:
                health = requests.get(f"{VOICESTUDIO_URL}/health", timeout=3)
                status = health.json() if health.ok else f"HTTP {health.status_code}"
                voice = VOICESTUDIO_VOICE or "(default — no cloned voice enrolled yet)"
                logger.info("[TTS] Engine: VoiceStudio (%s) — voice: %s | %s", VOICESTUDIO_MODEL, voice, status)
            except Exception as exc:
                logger.warning("[TTS] Engine: VoiceStudio (%s) NOT REACHABLE at %s (%s) — edge-tts will handle all speech until it is up",
                               VOICESTUDIO_MODEL, VOICESTUDIO_URL, exc)
        else:
            logger.info("[TTS] Engine: edge-tts (%s)", TTS_VOICE)

        logger.info("=" * 60)
        logger.info("Service Status:")
        logger.info("  - Vector Store: Ready")
        logger.info("  - Local LLM (Ollama, General): Ready")
        logger.info("  - Local LLM (Ollama, Realtime): Ready")
        logger.info("  - Brain (Unified Decision): Ready")
        logger.info("  - Task Executor: Ready")
        logger.info("  - Background Task Manager: Ready")
        logger.info("  - Vision (Ollama): Ready")
        logger.info("  - Chat Service: Ready")
        logger.info("  - TTS (%s, edge-tts fallback): Ready", TTS_ENGINE)
        logger.info("=" * 60)
        logger.info("J.A.R.V.I.S is online and ready!")
        logger.info("API: http://localhost:8000")
        logger.info("Frontend: http://localhost:8000/app/ (open in browser)")
        logger.info("=" * 60)

        yield

        logger.info("\nShutting down J.A.R.V.I.S...")
        _tts_pool.shutdown(wait=True)

        if task_manager:
            task_manager.shutdown()

        if chat_service:
            for session_id in list(chat_service.sessions.keys()):
                chat_service.save_chat_session(session_id)
            logger.info("All sessions saved. Goodbye!")

    except Exception as e:
        logger.error(f"Fatal error during startup: {e}", exc_info=True)
        raise


app = FastAPI(
    title="J.A.R.V.I.S API",
    description="Just A Rather Very Intelligent System",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class TimingMiddleware(BaseHTTPMiddleware):
    # The dashboard polls these every few seconds; their steady 200s would
    # drown the log. Successful polls are skipped — failures still log.
    QUIET_WHEN_OK = ("/health", "/system/stats")

    async def dispatch(self, request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - t0
        path = request.url.path
        if path in self.QUIET_WHEN_OK and 200 <= response.status_code < 300:
            return response
        logger.info("[REQUEST] %s %s -> %s (%.3fs)", request.method, path, response.status_code, elapsed)
        return response

app.add_middleware(TimingMiddleware)


@app.get("/api")
async def api_info():
    return {
        "message": "J.A.R.V.I.S API",
        "endpoints": {
            "/chat": "General chat (non-streaming)",
            "/chat/stream": "General chat (streaming chunks)",
            "/chat/realtime": "Realtime chat (non-streaming)",
            "/chat/realtime/stream": "Realtime chat (streaming chunks)",
            "/chat/jarvis/stream": "Jarvis unified route (two-stage brain: classify -> route -> execute/stream)",
            "/chat/history/{session_id}": "Get chat history",
            "/tasks/{task_id}": "Get background task status and result",
            "/health": "System health check",
            "/tts": "Text-to-speech (POST text, returns streamed MP3)"
        }
    }


@app.get("/health")
async def health():
    try:
        return {
            "status": "healthy",
            "vector_store": vector_store_service is not None,
            "llm_service": llm_service is not None,
            "realtime_service": realtime_service is not None,
            "brain_service": brain_service is not None,
            "mcp": mcp_manager.status() if mcp_manager else {},
            "task_executor": task_executor is not None,
            "task_manager": task_manager is not None,
            "vision_service": vision_service is not None,
            "chat_service": chat_service is not None
        }
    except Exception as e:
        logger.warning("[API /health] Error: %s", e)
        return {"status": "degraded", "error": str(e)}


# ---------------- System telemetry (command-center dashboard) ----------------

# Prime the CPU % counter so the first poll returns a real delta.
psutil.cpu_percent(None)
_net_prev = None  # (recv_bytes, monotonic_ts, sent_bytes)


def _gpu_stats():
    """GPU utilization via nvidia-smi; None when no NVIDIA GPU is present."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe,
             "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
             "--format=csv,noheader"],
            capture_output=True, text=True, timeout=2.5,
        )
        if out.returncode != 0:
            return None

        def _num(field: str) -> float | None:
            """Leading number of a field like '0 %' / '30403 MiB' / '42.76 W'."""
            m = re.match(r"[-+]?\d+(?:\.\d+)?", field.strip())
            return float(m.group()) if m else None

        name, util_s, mem_used_s, mem_total_s, temp_s, power_s = (
            p.strip() for p in out.stdout.splitlines()[0].split(",")
        )
        util, mem_used, mem_total, temp = _num(util_s), _num(mem_used_s), _num(mem_total_s), _num(temp_s)
        if util is None or mem_used is None or mem_total is None:
            return None
        return {
            "name": name,
            "utilization": int(util),
            "mem_used": int(mem_used),
            "mem_total": int(mem_total),
            "temp": int(temp) if temp is not None else 0,
            "power_w": _num(power_s),
        }
    except Exception:
        return None


@app.get("/system/stats")
def system_stats():
    """Live host telemetry: CPU / memory / GPU / temps / disk / net / battery."""
    global _net_prev
    now = time.monotonic()
    net = psutil.net_io_counters()
    net_rate = None
    if _net_prev is not None:
        dt = now - _net_prev[1]
        if dt > 0:
            net_rate = {
                "down": max(0.0, (net.bytes_recv - _net_prev[0]) / dt),
                "up": max(0.0, (net.bytes_sent - _net_prev[2]) / dt),
            }
    _net_prev = (net.bytes_recv, now, net.bytes_sent)

    temps = {}
    try:
        st = psutil.sensors_temperatures() or {}
        for label in ("coretemp", "k10temp", "cpu_thermal", "x86_pkg_temp", "acpitz"):
            if st.get(label):
                temps["cpu"] = max(f.current for f in st[label])
                break
    except Exception:
        pass

    battery = None
    try:
        b = psutil.sensors_battery()
        if b is not None:
            battery = {"percent": b.percent, "plugged": b.power_plugged}
    except Exception:
        pass

    try:
        load = list(os.getloadavg())
    except Exception:
        load = [0.0, 0.0, 0.0]

    vm = psutil.virtual_memory()
    du = psutil.disk_usage("/")
    return {
        "host": {
            "hostname": platform.node(),
            "system": platform.system(),
            "release": platform.release(),
            "cpu_model": platform.processor() or "",
            "cores": os.cpu_count(),
            "uptime_s": max(0.0, time.time() - psutil.boot_time()),
        },
        "cpu": {
            "percent": psutil.cpu_percent(None),
            "per_core": psutil.cpu_percent(None, percpu=True),
            "load": load,
        },
        "memory": {
            "percent": vm.percent,
            "total": vm.total,
            "used": vm.used,
            "available": vm.available,
        },
        "gpu": _gpu_stats(),
        "temps": temps,
        "disk": {"percent": du.percent, "total": du.total, "used": du.used, "free": du.free},
        "net": net_rate,
        "battery": battery,
    }


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    if not chat_service:
        raise HTTPException(status_code=503, detail="Chat service not initialized")

    logger.info("[API /chat] Incoming | session_id=%s | message_len=%d | message=%.100s",
            request.session_id or "new", len(request.message), request.message)

    try:
        session_id = chat_service.get_or_create_session(request.session_id)
        response_text = chat_service.process_message(session_id, request.message)
        chat_service.save_chat_session(session_id)
        logger.info("[API /chat] Done | session_id=%s | response_len=%d", session_id[:12], len(response_text))
        return ChatResponse(response=response_text, session_id=session_id)

    except ValueError as e:
        logger.warning("[API /chat] Invalid session_id: %s", e)
        raise HTTPException(status_code=400, detail=str(e))

    except LlmUnavailableError as e:
        logger.error("[API /chat] All LLM attempts failed: %s", e)
        raise HTTPException(status_code=503, detail=str(e))

    except Exception as e:
        if _is_rate_limit_error(e):
            logger.warning("[API /chat] Rate limit hit: %s", e)
            raise HTTPException(status_code=429, detail=RATE_LIMIT_MESSAGE)

        logger.error("[API /chat] Error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error processing chat: {str(e)}")


_SPLIT_RE = re.compile(r"(?<=[.!?,;:])\s+")
_MIN_WORDS_FIRST = 1
_MIN_WORDS = 1
_MERGE_IF_WORDS = 2
_TTS_BUFFER_TIMEOUT = 2.0
_TTS_BUFFER_MIN_WORDS = 4
_ABBREV_HOLD_RE = re.compile(r"^(?:Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|Vs|Etc)\.$", re.IGNORECASE)


def _should_hold_sentence_for_continuation(sent: str) -> bool:
    t = sent.strip()

    if not t.endswith("."):
        return False

    words = t.split()

    if len(words) != 1:
        return False

    return bool(_ABBREV_HOLD_RE.match(words[0]))


def _split_sentences(buf: str):
    parts = _SPLIT_RE.split(buf)

    if len(parts) <= 1:
        return [], buf

    raw = [p.strip() for p in parts[:-1] if p.strip()]
    sentences, pending = [], ""

    for s in raw:
        if pending:
            s = (pending + " " + s).strip()
            pending = ""

        min_req = _MIN_WORDS_FIRST if not sentences else _MIN_WORDS

        if len(s.split()) < min_req:
            pending = s
            continue

        sentences.append(s)

    remaining = (pending + " " + parts[-1].strip()).strip() if pending else parts[-1].strip()
    return sentences, remaining


def _merge_short(sentences):
    if not sentences:
        return []

    merged, i = [], 0

    while i < len(sentences):
        cur = sentences[i]
        j = i + 1

        while j < len(sentences) and len(sentences[j].split()) <= _MERGE_IF_WORDS:
            cur = (cur + " " + sentences[j]).strip()
            j += 1

        merged.append(cur)
        i = j

    return merged


# VoiceStudio on this box runs a single GPU worker — Ollama holds most of the V100's
# VRAM, so only ~2 GB is free and the pool floors to 1 worker. Its admission control
# answers HTTP 429 to any request submitted while one is already queued (a guard
# against a VRAM OOM crash). Fanning out N sentences at once therefore 429s N-1 of
# them and drops us onto the fallback voice. So we (a) keep exactly one request in
# flight at a time, and (b) retry briefly on 429 — in case the backend's own UI or an
# enrollment saturates the pool. Only if it's still busy (or down) do we fall back.
_vs_lock = threading.Lock()
_VOICESTUDIO_MAX_ATTEMPTS = 3
_VOICESTUDIO_RETRY_CAP_S = 15.0


def _tts_voicestudio(text: str) -> bytes:
    """Synthesize via VoiceStudio (cloned JARVIS voice). Returns MP3 bytes."""
    url = f"{VOICESTUDIO_URL}/v1/audio/speech"
    payload = {
        "model": VOICESTUDIO_MODEL,
        "input": text,
        "voice": VOICESTUDIO_VOICE or "default",
        "response_format": "mp3",
        "speed": VOICESTUDIO_SPEED,
    }
    with _vs_lock:  # one request in flight at a time → never trips the 429 gate ourselves
        for attempt in range(1, _VOICESTUDIO_MAX_ATTEMPTS + 1):
            resp = requests.post(url, json=payload, timeout=VOICESTUDIO_TIMEOUT)
            if resp.status_code == 429 and attempt < _VOICESTUDIO_MAX_ATTEMPTS:
                try:
                    wait = float(resp.headers.get("Retry-After", "2"))
                except ValueError:
                    wait = 2.0
                wait = max(1.0, min(wait, _VOICESTUDIO_RETRY_CAP_S))
                logger.info(
                    "[TTS] VoiceStudio busy (429) — retry %d/%d in %.1fs",
                    attempt, _VOICESTUDIO_MAX_ATTEMPTS - 1, wait,
                )
                time.sleep(wait)
                continue
            resp.raise_for_status()  # non-429, or retries exhausted → caller falls back
            audio = resp.content
            if not audio:
                raise RuntimeError("VoiceStudio returned empty audio")
            return audio
    raise RuntimeError("VoiceStudio synthesis failed (retries exhausted)")


def _tts_edge(text: str, voice: str, rate: str, pitch: str) -> bytes:
    async def _inner():
        communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
        parts = []

        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                parts.append(chunk["data"])

        return b"".join(parts)

    return asyncio.run(_inner())


def _generate_tts(text: str) -> bytes:
    """Synthesize one sentence. VoiceStudio first (cloned voice), edge-tts as
    automatic fallback so the assistant never goes silent."""
    if TTS_ENGINE == "voicestudio":
        try:
            return _tts_voicestudio(text)
        except Exception as exc:
            logger.warning("[TTS] VoiceStudio unavailable (%s); falling back to edge-tts", exc)
    return _tts_edge(text, TTS_VOICE, TTS_RATE, TTS_PITCH)


_tts_pool = ThreadPoolExecutor(max_workers=4)


def _stream_generator(session_id: str, chunk_iter, is_realtime: bool, tts_enabled: bool = False):
    yield f"data: {json.dumps({'session_id': session_id, 'chunk': '', 'done': False})}\n\n"
    buffer = ""
    held = None
    is_first = True
    audio_queue = []
    last_submit_time = time.perf_counter()

    def _submit(text):
        nonlocal last_submit_time

        if not text or not text.strip():
            return

        audio_queue.append((_tts_pool.submit(_generate_tts, text), text))
        last_submit_time = time.perf_counter()

    def _drain_ready():
        events = []

        while audio_queue and audio_queue[0][0].done():
            fut, sent = audio_queue.pop(0)

            try:
                audio = fut.result()
                b64 = base64.b64encode(audio).decode("ascii")
                events.append(f"data: {json.dumps({'audio': b64, 'sentence': sent})}\n\n")

            except Exception as exc:
                logger.warning("[TTS-INLINE] Failed for '%s': %s", sent[:40], exc)

        return events

    def _yield_completed_audio():
        if not tts_enabled:
            return

        for ev in _drain_ready():
            yield ev

    try:
        for chunk in chunk_iter:

            if isinstance(chunk, dict) and "_activity" in chunk:
                yield f"data: {json.dumps({'activity': chunk['_activity']})}\n\n"
                yield from _yield_completed_audio()
                continue

            if isinstance(chunk, dict) and "_search_results" in chunk:
                yield f"data: {json.dumps({'search_results': chunk['_search_results']})}\n\n"
                yield from _yield_completed_audio()
                continue

            if isinstance(chunk, dict) and "_actions" in chunk:
                yield f"data: {json.dumps({'actions': chunk['_actions']})}\n\n"
                yield from _yield_completed_audio()
                continue

            if isinstance(chunk, dict) and "_map" in chunk:
                yield f"data: {json.dumps({'map': chunk['_map']})}\n\n"
                yield from _yield_completed_audio()
                continue

            if isinstance(chunk, dict) and "_background_tasks" in chunk:
                yield f"data: {json.dumps({'background_tasks': chunk['_background_tasks']})}\n\n"
                yield from _yield_completed_audio()
                continue

            if not chunk:
                yield from _yield_completed_audio()
                continue

            yield f"data: {json.dumps({'chunk': chunk, 'done': False})}\n\n"

            if not tts_enabled:
                continue

            yield from _yield_completed_audio()

            buffer += chunk
            sentences, buffer = _split_sentences(buffer)
            sentences = _merge_short(sentences)

            if held and sentences and len(sentences[0].split()) <= _MERGE_IF_WORDS:
                held = (held + " " + sentences[0]).strip()
                sentences = sentences[1:]

            for i, sent in enumerate(sentences):
                min_w = _MIN_WORDS_FIRST if is_first else _MIN_WORDS
                if len(sent.split()) < min_w:
                    continue

                is_last = (i == len(sentences) - 1)

                if held:
                    _submit(held)
                    held = None
                    is_first = False

                if is_last and _should_hold_sentence_for_continuation(sent):
                    held = sent
                else:
                    _submit(sent)
                    is_first = False

            if buffer and len(buffer.split()) >= _TTS_BUFFER_MIN_WORDS:
                if time.perf_counter() - last_submit_time > _TTS_BUFFER_TIMEOUT:

                    if held:
                        _submit(held)
                        held = None
                        is_first = False

                    _submit(buffer.strip())
                    buffer = ""
                    is_first = False

                    yield from _yield_completed_audio()

    except Exception as e:
        for fut, _ in audio_queue:
            fut.cancel()

        yield f"data: {json.dumps({'chunk': '', 'done': True, 'error': str(e)})}\n\n"
        return

    if tts_enabled:
        remaining = buffer.strip()

        if held:
            if remaining and len(remaining.split()) <= _MERGE_IF_WORDS:
                _submit((held + " " + remaining).strip())
            else:
                _submit(held)
                if remaining:
                    _submit(remaining)

        elif remaining:
            _submit(remaining)

        for fut, sent in audio_queue:
            try:
                audio = fut.result(timeout=15)
                b64 = base64.b64encode(audio).decode("ascii")
                yield f"data: {json.dumps({'audio': b64, 'sentence': sent})}\n\n"

            except FuturesTimeoutError:
                logger.warning("[TTS-INLINE] Timeout for '%s' (15s)", (sent or "")[:40])

            except Exception as exc:
                logger.warning("[TTS-INLINE] Failed for '%s': %s", (sent or "")[:40], exc)

    yield f"data: {json.dumps({'chunk': '', 'done': True, 'session_id': session_id})}\n\n"


@app.post("/chat/stream")
async def chat_stream(request: ChatRequest):
    if not chat_service:
        raise HTTPException(status_code=503, detail="Chat service not initialized")

    logger.info("[API /chat/stream] Incoming | session_id=%s | message_len=%d | message=%.100s",
            request.session_id or "new", len(request.message), request.message)

    try:
        session_id = chat_service.get_or_create_session(request.session_id)
        chunk_iter = chat_service.process_message_stream(session_id, request.message)
        return StreamingResponse(
            _stream_generator(session_id, chunk_iter, is_realtime=False, tts_enabled=request.tts),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    except LlmUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))

    except Exception as e:
        if _is_rate_limit_error(e):
            raise HTTPException(status_code=429, detail=RATE_LIMIT_MESSAGE)

        logger.error("[API /chat/stream] Error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/chat/realtime", response_model=ChatResponse)
async def chat_realtime(request: ChatRequest):
    if not chat_service:
        raise HTTPException(status_code=503, detail="Chat service not initialized")

    if not realtime_service:
        raise HTTPException(status_code=503, detail="Realtime service not initialized")

    logger.info("[API /chat/realtime] Incoming | session_id=%s | message_len=%d | message=%.100s",
            request.session_id or "new", len(request.message), request.message)

    try:
        session_id = chat_service.get_or_create_session(request.session_id)
        response_text = chat_service.process_realtime_message(session_id, request.message)
        chat_service.save_chat_session(session_id)
        logger.info("[API /chat/realtime] Done | session_id=%s | response_len=%d", session_id[:12], len(response_text))
        return ChatResponse(response=response_text, session_id=session_id)

    except ValueError as e:
        logger.warning("[API /chat/realtime] Invalid session_id: %s", e)
        raise HTTPException(status_code=400, detail=str(e))

    except LlmUnavailableError as e:
        logger.error("[API /chat/realtime] All LLM attempts failed: %s", e)
        raise HTTPException(status_code=503, detail=str(e))

    except Exception as e:
        if _is_rate_limit_error(e):
            logger.warning("[API /chat/realtime] Rate limit hit: %s", e)
            raise HTTPException(status_code=429, detail=RATE_LIMIT_MESSAGE)

        logger.error("[API /chat/realtime] Error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error processing chat: {str(e)}")


@app.post("/chat/realtime/stream")
async def chat_realtime_stream(request: ChatRequest):
    if not chat_service or not realtime_service:
        raise HTTPException(status_code=503, detail="Service not initialized")

    logger.info("[API /chat/realtime/stream] Incoming | session_id=%s | message_len=%d | message=%.100s",
            request.session_id or "new", len(request.message), request.message)

    try:
        session_id = chat_service.get_or_create_session(request.session_id)
        chunk_iter = chat_service.process_realtime_message_stream(session_id, request.message)
        return StreamingResponse(
            _stream_generator(session_id, chunk_iter, is_realtime=True, tts_enabled=request.tts),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    except LlmUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))

    except Exception as e:
        if _is_rate_limit_error(e):
            raise HTTPException(status_code=429, detail=RATE_LIMIT_MESSAGE)

        logger.error("[API /chat/realtime/stream] Error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/chat/jarvis/stream")
async def chat_jarvis_stream(request: ChatRequest):
    if not chat_service:
        raise HTTPException(status_code=503, detail="Service not initialized")

    logger.info("[API /chat/jarvis/stream] Incoming | session_id=%s | message_len=%d | img=%s | message=%.100s",
            request.session_id or "new", len(request.message), "yes" if request.imgbase64 else "no", request.message)

    try:
        session_id = chat_service.get_or_create_session(request.session_id)
        chunk_iter = chat_service.process_jarvis_message_stream(
            session_id, request.message, imgbase64=request.imgbase64
        )

        return StreamingResponse(
            _stream_generator(session_id, chunk_iter, is_realtime=True, tts_enabled=request.tts),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    except LlmUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))

    except Exception as e:
        if _is_rate_limit_error(e):
            raise HTTPException(status_code=429, detail=RATE_LIMIT_MESSAGE)

        logger.error("[API /chat/jarvis/stream] Error: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/tasks/{task_id}")
async def get_task_status(task_id: str):
    if not task_manager:
        raise HTTPException(status_code=503, detail="Task manager not initialized")

    if not task_id or len(task_id) > 32:
        raise HTTPException(status_code=400, detail="Invalid task_id")

    data = task_manager.get_serializable(task_id)

    if not data:
        raise HTTPException(status_code=404, detail="Task not found")

    return data


@app.get("/tasks/{task_id}/image")
async def get_task_image(task_id: str):
    if not task_manager:
        raise HTTPException(status_code=503, detail="Task manager not initialized")

    if not task_id or len(task_id) > 32:
        raise HTTPException(status_code=400, detail="Invalid task_id")

    entry = task_manager.get(task_id)

    if not entry:
        raise HTTPException(status_code=404, detail="Task not found")

    if entry.status != "completed" or not entry.image_bytes:
        raise HTTPException(status_code=404, detail="Image not ready")

    return Response(content=entry.image_bytes, media_type="image/png")


@app.get("/chat/history/{session_id}")
async def get_chat_history(session_id: str):
    if not chat_service:
        raise HTTPException(status_code=503, detail="Chat service not initialized")

    if not chat_service.validate_session_id(session_id):
        raise HTTPException(status_code=400, detail="Invalid session_id format")

    try:
        messages = chat_service.get_chat_history(session_id)
        return {
            "session_id": session_id,
            "messages": [{"role": msg.role, "content": msg.content} for msg in messages]
        }

    except Exception as e:
        logger.error(f"Error retrieving history: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error retrieving history: {str(e)}")


@app.post("/tts")
async def text_to_speech(request: TTSRequest):
    text = request.text.strip()

    if not text:
        raise HTTPException(status_code=400, detail="Text is required")

    async def generate():
        try:
            audio = await asyncio.to_thread(_generate_tts, text)
            step = 32 * 1024
            for i in range(0, len(audio), step):
                yield audio[i:i + step]
        except Exception as e:
            logger.error("[TTS] Error generating speech: %s", e)

    return StreamingResponse(
        generate(),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-cache"},
    )


_frontend_dir = Path(__file__).resolve().parent.parent / "frontend"

if _frontend_dir.exists():
    app.mount("/app", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")

# Command Center — the org dashboard. Served as the MAIN page once built
# (npm run build in dashboard/ produces this dist/).
# Mounted LAST so every API route and the /app mount above take precedence;
# it only catches what those did not (/, /assets/..., SPA paths).
_command_center_dir = Path(__file__).resolve().parent.parent / "dashboard" / "dist"

if _command_center_dir.exists():
    _cc_index = _command_center_dir / "index.html"

    @app.get("/", include_in_schema=False)
    async def _command_center_index():
        # Routes take precedence over the mounts below. The entry HTML must
        # never be browser-cached: if it is, the page keeps pointing at the
        # PREVIOUS build's hashed bundle after every `npm run build` — the
        # classic "I rebuilt but I still see the old behavior" bug. The
        # hashed assets themselves are safe to cache (new name per build).
        return FileResponse(_cc_index, headers={"Cache-Control": "no-cache"})

    app.mount("/cc", StaticFiles(directory=str(_command_center_dir), html=True), name="command-center")
    app.mount("/", StaticFiles(directory=str(_command_center_dir), html=True), name="command-center-main")
else:
    @app.get("/", include_in_schema=False)
    async def root_redirect():
        return RedirectResponse(url="/app/", status_code=302)


def run():
    # Silence uvicorn's access log — the dashboard polls /health and
    # /system/stats every few seconds and their steady 200s drown the log.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info",
        access_log=False
    )


if __name__ == "__main__":
    run()