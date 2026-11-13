import { createRoot } from "react-dom/client";
import { useEffect, useRef } from "react";
import "./theme.css";
import { useDraggable } from "./hooks/useDraggable";

function measure(el: HTMLElement, pos: { x: number; y: number }) {
  const r = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  return (
    `W=${window.innerWidth}x${window.innerHeight} ` +
    `offT=${el.offsetTop} offL=${el.offsetLeft} offW=${el.offsetWidth} offH=${el.offsetHeight} ` +
    `rT=${r.top.toFixed(1)} rB=${r.bottom.toFixed(1)} rH=${r.height.toFixed(1)} ` +
    `cssR=${cs.right} cssB=${cs.bottom} cssH=${cs.height} ` +
    `pos=${JSON.stringify(pos)} T=${el.style.transform}`
  );
}

function Shell() {
  const ref = useRef<HTMLDivElement | null>(null);
  const drag = useDraggable(ref, "conversation");

  // Sample repeatedly; the last sample wins so it lands AFTER the
  // hook's clamp effect + its re-render.
  useEffect(() => {
    const iv = window.setInterval(() => {
      if (ref.current) document.title = measure(ref.current, drag.pos);
    }, 50);
    return () => window.clearInterval(iv);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drag.pos]);

  return (
    <div ref={ref} className={`chat-widget open ${drag.dragging ? "dragging" : ""}`} style={drag.style}>
      <div className="widget-head" style={{ height: 40, display: "grid", placeItems: "center" }}>Conversation</div>
      <div style={{ flex: 1 }}>body</div>
    </div>
  );
}

const stage = document.getElementById("stage")!;
createRoot(stage).render(<Shell />);
