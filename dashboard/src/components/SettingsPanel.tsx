import { useRef } from "react";
import { GLYPHS, Icon } from "./Icon";
import type { JarvisSettings } from "../lib/settings";
import { useDraggable } from "../hooks/useDraggable";

interface SettingsPanelProps {
  open: boolean;
  settings: JarvisSettings;
  onChange: (patch: Partial<JarvisSettings>) => void;
  onClose: () => void;
}

const TOGGLES: { key: keyof JarvisSettings; label: string; hint: string }[] = [
  {
    key: "autoOpenActivity",
    label: "Auto-open activity flow",
    hint: "Show the step-by-step brain flow as it happens.",
  },
  {
    key: "autoOpenSearchResults",
    label: "Auto-open search results",
    hint: "Open the Live Search panel when sources arrive.",
  },
  {
    key: "thinkingSounds",
    label: "Thinking sounds",
    hint: "A soft cue while the brain is processing.",
  },
  {
    key: "voiceInterrupt",
    label: "Voice interrupt",
    hint: "Start speaking to cut JARVIS off mid-sentence.",
  },
  {
    key: "handsFreeWake",
    label: "Hands-free wake",
    hint: 'Say "Jarvis" or clap twice from standby.',
  },
];

/** Settings panel — the same five toggles (and storage key) as the classic
 *  frontend, so preferences carry over between the two pages. */
export function SettingsPanel({ open, settings, onChange, onClose }: SettingsPanelProps) {
  const shellRef = useRef<HTMLElement | null>(null);
  const drag = useDraggable(shellRef, "settings");

  if (!open) return null;

  return (
    <aside
      ref={shellRef}
      className={`side-panel settings-panel draggable ${drag.dragging ? "dragging" : ""}`}
      style={drag.style}
      role="region"
      aria-label="Settings"
    >
      <div
        className="side-panel-head"
        {...drag.handlers}
        onDoubleClick={drag.reset}
        title="Drag to move · double-click to reset position"
      >
        <h3 className="side-panel-title">
          <Icon d={GLYPHS.gear} size={14} />
          Settings
        </h3>
        <span className="side-panel-tools">
          <button type="button" className="side-panel-close" title="Reset position" aria-label="Reset settings panel position" onClick={drag.reset}>
            <Icon d={GLYPHS.home} size={13} />
          </button>
          <button
            type="button"
            className="side-panel-close"
            onClick={onClose}
            title="Close"
            aria-label="Close settings"
          >
            <Icon d={GLYPHS.x} size={13} />
          </button>
        </span>
      </div>
      <div className="settings-body">
        {TOGGLES.map((t) => (
          <label key={t.key} className="setting-row">
            <span className="setting-text">
              <b>{t.label}</b>
              <i>{t.hint}</i>
            </span>
            <span className={`toggle ${settings[t.key] ? "on" : ""}`}>
              <input
                type="checkbox"
                checked={settings[t.key]}
                onChange={(e) => onChange({ [t.key]: e.target.checked })}
              />
              <span className="toggle-knob" />
            </span>
          </label>
        ))}
      </div>
    </aside>
  );
}
