import { useEffect, useRef, useState } from "react";
import { Widget } from "./Widget";
import { GLYPHS, Icon } from "./Icon";
import { useDraggable } from "../hooks/useDraggable";
import { TaskCard } from "./TaskCard";
import type { ChatMessage, Phase } from "../types";
import { WELCOME_CHIPS } from "../lib/commands";

interface ChatWidgetProps {
  open: boolean;
  onToggle: () => void;
  messages: ChatMessage[];
  phase: Phase;
  online: boolean | null;
  interim: string;
  onSend: (text: string) => void;
  busy: boolean;
  /** Welcome screen (greeting + chips) — shown when no exchange has happened. */
  welcome: string | null;
  /** TTS (cloned-voice) master switch. */
  ttsOn: boolean;
  onToggleTts: () => void;
  /** Camera: attach live vision. camOn mirrors the feed state. */
  camOn: boolean;
  onToggleCam: () => void;
  /** Live vision mode — every message carries a camera frame. */
  visionMode: boolean;
  onToggleVision: () => void;
  onNewChat: () => void;
  notify: (msg: string) => void;
  onTaskUpdate: (taskId: string, patch: Partial<import("../types").BackgroundTaskItem>) => void;
}

/**
 * The conversation widget — classic-frontend parity: welcome screen with
 * greeting + suggestion chips, task cards inside replies, TTS + camera
 * controls in the input row, and a character counter past 100 chars.
 */
export function ChatWidget({
  open,
  onToggle,
  messages,
  phase,
  online,
  interim,
  onSend,
  busy,
  welcome,
  ttsOn,
  onToggleTts,
  camOn,
  onToggleCam,
  visionMode,
  onToggleVision,
  onNewChat,
  notify,
  onTaskUpdate,
}: ChatWidgetProps) {
  const [draft, setDraft] = useState("");
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  // The .chat-widget wrapper is the positioned (absolute) element, so IT is
  // what gets dragged — dragging the inner .widget would only move it inside
  // the fixed corner box and look "stuck".
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const drag = useDraggable(wrapperRef, "conversation");

  const showInterim = phase === "listening" && interim.length > 0;
  const shownDraft = showInterim ? interim : draft;
  const hasConversation = messages.some((m) => m.role === "user");
  const charCount = shownDraft.length;
  const showCount = charCount > 100;

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, open, interim, welcome]);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  const submit = (text?: string) => {
    const value = (text ?? shownDraft).trim();
    if (!value || busy) return;
    setDraft("");
    onSend(value);
  };

  return (
    <>
      {!open && (
        <button
          type="button"
          className="chat-pill"
          onClick={onToggle}
          title="Open conversation"
        >
          <Icon d={GLYPHS.chat} size={17} />
          <span className="chat-pill-label">CONVERSE</span>
          <span className={`chat-pill-dot ${busy ? "busy" : ""}`} />
        </button>
      )}

      <div
        ref={wrapperRef}
        className={`chat-widget ${open ? "open" : ""} ${drag.dragging ? "dragging" : ""}`}
        style={open ? drag.style : undefined}
        aria-hidden={!open}
      >
        <Widget
          title="Conversation"
          icon={<Icon d={GLYPHS.chat} size={15} />}
          collapsed={!open}
          headerProps={{
            ...drag.handlers,
            onDoubleClick: drag.reset,
          }}
          onCollapse={(c) => {
            if (c) onToggle();
          }}
          actions={
            <>
              <button
                type="button"
                className="widget-btn"
                title="New conversation"
                aria-label="New conversation"
                onClick={onNewChat}
              >
                <Icon d={GLYPHS.plus} size={14} />
              </button>
              <button type="button" className="widget-btn" title="Reset position" aria-label="Reset position" onClick={drag.reset}>
                <Icon d={GLYPHS.home} size={13} />
              </button>
              <button type="button" className="widget-btn chat-min" title="Minimise to corner" onClick={onToggle}>
                <span className="min-glyph" />
              </button>
            </>
          }
          meta={
            <span className={`link-tag ${online === true ? "online" : online === false ? "demo" : "pending"}`}>
              <span className="link-dot" />
              {online === true ? "CORE LINKED" : online === false ? "DEMO MODE" : "LINKING…"}
            </span>
          }
          bodyClassName="chat-body"
        >
          <div className="chat-msgs" ref={scrollRef}>
            {welcome && !hasConversation && (
              <div className="welcome">
                <div className="welcome-greeting">{welcome}</div>
                <div className="welcome-sub">Command center assembled. At your disposal, sir.</div>
                <div className="chips welcome-chips">
                  {WELCOME_CHIPS.map((c) => (
                    <button
                      key={c.label}
                      type="button"
                      className="chip welcome-chip"
                      onClick={() => {
                        setDraft("");
                        submit(c.msg);
                      }}
                      disabled={busy}
                    >
                      {c.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m) => (
              <div key={m.id} className={`msg-wrap`}>
                <div className={`msg ${m.role} ${m.live ? "live" : ""}`}>
                  {m.text}
                  {m.live && <span className="caret" />}
                </div>
                {m.tasks?.map((t) => (
                  <TaskCard key={t.task_id} task={t} onUpdate={onTaskUpdate} notify={notify} />
                ))}
              </div>
            ))}
            {phase === "listening" && (
              <div className="msg interim">{interim ? `${interim}…` : "Listening…"}</div>
            )}
          </div>
          <div className="chat-toolbar">
            <button
              type="button"
              className={`tool-btn ${ttsOn ? "on" : ""}`}
              onClick={onToggleTts}
              title={ttsOn ? "Voice: ON — tap to mute" : "Voice: OFF — tap to enable"}
            >
              <Icon d={GLYPHS.volume} size={13} />
              <span>VOICE</span>
            </button>
            <button
              type="button"
              className={`tool-btn ${visionMode ? "on" : ""}`}
              onClick={onToggleVision}
              title={
                visionMode
                  ? "Live vision: ON — every message carries a camera frame"
                  : "Live vision: OFF — tap to attach the camera to messages"
              }
            >
              <Icon d={GLYPHS.cam} size={13} />
              <span>VISION</span>
            </button>
            <button
              type="button"
              className={`tool-btn ${camOn ? "on" : ""}`}
              onClick={onToggleCam}
              title={camOn ? "Camera feed: open — tap to close" : "Camera feed: closed — tap to open"}
            >
              <Icon d={GLYPHS.cam} size={13} />
              <span>CAM</span>
            </button>
            {showCount && <span className="char-count">{charCount} / 32,000</span>}
          </div>
          <form
            className="chat-input-row"
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <input
              ref={inputRef}
              value={shownDraft}
              placeholder={
                phase === "listening"
                  ? "Speak, or type…"
                  : phase === "thinking"
                    ? "Jarvis is thinking…"
                    : visionMode
                      ? "Vision live — address the butler…"
                      : "Address the butler…"
              }
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") setDraft("");
              }}
              disabled={busy}
            />
            <button type="submit" className="chat-send" disabled={busy || !shownDraft.trim()} title="Send">
              <Icon d={GLYPHS.send} size={15} />
            </button>
          </form>
        </Widget>
      </div>
    </>
  );
}
