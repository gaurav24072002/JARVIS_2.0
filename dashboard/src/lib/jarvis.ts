/**
 * JARVIS backend client.
 *
 * The command center talks to the JARVIS FastAPI core (same contract as the
 * classic frontend):
 *   GET  /health             → 200 when the brain is up
 *   POST /chat/jarvis/stream → SSE: {session_id}, {activity}, {chunk},
 *                              {audio: b64, sentence}, {actions},
 *                              {search_results}, {background_tasks},
 *                              {done[, error]}
 *   POST /tts                → audio/mpeg bytes (cloned JARVIS voice)
 *   GET  /tasks/{id}         → background task status + result
 *   GET  /tasks/{id}/image   → generated image bytes
 *
 * By default the dashboard talks to the JARVIS core on the SAME origin (the
 * core serves it at /). For the standalone dev server (port 5175) set
 * VITE_JARVIS_API=https://localhost:8000. When the core is unreachable the
 * UI drops into demo mode automatically — driven by the live health check.
 */

const API_BASE: string = (import.meta.env.VITE_JARVIS_API ?? "").replace(/\/+$/, "");
export { API_BASE };

/** The core only runs the vision route when this token appears in the
 *  message text (app/services/chat_service.py). Appended automatically
 *  whenever a camera frame is attached — the classic frontend does the same. */
export const CAM_BYPASS_TOKEN = "TTCAMTOKENTT";

let sessionId = `cc-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

/** "New chat" — mint a fresh session so the core starts clean context. */
export function resetSession(): void {
  sessionId = `cc-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

export function currentSessionId(): string {
  return sessionId;
}

export async function healthCheck(timeoutMs = 2500): Promise<boolean> {
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), timeoutMs);
    const res = await fetch(`${API_BASE}/health`, { signal: ctl.signal });
    clearTimeout(t);
    return res.ok;
  } catch {
    return false;
  }
}

/* ---------------- wire types (classic-frontend contract) ---------------- */

/** Brain activity feed — the "Activity" flow of the classic UI. */
export interface JarvisActivity {
  event: string;
  message?: string;
  route?: string;
  query_type?: string;
  intent?: string;
  reasoning?: string;
  elapsed_ms?: number | null;
  query?: string;
  // MCP tool events
  server?: string;
  tool?: string;
  target?: string;
  error?: string;
  summary?: string;
}

export interface SearchHit {
  title?: string;
  content?: string;
  url?: string;
  score?: number | null;
}

/** Live-search payload — the "Live search" widget of the classic UI. */
export interface SearchResultsPayload {
  query?: string;
  answer?: string;
  results?: SearchHit[];
}

/** A dispatched background task (image generation / content writing).
 *  The core sends `{task_id, type, label}` — type is e.g. "generate image"
 *  or "content". */
export interface BackgroundTaskInfo {
  task_id: string;
  type?: string;
  label?: string;
}

/** One endpoint of a maps query (mcp-servers/maps → task_executor._do_mcp_maps). */
export interface MapPlace {
  label?: string;
  lat?: number;
  lon?: number;
}

/** Maps payload — distance/route between two places.
 *  `route` is `[lon, lat]` pairs (GeoJSON order); the UI flips to Leaflet's [lat, lon]. */
export interface MapPayload {
  origin?: MapPlace;
  destination?: MapPlace;
  mode?: string;
  distance_km?: number;
  duration_min?: number;
  route?: [number, number][];
}

export interface JarvisCameraAction {
  action: "open" | "close" | "open_and_capture";
  frame_count?: number;
  frame_width?: number;
  /** Follow-up question asked once a frame is captured. */
  resend_message?: string;
}

/** Server-side action protocol (task_executor.py → chat_service):
 *  the core resolves the intent to concrete targets and hands them to the
 *  browser to EXECUTE — opening tabs, running the camera, showing images. */
export interface JarvisActions {
  wopens?: string[];
  plays?: string[];
  images?: string[];
  contents?: string[];
  googlesearches?: string[];
  youtubesearches?: string[];
  cam?: JarvisCameraAction;
}

