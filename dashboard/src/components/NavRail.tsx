import { NAV_ITEMS } from "../types";
import { Widget } from "./Widget";
import { SystemWidget } from "./SystemWidget";
import { GLYPHS, Icon } from "./Icon";
import { Waveform } from "./Waveform";
import { useSystemStats } from "../hooks/useSystemStats";
import type { MicMeter } from "../lib/mic";
import type { Phase } from "../types";

interface NavRailProps {
  activeId: string;
  onSelect: (id: string) => void;
  mic: MicMeter;
  phase: Phase;
  onSpeak: () => void;
  micError: string | null;
  online: boolean | null;
}

export function NavRail({ activeId, onSelect, mic, phase, onSpeak, micError, online }: NavRailProps) {
  const listening = phase === "listening";
  const { stats, simulated } = useSystemStats(online);

  return (
    <nav className="nav-rail">
      <div className="nav-scroll">
        <div className="nav-section">Command</div>
        {NAV_ITEMS.map((item) => {
          const active = item.id === activeId;
          return (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${active ? "active" : ""} ${item.online ? "" : "offline"}`}
              onClick={() => onSelect(item.id)}
              title={item.online ? item.label : `${item.label} — module offline`}
            >
              <span className="nav-icon">
                <Icon d={item.icon} size={17} strokeWidth={1.5} />
              </span>
              <span className="nav-label">{item.label}</span>
              {item.badge && <span className="nav-badge">{item.badge}</span>}
              {!item.online && <span className="nav-offline" title="Module offline" />}
            </button>
          );
        })}
      </div>

      <SystemWidget stats={stats} simulated={simulated} />

      <Widget
        title="Voice Status"
        icon={<Icon d={GLYPHS.mic} size={15} />}
        className="voice-panel"
        dragKey="voice"
        meta={
          <span className={`voice-state ${listening ? "live" : ""}`}>
            <span className="voice-dot" />
            {listening ? "LISTENING" : micError ? "NO MIC" : "ARMED"}
          </span>
        }
        bodyClassName="voice-body"
      >
        <div className="voice-wave">
          <Waveform mic={mic} width={168} height={34} />
        </div>
        <button type="button" className="speak-btn" onClick={onSpeak}>
          <Icon d={GLYPHS.mic} size={15} />
          {listening ? "Tap to stop" : "Tap to speak"}
        </button>
        {micError && <div className="voice-error">{micError}</div>}
      </Widget>
    </nav>
  );
}
