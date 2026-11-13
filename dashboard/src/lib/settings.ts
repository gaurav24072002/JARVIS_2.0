/**
 * Persisted preferences — the SAME localStorage key and defaults as the
 * classic JARVIS frontend (`jarvis_settings`), so a preference set on the
 * old page carries over to this one and vice versa.
 */

export interface JarvisSettings {
  /** Open the activity-flow panel automatically when events arrive. */
  autoOpenActivity: boolean;
  /** Open the search-results panel automatically when results arrive. */
  autoOpenSearchResults: boolean;
  /** Play a short cue while the brain is processing. */
  thinkingSounds: boolean;
  /** Speaking a new line interrupts JARVIS mid-sentence. */
  voiceInterrupt: boolean;
  /** Hands-free wake: say "Jarvis" (or clap twice) from standby. */
  handsFreeWake: boolean;
}

export const SETTINGS_KEY = "jarvis_settings";

export const DEFAULT_SETTINGS: JarvisSettings = {
  autoOpenActivity: true,
  autoOpenSearchResults: true,
  thinkingSounds: false,
  voiceInterrupt: true,
  handsFreeWake: true,
};

export function loadSettings(): JarvisSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<JarvisSettings>;
      return { ...DEFAULT_SETTINGS, ...parsed };
    }
  } catch {
    /* corrupted slot — start fresh */
  }
  return { ...DEFAULT_SETTINGS };
}

export function saveSettings(s: JarvisSettings): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(s));
  } catch {
    /* private mode — settings just won't persist */
  }
}
