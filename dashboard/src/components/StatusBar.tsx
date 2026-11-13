import { GLYPHS, Icon } from "./Icon";
import type { Phase } from "../types";

interface StatusBarProps {
  phase: Phase;
  online: boolean | null;
  onTalk: () => void;
  onBriefing: () => void;
  handsFreeOn: boolean;
  wakeArmed: boolean;
  onToggleHandsFree: () => void;
}

export function StatusBar({
  phase,
  online,
  onTalk,
  onBriefing,
  handsFreeOn,
  wakeArmed,
  onToggleHandsFree,
}: StatusBarProps) {
  const talking = phase === "listening" || phase === "thinking" || phase === "speaking";

  return (
    <footer className="statusbar">
      <div className="chips">
        <div className="chip" title="Deployment">
          <Icon d={GLYPHS.pin} size={13} />
          <span className="chip-k">LOCATION</span>
          <span className="chip-v">Local Grid</span>
        </div>
        <div className="chip" title="Environment">
          <Icon d={GLYPHS.sun} size={13} />
          <span className="chip-k">WEATHER</span>
          <span className="chip-v">26°C · Clear</span>
        </div>
        <div className={`chip ${online === false ? "warn" : ""}`} title="Core link">
          <Icon d={GLYPHS.wifi} size={13} />
          <span className="chip-k">CORE LINK</span>
          <span className="chip-v">
            {online === true ? "Excellent" : online === false ? "Offline — demo" : "Checking…"}
          </span>
        </div>
        <button
          type="button"
          className={`chip ${handsFreeOn ? "" : "warn"}`}
          onClick={onToggleHandsFree}
          title='Hands-free wake — say "Jarvis" / "wake up Jarvis" or clap twice. Click to toggle.'
        >
          <Icon d={GLYPHS.power} size={13} />
          <span className="chip-k">HANDS-FREE</span>
          <span className="chip-v">
            {handsFreeOn ? (wakeArmed ? "Standby — wake word armed" : "On — continuous") : "Off"}
          </span>
        </button>
      </div>

      <button
        type="button"
        className={`talk-capsule ${talking ? "talking" : ""}`}
        onClick={onTalk}
        title="Toggle listening"
      >
        <span className="talk-bar" aria-hidden />
        <span className="talk-text">
          <b>TALK TO JARVIS</b>
          <i>
            {phase === "listening"
              ? "I am listening…"
              : phase === "thinking"
                ? "Processing, sir…"
                : phase === "speaking"
                  ? "Responding…"
                  : "I am listening…"}
          </i>
        </span>
        <span className="talk-bar right" aria-hidden />
      </button>

      <button type="button" className="briefing-btn" onClick={onBriefing}>
        <Icon d={GLYPHS.zap} size={14} />
        Executive Briefing
      </button>
    </footer>
  );
}
