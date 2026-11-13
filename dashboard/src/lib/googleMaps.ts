/**
 * Loads the Google Maps JavaScript API (client-side, standard for a
 * public dashboard key — restrict it in Google Cloud Console by HTTP
 * referrer + enabled APIs). The key comes from the build-time env var
 * VITE_GOOGLE_MAPS_KEY (dashboard/.env). We inject the loader exactly
 * once and resolve with the `google.maps` namespace.
 */

declare global {
  interface Window {
    google?: {
      maps?: any;
      [k: string]: any;
    };
  }
}

let loader: Promise<any> | null = null;

export function loadGoogleMaps(): Promise<any> {
  if (typeof window !== "undefined" && window.google?.maps?.Map) {
    return Promise.resolve(window.google.maps);
  }
  const key = (import.meta.env.VITE_GOOGLE_MAPS_KEY ?? "").trim();
  if (!key) return Promise.reject(new Error("NO_KEY"));

  if (!loader) {
    const w = window as any;
    loader = new Promise((resolve, reject) => {
      let done = false;
      const finish = (err?: unknown) => {
        if (done) return;
        done = true;
        if (err) reject(err);
        else if (w.google?.maps?.Map) resolve(w.google.maps);
        else reject(new Error("Google Maps initialisation failed"));
      };
      // Classic async-callback pattern: the loader invokes this once the
      // `google.maps` namespace is ready. Defined on window BEFORE the script
      // tag so the callback resolves.
      w.__jarvisGmapsLoaded = () => finish();
      w.google = w.google || {};
      w.google.maps = w.google.maps || {};

      const s = document.createElement("script");
      // `loading=async` is Google's modern loading pattern (without it the
      // loader warns about suboptimal loading).
      s.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(key)}` +
        `&loading=async&callback=__jarvisGmapsLoaded&language=en`;
      s.async = true;
      s.onerror = () => finish(new Error("Google Maps script failed to load"));
      document.head.appendChild(s);
    });
    // Never cache a rejection — allow a later retry (e.g. key added at runtime).
    loader.catch(() => {
      loader = null;
    });
  }
  return loader;
}
