/**
 * JarvisVoice — gapless TTS playback, ported from the classic JARVIS
 * frontend's TTSPlayer (frontend/script.js), where it replaced the old
 * per-sentence <audio> reload (each reload left a 200–500 ms audible gap).
 *
 * Sentences arrive one by one as base64 MP3 chunks while the LLM is still
 * streaming. A MediaSource + SourceBuffer streams the MP3 into ONE audio
 * element: playback starts as soon as the FIRST chunk lands and continues
 * gapless, the way a human (or a machine) talks. Browsers without MSE fall
 * back to the old per-chunk behavior.
 *
 * Contract (mirrors the classic frontend's TTSPlayer, script.js:117):
 *   enqueue(b64)            — a sentence of audio arrived (any time)
 *   finish()                — the server has sent ALL audio for this turn
 *   stop()                  — interrupt; ALWAYS fires onPlaybackComplete, so
 *                             a turn can never be left unsettled
 *   onPlaybackComplete      — fires EXACTLY ONCE per turn, when the last
 *                             sentence ends (or on stop())
 */
export interface JarvisVoice {
  /** Master switch — when false, enqueue() is a no-op. */
  enabled: boolean;
  enqueue(base64: string): void;
  /** Called by the app when the stream's `done` event arrives. */
  finish(): void;
  /** Stop playback and fire the completion callback (classic-frontend parity). */
  stop(): void;
  /** Clear the `stopped` latch so the next turn can play. */
  reset(): void;
  /** Prime audio inside a user gesture so later play() is allowed. */
  unlock(): void;
  /** True while at least one sentence is queued or playing. */
  active(): boolean;
  /**
   * Smoothed output level 0..1 of the CURRENT voice (fast attack, slow
   * release). Drives the orb's audio-reactive scale while Jarvis speaks —
   * the same reactive behavior the mic meter gives while the user speaks.
   * Returns 0 when nothing is playing (or the meter tap is unavailable).
   */
  level(): number;
  onPlaybackComplete: (() => void) | null;
}

function b64ToBytes(b64: string) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

function supportsMSE(): boolean {
  return (
    typeof MediaSource !== "undefined" &&
    !!MediaSource.isTypeSupported &&
    MediaSource.isTypeSupported("audio/mp3")
  );
}

/* ---- Output level meter (drives the orb while Jarvis speaks) ----
 * Each audio element is tapped into ONE shared AnalyserNode. The tap is only
 * made when the AudioContext is actually RUNNING: a suspended context would
 * mute the element (MediaElementSource routes ALL of its output through
 * WebAudio), so if we can't guarantee running state the element stays on the
 * default output path and level() simply reports 0. */
interface VoiceMeter {
  ctx: AudioContext;
  analyser: AnalyserNode;
  buf: Float32Array;
  level: number;
}
const meter: VoiceMeter = {
  ctx: null as unknown as AudioContext,
  analyser: null as unknown as AnalyserNode,
  buf: new Float32Array(0),
  level: 0,
};
let meterReady = false;

function ensureMeter() {
  if (meterReady) return;
  try {
    const Ctor = window.AudioContext || (window as any).webkitAudioContext;
    const ctx: AudioContext = new Ctor();
    void ctx.resume().catch(() => {});
    // Autoplay policy: if not running yet, any later pointerdown resumes.
    window.addEventListener(
      "pointerdown",
      () => {
        if (ctx.state === "suspended") void ctx.resume().catch(() => {});
      },
      { passive: true },
    );
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    analyser.smoothingTimeConstant = 0.5;
    meter.ctx = ctx;
    meter.analyser = analyser;
    meterReady = true;
  } catch {
    meterReady = false; // no WebAudio — the meter stays dark, audio is fine
  }
}

function tapElement(audioEl: HTMLAudioElement): void {
  if (!meterReady) return;
  if (meter.ctx.state !== "running") return; // never risk muting the voice
  try {
    const src = meter.ctx.createMediaElementSource(audioEl);
    src.connect(meter.analyser);
    meter.analyser.connect(meter.ctx.destination);
  } catch {
    /* element already tapped or unsupported — audio still plays direct */
  }
}

