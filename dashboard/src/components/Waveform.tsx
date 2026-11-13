import { useEffect, useRef } from "react";
import type { MicMeter } from "../lib/mic";

interface WaveformProps {
  mic: MicMeter;
  width?: number;
  height?: number;
}

/**
 * Small live waveform of the mic signal (mirrored time-domain).
 * Falls back to a decorative swell driven by the smoothed level when there is
 * no real signal (synthetic ?pulse=1 mode, or before the mic starts).
 */
export function Waveform({ mic, width = 150, height = 30 }: WaveformProps) {
  const ref = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);

    let raf = 0;
    let t = 0;
    const draw = () => {
      t += 16;
      ctx.clearRect(0, 0, width, height);
      const mid = height / 2;
      const buf = mic.waveform();
      const level = mic.level();

      ctx.strokeStyle = "rgba(56, 244, 255, 0.9)";
      ctx.lineWidth = 1.4;
      ctx.lineCap = "round";
      ctx.beginPath();

      if (buf && buf.length > 1) {
        const step = Math.max(1, Math.floor(buf.length / (width * 2)));
        const n = Math.floor(width / 2);
        for (let i = 0; i <= n; i++) {
          const v = buf[i * step] ?? 0;
          const x = (i / n) * (width / 2);
          const y = mid + v * (height * 0.46);
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
          // mirror
          ctx.lineTo(x, mid - v * (height * 0.46));
        }
      } else {
        // decorative: sine swell following the smoothed level
        const amp = 2 + level * (height * 0.42);
        for (let i = 0; i <= width; i++) {
          const x = i;
          const y = mid + Math.sin(i * 0.22 + t / 240) * amp * Math.sin(i / width * Math.PI);
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
      }
      ctx.stroke();

      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [mic, width, height]);

  return (
    <canvas
      ref={ref}
      className="waveform"
      style={{ width, height }}
      aria-hidden
    />
  );
}
