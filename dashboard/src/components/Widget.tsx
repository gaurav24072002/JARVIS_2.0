import { useRef, type HTMLAttributes, type ReactNode } from "react";
import { useDraggable } from "../hooks/useDraggable";
import { GLYPHS, Icon } from "./Icon";

interface WidgetProps {
  title: string;
  icon?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  collapsed?: boolean;
  onCollapse?: (collapsed: boolean) => void;
  className?: string;
  bodyClassName?: string;
  /** Set to enable drag-to-move. The key names the persisted position slot. */
  dragKey?: string;
  /**
   * Pointer/double-click handlers to attach to the header when the PARENT
   * owns the drag (e.g. the chat wrapper, which is the positioned element).
   * Ignored when this widget drags itself (dragKey set).
   */
  headerProps?: HTMLAttributes<HTMLElement>;
  children: ReactNode;
}

/**
 * Widget — the "widget-light" shell every section of the command center
 * uses: a slim header (glyph, title, status meta, actions) over a glassy
 * body. Collapse is per-widget, so sections can be parked without unloading.
 *
 * Every widget is **draggable** (set `dragKey`): grab its header and move it
 * anywhere on the deck. The position is remembered per widget; the home
 * button (or a double-click on the header) sends it back.
 */
export function Widget({
  title,
  icon,
  meta,
  actions,
  collapsed,
  onCollapse,
  className,
  bodyClassName,
  dragKey,
  headerProps,
  children,
}: WidgetProps) {
  const sectionRef = useRef<HTMLElement | null>(null);
  const drag = useDraggable(sectionRef, dragKey);
  const draggable = Boolean(dragKey);
  const headProps = draggable
    ? { ...drag.handlers, onDoubleClick: drag.reset }
    : (headerProps ?? {});

  return (
    <section
      ref={sectionRef}
      className={`widget ${className ?? ""} ${draggable ? "draggable" : ""} ${drag.dragging ? "dragging" : ""}`}
      style={draggable ? drag.style : undefined}
    >
      <header
        className="widget-head"
        {...headProps}
        title={draggable ? "Drag to move · home button or double-click to reset" : undefined}
      >
        <div className="widget-id">
          {icon && <span className="widget-glyph">{icon}</span>}
          <h3 className="widget-title">{title}</h3>
        </div>
        <div className="widget-tools">
          {meta}
          {actions}
          {draggable && (
            <button
              type="button"
              className="widget-btn"
              title="Reset position"
              aria-label="Reset position"
              onClick={drag.reset}
            >
              <Icon d={GLYPHS.home} size={13} />
            </button>
          )}
          {onCollapse && (
            <button
              type="button"
              className="widget-btn"
              title={collapsed ? "Expand" : "Collapse"}
              onClick={() => onCollapse(!collapsed)}
            >
              <span className={`collapse-caret ${collapsed ? "down" : "up"}`} />
            </button>
          )}
        </div>
      </header>
      {!collapsed && (
        <div className={`widget-body ${bodyClassName ?? ""}`}>{children}</div>
      )}
    </section>
  );
}
