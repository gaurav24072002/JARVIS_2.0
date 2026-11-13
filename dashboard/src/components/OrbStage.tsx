import { useEffect, useRef, useState } from "react";
import {
  JarvisOrb,
  type JarvisState,
  type JarvisStateTarget,
} from "jarvis-ai-web-animation";
import type { Phase } from "../types";
import type { MicMeter } from "../lib/mic";
import type { JarvisVoice } from "../lib/audio";

/* Custom moods the built-in set doesn't cover. */
const LISTENING: JarvisStateTarget = {
  energy: 1.4,
  rotationSpeed: 0.64,
  particleSpeed: 1.55,
  shellRadius: 1.1,
  ringSpread: 1.05,
  filamentOpacity: 0.72,
  coreScale: 1.12,
  bloom: 0.95,
};

const SPEAKING: JarvisStateTarget = {
  energy: 1.08,
  rotationSpeed: 0.5,
  particleSpeed: 0.95,
  shellRadius: 1.05,
  ringSpread: 0.96,
  filamentOpacity: 0.58,
  coreScale: 1.05,
  bloom: 0.82,
};

const PHASE_STATE: Record<Phase, JarvisState> = {
  idle: "idle",
  listening: LISTENING,
  thinking: "thinking",
  speaking: SPEAKING,
  success: "success",
  error: "alert",
};

const PHASE_LABEL: Record<Phase, { name: string; note: string }> = {
  idle: { name: "STANDBY", note: "Core responsive — click the orb or press SPACE to speak" },
  listening: { name: "LISTENING", note: "I am hearing you, sir" },
  thinking: { name: "PROCESSING", note: "Running the numbers" },
  speaking: { name: "RESPONDING", note: "Voice channel open" },
  success: { name: "COMPLETE", note: "Order executed" },
  error: { name: "FAULT", note: "Something refused to behave" },
};

interface OrbStageProps {
  phase: Phase;
  mic: MicMeter;
  voice: JarvisVoice;
  onOrbClick: () => void;
}

/**
 * The centre of the command center: the Jarvis orb, live and audio-reactive.
 *
 * The orb's scale follows whoever is sounding — YOUR voice via the mic meter
 * (idle/listening), or JARVIS's own voice via the TTS output meter — both
 * with fast attack / slow release, so it visibly swells with the volume of
 * what is being said. Its energy intensity is driven from the same level.
 */
export function OrbStage({ phase, mic, voice, onOrbClick }: OrbStageProps) {
  const boxRef = useRef<HTMLDivElement | null>(null);
  const [intensity, setIntensity] = useState<number | undefined>(undefined);

  const micDriven = phase === "idle" || phase === "listening";
  // Audio-reactive in every conversational phase (Jarvis's voice can start
  // during "thinking", when the first audio chunk lands mid-stream).
  const driven = phase !== "success" && phase !== "error";

  useEffect(() => {
    if (!driven) {
      if (boxRef.current) boxRef.current.style.transform = "scale(1)";
      setIntensity(undefined);
      return;
    }
    let raf = 0;
    let lastQ = -1;
    const loop = () => {
      // Both sources at once is possible (you interjecting while he talks) —
      // take the louder one so the orb always mirrors the room.
      const lv = Math.max(micDriven ? mic.level() : 0, voice.level());
      if (boxRef.current) {
        boxRef.current.style.transform = `scale(${(1 + lv * 0.34).toFixed(4)})`;
      }
      // Quantize so React only re-renders when the orb actually needs a
      // new energy target; the renderer eases toward it smoothly.
      const q = Math.round((0.72 + lv * 1.7) * 10) / 10;
      if (q !== lastQ) {
        lastQ = q;
        setIntensity(lv > 0.02 ? q : undefined);
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [driven, micDriven, mic, voice]);

  const label = PHASE_LABEL[phase];

  return (
    <div className="orb-stage">
      <div className="orb-backdrop" aria-hidden>
        <div className="orb-glow" />
        <div className="orb-ring r1" />
        <div className="orb-ring r2" />
        <div className="orb-ring r3" />
      </div>

      <button
        type="button"
        className="orb-hit"
        onClick={onOrbClick}
        aria-label="Toggle listening"
        title="Toggle listening"
      >
        <div className="orb-box" ref={boxRef}>
          <JarvisOrb
            size="hero"
            state={PHASE_STATE[phase]}
            palette="cyan"
            quality="auto"
            intensity={intensity}
            breathing={phase === "speaking"}
            breathingIntensity={1.1}
            interactive
            ariaLabel={`Jarvis orb — ${label.name}`}
          />
        </div>
      </button>

      <div className="phase-readout" aria-live="polite">
        <span className={`phase-dot ${phase}`} />
        <span className="phase-name">{label.name}</span>
        <span className="phase-note">{label.note}</span>
      </div>
    </div>
  );
}
