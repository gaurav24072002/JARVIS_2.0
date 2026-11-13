import { useEffect, useRef } from "react";
import type { JarvisActivity } from "../lib/jarvis";
import { GLYPHS, Icon } from "./Icon";
import { useDraggable } from "../hooks/useDraggable";

export interface ActivityEntry {
  id: string;
  step: number; // 0 = unnumbered (sub-step)
  label: string;
  detail: string;
  route: string; // '' | general | realtime | vision | task | chat
  sub: boolean;
}

const STEPS: Record<string, { step: number; label: string }> = {
  query_detected: { step: 1, label: "Query detected" },
  decision: { step: 2, label: "Primary Brain" },
  intent_classified: { step: 3, label: "Task Brain" },
  routing: { step: 4, label: "Route selected" },
  tasks_executing: { step: 0, label: "Executing tasks" },
  tasks_completed: { step: 0, label: "Tasks completed" },
  mcp_tool_selected: { step: 0, label: "MCP tool" },
  mcp_tool_executed: { step: 0, label: "Tool result" },
  mcp_tool_failed: { step: 0, label: "Tool error" },
  actions_emitted: { step: 0, label: "Actions sent" },
  vision_analyzing: { step: 0, label: "Analyzing image" },
  streaming_started: { step: 5, label: "Streaming response" },
  extracting_query: { step: 0, label: "Extracting query" },
  searching_web: { step: 0, label: "Searching web" },
  search_completed: { step: 0, label: "Search completed" },
  context_retrieved: { step: 0, label: "Context retrieved" },
  background_dispatched: { step: 0, label: "Background tasks" },
  first_chunk: { step: 6, label: "Core responded" },
};

const cap = (s?: string) => (s && s.length ? s.charAt(0).toUpperCase() + s.slice(1) : "?");
const timing = (ms?: number | null) =>
  ms != null ? ` (${ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`})` : "";

/** Ported verbatim in spirit from the classic frontend's appendActivity(). */
export function toActivityEntry(a: JarvisActivity, id: string): ActivityEntry {
  const stepInfo = STEPS[a.event] || { step: 0, label: a.event || "Activity" };
  let detail = "";
  let route = "";
  let sub = false;

  const routeOf = (r?: string) => {
    if (r === "general") route = "general";
    else if (r === "realtime") route = "realtime";
    else if (r === "vision" || r === "camera") route = "vision";
    else if (r === "task" || r === "mixed") route = "task";
    else if (r === "chat") route = "chat";
  };

  switch (a.event) {
    case "query_detected":
      detail = a.message || "";
      break;
    case "decision": {
      const cat = cap(a.query_type);
      detail = `${cat} — ${a.reasoning || ""}${timing(a.elapsed_ms)}`;
      routeOf(a.query_type);
      break;
    }
    case "intent_classified":
      detail = cap(a.intent);
      sub = true;
      route = "task";
      break;
    case "routing":
      detail = `→ ${cap(a.route)}`;
      routeOf(a.route);
      break;
    case "tasks_executing":
      detail = a.message || "Running tasks…";
      sub = true;
      route = "task";
      break;
    case "tasks_completed":
      detail = a.message || "Completed";
      sub = true;
      route = "task";
      break;
    case "actions_emitted":
      detail = a.message || "Actions sent";
      sub = true;
      break;
    case "mcp_tool_selected": {
      const who = a.server ? cap(a.server) : "MCP";
      detail = `${who} — ${a.intent || "tool"}${a.target ? ` (${a.target})` : ""}`;
      sub = true;
      route = "task";
      break;
    }
    case "mcp_tool_executed":
      detail = `${a.server || "mcp"}.${a.tool || "tool"}${a.target ? ` (${a.target})` : ""}${timing(a.elapsed_ms)}`;
      sub = true;
      route = "task";
      break;
    case "mcp_tool_failed":
      detail = `${a.server || "mcp"}.${a.tool || "tool"}: ${a.error || a.summary || "failed"}`;
      sub = true;
      route = "task";
      break;
    case "vision_analyzing":
      detail = a.message || "Analyzing image…";
      sub = true;
      route = "vision";
      break;
    case "streaming_started":
      detail = `Generating via ${cap(a.route)}`;
      routeOf(a.route);
      break;
    case "first_chunk":
      detail =
        a.elapsed_ms != null
          ? `Core responded in ${a.elapsed_ms < 1000 ? `${a.elapsed_ms} ms` : `${(a.elapsed_ms / 1000).toFixed(2)} s`}`
          : "Response started";
      routeOf(a.route);
      break;
    case "extracting_query":
      detail = a.message || "Parsing your question for search…";
      sub = true;
      break;
    case "searching_web":
      detail = a.message || (a.query ? `Query: “${a.query}”` : "Scanning Pulse…");
      sub = true;
      route = "realtime";
      break;
    case "search_completed":
      detail = a.message || "Search completed";
      sub = true;
      route = "realtime";
      break;
    case "context_retrieved":
      detail = a.message || "Knowledge base ready";
      sub = true;
      route = "general";
      break;
    default:
      detail = a.message || a.reasoning || "";
  }

  return { id, step: stepInfo.step, label: stepInfo.label, detail, route, sub };
}

interface ActivityFeedProps {
  open: boolean;
  entries: ActivityEntry[];
  placeholder: string | null; // e.g. "Processing…" while a turn is running
  onClose: () => void;
}

/** The "Activity" flow panel (classic frontend parity): step number, label,
 *  detail line, route-colored accent. */
export function ActivityFeed({ open, entries, placeholder, onClose }: ActivityFeedProps) {
  const listRef = useRef<HTMLDivElement | null>(null);
  const shellRef = useRef<HTMLElement | null>(null);
  const drag = useDraggable(shellRef, "activity");

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [entries, open, placeholder]);

  if (!open) return null;

  return (
    <aside
      ref={shellRef}
      className={`side-panel activity-panel draggable ${drag.dragging ? "dragging" : ""}`}
      style={drag.style}
      role="region"
      aria-label="Activity flow"
    >
      <div
        className="side-panel-head"
        {...drag.handlers}
        onDoubleClick={drag.reset}
        title="Drag to move · double-click to reset position"
      >
        <h3 className="side-panel-title">Activity</h3>
        <span className="side-panel-tools">
          <button type="button" className="side-panel-close" title="Reset position" aria-label="Reset activity panel position" onClick={drag.reset}>
            <Icon d={GLYPHS.home} size={13} />
          </button>
          <button type="button" className="side-panel-close" onClick={onClose} title="Close" aria-label="Close activity panel">
            <Icon d={GLYPHS.x} size={13} />
          </button>
        </span>
      </div>
      <div className="activity-list" ref={listRef}>
        {placeholder && entries.length === 0 && <div className="activity-empty">{placeholder}</div>}
        {!placeholder && entries.length === 0 && (
          <div className="activity-empty">Send a message to see the flow here.</div>
        )}
        {entries.map((e) => (
          <div
            key={e.id}
            className={`activity-item${e.sub ? " activity-sub" : ""}${e.route ? ` route-${e.route}` : ""}`}
          >
            <div className="activity-event">
              {e.step > 0 && <span className="activity-step">{e.step}</span>}
              {e.label}
            </div>
            {e.detail && <div className="activity-detail">{e.detail}</div>}
          </div>
        ))}
      </div>
    </aside>
  );
}
