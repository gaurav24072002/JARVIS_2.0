import { useEffect, useRef, useState } from "react";
import { GLYPHS, Icon } from "./Icon";
import type { MapPayload, MapPlace } from "../lib/jarvis";
import { useDraggable } from "../hooks/useDraggable";
import { loadGoogleMaps } from "../lib/googleMaps";

interface MapWidgetProps {
  open: boolean;
  payload: MapPayload | null;
  onClose: () => void;
}

const MODE_LABELS: Record<string, string> = {
  drive: "by road",
  bus: "by road",
  bike: "by bike",
  foot: "on foot",
  walk: "on foot",
  flight: "straight line",
};

function fmtDistance(km?: number): string {
  if (typeof km !== "number" || !isFinite(km) || km <= 0) return "";
  if (km < 1) return `${Math.round(km * 1000)} m`;
  return `${km.toLocaleString(undefined, { maximumFractionDigits: 0 })} km`;
}

function fmtDuration(min?: number): string {
  if (typeof min !== "number" || !isFinite(min) || min <= 0) return "";
  const m = Math.round(min);
  const h = Math.floor(m / 60);
  const r = m % 60;
  if (h && r) return `${h}h ${r}m`;
  if (h) return `${h}h`;
  return `${m} min`;
}

/** Dark map style tuned to the command-center deck (Google Maps JS API). */
const DARK_STYLE: any[] = [
  { elementType: "geometry", stylers: [{ color: "#0d1220" }] },
  { elementType: "labels.text.fill", stylers: [{ color: "#8aa0c4" }] },
  { elementType: "labels.text.stroke", stylers: [{ color: "#0a0e18" }] },
  { featureType: "administrative", elementType: "geometry", stylers: [{ color: "#1a2438" }] },
  { featureType: "administrative.country", elementType: "geometry.stroke", stylers: [{ color: "#2a3b58" }] },
  { featureType: "poi", stylers: [{ visibility: "off" }] },
  { featureType: "poi.park", elementType: "geometry", stylers: [{ color: "#12203a" }] },
  { featureType: "road", elementType: "geometry", stylers: [{ color: "#1c2740" }] },
  { featureType: "road", elementType: "geometry.stroke", stylers: [{ color: "#101a2e" }] },
  { featureType: "road.highway", elementType: "geometry", stylers: [{ color: "#233350" }] },
  { featureType: "road.highway", elementType: "geometry.stroke", stylers: [{ color: "#0f1a2e" }] },
  { featureType: "transit", stylers: [{ visibility: "off" }] },
  { featureType: "water", elementType: "geometry", stylers: [{ color: "#08111f" }] },
  { featureType: "water", elementType: "labels.text.fill", stylers: [{ color: "#2f4b6b" }] },
];

/**
 * The maps widget — opens when JARVIS resolves a distance/route query
 * (mcp-servers/maps). A real Google map (dark style), two glowing endpoint
 * markers, and the routed path (or the straight flight line) drawn from
 * JARVIS's own OSRM geometry. Draggable like every other panel.
 */
