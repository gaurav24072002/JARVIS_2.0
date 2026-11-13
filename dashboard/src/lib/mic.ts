/**
 * MicMeter — live microphone level meter.
 *
 * Owns the MediaStream + AnalyserNode and exposes a frame-accurate,
 * smoothing-ready level (0..1) for rAF consumers (the orb's audio-reactive
 * scale, the voice-status waveform). It never touches React state, so it can
 * be read from any animation loop without re-renders.
 *
 * `?pulse=1` in the URL switches to a synthetic level source — handy for
 * demos/screenshots on machines without a usable mic.
 */
export interface MicMeter {
  /** Request mic access (or the synthetic source). Resolves when ready. */
  start(): Promise<void>;
  /** Release the mic stream. */
  stop(): void;
  /** Smoothed level 0..1 (fast attack, slow release). */
  level(): number;
  /** Raw time-domain samples for waveform rendering (Float32Array). */
  waveform(): Float32Array;
  /** True when a real microphone is driving the level. */
  live(): boolean;
  readonly error: string | null;
}

const PULSE = /(\?|&)pulse=1/.test(
  typeof location !== "undefined" ? location.search : "",
);

export function createMicMeter(): MicMeter {
  let ctx: AudioContext | null = null;
  let analyser: AnalyserNode | null = null;
  let stream: MediaStream | null = null;
  let buf: Float32Array = new Float32Array(0);
  let started = false;
  let level = 0;
  let err: string | null = null;

  // Autoplay policy: a suspended AudioContext reads no samples, so the meter
  // (and any gesture that lands later) must resume it on the first click.
  window.addEventListener(
    "pointerdown",
    () => {
      if (ctx && ctx.state === "suspended") void ctx.resume().catch(() => {});
    },
    { passive: true },
  );

  const read = () => {
    if (!analyser) return;
    if (buf.length !== analyser.fftSize) buf = new Float32Array(analyser.fftSize);
    analyser.getFloatTimeDomainData(buf as Float32Array<ArrayBuffer>);
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    const rms = Math.sqrt(sum / buf.length);
    // Speech RMS on a laptop mic typically sits around 0.02–0.3.
    const target = Math.min(1, Math.max(0, (rms - 0.008) * 7));
    // Fast attack (0.55), slow release (0.10) → punchy but no jitter.
    level = target > level ? level + (target - level) * 0.55 : level + (target - level) * 0.10;
  };

  const synthetic = (t: number) => {
    // Two slow sines + a whisper of noise = a convincing "someone is talking" curve.
    const s =
      0.32 +
      0.3 * Math.sin(t / 620) * Math.sin(t / 233) +
      0.12 * Math.sin(t / 97) +
      (Math.random() - 0.5) * 0.05;
    const target = Math.min(1, Math.max(0, s));
    level = target > level ? level + (target - level) * 0.5 : level + (target - level) * 0.12;
  };

  return {
    async start() {
      if (started) return;
      started = true;
      if (PULSE) {
        // synthetic mode — no AudioContext needed
        const loop = (t: number) => { synthetic(t); requestAnimationFrame(loop); };
        requestAnimationFrame(loop);
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        });
        ctx = new AudioContext();
        const src = ctx.createMediaStreamSource(stream);
        analyser = ctx.createAnalyser();
        analyser.fftSize = 2048;
        analyser.smoothingTimeConstant = 0.55;
        src.connect(analyser);
        const loop = () => { read(); requestAnimationFrame(loop); };
        requestAnimationFrame(loop);
      } catch (e) {
        started = false;
        err = e instanceof Error ? e.message : String(e);
        throw new Error("Microphone unavailable: " + err);
      }
    },
    stop() {
      stream?.getTracks().forEach((t) => t.stop());
      stream = null;
      ctx?.close().catch(() => {});
      ctx = null;
      analyser = null;
      level = 0;
      started = false;
    },
    level: () => level,
    waveform: () => buf,
    live: () => !!analyser,
    get error() { return err; },
  } as MicMeter;
}
