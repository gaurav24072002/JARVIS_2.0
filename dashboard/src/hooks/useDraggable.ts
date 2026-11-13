import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from "react";

/** Keep widgets this far inside the viewport when dragged. */
const EDGE = 14;

interface DragBounds {
  id: number;
  px: number;
  py: number;
  bx: number;
  by: number;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

function readPos(key: string): { x: number; y: number } {
  try {
    const raw = localStorage.getItem(`jarvis-widget-pos:${key}`);
    if (raw) {
      const p = JSON.parse(raw) as { x?: number; y?: number };
      if (typeof p.x === "number" && typeof p.y === "number" && isFinite(p.x) && isFinite(p.y)) {
        return { x: p.x, y: p.y };
      }
    }
  } catch {
    /* corrupted slot — start fresh */
  }
  return { x: 0, y: 0 };
}

export interface Draggable {
  /** Inline style for the shell (translate by the stored offset). */
  style: { transform: string };
  /** Spread onto the drag handle (header). */
  handlers: {
    onPointerDown: (e: ReactPointerEvent<HTMLElement>) => void;
    onPointerMove: (e: ReactPointerEvent<HTMLElement>) => void;
    onPointerUp: (e: ReactPointerEvent<HTMLElement>) => void;
    onPointerCancel: (e: ReactPointerEvent<HTMLElement>) => void;
  };
  /** True while a drag is in flight (for the .dragging style). */
  dragging: boolean;
  /** Current offset from the natural position. */
  pos: { x: number; y: number };
  /** Snap back to the natural position and clear the saved slot. */
  reset: () => void;
}

/**
 * useDraggable — grab the header, move the panel anywhere on the deck.
 *
 * The offset is persisted per `key` (`jarvis-widget-pos:<key>`), clamped so
 * the panel stays in the viewport, and can be cleared with `reset()`
 * (double-click on the header or the home button in the header).
 *
 * Pass `key = undefined` for a no-op drag (all handlers inert, pos at 0).
 */
export function useDraggable(
  shellRef: RefObject<HTMLElement | null>,
  key?: string,
): Draggable {
  const [pos, setPos] = useState(() => (key ? readPos(key) : { x: 0, y: 0 }));
  const [dragging, setDragging] = useState(false);
  const boundsRef = useRef<DragBounds | null>(null);
  const posRef = useRef(pos);
  posRef.current = pos;

  // A saved offset can become stale (window resized, different screen, a
  // drag that ended mid-throw): if it parks the panel off-viewport, clamp it
  // back in. Without this the panel is "stuck" somewhere unreachable.
  useEffect(() => {
    if (!key) return;
    const clamp = () => {
      const el = shellRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      // r already includes the current offset — solve for the allowed range.
      const minX = EDGE - (r.left - posRef.current.x);
      const maxX = window.innerWidth - EDGE - r.width - (r.left - posRef.current.x);
      const minY = EDGE - (r.top - posRef.current.y);
      const maxY = window.innerHeight - EDGE - r.height - (r.top - posRef.current.y);
      const next = {
        x: Math.min(maxX, Math.max(minX, posRef.current.x)),
        y: Math.min(maxY, Math.max(minY, posRef.current.y)),
      };
      if (next.x !== posRef.current.x || next.y !== posRef.current.y) setPos(next);
    };
    clamp();
    window.addEventListener("resize", clamp);
    return () => window.removeEventListener("resize", clamp);
  }, [key, shellRef]);

  const start = (e: ReactPointerEvent<HTMLElement>) => {
    if (!key) return;
    // Never steal drags from interactive controls.
    if ((e.target as HTMLElement).closest("button, input, a, select, textarea")) return;
    const el = shellRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    boundsRef.current = {
      id: e.pointerId,
      px: e.clientX,
      py: e.clientY,
      bx: posRef.current.x,
      by: posRef.current.y,
      minX: EDGE - r.left,
      maxX: window.innerWidth - EDGE - r.width - r.left,
      minY: EDGE - r.top,
      maxY: window.innerHeight - EDGE - r.height - r.top,
    };
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      /* capture unsupported — drag still works via bubbling */
    }
    setDragging(true);
  };

  const move = (e: ReactPointerEvent<HTMLElement>) => {
    const b = boundsRef.current;
    if (!b || e.pointerId !== b.id) return;
    setPos({
      x: Math.min(b.maxX, Math.max(b.minX, b.bx + e.clientX - b.px)),
      y: Math.min(b.maxY, Math.max(b.minY, b.by + e.clientY - b.py)),
    });
  };

  const end = (e: ReactPointerEvent<HTMLElement>) => {
    const b = boundsRef.current;
    if (!b || e.pointerId !== b.id) return;
    boundsRef.current = null;
    setDragging(false);
    if (key) {
      try {
        localStorage.setItem(`jarvis-widget-pos:${key}`, JSON.stringify(posRef.current));
      } catch {
        /* private mode — position just won't persist */
      }
    }
  };

  const reset = () => {
    if (!key) return;
    setPos({ x: 0, y: 0 });
    try {
      localStorage.removeItem(`jarvis-widget-pos:${key}`);
    } catch {
      /* ignore */
    }
  };

  return {
    style: { transform: `translate(${pos.x}px, ${pos.y}px)` },
    handlers: {
      onPointerDown: key ? start : () => {},
      onPointerMove: key ? move : () => {},
      onPointerUp: key ? end : () => {},
      onPointerCancel: key ? end : () => {},
    },
    dragging,
    pos,
    reset,
  };
}
