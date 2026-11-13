import { useEffect, useRef } from "react";
import { fetchTask, taskViewerUrl } from "../lib/jarvis";
import type { BackgroundTaskItem } from "../types";
import { GLYPHS, Icon } from "./Icon";

interface TaskCardProps {
  task: BackgroundTaskItem;
  /** Push a status/error update up to the owning message. */
  onUpdate: (taskId: string, patch: Partial<BackgroundTaskItem>) => void;
  /** Toast hook (result ready / failed). */
  notify: (msg: string) => void;
}

function taskLabel(type?: string): string {
  if (type === "generate image") return "Image Generation";
  if (type === "content") return "Content Writing";
  return type ? type.charAt(0).toUpperCase() + type.slice(1) : "Background task";
}

/**
 * One background task (image / content generation), ported from the classic
 * frontend's bg-task cards: spinner while the core works, then "Open in new
 * tab" (the classic viewer at /app/viewer.html) or a failure note.
 * Polls GET /tasks/{id} every 1.5 s (max 120 polls — 3 min).
 */
export function TaskCard({ task, onUpdate, notify }: TaskCardProps) {
  const notifiedRef = useRef(false);

  useEffect(() => {
    if (task.status !== "running") return;
    let polls = 0;
    const maxPolls = 120;
    const timer = window.setInterval(async () => {
      polls += 1;
      if (polls > maxPolls) {
        window.clearInterval(timer);
        onUpdate(task.task_id, { status: "failed", error: "Timed out" });
        return;
      }
      const info = await fetchTask(task.task_id);
      if (!info) return; // transient — keep polling
      if (info.status === "completed") {
        window.clearInterval(timer);
        onUpdate(task.task_id, { status: "completed" });
      } else if (info.status === "failed") {
        window.clearInterval(timer);
        onUpdate(task.task_id, { status: "failed", error: info.error || "Task failed" });
      }
    }, 1500);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [task.task_id]);

  // Toast + (classic-frontend parity) attempt to open the viewer once, when
  // the result is ready. Browsers usually block the non-gesture open, which
  // is exactly what the button below is for.
  useEffect(() => {
    if (task.status !== "completed" || notifiedRef.current) return;
    notifiedRef.current = true;
    const url = taskViewerUrl(task.task_id);
    let opened: Window | null = null;
    try {
      opened = window.open(url, "_blank", "noopener");
    } catch {
      opened = null;
    }
    notify(opened ? "Result ready, sir." : "Result ready — open the card to view it, sir.");
  }, [task.status, task.task_id, notify]);

  return (
    <div className={`task-card ${task.status === "completed" ? "task-done" : ""} ${task.status === "failed" ? "task-failed" : ""}`}>
      <div className="task-head">
        {task.status === "running" ? (
          <span className="task-spinner" aria-hidden />
        ) : task.status === "completed" ? (
          <span className="task-done-icon"><Icon d={GLYPHS.check} size={11} /></span>
        ) : (
          <span className="task-fail-icon"><Icon d={GLYPHS.x} size={11} /></span>
        )}
        <span className="task-label">{taskLabel(task.type)}</span>
        <span className="task-status">
          {task.status === "running" ? "Working…" : task.status === "completed" ? "Ready!" : task.error || "Failed"}
        </span>
      </div>
      {task.label && <div className="task-prompt">“{task.label}”</div>}
      {task.status === "completed" && (
        <button
          type="button"
          className="task-view-btn"
          onClick={() => {
            const w = window.open(taskViewerUrl(task.task_id), "_blank", "noopener");
            if (!w) notify("Pop-up blocked — allow pop-ups or use the card link, sir.");
          }}
        >
          <Icon d={GLYPHS.plus} size={12} />
          Open in new tab
        </button>
      )}
    </div>
  );
}
