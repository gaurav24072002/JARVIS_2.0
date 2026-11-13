import { useEffect, useState } from "react";
import { GLYPHS, Icon } from "./Icon";

interface TopBarProps {
  online: boolean | null;
  phase: string;
  settingsOpen: boolean;
  onSettings: () => void;
  activityOpen: boolean;
  onActivity: () => void;
  hasActivity: boolean;
  searchOpen: boolean;
  onSearch: () => void;
  hasSearch: boolean;
  onNewChat: () => void;
}

function useClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return now;
}

const pad = (n: number) => String(n).padStart(2, "0");

export function TopBar({
  online,
  phase,
  settingsOpen,
  onSettings,
  activityOpen,
  onActivity,
  hasActivity,
  searchOpen,
  onSearch,
  hasSearch,
  onNewChat,
}: TopBarProps) {
  const now = useClock();
  const date = now.toLocaleDateString("en-GB", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  const time = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;

  const sysState =
    online === true ? { text: "OPTIMAL", tone: "ok" }
    : online === false ? { text: "SIMULATION", tone: "warn" }
    : { text: "BOOTING", tone: "pending" };

  return (
    <header className="topbar">
      <div className="brand">
        <div className="brand-mark" aria-hidden>
          <span className="brand-ring" />
          <span className="brand-core" />
        </div>
        <div className="brand-text">
          <span className="brand-name">J.A.R.V.I.S</span>
          <span className="brand-sub">COMMAND CENTER</span>
        </div>
      </div>

      <div className="sys-block">
        <div className={`sys-status ${sysState.tone}`}>
          <span className="sys-dot" />
          SYSTEM STATUS <b>{sysState.text}</b>
        </div>
        <div className="sys-clock">
          <span className="sys-date">{date}</span>
          <span className="sys-time">{time}</span>
        </div>
      </div>

      <div className="top-actions">
        <div className="search">
          <Icon d={GLYPHS.search} size={14} />
          <input
            placeholder={hasSearch ? "Live search open — view results" : "Search…"}
            aria-label="Search"
            onClick={() => {
              if (hasSearch) onSearch();
            }}
          />
        </div>
        <button type="button" className="icon-btn" title="New chat" onClick={onNewChat}>
          <Icon d={GLYPHS.plus} size={16} />
        </button>
        <button
          type="button"
          className={`icon-btn ${activityOpen ? "active" : ""}`}
          title="Activity flow"
          onClick={onActivity}
          disabled={!hasActivity}
        >
          <Icon d={GLYPHS.list} size={16} />
        </button>
        <button
          type="button"
          className={`icon-btn ${searchOpen ? "active" : ""}`}
          title="Live search results"
          onClick={onSearch}
          disabled={!hasSearch}
        >
          <Icon d={GLYPHS.search} size={16} />
        </button>
        <button
          type="button"
          className={`icon-btn ${settingsOpen ? "active" : ""}`}
          title="Settings"
          onClick={onSettings}
        >
          <Icon d={GLYPHS.gear} size={16} />
        </button>
        <div className="operator" title={`Session: ${phase}`}>
          <span className="operator-avatar"><Icon d={GLYPHS.user} size={15} /></span>
          <span className="operator-text">
            <b>Operator</b>
            <i>Commander</i>
          </span>
        </div>
      </div>
    </header>
  );
}
