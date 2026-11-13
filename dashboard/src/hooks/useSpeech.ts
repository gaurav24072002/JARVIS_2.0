import { useCallback, useEffect, useRef, useState } from "react";

interface SpeechAPI {
  start(): void;
  stop(): void;
  listening: boolean;
  interim: string;
  supported: boolean;
  error: string | null;
}

export interface SpeechCallbacks {
  /** A final transcript arrived (the user said something). */
  onFinal?: (text: string) => void;
  /** Interim (not-final) transcript — used for voice-interrupt while TTS plays. */
  onInterim?: (text: string) => void;
  /** The recognition session ended WITHOUT a final (silence / auto-stop). */
  onEnd?: () => void;
  /** A recognizer error fired (permission, network, …). */
  onError?: (error: string) => void;
}

/**
 * Thin wrapper over the Web Speech API (webkitSpeechRecognition) —
 * same STT engine the JARVIS frontend uses.
 */
export function useSpeech(cb: SpeechCallbacks): SpeechAPI {
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);
  const recRef = useRef<any>(null);
  const cbRef = useRef(cb);
  cbRef.current = cb;

  const supported = typeof window !== "undefined" && !!((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);

  useEffect(() => {
    if (!supported) return;
    const Ctor = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    const rec = new Ctor();
    rec.lang = "en-GB";
    rec.continuous = false;
    rec.interimResults = true;
    rec.maxAlternatives = 1;

    rec.onresult = (e: any) => {
      let interimText = "";
      let finalText = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) finalText += r[0].transcript;
        else interimText += r[0].transcript;
      }
      setInterim(interimText);
      if (interimText) cbRef.current.onInterim?.(interimText.trim());
      if (finalText) {
        setInterim("");
        cbRef.current.onFinal?.(finalText.trim());
      }
    };
    rec.onerror = (e: any) => {
      const msg = e?.error === "not-allowed" ? "Microphone permission denied" : `Speech error: ${e?.error ?? "unknown"}`;
      setError(msg);
      setListening(false);
      cbRef.current.onError?.(msg);
    };
    rec.onend = () => {
      setListening(false);
      setInterim("");
      cbRef.current.onEnd?.();
    };
    recRef.current = rec;
    return () => {
      try { rec.abort(); } catch { /* noop */ }
      recRef.current = null;
    };
  }, [supported]);

  const start = useCallback(() => {
    const rec = recRef.current;
    if (!rec) return;
    setError(null);
    try {
      rec.start();
      setListening(true);
    } catch {
      /* already started — ignore */
    }
  }, []);

  const stop = useCallback(() => {
    try { recRef.current?.stop(); } catch { /* noop */ }
    setListening(false);
  }, []);

  return { start, stop, listening, interim, supported, error };
}