export function createJarvisVoice(): JarvisVoice {
  let stopped = false;
  let playing = false;
  let queue: string[] = [];
  let audio: HTMLAudioElement | null = null;
  let ms: MediaSource | null = null;
  let sb: SourceBuffer | null = null;
  let legacy = false;
  let loopId = 0;
  let playbackStarted = false;
  let doneFired = false;
  let pendingFinish = false;
  let onSourceOpen: (() => void) | null = null;
  let onEnded: (() => void) | null = null;
  // The browser refused play() (autoplay policy). Audio is dead for this
  // turn, but the turn must still settle — never hang on an 'ended' event
  // that will never come. Cleared again by reset().
  let playBlocked = false;

  const q: JarvisVoice = {
    enabled: true,
    enqueue(base64) {
      if (!q.enabled || stopped || playBlocked) return;
      if (!base64) return;
      start();
      if (legacy) {
        queue.push(base64);
        if (!playing) void legacyLoop();
        return;
      }
      queue.push(base64);
      pump();
      ensurePlaying();
    },
    finish() {
      if (stopped) return;
      if (legacy) return; // legacy loop ends on its own
      if (!playbackStarted) {
        done();
        return;
      }
      if (sb) finishSource();
      else pendingFinish = true; // sourceopen hasn't fired yet
    },
    stop() {
      // Classic-frontend parity (TTSPlayer.stop, script.js:252): stopping
      // ALWAYS fires the completion callback, so whatever turn is pending is
      // guaranteed to settle. A "quiet" stop that skipped the callback could
      // leave the app's busy-latch set forever (dead UI, dead wake word).
      stopped = true;
      loopId += 1; // kill any in-flight legacy loop
      doneFired = true; // suppress stale 'ended' handlers
      queue = [];
      try {
        audio?.pause();
      } catch {
        /* noop */
      }
      try {
        if (ms && ms.readyState === "open") ms.endOfStream();
      } catch {
        /* noop */
      }
      playing = false;
      fireComplete();
    },
    reset() {
      q.stop();
      stopped = false;
      doneFired = false;
      playBlocked = false; // a fresh turn may try play() again
    },
    unlock() {
      // Prime audio inside a user gesture so the later play() is allowed.
      try {
        const Ctor = window.AudioContext || (window as any).webkitAudioContext;
        const ctx = new Ctor();
        const g = ctx.createGain();
        g.gain.value = 0;
        const o = ctx.createOscillator();
        o.connect(g);
        g.connect(ctx.destination);
        o.start(0);
        o.stop(ctx.currentTime + 0.001);
        setTimeout(() => ctx.close(), 200);
      } catch {
        /* noop */
      }
      try {
        if (supportsMSE()) {
          start();
          if (audio) {
            const p = audio.play();
            if (p) p.catch(() => {});
          }
        }
      } catch {
        /* noop */
      }
    },
    active() {
      return queue.length > 0 || (playing && !!audio);
    },
    level() {
      if (!meterReady) return 0;
      const a = meter.analyser;
      if (a.getFloatTimeDomainData) {
        if (meter.buf.length !== a.fftSize) meter.buf = new Float32Array(a.fftSize);
        a.getFloatTimeDomainData(meter.buf as Float32Array<ArrayBuffer>);
        let sum = 0;
        for (let i = 0; i < meter.buf.length; i++) sum += meter.buf[i] * meter.buf[i];
        const rms = Math.sqrt(sum / meter.buf.length);
        // TTS RMS on a laptop speaker sits around 0.02–0.35 — map like MicMeter.
        const target = Math.min(1, Math.max(0, (rms - 0.008) * 7));
        meter.level =
          target > meter.level
            ? meter.level + (target - meter.level) * 0.55
            : meter.level + (target - meter.level) * 0.1;
      }
      return meter.level;
    },
    onPlaybackComplete: null,
  };

  function start() {
    if (audio) return;
    legacy = !supportsMSE();
    audio = new Audio();
    audio.preload = "auto";
    ensureMeter();
    tapElement(audio);
    if (legacy) return;
    ms = new MediaSource();
    onSourceOpen = () => {
      sb = ms!.addSourceBuffer("audio/mp3");
      sb.addEventListener("updateend", () => pump());
      pump();
      if (pendingFinish) finishSource();
    };
    ms.addEventListener("sourceopen", onSourceOpen);
    audio.src = URL.createObjectURL(ms);
    onEnded = () => done();
    audio.addEventListener("ended", onEnded);
    audio.addEventListener("error", onEnded);
  }

  function pump() {
    if (legacy || !sb || sb.updating || queue.length === 0) return;
    const b64 = queue.shift();
    if (!b64) return;
    try {
      sb.appendBuffer(b64ToBytes(b64).buffer);
    } catch (e) {
      console.warn("TTS append failed:", e);
    }
  }

  function ensurePlaying() {
    if (playbackStarted || playBlocked) return;
    playbackStarted = true;
    playing = true;
    if (audio) {
      const p = audio.play();
      if (p)
        p.catch(() => {
          // Autoplay policy refused the element. Playback will never start
          // and no 'ended' event will ever arrive, so settle the turn clean:
          // text is already on screen, audio is sacrificed, the app moves on.
          playBlocked = true;
          playing = false;
          playbackStarted = false;
          done();
        });
    }
  }

  function finishSource() {
    if (!ms) return;
    const end = () => {
      try {
        if (ms && ms.readyState === "open") ms.endOfStream();
      } catch {
        /* noop */
      }
    };
    if (sb && !sb.updating) end();
    else if (sb) sb.addEventListener("updateend", end, { once: true });
  }

  function fireComplete() {
    if (typeof q.onPlaybackComplete === "function") q.onPlaybackComplete();
  }

  function done() {
    if (doneFired) return;
    doneFired = true;
    playing = false;
    queue = [];
    teardownMedia();
    fireComplete();
  }

  function teardownMedia() {
    try {
      if (ms && ms.readyState === "open") ms.endOfStream();
    } catch {
      /* noop */
    }
    if (onSourceOpen && ms) {
      try {
        ms.removeEventListener("sourceopen", onSourceOpen);
      } catch {
        /* noop */
      }
    }
    ms = null;
    sb = null;
    pendingFinish = false;
    if (audio) {
      if (onEnded) {
        try {
          audio.removeEventListener("ended", onEnded);
        } catch {
          /* noop */
        }
        try {
          audio.removeEventListener("error", onEnded);
        } catch {
          /* noop */
        }
      }
      try {
        audio.pause();
      } catch {
        /* noop */
      }
      try {
        audio.removeAttribute("src");
        audio.load();
      } catch {
        /* noop */
      }
      audio = null;
    }
    playbackStarted = false;
  }

  /* ---- Legacy fallback (no MediaSource): old per-chunk data:URL behavior ---- */
  async function legacyLoop() {
    if (playing) return;
    playing = true;
    loopId += 1;
    const myId = loopId;
    while (queue.length > 0) {
      if (stopped || myId !== loopId) break;
      const b64 = queue.shift();
      if (!b64) break;
      try {
        await playB64(b64);
      } catch (e) {
        console.warn("TTS segment error:", e);
      }
    }
    if (myId !== loopId) {
      playing = false;
      return;
    }
    playing = false;
    if (audio) {
      try {
        audio.pause();
      } catch {
        /* noop */
      }
    }
    fireComplete();
  }

  function playB64(b64: string): Promise<void> {
    return new Promise((resolve) => {
      if (!audio) {
        resolve();
        return;
      }
      audio.src = `data:audio/mp3;base64,${b64}`;
      const finishOnce = () => {
        audio!.onended = null;
        audio!.onerror = null;
        resolve();
      };
      audio.onended = finishOnce;
      audio.onerror = finishOnce;
      const p = audio.play();
      if (p) p.catch(finishOnce);
    });
  }

  return q;
}