/* ---------------- background tasks (image / content generation) ---------------- */

export type TaskStatus = "running" | "completed" | "failed";

export interface TaskResult {
  type: "image" | "content";
  /** Image tasks: same-origin URL under /tasks/{id}/image. */
  url?: string;
  /** Content tasks: the generated text. */
  text?: string;
  prompt?: string;
}

export interface TaskInfo {
  task_id: string;
  status: TaskStatus;
  created_at?: string | null;
  error?: string | null;
  result?: TaskResult | null;
}

/** Poll one background task (the classic UI polls every 1.5 s). */
export async function fetchTask(taskId: string): Promise<TaskInfo | null> {
  try {
    const res = await fetch(`${API_BASE}/tasks/${encodeURIComponent(taskId)}`);
    if (!res.ok) return null;
    return (await res.json()) as TaskInfo;
  } catch {
    return null;
  }
}

/** Absolute URL for a completed task's result image. */
export function taskImageUrl(task: TaskInfo): string {
  const url = task.result?.url;
  if (!url) return "";
  if (/^https?:\/\//i.test(url)) return url;
  return `${API_BASE}${url.startsWith("/") ? "" : "/"}${url}`;
}

/** The classic result viewer, still served by the core at /app/. */
export function taskViewerUrl(taskId: string): string {
  const origin = typeof window !== "undefined" ? window.location.origin : "";
  return `${origin}/app/viewer.html?task_id=${encodeURIComponent(taskId)}`;
}

/* ---------------- streaming chat ---------------- */

export interface StreamHandlers {
  onChunk?: (text: string) => void;
  onAudio?: (base64: string) => void;
  onActions?: (actions: JarvisActions) => void;
  onActivity?: (activity: JarvisActivity) => void;
  onSearchResults?: (payload: SearchResultsPayload) => void;
  onMap?: (payload: MapPayload) => void;
  onBackgroundTasks?: (tasks: BackgroundTaskInfo[]) => void;
  onDone?: (error?: string) => void;
}

export interface StreamOptions {
  /** Base64 JPEG/PNG frame to attach (camera capture → vision route). */
  imageBase64?: string;
  /** Ask the core to synthesize cloned-voice audio (default: true). */
  tts?: boolean;
  /**
   * Caller-supplied abort (barge-in). When this signal is aborted, the stream
   * is dropped WITHOUT calling onDone — the caller is taking over the turn
   * (stopping the voice and re-arming the mic), so the app must not also
   * settle it as a completed response.
   */
  signal?: AbortSignal;
}

/** How long a single turn may take (the classic frontend uses 5 minutes). */
const TURN_TIMEOUT_MS = 300_000;

export async function streamChat(
  message: string,
  h: StreamHandlers,
  opts?: StreamOptions,
): Promise<void> {
  // The unified brain route — the same one the classic UI uses (classify →
  // route → execute), with the cloned-voice TTS interleaved into the stream.
  const body: Record<string, unknown> = {
    message: opts?.imageBase64 ? `${message} ${CAM_BYPASS_TOKEN}` : message,
    session_id: sessionId,
    tts: opts?.tts !== false,
  };
  if (opts?.imageBase64) body.imgbase64 = opts.imageBase64;

  const ctl = new AbortController();
  const timeout = setTimeout(() => ctl.abort(), TURN_TIMEOUT_MS);
  // Fold a caller-supplied signal (barge-in) into the internal controller.
  const onExternalAbort = () => ctl.abort();
  if (opts?.signal) {
    if (opts.signal.aborted) ctl.abort();
    else opts.signal.addEventListener("abort", onExternalAbort);
  }

  try {
    const res = await fetch(`${API_BASE}/chat/jarvis/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: ctl.signal,
    });
    if (!res.ok || !res.body) {
      let msg = res.status === 400 ? "That request was rejected, sir." : `Core error ${res.status}`;
      if (res.status === 429) msg = "Rate limit reached — wait a moment, sir.";
      if (res.status === 503) msg = "Service temporarily unavailable, sir.";
      try {
        const detail = await res.json();
        if (detail && typeof detail.detail === "string" && detail.detail) msg = detail.detail;
      } catch {
        /* non-JSON error body — keep the default */
      }
      h.onDone?.(msg);
      return;
    }

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let pending = "";
    let doneError: string | undefined;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += dec.decode(value, { stream: true });
      let idx;
      while ((idx = pending.indexOf("\n\n")) !== -1) {
        const frame = pending.slice(0, idx);
        pending = pending.slice(idx + 2);
        const line = frame.replace(/^data:\s?/, "");
        if (!line) continue;
        try {
          const ev = JSON.parse(line);
          if (typeof ev.session_id === "string" && ev.session_id) sessionId = ev.session_id;
          if (typeof ev.chunk === "string" && ev.chunk) h.onChunk?.(ev.chunk);
          if (typeof ev.audio === "string") h.onAudio?.(ev.audio);
          if (ev.actions && typeof ev.actions === "object") h.onActions?.(ev.actions);
          if (ev.activity && typeof ev.activity === "object") h.onActivity?.(ev.activity);
          if (ev.search_results && typeof ev.search_results === "object")
            h.onSearchResults?.(ev.search_results);
          if (ev.map && typeof ev.map === "object") h.onMap?.(ev.map);
          if (Array.isArray(ev.background_tasks) && ev.background_tasks.length)
            h.onBackgroundTasks?.(ev.background_tasks);
          if (ev.done) doneError = typeof ev.error === "string" ? ev.error : undefined;
          if (ev.error && typeof ev.error === "string" && !ev.done) throw new Error(ev.error);
        } catch (e) {
          if (e instanceof SyntaxError) continue; // non-JSON frame — ignore
          throw e; // real stream error (data.error)
        }
      }
    }
    // onDone fires exactly once, at end of stream — the core's `done` event may
    // carry an error, otherwise it is undefined.
    h.onDone?.(doneError);
  } catch (e) {
    if (opts?.signal?.aborted) {
      // Barge-in: the caller cancelled the turn and takes over. Do NOT settle
      // it here — that would double-handle the interrupt.
      return;
    }
    const aborted = e instanceof DOMException && e.name === "AbortError";
    h.onDone?.(aborted ? "The uplink timed out, sir." : "The uplink refused the request, sir.");
  } finally {
    clearTimeout(timeout);
    if (opts?.signal) opts.signal.removeEventListener("abort", onExternalAbort);
  }
}

/** Synthesize text with the core (cloned JARVIS voice), returns MP3 bytes. */
export async function synthesize(text: string): Promise<Blob | null> {
  const res = await fetch(`${API_BASE}/tts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) return null;
  const blob = await res.blob();
  return blob.size > 0 ? blob : null;
}

/** Synthesize + decode to base64 (for the gapless voice queue). */
export async function synthesizeBase64(text: string): Promise<string | null> {
  const blob = await synthesize(text);
  if (!blob) return null;
  const dataUrl: string = await new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result));
    fr.onerror = () => reject(new Error("Failed to read audio blob"));
    fr.readAsDataURL(blob);
  });
  return dataUrl.split(",")[1] || null;
}

/* ---------------- Demo mode ---------------- */

const DEMO_LINES = [
  "Right, sir. I've noted it — although I should point out my core is presently offline, so this is a very convincing simulation of competence.",
  "Understood. In a fully-wired state I would already be executing. For now I am content to be a handsome orb with excellent posture.",
  "Noted, sir. Link me to the JARVIS core and I will answer with actual substance rather than this charming nonsense.",
  "I have filed that under 'ambitious'. My GPU colleagues are asleep, so we shall discuss it once they are not.",
];

let demoIdx = 0;
export function demoReply(): string {
  const line = DEMO_LINES[demoIdx % DEMO_LINES.length];
  demoIdx += 1;
  return line;
}
