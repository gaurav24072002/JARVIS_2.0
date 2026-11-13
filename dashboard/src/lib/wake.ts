/**
 * WakeWatcher — hands-free standby, ported from the classic JARVIS frontend
 * (frontend/script.js, which is the proven implementation):
 *
 *   - a continuous background SpeechRecognition session that listens for the
 *     wake phrase ("jarvis", "wake up jarvis", "hey jarvis", …) and can carry
 *     a trailing command ("wake up jarvis, play music");
 *   - a double-clap detector (Web Audio, adaptive threshold);
 *   - a two-note wake chime on activation.
 *
 * The watcher is passive: it only *reports* a wake event. The app decides
 * what happens next. At most one SpeechRecognition instance should run at a
 * time (the app stops this watcher before starting the foreground recognizer).
 */

export type WakeSource = "wake-word" | "claps";

export interface WakeWatcher {
  /** Begin standby (wake word + claps). Idempotent; safe to call repeatedly. */
  start(): void;
  /** Stop standby and release the mic/analyzer/recognition resources. */
  stop(): void;
  /** True while standby is active. */
  running(): boolean;
  /** True when the browser exposes SpeechRecognition. */
  readonly supported: boolean;
  /** Fired at most once per ~1.5 s, whichever trigger hits first. */
  onWake: ((source: WakeSource, command: string | null) => void) | null;
  /** Fired when the mic is unavailable (permission denied, no device, …). */
  onUnavailable: ((reason: string) => void) | null;
  /**
   * Allow/deny the double-clap trigger. The app latches this OFF after a
   * shutdown ("goodbye") — classic-frontend parity: claps stay dead for the
   * rest of the session, only a spoken wake word brings JARVIS back.
   */
  setClapsEnabled(on: boolean): void;
}

const WAKE_WORD_RE =
  /\b(?:wake\s*up\s*|hey\s+|ok(?:ay)?\s+)?jarvis\b|\bj\s*a\.?\s*r\.?v\.?i\.?s\b/i;
const CLAP_WINDOW_MS = 900; // two claps within this window count
const CLAP_RMS_MIN = 0.045; // absolute floor for a clap
const RESTART_DELAY_MS = 450; // Chrome auto-stops continuous sessions; keep it alive
const FIRE_LATCH_MS = 1500; // don't double-fire (clap + word in the same instant)

function extractWakeCommand(transcript: string | null): string | null {
  if (!transcript) return null;
  const m = transcript.match(WAKE_WORD_RE);
  if (!m || m.index === undefined) return null;
  const rest = transcript
    .slice(m.index + m[0].length)
    .replace(/^[,.\s]+/, "")
    .trim();
  return rest.length >= 3 ? rest : null;
}

