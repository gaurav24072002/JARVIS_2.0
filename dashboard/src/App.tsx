import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { TopBar } from "./components/TopBar";
import { NavRail } from "./components/NavRail";
import { OrbStage } from "./components/OrbStage";
import { ChatWidget } from "./components/ChatWidget";
import { StatusBar } from "./components/StatusBar";
import { ActivityFeed, toActivityEntry, type ActivityEntry } from "./components/ActivityFeed";
import { SearchResultsPanel } from "./components/SearchResultsPanel";
import { MapWidget } from "./components/MapWidget";
import { SettingsPanel } from "./components/SettingsPanel";
import { GLYPHS, Icon } from "./components/Icon";
import { createMicMeter } from "./lib/mic";
import { createJarvisVoice } from "./lib/audio";
import { createWakeWatcher, type WakeSource } from "./lib/wake";
import { createBargeInListener, type BargeInSource } from "./lib/bargeIn";
import { useSpeech } from "./hooks/useSpeech";
import {
  demoReply,
  healthCheck,
  resetSession,
  streamChat,
  synthesizeBase64,
  type JarvisActions,
  type MapPayload,
  type SearchResultsPayload,
} from "./lib/jarvis";
import {
  SHUTDOWN_GOODBYE,
  isCameraQuery,
  isShutdownCommand,
  timeGreeting,
} from "./lib/commands";
import {
  loadSettings,
  saveSettings,
  type JarvisSettings,
} from "./lib/settings";
import { NAV_ITEMS, type BackgroundTaskItem, type ChatMessage, type Phase } from "./types";

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const uid = () =>
  `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

/** Browser TTS fallback for demo mode (the core's cloned voice is offline). */
function speakBrowser(text: string): Promise<void> {
  return new Promise((resolve) => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      resolve();
      return;
    }
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.rate = 1.03;
    u.pitch = 0.82;
    let settled = false;
    const done = () => {
      if (!settled) {
        settled = true;
        resolve();
      }
    };
    u.onend = done;
    u.onerror = done;
    window.speechSynthesis.speak(u);
    setTimeout(done, Math.max(3000, text.length * 95));
  });
}

/** Wait until a video element has decodable frames (or give up). */
function waitVideoReady(v: HTMLVideoElement | null, ms: number): Promise<void> {
  if (!v) return Promise.resolve();
  if (v.readyState >= 2) return Promise.resolve();
  return new Promise((resolve) => {
    const t = window.setTimeout(resolve, ms);
    const done = () => {
      window.clearTimeout(t);
      resolve();
    };
    v.onloadeddata = done;
    v.onerror = done;
  });
}

export function App() {
  const [phase, setPhase] = useState<Phase>("idle");
  const [online, setOnline] = useState<boolean | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatOpen, setChatOpen] = useState(true);
  const [activeNav, setActiveNav] = useState("command");
  const [toast, setToast] = useState<string | null>(null);
  const [micError, setMicError] = useState<string | null>(null);
  const [wakeArmed, setWakeArmed] = useState(false);
  const [camOpen, setCamOpen] = useState(false);
  const [camMin, setCamMin] = useState(false);
  const [visionMode, setVisionMode] = useState(false);
  const [ttsOn, setTtsOn] = useState(true);
  const [activityOpen, setActivityOpen] = useState(false);
  const [activityEntries, setActivityEntries] = useState<ActivityEntry[]>([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchPayload, setSearchPayload] = useState<SearchResultsPayload | null>(null);
  const [mapOpen, setMapOpen] = useState(false);
  const [mapPayload, setMapPayload] = useState<MapPayload | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settings, setSettings] = useState<JarvisSettings>(() => loadSettings());
  const [welcome] = useState(() => timeGreeting());

  const mic = useMemo(() => createMicMeter(), []);
  const voice = useMemo(() => createJarvisVoice(), []);
  const wake = useMemo(() => createWakeWatcher(), []);
  const bargeIn = useMemo(() => createBargeInListener(), []);

  const busyRef = useRef(false);
  const handsFreeRef = useRef(true);
  const autoListenRef = useRef(true);
  const micReadyRef = useRef(false);
  const emptyRestartsRef = useRef(0);
  const pendingResendRef = useRef<{ message: string; frame: string } | null>(null);
  const camStreamRef = useRef<MediaStream | null>(null);
  const camVideoRef = useRef<HTMLVideoElement | null>(null);
  const visionRef = useRef(false);
  visionRef.current = visionMode;
  const onlineRef = useRef<boolean | null>(null);
  onlineRef.current = online;
  const phaseRef = useRef(phase);
  phaseRef.current = phase;
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const ttsOnRef = useRef(true);
  ttsOnRef.current = ttsOn;
  const toastTimer = useRef(0);

  const showToast = useCallback((text: string) => {
    setToast(text);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 2800);
  }, []);

  /* ---- settings ---- */
  const updateSettings = useCallback((patch: Partial<JarvisSettings>) => {
    setSettings((s) => {
      const next = { ...s, ...patch };
      saveSettings(next);
      return next;
    });
    // Hands-free wake toggle drives the watcher directly.
    if (patch.handsFreeWake !== undefined) {
      handsFreeRef.current = patch.handsFreeWake;
      if (!patch.handsFreeWake) {
        wake.stop();
        setWakeArmed(false);
        showToast("Hands-free wake off. Re-arm from the status bar or settings.");
      } else {
        showToast("Hands-free wake armed — say “Jarvis” or clap twice.");
      }
    }
  }, [showToast, wake]);

  /* ---- camera ---- */
  const openCamera = useCallback(async () => {
    if (camStreamRef.current) {
      setCamOpen(true);
      setCamMin(false);
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      showToast("This browser will not share a camera, sir.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user" },
        audio: false,
      });
      camStreamRef.current = stream;
      // Classic-frontend parity (startCamera, script.js:893): attach the feed
      // to the always-mounted <video> IMMEDIATELY, before the panel re-renders
      // — a frame must be grabbable the instant a vision turn needs one.
      const v = camVideoRef.current;
      if (v) {
        v.srcObject = stream;
        void v.play().catch(() => {});
      }
      setCamOpen(true);
      setCamMin(false);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      showToast(
        /permission|denied|not-allowed/i.test(msg)
          ? "Camera permission was denied, sir."
          : "The camera would not open, sir.",
      );
    }
  }, [showToast]);

  const closeCamera = useCallback(() => {
    camStreamRef.current?.getTracks().forEach((t) => t.stop());
    camStreamRef.current = null;
    setCamOpen(false);
    setCamMin(false);
    setVisionMode(false);
    visionRef.current = false;
  }, []);

  const toggleCam = useCallback(() => {
    if (camStreamRef.current) {
      if (camMin) setCamMin(false);
      else closeCamera();
    } else {
      void openCamera();
    }
  }, [camMin, closeCamera, openCamera]);

  const toggleVision = useCallback(() => {
    setVisionMode((v) => {
      const next = !v;
      visionRef.current = next;
      if (next) {
        void openCamera();
        showToast("Live vision on — every message carries a camera frame.");
      } else {
        showToast("Live vision off.");
      }
      return next;
    });
  }, [openCamera, showToast]);

  useEffect(() => {
    const v = camVideoRef.current;
    if (v && camStreamRef.current) {
      v.srcObject = camStreamRef.current;
      void v.play().catch(() => {});
    }
  }, [camOpen, camMin]);

  useEffect(
    () => () => {
      camStreamRef.current?.getTracks().forEach((t) => t.stop());
      camStreamRef.current = null;
    },
    [],
  );

  const captureFrame = useCallback((): string | null => {
    const v = camVideoRef.current;
    if (!v || !v.videoWidth) return null;
    const c = document.createElement("canvas");
    c.width = v.videoWidth;
    c.height = v.videoHeight;
    const g = c.getContext("2d");
    if (!g) return null;
    g.drawImage(v, 0, 0);
    try {
      return c.toDataURL("image/jpeg", 0.9).split(",")[1] || null;
    } catch {
      return null;
    }
  }, []);

  /* ---- message helpers ---- */
  const pushAssistantText = useCallback((text: string) => {
    setMessages((m) => {
      const last = m[m.length - 1];
      if (last && last.role === "assistant") {
        return [
          ...m.slice(0, -1),
          { ...last, text: last.text ? last.text + " " + text : text },
        ];
      }
      return [...m, { id: uid(), role: "assistant" as const, text, ts: Date.now() }];
    });
  }, []);

  const updateTask = useCallback((taskId: string, patch: Partial<BackgroundTaskItem>) => {
    setMessages((m) =>
      m.map((msg) =>
        msg.tasks
          ? {
              ...msg,
              tasks: msg.tasks.map((t) => (t.task_id === taskId ? { ...t, ...patch } : t)),
            }
          : msg,
      ),
    );
  }, []);

  /* ---- server action protocol (client-side execution) ---- */
  const executeActions = useCallback(
    async (a: JarvisActions, ctx: { message: string; hasImage: boolean }) => {
      const safeOpen = (url: unknown) => {
        if (typeof url !== "string" || !/^https?:\/\//i.test(url)) return;
        const w = window.open(url, "_blank", "noopener");
        if (!w) showToast("Pop-up blocked — allow pop-ups for this site, sir.");
      };
      (a.wopens ?? []).forEach(safeOpen);
      (a.plays ?? []).forEach(safeOpen);
      (a.googlesearches ?? []).forEach(safeOpen);
      (a.youtubesearches ?? []).forEach(safeOpen);
      (a.images ?? []).forEach(safeOpen);
      (a.contents ?? []).forEach((c) => {
        if (typeof c === "string" && c.trim()) pushAssistantText(c);
      });
      if (!a.cam) return;
      if (a.cam.action === "open") {
        void openCamera();
      } else if (a.cam.action === "close") {
        closeCamera();
      } else if (a.cam.action === "open_and_capture") {
        if (ctx.hasImage) {
          closeCamera();
          return;
        }
        void (async () => {
          await openCamera();
          const frame = await waitVideoReady(camVideoRef.current, 4000).then(captureFrame);
          closeCamera();
          if (frame) {
            pendingResendRef.current = {
              message: a.cam?.resend_message || ctx.message,
              frame,
            };
          } else {
            showToast("The camera gave me nothing useful, sir.");
          }
        })();
      }
    },
    [openCamera, closeCamera, showToast, pushAssistantText, captureFrame],
  );

  /* ---- core link detection ---- */
  useEffect(() => {
    let alive = true;
    const check = async () => {
      const ok = await healthCheck();
      if (alive) setOnline(ok);
    };
    check();
    const t = window.setInterval(check, 8000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  /* ---- forward refs ---- */
  const sendRef = useRef<((text: string, imageBase64?: string) => void) | null>(null);
  const speechRef = useRef<{ stop(): void } | null>(null);
  const startListeningRef = useRef<() => void>(() => {});
  const armWakeRef = useRef<() => void>(() => {});
  const settleRef = useRef<() => void>(() => {});
  /** The in-flight turn's stream, abortable by a barge-in ("stop, Jarvis"). */
  const bargeInAbortRef = useRef<AbortController | null>(null);

  /* ---- TTS master switch + voice interrupt ---- */
  const toggleTts = useCallback(() => {
    setTtsOn((on) => {
      const next = !on;
      ttsOnRef.current = next;
      voice.enabled = next;
      if (!next) {
        // Classic-frontend parity: stop() settles any pending turn — the app
        // must never sit in a half-finished state after a mute.
        voice.stop();
        showToast("Voice muted, sir.");
      } else {
        // Clear the stopped latch (only if nothing is playing) so the next
        // turn can speak.
        if (!voice.active()) voice.reset();
        showToast("Voice on.");
      }
      return next;
    });
  }, [showToast, voice]);

  const interruptIfSpeaking = useCallback(() => {
    if (!settingsRef.current.voiceInterrupt) return;
    if (voice.active()) {
      voice.stop(); // classic-frontend parity: stop settles the turn
    }
  }, [voice]);

  /* ---- settle: shared post-response transition ---- */
  const settle = useCallback(() => {
    if (!busyRef.current) return;
    busyRef.current = false;
    bargeIn.stop(); // turn is over — release the interruption listener
    setPhase("success");
    const resend = pendingResendRef.current;
    pendingResendRef.current = null;
    window.setTimeout(() => {
      if (phaseRef.current === "listening") {
        setPhase("idle");
        return;
      }
      if (resend) {
        void sendRef.current?.(resend.message, resend.frame);
        return;
      }
      if (autoListenRef.current) {
        void startListeningRef.current();
      } else {
        setPhase("idle");
        void armWakeRef.current();
      }
    }, 1200);
  }, []);
  settleRef.current = settle;

  /* ---- shutdown (classic-frontend handleShutdown) ---- */
  const shutdownArmedRef = useRef(false);
  const handleShutdown = useCallback(
    (userText: string) => {
      speechRef.current?.stop();
      wake.stop();
      bargeIn.stop(); // release the interruption listener too
      wake.setClapsEnabled(false); // latched dead for the session
      autoListenRef.current = false;
      setWakeArmed(true);
      shutdownArmedRef.current = false;
      setMessages((m) => [
        ...m,
        { id: uid(), role: "user", text: userText, ts: Date.now() },
        { id: uid(), role: "assistant", text: SHUTDOWN_GOODBYE, ts: Date.now() },
      ]);
      showToast("Standing by, sir.");
      const arm = () => {
        if (!shutdownArmedRef.current) {
          shutdownArmedRef.current = true;
          void armWakeRef.current();
        }
      };
      void (async () => {
        const b64 =
          onlineRef.current === true && ttsOnRef.current
            ? await synthesizeBase64(SHUTDOWN_GOODBYE)
            : null;
        if (b64 && voice.enabled) {
          voice.reset();
          voice.onPlaybackComplete = arm;
          voice.enqueue(b64);
          voice.finish();
        } else {
          arm();
        }
      })();
      window.setTimeout(arm, 20000); // safety net
    },
    [showToast, voice, wake],
  );

  /* ---- listening (foreground single-shot recognizer) ---- */
  const speech = useSpeech({
    onInterim: () => interruptIfSpeaking(),
    onFinal: (text: string) => {
      interruptIfSpeaking();
      void sendRef.current?.(text);
    },
    onEnd: () => {
      if (phaseRef.current !== "listening" || busyRef.current) return;
      if (autoListenRef.current) {
        if (emptyRestartsRef.current < 2) {
          emptyRestartsRef.current += 1;
          window.setTimeout(() => {
            if (
              !busyRef.current &&
              phaseRef.current !== "speaking" &&
              phaseRef.current !== "thinking"
            ) {
              startListeningRef.current();
            }
          }, 600);
        } else {
          emptyRestartsRef.current = 0;
          setPhase("idle");
          armWakeRef.current();
        }
      } else {
        setPhase("idle");
        armWakeRef.current();
      }
    },
    onError: (msg: string) => {
      if (/permission|not-allowed|denied/i.test(msg)) {
        autoListenRef.current = false;
        handsFreeRef.current = false;
        setWakeArmed(false);
        showToast("Microphone blocked — hands-free wake is off.");
        setPhase("idle");
      }
    },
  });

  const ensureMic = useCallback(
    async (): Promise<boolean> => {
      if (micReadyRef.current) return true;
      try {
        await mic.start();
        micReadyRef.current = true;
        setMicError(null);
        return true;
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        setMicError(msg);
        showToast(msg);
        return false;
      }
    },
    [mic, showToast],
  );

  speechRef.current = speech;

  const startListening = useCallback(async () => {
    if (busyRef.current) return;
    wake.stop();
    const ok = await ensureMic();
    if (!ok) {
      setPhase("idle");
      return;
    }
    emptyRestartsRef.current = 0;
    speech.stop();
    speech.start();
    setPhase("listening");
  }, [ensureMic, speech, wake]);
  startListeningRef.current = () => {
    void startListening();
  };

  const inSession = () =>
    phaseRef.current === "listening" ||
    phaseRef.current === "thinking" ||
    phaseRef.current === "speaking";

  const armWake = useCallback(async () => {
    if (busyRef.current || !handsFreeRef.current) return;
    if (!settingsRef.current.handsFreeWake) return;
    if (inSession()) return;
    // Classic-frontend parity (enterStandby, script.js): arming standby needs
    // NO mic meter — the wake watcher takes its own stream. Gating on the
    // meter meant one failed meter check silently killed hands-free wake.
    wake.start();
    setWakeArmed(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wake]);
  armWakeRef.current = () => {
    void armWake();
  };

  /* ---- the send pipeline ---- */
  const send = useCallback(
    async (text: string, imageBase64?: string) => {
      if (busyRef.current) {
        if (!voice.active()) return; // a real in-flight stream — ignore
        // Barge-in (classic-frontend parity): the old frontend accepted a new
        // command while TTS was still talking. Stop the utterance without
        // settling (settle would re-arm listening underneath the new turn).
        voice.onPlaybackComplete = null;
        voice.stop();
        busyRef.current = false;
        pendingResendRef.current = null;
      }
      let value = text.trim();
      if (!value) return;

      // Classic-frontend parity: a short closure command never round-trips.
      if (isShutdownCommand(value)) {
        handleShutdown(value);
        return;
      }

      // Classic-frontend parity (script.js:1240/1813): EVERY turn starts from
      // a clean, unlocked player. Without this, one earlier stop() (mute,
      // interrupt, error) latches the player and JARVIS is silent for the
      // rest of the session; unlock() also primes audio inside the gesture
      // that started this turn.
      voice.reset();
      voice.unlock();

      busyRef.current = true;
      if (!imageBase64) pendingResendRef.current = null;

      speech.stop();

      // Camera: live vision mode attaches a frame to EVERY message; a vision
      // question ("what do you see?") opens the camera on demand.
      let frame = imageBase64;
      const wantsCamera =
        visionRef.current || (onlineRef.current === true && isCameraQuery(value));
      if (wantsCamera && !frame && onlineRef.current === true) {
        await openCamera();
        await waitVideoReady(camVideoRef.current, 3000);
        frame = captureFrame() ?? undefined;
        if (!frame) showToast("The camera gave me nothing useful, sir.");
      }
      if (wantsCamera && !value) value = "What do you see?";

      setMessages((m) => [
        ...m,
        { id: uid(), role: "user", text: value, ts: Date.now() },
      ]);
      setPhase("thinking");
      setActivityEntries([]);
      // Arm barge-in for the whole turn (thinking + speaking). It is the ONE
      // recognizer listening while the mic is otherwise closed — it lets the
      // user cut JARVIS off with "stop, Jarvis" / "wait" / the wake word.
      bargeIn.start();

      const replyId = uid();
      let acc = "";
      const append = (chunk: string) => {
        acc += chunk;
        setMessages((m) => {
          const last = m[m.length - 1];
          if (last && last.id === replyId) {
            return [...m.slice(0, -1), { ...last, text: last.text + chunk }];
          }
          return [
            ...m,
            { id: replyId, role: "assistant", text: chunk, ts: Date.now(), live: true },
          ];
        });
      };

      const attachTasks = (tasks: { task_id: string; type?: string; label?: string }[]) => {
        setMessages((m) => {
          const items: BackgroundTaskItem[] = tasks.map((t) => ({
            task_id: t.task_id,
            type: t.type,
            label: t.label,
            status: "running",
          }));
          const last = m[m.length - 1];
          if (last && last.id === replyId) {
            return [...m.slice(0, -1), { ...last, tasks: [...(last.tasks ?? []), ...items] }];
          }
          return [
            ...m,
            {
              id: replyId,
              role: "assistant",
              text: "",
              ts: Date.now(),
              tasks: items,
            },
          ];
        });
      };

      const finish = (err?: string, demo = false) => {
        setMessages((m) =>
          m.map((x) =>
            x.id === replyId
              ? { ...x, live: false, text: x.text || (err ?? "…") }
              : x,
          ),
        );
        if (err) {
          // Kill any in-flight audio WITHOUT settling the turn (classic
          // frontend: an errored turn never auto-restarts listening).
          voice.onPlaybackComplete = null;
          voice.stop();
          bargeIn.stop();
          showToast(err);
          setPhase("error");
          window.setTimeout(() => setPhase((p) => (p === "error" ? "idle" : p)), 2400);
          busyRef.current = false;
          return;
        }
        if (voice.active()) {
          setPhase("speaking");
          voice.onPlaybackComplete = () => settleRef.current();
        } else if (demo && acc && ttsOnRef.current) {
          setPhase("speaking");
          void speakBrowser(acc).then(() => settleRef.current());
        } else {
          settleRef.current();
        }
      };

      if (onlineRef.current === true) {
        // Barge-in ("stop, Jarvis") aborts this stream in flight; streamChat
        // then returns WITHOUT onDone — the barge-in handler takes over.
        const biCtl = new AbortController();
        bargeInAbortRef.current = biCtl;
        await streamChat(
          value,
          {
            onChunk: append,
            onAudio: (b64) => {
              if (ttsOnRef.current) voice.enqueue(b64);
            },
            onActions: (actions) => {
              void executeActions(actions, { message: value, hasImage: !!frame });
            },
            onActivity: (a) => {
              setActivityEntries((e) => [...e, toActivityEntry(a, uid())]);
              if (settingsRef.current.autoOpenActivity) setActivityOpen(true);
            },
            onSearchResults: (payload) => {
              setSearchPayload(payload);
              if (settingsRef.current.autoOpenSearchResults) setSearchOpen(true);
            },
            onMap: (payload) => {
              setMapPayload(payload);
              setMapOpen(true);
            },
            onBackgroundTasks: (tasks) => attachTasks(tasks),
            onDone: (e) => {
              voice.finish();
              finish(e);
            },
          },
          { imageBase64: frame, tts: ttsOnRef.current, signal: biCtl.signal },
        );
        bargeInAbortRef.current = null;
      } else {
        await sleep(850 + Math.random() * 550);
        const line = demoReply();
        for (let i = 0; i < line.length; i++) {
          append(line[i]);
          await sleep(11);
        }
        finish(undefined, true);
      }
    },
    [
      captureFrame,
      executeActions,
      handleShutdown,
      openCamera,
      showToast,
      speech,
      voice,
    ],
  );
  sendRef.current = send;

  /* ---- hands-free wake (say "Jarvis" / clap twice) ---- */
  useEffect(() => {
    wake.onWake = (source: WakeSource, command: string | null) => {
      if (busyRef.current) return;
      autoListenRef.current = true;
      handsFreeRef.current = true;
      setWakeArmed(true);
      if (command) {
        showToast("Yes, sir.");
        void sendRef.current?.(command);
      } else {
        showToast(source === "claps" ? "I heard that, sir." : "At your service, sir.");
        startListeningRef.current();
      }
    };
    wake.onUnavailable = (reason: string) => {
      showToast(`Hands-free wake: ${reason}`);
    };
    return () => {
      wake.stop();
      wake.onWake = null;
      wake.onUnavailable = null;
    };
  }, [showToast, wake]);

  /* ---- barge-in: "stop, Jarvis" / "wait" / the wake word mid-turn ----
   * Runs for the whole life of a turn (thinking + speaking) — the one thing
   * that lets the user cut JARVIS off. On trigger we take over the turn:
   * silence the voice, cancel the in-flight stream, and hand the mic to the
   * foreground recognizer so the user can immediately say their new command.
   * Only one SpeechRecognition is live at a time: stop this one first. */
  useEffect(() => {
    bargeIn.onTrigger = (source: BargeInSource) => {
      if (!busyRef.current) return; // not in a turn — nothing to interrupt
      // Echo guard: while JARVIS's voice is actually playing, the room mic
      // may feed HIS OWN words ("wait a moment, sir") back into this
      // recognizer. A bare stop-phrase is trusted only while he is silent;
      // while audio is audible, the user must use the wake word
      // ("stop, Jarvis") — which is exactly how interruptions are phrased
      // in normal use.
      if (voice.active() && source === "stop-phrase") return;
      bargeIn.stop();
      bargeInAbortRef.current?.abort(); // stop the stream source first
      bargeInAbortRef.current = null;
      voice.onPlaybackComplete = null; // quiet halt, not settle
      voice.stop();
      busyRef.current = false;
      pendingResendRef.current = null;
      showToast(source === "wake-word" ? "Yes, sir." : "Stopped, sir.");
      startListeningRef.current();
    };
    bargeIn.onUnavailable = (reason: string) => showToast(`Interruption: ${reason}`);
    return () => {
      bargeIn.stop();
      bargeIn.onTrigger = null;
      bargeIn.onUnavailable = null;
    };
  }, [showToast, voice, bargeIn]);

  const toggleTalk = useCallback(async () => {
    if (phaseRef.current === "listening") {
      speech.stop();
      setPhase("idle");
      void armWake();
      return;
    }
    if (busyRef.current) return;
    autoListenRef.current = true;
    handsFreeRef.current = true;
    setWakeArmed(true);
    voice.unlock();
    void startListening();
  }, [armWake, speech, startListening, voice]);

  const toggleHandsFree = useCallback(() => {
    if (handsFreeRef.current) {
      handsFreeRef.current = false;
      wake.stop();
      setWakeArmed(false);
      showToast("Hands-free wake off. Tap the chip to re-arm.");
    } else {
      handsFreeRef.current = true;
      showToast("Hands-free wake armed — say “Jarvis” or clap twice.");
      if (phaseRef.current === "idle") void armWakeRef.current();
    }
  }, [armWake, showToast, wake]);

  /* ---- new conversation (classic-frontend newChat) ---- */
  const newChat = useCallback(() => {
    voice.reset();
    closeCamera();
    resetSession();
    setMessages([]);
    setActivityEntries([]);
    setActivityOpen(false);
    setSearchPayload(null);
    setSearchOpen(false);
    setSettingsOpen(false);
    showToast("Fresh deck, sir.");
  }, [closeCamera, showToast, voice]);

  /* ---- arm standby on load (classic frontend init: enterStandby @ 1500ms,
       no gesture required) ---- */
  useEffect(() => {
    const t = window.setTimeout(() => {
      if (loadSettings().handsFreeWake) void armWake();
    }, 1500);
    const armOnInteraction = () => {
      if (
        handsFreeRef.current &&
        !busyRef.current &&
        phaseRef.current === "idle"
      ) {
        void armWake();
      }
    };
    window.addEventListener("pointerdown", armOnInteraction);
    return () => {
      window.clearTimeout(t);
      window.removeEventListener("pointerdown", armOnInteraction);
    };
  }, [armWake]);

  /* ---- keyboard: SPACE toggles listening, ESC drops to standby ---- */
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.code === "Space") {
        e.preventDefault();
        void toggleTalk();
      } else if (e.key === "Escape" && phaseRef.current === "listening") {
        speech.stop();
        setPhase("idle");
        void armWake();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleTalk, speech, armWake]);

  const selectNav = useCallback(
    (id: string) => {
      setActiveNav(id);
      if (id === "conversations") {
        setChatOpen(true);
        return;
      }
      const item = NAV_ITEMS.find((n) => n.id === id);
      if (item && !item.online) {
        showToast(`${item.label.toUpperCase()} — MODULE OFFLINE`);
      }
    },
    [showToast],
  );

  const briefing = useCallback(() => {
    setChatOpen(true);
    void sendRef.current?.("Give me an executive briefing, Jarvis.");
  }, []);

  const busy = phase === "thinking" || phase === "speaking";
  const handsFreeOn = handsFreeRef.current && settings.handsFreeWake;

  return (
    <div className="app">
      <TopBar
        online={online}
        phase={phase}
        onSettings={() => setSettingsOpen((o) => !o)}
        settingsOpen={settingsOpen}
        onActivity={() => setActivityOpen((o) => !o)}
        activityOpen={activityOpen}
        hasActivity={activityEntries.length > 0}
        onSearch={() => setSearchOpen((o) => !o)}
        searchOpen={searchOpen}
        hasSearch={!!searchPayload}
        onNewChat={newChat}
      />
      <NavRail
        activeId={activeNav}
        onSelect={selectNav}
        mic={mic}
        phase={phase}
        onSpeak={() => void toggleTalk()}
        micError={micError}
        online={online}
      />
      <main className="stage">
        <OrbStage phase={phase} mic={mic} voice={voice} onOrbClick={() => void toggleTalk()} />
        <ActivityFeed
          open={activityOpen}
          entries={activityEntries}
          placeholder={phase === "thinking" ? "Processing, sir…" : null}
          onClose={() => setActivityOpen(false)}
        />
        <SearchResultsPanel
          open={searchOpen}
          payload={searchPayload}
          onClose={() => setSearchOpen(false)}
        />
        <MapWidget
          open={mapOpen}
          payload={mapPayload}
          onClose={() => setMapOpen(false)}
        />
        <SettingsPanel
          open={settingsOpen}
          settings={settings}
          onChange={updateSettings}
          onClose={() => setSettingsOpen(false)}
        />
        <ChatWidget
          open={chatOpen}
          onToggle={() => setChatOpen((o) => !o)}
          messages={messages}
          phase={phase}
          online={online}
          interim={speech.interim}
          onSend={(t) => void send(t)}
          busy={busy}
          welcome={welcome}
          ttsOn={ttsOn}
          onToggleTts={toggleTts}
          camOn={!!camStreamRef.current}
          onToggleCam={toggleCam}
          visionMode={visionMode}
          onToggleVision={toggleVision}
          onNewChat={newChat}
          notify={showToast}
          onTaskUpdate={updateTask}
        />
      </main>
      <StatusBar
        phase={phase}
        online={online}
        onTalk={() => void toggleTalk()}
        onBriefing={briefing}
        handsFreeOn={handsFreeOn}
        wakeArmed={wakeArmed}
        onToggleHandsFree={toggleHandsFree}
      />
      {/* The camera panel (and its <video>) stay MOUNTED at all times —
          classic-frontend parity: the <video> is always in the DOM, so a
          frame can be grabbed the instant a vision turn needs one. When the
          camera is closed it is parked off-screen (not display:none, which
          would pause frame production). */}
      <div
        className={`cam-panel${camMin ? " cam-panel-minimised" : ""}${camOpen ? "" : " cam-panel-offscreen"}`}
        role="region"
        aria-label="Camera feed"
      >
          <div className="cam-head">
            <span className="cam-title">
              CAMERA FEED
              {visionMode && <span className="cam-live-tag">VISION LIVE</span>}
            </span>
            <button
              type="button"
              className="cam-minimise"
              onClick={() => setCamMin((m) => !m)}
              title={camMin ? "Restore feed" : "Minimise feed"}
              aria-label={camMin ? "Restore camera feed" : "Minimise camera feed"}
            >
              <Icon d={camMin ? GLYPHS.cam : GLYPHS.minus} size={12} />
            </button>
            <button
              type="button"
              className="cam-close"
              onClick={closeCamera}
              title="Close camera"
              aria-label="Close camera"
            >
              <Icon d={GLYPHS.x} size={12} />
            </button>
          </div>
          <video ref={camVideoRef} autoPlay playsInline muted className="cam-video" />
          <div className="cam-foot">LIVE · MIRROR</div>
      </div>
      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
