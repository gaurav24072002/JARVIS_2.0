import { API_BASE } from "./jarvis";

export interface SystemStats {
  host: {
    hostname: string;
    system: string;
    release: string;
    cpu_model: string;
    cores: number;
    uptime_s: number;
  };
  cpu: { percent: number; per_core: number[]; load: number[] };
  memory: { percent: number; total: number; used: number; available: number };
  gpu: {
    name: string;
    utilization: number;
    mem_used: number;
    mem_total: number;
    temp: number;
    power_w: number | null;
  } | null;
  temps: { cpu?: number };
  disk: { percent: number; total: number; used: number; free: number };
  net: { down: number; up: number } | null;
  battery: { percent: number; plugged: boolean } | null;
}

/** One poll of the core's /system/stats endpoint. null when unreachable. */
export async function fetchSystemStats(timeoutMs = 2500): Promise<SystemStats | null> {
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), timeoutMs);
    const res = await fetch(`${API_BASE}/system/stats`, { signal: ctl.signal });
    clearTimeout(t);
    if (!res.ok) return null;
    return (await res.json()) as SystemStats;
  } catch {
    return null;
  }
}

/** A convincing synthetic host for demo mode (core offline). */
export function demoStats(t: number): SystemStats {
  const s = (base: number, amp: number) => base + amp * Math.sin(t / 1900);
  const total = 48_000_000_000;
  const pct = (p: number) => Math.round(Math.max(1, Math.min(99, p)));
  return {
    host: {
      hostname: "simulated-host",
      system: "Linux",
      release: "6.8.0",
      cpu_model: "Simulated Core",
      cores: 36,
      uptime_s: 3 * 86400 + 4 * 3600 + 12 * 60 + (t / 1000) % 60,
    },
    cpu: { percent: pct(s(38, 17)), per_core: [], load: [1.2, 1.1, 1.0] },
    memory: { percent: pct(s(58, 5)), total, used: (total * s(58, 5)) / 100, available: total - (total * s(58, 5)) / 100 },
    gpu: {
      name: "Simulated GPU",
      utilization: pct(s(14, 10)),
      mem_used: 4612,
      mem_total: 24576,
      temp: Math.round(s(48, 3)),
      power_w: Math.round(s(46, 8)),
    },
    temps: { cpu: Math.round(s(52, 4)) },
    disk: { percent: 61, total: 1_000_000_000_000, used: 610_000_000_000, free: 390_000_000_000 },
    net: { down: 2.3e6 * (0.5 + 0.5 * Math.sin(t / 700)), up: 9.5e4 * (0.5 + 0.5 * Math.cos(t / 900)) },
    battery: null,
  };
}
