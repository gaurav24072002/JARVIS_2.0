export type Phase = "idle" | "listening" | "thinking" | "speaking" | "success" | "error";

/** A background task (image / content generation) attached to a reply. */
export interface BackgroundTaskItem {
  task_id: string;
  type?: string;
  label?: string;
  status: "running" | "completed" | "failed";
  error?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  ts: number;
  /** true while an assistant reply is still streaming in */
  live?: boolean;
  /** background tasks dispatched with this reply (classic-frontend task cards) */
  tasks?: BackgroundTaskItem[];
}

export interface NavItem {
  id: string;
  label: string;
  icon: string; // emoji-free glyph: we render a small svg path keyed by id
  badge?: string;
  online?: boolean; // sections not built yet are "offline" placeholders
}

export const NAV_ITEMS: NavItem[] = [
  { id: "command", label: "Command Center", icon: "M3 12h4l3-8 4 16 3-8h4", online: true },
  { id: "core", label: "AI Core", icon: "M12 2v4M12 18v4M2 12h4M18 12h4M12 8a4 4 0 100 8 4 4 0 000-8z", online: false },
  { id: "agents", label: "Agents", icon: "M9 7a3 3 0 11-6 0 3 3 0 016 0zM17 13a3 3 0 11-6 0 3 3 0 016 0zM5 13a3 3 0 116 0 3 3 0 01-6 0zM15 7a3 3 0 11-6 0 3 3 0 016 0z", online: false },
  { id: "tasks", label: "Tasks", icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4", badge: "3", online: false },
  { id: "calendar", label: "Calendar", icon: "M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z", online: false },
  { id: "memory", label: "Memory", icon: "M13 10V3L4 14h7v7l9-11h-7z", online: false },
  { id: "conversations", label: "Conversations", icon: "M8 10h8m-8 4h5m9 6l-4-4H5a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v8a2 2 0 01-2 2h-1l-5 5z", badge: "12", online: false },
  { id: "tools", label: "Tools & Skills", icon: "M10.325 4.317a1.724 1.724 0 012.573-1.986l1.524 1.524a1.724 1.724 0 01-1.986 2.573l-1.524-1.524zm7.04 7.04a1.724 1.724 0 012.573-1.986l.537.537a1.724 1.724 0 01-2.573 2.573l-.537-.537zm-7.5-2.5l4.5 4.5M4 12l3 3", badge: "18", online: false },
  { id: "workflows", label: "Workflows", icon: "M4 6h4v4H4zM16 14h4v4h-4zM8 8h8m0 0l-2 2m2-2l-2-2m2 6l-2 2m2-2l-2-2", online: false },
];
