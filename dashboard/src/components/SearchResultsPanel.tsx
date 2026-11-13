import { useRef } from "react";
import { GLYPHS, Icon } from "./Icon";
import type { SearchHit, SearchResultsPayload } from "../lib/jarvis";
import { useDraggable } from "../hooks/useDraggable";

interface SearchResultsPanelProps {
  open: boolean;
  payload: SearchResultsPayload | null;
  onClose: () => void;
}

/** Friendly label for a bare URL used as a result "title". */
function friendlyUrlLabel(url: string): string {
  try {
    const u = new URL(url);
    const host = u.hostname.replace(/^www\./, "");
    return host || url;
  } catch {
    return url;
  }
}

const isUrlLike = (s: string) => s.length > 40 && /^https?:\/\//i.test(s);

function hitTitle(hit: SearchHit): string {
  const raw = hit.title || hit.url || "";
  if (!raw) return "Source";
  if (isUrlLike(raw)) return friendlyUrlLabel(raw);
  return raw;
}

/** The "Live search" results panel — classic-frontend renderSearchResults():
 *  title fallbacks, 220-char content clamp, relevance % from the score. */
export function SearchResultsPanel({ open, payload, onClose }: SearchResultsPanelProps) {
  const shellRef = useRef<HTMLElement | null>(null);
  const drag = useDraggable(shellRef, "search");

  if (!open || !payload) return null;

  const results = payload.results ?? [];

  return (
    <aside
      ref={shellRef}
      className={`side-panel search-panel draggable ${drag.dragging ? "dragging" : ""}`}
      style={drag.style}
      role="region"
      aria-label="Live search results"
    >
      <div
        className="side-panel-head"
        {...drag.handlers}
        onDoubleClick={drag.reset}
        title="Drag to move · double-click to reset position"
      >
        <h3 className="side-panel-title">Live Search</h3>
        <span className="side-panel-tools">
          <button type="button" className="side-panel-close" title="Reset position" aria-label="Reset search panel position" onClick={drag.reset}>
            <Icon d={GLYPHS.home} size={13} />
          </button>
          <button
            type="button"
            className="side-panel-close"
            onClick={onClose}
            title="Close"
            aria-label="Close search results"
          >
            <Icon d={GLYPHS.x} size={13} />
          </button>
        </span>
      </div>
      <div className="search-panel-body">
        {payload.query && <div className="search-query">“{payload.query}”</div>}
        {payload.answer && <div className="search-answer">{payload.answer}</div>}
        {results.length === 0 && <div className="activity-empty">No sources were returned, sir.</div>}
        <ol className="search-results">
          {results.map((hit, i) => {
            const url = hit.url || "";
            const http = /^https?:\/\//i.test(url);
            return (
              <li key={`${url || hit.title || i}`} className="search-hit">
                <div className="search-hit-head">
                  {hit.url && http ? (
                    <a
                      className="search-hit-title"
                      href={hit.url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {hitTitle(hit)}
                    </a>
                  ) : (
                    <span className="search-hit-title">{hitTitle(hit)}</span>
                  )}
                  {typeof hit.score === "number" && (
                    <span className="search-hit-score">{Math.round(hit.score * 100)}%</span>
                  )}
                </div>
                {hit.content && <div className="search-hit-content">{hit.content.slice(0, 220)}</div>}
              </li>
            );
          })}
        </ol>
      </div>
    </aside>
  );
}