export function createWakeWatcher(): WakeWatcher {
  const hasSR =
    typeof window !== "undefined" &&
    !!(
      (window as any).SpeechRecognition ||
      (window as any).webkitSpeechRecognition
    );

  let enabled = false;
  let stoppedByUser = true;
  let clapsAllowed = true;
  let lastFireAt = 0;
  let rec: any = null;
  let recRestartTimer: number | null = null;
  let unavailableReported = false;
  // Liveness bookkeeping for the keep-alive watchdog below.
  let lastActivityAt = 0;
  let watchdog: number | null = null;

  interface ClapState {
    ctx: AudioContext;
    analyser: AnalyserNode;
    stream: MediaStream;
    data: Float32Array<ArrayBuffer>;
    baseline: number;
    armed: boolean;
    lastClapAt: number;
    timer: number;
  }
  let claps: ClapState | null = null;
  let chimeCtx: AudioContext | null = null;

  // Autoplay policy: a suspended AudioContext delivers NO samples, so clap
  // detection stays dead until a user interaction resumes it. The mic
  // permission click (or any click) is the earliest such interaction.
  window.addEventListener(
    "pointerdown",
    () => {
      if (claps && claps.ctx.state === "suspended") {
        void claps.ctx.resume().catch(() => {});
      }
      if (chimeCtx && chimeCtx.state === "suspended") {
        void chimeCtx.resume().catch(() => {});
      }
    },
    { passive: true },
  );

  const fire = (source: WakeSource, command: string | null) => {
    const now = performance.now();
    if (now - lastFireAt < FIRE_LATCH_MS) return;
    lastFireAt = now;
    playWakeChime();
    w.onWake?.(source, command);
  };

  const reportUnavailable = (reason: string) => {
    if (unavailableReported) return;
    unavailableReported = true;
    w.onUnavailable?.(reason);
  };

  /* ---- wake-word recognizer (continuous; Chrome restarts ~every 60 s) ---- */
  const startRec = () => {
    if (!hasSR || rec) return;
    const Ctor = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    try {
      rec = new Ctor();
    } catch {
      return;
    }
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.lang = "en-GB";

    // A live session reports itself (start / results) — the watchdog below
    // uses this to tell a healthy-but-silent session from a dead one.
    rec.onstart = () => {
      lastActivityAt = performance.now();
    };
    rec.onresult = (e: any) => {
      lastActivityAt = performance.now();
      if (!enabled) return;
      // Fire on FINAL results only. Interim results are a race: a single
      // "Jarvis, what's the weather" can deliver "Jarvis" first (→ fire with
      // no command, enter listening, stop this watcher) and lose the rest.
      // A final result is a completed sentence, so the trailing command is
      // already attached when we extract it — single-utterance wake works.
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (!r || !r.isFinal) continue;
        const text: string = (r[0] || {}).transcript || "";
        if (text && WAKE_WORD_RE.test(text)) {
          fire("wake-word", extractWakeCommand(text));
          return;
        }
      }
    };

    rec.onerror = (e: any) => {
      const err = String(e?.error ?? "");
      if (/not-allowed|denied|service-not-allowed/i.test(err)) {
        // Mic permission denied — stop trying, claps may still work.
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
      // Chrome auto-stops continuous sessions; keep the standby alive.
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

  /* ---- clap detector (Web Audio, adaptive threshold) ---- */
  const clapSample = (s: ClapState) => {
    if (!enabled) return;
    s.analyser.getFloatTimeDomainData(s.data);
    let sum = 0;
    for (let i = 0; i < s.data.length; i++) sum += s.data[i] * s.data[i];
    const rms = Math.sqrt(sum / s.data.length);
    s.baseline = s.baseline * 0.99 + rms * 0.01; // slow ambient level
    const threshold = Math.max(CLAP_RMS_MIN, s.baseline * 4);

    if (s.armed && rms > threshold) {
      s.armed = false; // wait for decay before the next clap
      const now = performance.now();
      if (now - s.lastClapAt < CLAP_WINDOW_MS) {
        s.lastClapAt = 0;
        fire("claps", null);
      } else {
        s.lastClapAt = now;
      }
    } else if (!s.armed && rms < threshold * 0.45) {
      s.armed = true;
    }
  };

  const startClaps = async () => {
    if (claps || !navigator.mediaDevices?.getUserMedia) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
      const Ctor = (window.AudioContext || (window as any).webkitAudioContext);
      const ctx = new Ctor();
      void ctx.resume().catch(() => {}); // may be suspended until a gesture
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const state: ClapState = {
        ctx,
        analyser,
        stream,
        data: new Float32Array(analyser.fftSize),
        baseline: 0.001,
        armed: true,
        lastClapAt: 0,
        timer: window.setInterval(() => clapSample(state), 25),
      };
      claps = state;
    } catch {
      reportUnavailable("no microphone available for clap detection");
    }
  };

  const stopClaps = () => {
    if (!claps) return;
    window.clearInterval(claps.timer);
    try {
      claps.stream.getTracks().forEach((t) => t.stop());
    } catch {
      /* noop */
    }
    try {
      claps.ctx.close();
    } catch {
      /* noop */
    }
    claps = null;
  };

  const playWakeChime = () => {
    try {
      const Ctor = window.AudioContext || (window as any).webkitAudioContext;
      if (!chimeCtx) chimeCtx = new Ctor();
      const ctx = chimeCtx;
      if (ctx.state === "suspended") void ctx.resume();
      const t0 = ctx.currentTime + 0.02;
      ([
        [880, t0],
        [1318.5, t0 + 0.15],
      ] as [number, number][]).forEach(([freq, t]) => {
        const o = ctx.createOscillator();
        const g = ctx.createGain();
        o.type = "sine";
        o.frequency.value = freq;
        g.gain.setValueAtTime(0.0001, t);
        g.gain.exponentialRampToValueAtTime(0.15, t + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t + 0.2);
        o.connect(g);
        g.connect(ctx.destination);
        o.start(t);
        o.stop(t + 0.25);
      });
    } catch {
      /* audio unavailable — the wake still fires */
    }
  };

  // Keep-alive watchdog: Chrome occasionally ends a continuous session
  // WITHOUT firing onend (the session goes silently dead, standby is blind).
  // If we see no liveness signal for a while, force a clean restart so the
  // wake word is ALWAYS available — "wake up at any time".
  const WATCHDOG_MS = 20000;
  const startWatchdog = () => {
    if (watchdog !== null) return;
    watchdog = window.setInterval(() => {
      if (!enabled || stoppedByUser) return;
      if (recRestartTimer !== null) return; // a restart is already queued
      if (performance.now() - lastActivityAt > WATCHDOG_MS) {
        stopRecOnly();
        startRec();
      }
    }, WATCHDOG_MS);
  };
  const stopWatchdog = () => {
    if (watchdog !== null) {
      window.clearInterval(watchdog);
      watchdog = null;
    }
  };

  const w: WakeWatcher = {
    supported: hasSR,
    start() {
      enabled = true;
      stoppedByUser = false;
      unavailableReported = false;
      lastActivityAt = performance.now();
      startRec();
      startWatchdog();
      if (clapsAllowed) void startClaps();
    },
    setClapsEnabled(on: boolean) {
      clapsAllowed = on;
      if (!on) {
        stopClaps();
      } else if (enabled && !stoppedByUser) {
        void startClaps();
      }
    },
    stop() {
      enabled = false;
      stoppedByUser = true;
      stopRecOnly();
      stopWatchdog();
      stopClaps();
    },
    running: () => enabled,
    onWake: null,
    onUnavailable: null,
  };

  return w;
}
