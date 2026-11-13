import { GLYPHS, Icon } from "./Icon";
import { Widget } from "./Widget";
import type { SystemStats } from "../lib/system";

function fmtBytes(b: number, perSec = false): string {
  const units = perSec
    ? ["B/s", "KiB/s", "MiB/s", "GiB/s"]
    : ["B", "KiB", "MiB", "GiB", "TiB"];
  let v = b;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v >= 100 || i === 0 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
}

function fmtUptime(s: number): string {
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function tone(p: number): string {
  if (p >= 95) return "bad";
  if (p >= 85) return "warn";
  return "";
}

interface SystemWidgetProps {
  stats: SystemStats | null;
  simulated: boolean;
}

/**
 * System — live host telemetry (CPU, memory, GPU, disk, temps, net, uptime).
 * Polls the core every few seconds; shows a simulated host when the core is
 * offline. Draggable like every other widget.
 */
export function SystemWidget({ stats, simulated }: SystemWidgetProps) {
  const rows = stats
    ? [
        { k: "CPU", pct: stats.cpu.percent, sub: `${stats.host.cores} threads` },
        { k: "MEM", pct: stats.memory.percent, sub: `${fmtBytes(stats.memory.total)} total` },
        ...(stats.gpu
          ? [{ k: "GPU", pct: stats.gpu.utilization, sub: `${stats.gpu.mem_used} / ${stats.gpu.mem_total} MiB` }]
          : []),
        { k: "DISK", pct: stats.disk.percent, sub: `${fmtBytes(stats.disk.free)} free` },
      ]
    : [];

  return (
    <Widget
      title="System"
      dragKey="system"
      icon={<Icon d={GLYPHS.zap} size={15} />}
      meta={
        <span className={`voice-state ${simulated ? "" : "live"}`} title={simulated ? "Simulated telemetry — core offline" : "Live telemetry from the core"}>
          <span className="voice-dot" />
          {simulated ? "SIM" : "LIVE"}
        </span>
      }
      bodyClassName="sys-body"
    >
      {stats ? (
        <>
          {rows.map((r) => (
            <div className="sys-row" key={r.k}>
              <span className="sys-k">{r.k}</span>
              <div className={`sys-bar ${tone(r.pct)}`} title={r.sub}>
                <i style={{ width: `${Math.min(100, Math.max(0, r.pct))}%` }} />
              </div>
              <span className="sys-v">{Math.round(r.pct)}%</span>
            </div>
          ))}
          <div className="sys-grid">
            <span title="CPU temperature">
              TEMP<b>{stats.temps.cpu != null ? `${Math.round(stats.temps.cpu)}°C` : "—"}</b>
            </span>
            {stats.gpu && (
              <span title="GPU temperature">
                GPU<b>{stats.gpu.temp}°C</b>
              </span>
            )}
            {stats.net && (
              <>
                <span title="Network down">
                  ↓<b>{fmtBytes(stats.net.down, true)}</b>
                </span>
                <span title="Network up">
                  ↑<b>{fmtBytes(stats.net.up, true)}</b>
                </span>
              </>
            )}
            <span title="Host uptime">
              UP<b>{fmtUptime(stats.host.uptime_s)}</b>
            </span>
            {stats.battery && (
              <span title="Battery">
                BAT<b>{Math.round(stats.battery.percent)}%</b>
              </span>
            )}
          </div>
        </>
      ) : (
        <div className="sys-pending">Awaiting telemetry, sir…</div>
      )}
    </Widget>
  );
}
