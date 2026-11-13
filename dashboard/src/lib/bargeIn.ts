/**
 * BargeInListener — lets the user interrupt JARVIS *while he is speaking*.
 *
 * The rest of the app tears down every recognizer at the start of a turn, so
 * nothing is listening during TTS and a "stop, Jarvis" falls on deaf ears. This
 * is the ONE recognizer that runs for the whole life of a turn (thinking +
 * speaking). It is passive: it only *reports* that the user wants in. The app
 * decides what to do (stop the voice, cancel the stream, open the mic).
 *
 * It shares the Web Speech API the wake watcher and foreground recognizer use.
 * At most one SpeechRecognition instance should be live at a time — the app
 * guarantees that by keeping the others stopped while this one runs.
 *
 * Triggers (see isBargeIn): a short imperative ("stop", "wait", "hold on",
 * "quiet", …) or the bare wake word ("jarvis"). A short-length guard keeps
 * JARVIS's *own* voice — picked up by the mic while he talks — from
 * accidentally barge-ing-in on a long sentence that merely contains "stop".
 */

export type BargeInSource = "stop-phrase" | "wake-word";

export interface BargeInListener {
  /** Begin listening for interruptions. Idempotent; safe to call repeatedly. */
  start(): void;
  /** Stop listening and release the recognizer. */
  stop(): void;
  /** True while armed. */
  running(): boolean;
  /** True when the browser exposes SpeechRecognition. */
  readonly supported: boolean;
  /**
   * Fired when the user says something that should interrupt JARVIS.
   * `transcript` is what was recognized (for logging/toasts).
   */
  onTrigger: ((source: BargeInSource, transcript: string) => void) | null;
  /** Fired when the mic is unavailable (permission denied, no device, …). */
  onUnavailable: ((reason: string) => void) | null;
}

const BARGE_IN_RE =
  /\b(?:stop|wait|hold\s*on|hang\s*on|quiet|silence|pause|shh|enough|cancel|never\s*mind|sorry|jarvis)\b/i;
const WAKE_ONLY_RE = /\b(?:jarvis)\b/i;
// A real interruption is a quick interjection. JARVIS's own sentences are long,
// so we only treat a recognition as a barge-in if it is short (or a bare wake).
const MAX_WORDS = 6;
const RESTART_DELAY_MS = 450; // Chrome auto-stops continuous sessions; keep alive
const FIRE_DEBOUNCE_MS = 1000; // ignore an immediate re-fire (echo / repeat)

/** Decide whether a recognized chunk should interrupt JARVIS. */
export function isBargeIn(text: string | null | undefined): BargeInSource | null {
  if (!text) return null;
  const t = text.trim();
  if (!t || !BARGE_IN_RE.test(t)) return null;
  const words = t.split(/\s+/).filter(Boolean).length;
  const hasWake = WAKE_ONLY_RE.test(t);
  if (!hasWake && words > MAX_WORDS) return null; // long JARVIS-echo — ignore
  return hasWake ? "wake-word" : "stop-phrase";
}

export function createBargeInListener(): BargeInListener {
  const hasSR =
    typeof window !== "undefined" &&
    !!(
      (window as any).SpeechRecognition ||
      (window as any).webkitSpeechRecognition
    );

  let enabled = false;
  let stoppedByUser = true;
  let lastFireAt = 0;
  let rec: any = null;
  let recRestartTimer: number | null = null;
  let unavailableReported = false;

  const w: BargeInListener = {
    supported: hasSR,
    // Stubs — reassigned below once the recognizer closures exist.
    start: () => {},
    stop: () => {},
    running: () => false,
    onTrigger: null,
    onUnavailable: null,
  };

  const fire = (source: BargeInSource, transcript: string) => {
    const now = performance.now();
    if (now - lastFireAt < FIRE_DEBOUNCE_MS) return;
    lastFireAt = now;
    w.onTrigger?.(source, transcript);
  };

  const reportUnavailable = (reason: string) => {
    if (unavailableReported) return;
    unavailableReported = true;
    w.onUnavailable?.(reason);
  };

  const startRec = () => {
    if (!hasSR || rec) return;
    const Ctor =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    try {
      rec = new Ctor();
    } catch {
      return;
    }
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.lang = "en-GB";

    rec.onresult = (e: any) => {
      if (!enabled) return;
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const text: string = (e.results[i][0] || {}).transcript || "";
        if (!text) continue;
        const src = isBargeIn(text);
        if (src) {
          fire(src, text.trim());
          return;
        }
      }
    };

    rec.onerror = (e: any) => {
      const err = String(e?.error ?? "");
      if (/not-allowed|denied|service-not-allowed/i.test(err)) {
        enabled = false;
        stopRecOnly();
        reportUnavailable("microphone permission denied");
      }
    };

    rec.onend = () => {
      if (!enabled || stoppedByUser) {
        rec = null;
        return;
      }
      if (recRestartTimer !== null) return;
      recRestartTimer = window.setTimeout(() => {
        recRestartTimer = null;
        if (!enabled || stoppedByUser) return;
        try {
          rec?.start();
        } catch {
          /* already started — ignore */
        }
      }, RESTART_DELAY_MS);
    };

    try {
      rec.start();
    } catch {
      /* already started — ignore */
    }
  };

  const stopRecOnly = () => {
    if (recRestartTimer !== null) {
      window.clearTimeout(recRestartTimer);
      recRestartTimer = null;
    }
    if (rec) {
      try {
        rec.abort();
      } catch {
        /* noop */
      }
      rec = null;
    }
  };

  w.start = () => {
    enabled = true;
    stoppedByUser = false;
    unavailableReported = false;
    startRec();
  };

  w.stop = () => {
    enabled = false;
    stoppedByUser = true;
    stopRecOnly();
  };

  w.running = () => enabled;

  return w;
}