export function MapWidget({ open, payload, onClose }: MapWidgetProps) {
  const shellRef = useRef<HTMLElement | null>(null);
  const drag = useDraggable(shellRef, "map");
  const mapElRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<any>(null);
  const overlaysRef = useRef<any[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "no-key" | "error">("loading");

  const clearOverlays = () => {
    overlaysRef.current.forEach((o) => {
      try {
        o.setMap(null);
      } catch {
        /* already disposed */
      }
    });
    overlaysRef.current = [];
  };

  // Create the Google map once per open cycle; tear it down on close.
  useEffect(() => {
    if (!open || !mapElRef.current) return;
    let cancelled = false;
    setStatus("loading");
    loadGoogleMaps()
      .then((gmaps) => {
        if (cancelled || !mapElRef.current) return;
        const map = new gmaps.Map(mapElRef.current, {
          center: { lat: 28.61, lng: 77.2 },
          zoom: 4,
          styles: DARK_STYLE,
          backgroundColor: "#0b1120",
          disableDefaultUI: true,
          zoomControl: true,
          gestureHandling: "greedy",
          keyboardShortcuts: true,
          draggable: true,
        });
        mapRef.current = map;
        setStatus("ready");
      })
      .catch((e) => {
        if (!cancelled) setStatus(e?.message === "NO_KEY" ? "no-key" : "error");
      });

    const onResize = () => {
      try {
        mapRef.current?.invalidateSize?.();
      } catch {
        /* ignore */
      }
    };
    window.addEventListener("resize", onResize);
    return () => {
      cancelled = true;
      window.removeEventListener("resize", onResize);
      clearOverlays();
      const m = mapRef.current;
      if (m) {
        try {
          m.getDiv().innerHTML = "";
        } catch {
          /* ignore */
        }
      }
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Draw endpoint markers + the route polyline once the map is ready.
  useEffect(() => {
    if (!open || status !== "ready" || !payload) return;
    const gmaps = window.google?.maps;
    const map = mapRef.current;
    if (!gmaps || !map) return;

    clearOverlays();
    const pts: any[] = [];
    const toLatLng = (p?: MapPlace) =>
      p && typeof p.lat === "number" && typeof p.lon === "number"
        ? new gmaps.LatLng(p.lat, p.lon)
        : null;

    const pin = (p?: MapPlace, color?: string) => {
      const ll = toLatLng(p);
      if (!ll) return;
      const mk = new gmaps.Marker({
        map,
        position: ll,
        icon: {
          path: gmaps.SymbolPath.CIRCLE,
          scale: 9,
          fillColor: color ?? "#38e6ff",
          fillOpacity: 1,
          strokeColor: "#0b1120",
          strokeWeight: 3,
        },
        zIndex: 10,
      });
      if (p?.label) mk.setTitle(p.label);
      overlaysRef.current.push(mk);
      pts.push(ll);
    };

    pin(payload.origin, "#ffc857");
    pin(payload.destination, "#38e6ff");

    // `route` arrives as [lon, lat] (GeoJSON order) — flip to Google's LatLng.
    const route = (payload.route ?? [])
      .map(([lon, lat]) => [lat, lon] as [number, number])
      .filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b))
      .map(([lat, lng]) => new gmaps.LatLng(lat, lng));
    if (route.length >= 2) {
      const line = new gmaps.Polyline({
        map,
        path: route,
        strokeColor: "#38e6ff",
        strokeOpacity: 0.9,
        strokeWeight: 4,
      });
      overlaysRef.current.push(line);
      const b = new gmaps.LatLngBounds();
      route.forEach((ll) => b.extend(ll));
      pts.forEach((ll) => b.extend(ll));
      map.fitBounds(b, 40);
      // Re-fit once the tiles/animation settle.
      window.setTimeout(() => {
        try {
          map.fitBounds(b, 40);
        } catch {
          /* ignore */
        }
      }, 300);
    } else if (pts.length === 1) {
      map.setCenter(pts[0]);
      map.setZoom(12);
    }
  }, [open, payload, status]);

  if (!open || !payload) return null;

  const o = payload.origin?.label || "origin";
  const d = payload.destination?.label || "destination";
  const mode = MODE_LABELS[(payload.mode || "").toLowerCase()] || payload.mode || "";
  const stats = [fmtDistance(payload.distance_km), fmtDuration(payload.duration_min), mode].filter(Boolean);

  const statusNote =
    status === "no-key"
      ? "Google Maps is ready — just needs its API key (VITE_GOOGLE_MAPS_KEY) and a rebuild, sir."
      : status === "error"
        ? "The Google map could not be loaded, sir."
        : status === "loading"
          ? "Loading map…"
          : null;

  return (
    <aside
      ref={shellRef}
      className={`side-panel map-panel draggable ${drag.dragging ? "dragging" : ""}`}
      style={drag.style}
      role="region"
      aria-label="Map"
    >
      <div
        className="side-panel-head"
        {...drag.handlers}
        onDoubleClick={drag.reset}
        title="Drag to move · double-click to reset position"
      >
        <h3 className="side-panel-title">
          <Icon d={GLYPHS.pin} size={13} />
          Map
        </h3>
        <span className="side-panel-tools">
          <button
            type="button"
            className="side-panel-close"
            title="Reset position"
            aria-label="Reset map position"
            onClick={drag.reset}
          >
            <Icon d={GLYPHS.home} size={13} />
          </button>
          <button
            type="button"
            className="side-panel-close"
            onClick={onClose}
            title="Close"
            aria-label="Close map"
          >
            <Icon d={GLYPHS.x} size={13} />
          </button>
        </span>
      </div>
      {/* Google Maps takes OVER .map-panel-map (it clears the container's
          children and owns it exclusively) — so the status overlay is a
          SIBLING, never a child. A React-managed child inside the container
          makes React's next removal throw "removeChild: not a child" and
          unmounts the whole panel (the blank-map bug). */}
      <div className="map-panel-map-wrap">
        <div className="map-panel-map" ref={mapElRef} />
        {statusNote && (
          <div className="map-status-note">
            <Icon d={GLYPHS.pin} size={14} />
            <span>{statusNote}</span>
          </div>
        )}
      </div>
      <div className="map-panel-footer">
        <span className="map-route-label">
          {o} <span className="map-route-arrow">→</span> {d}
        </span>
        {stats.length > 0 && <span className="map-stats">{stats.join(" · ")}</span>}
      </div>
    </aside>
  );
}
