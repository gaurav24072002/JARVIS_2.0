import { useEffect, useState } from "react";
import { demoStats, fetchSystemStats, type SystemStats } from "../lib/system";

const POLL_MS = 3000;

/**
 * Live host telemetry. Polls the core while it's online; otherwise (or on a
 * failed poll, as a graceful fallback) falls back to simulated readings so
 * the widget is never empty.
 */
export function useSystemStats(online: boolean | null) {
  const [stats, setStats] = useState<SystemStats | null>(null);
  const simulated = online !== true;

  useEffect(() => {
    let alive = true;
    const tick = async () => {
      let next: SystemStats | null = null;
      if (online === true) next = await fetchSystemStats();
      if (!alive) return;
      if (next) {
        setStats(next);
      } else {
        // Offline, or a failed poll: keep the last real reading briefly,
        // otherwise run the synthetic host.
        setStats((prev) => prev ?? demoStats(performance.now()));
        if (online !== true) setStats(demoStats(performance.now()));
      }
    };
    void tick();
    const id = window.setInterval(() => void tick(), POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [online]);

  return { stats, simulated };
}
