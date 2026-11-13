/**
 * Command detection — ported verbatim in spirit from the classic JARVIS
 * frontend (frontend/script.js):
 *
 *  - closure/shutdown commands ("goodbye", "shut down", "go to sleep", …)
 *    are intercepted client-side; the spoken goodbye uses the core's cloned
 *    voice and JARVIS falls back to wake-word-only standby;
 *  - camera/vision queries ("what do you see?", …) attach a live camera
 *    frame to the message.
 *
 * Keeping these on the client matches the proven old-frontend behavior:
 * a "goodbye" never round-trips through the LLM.
 */

const SHUTDOWN_PATTERNS = [
  /\bbye\b/i,
  /\bgood\s?byes?\b/i,
  /\bsee\s?ya\b/i,
  /\bsee\s?you\b/i,
  /\bthat'?s\s?all\b/i,
  /\bshut\s?down\b/i,
  /\bshut\s+it\s+down\b/i,
  /\bpower\s?(down|off)\b/i,
  /\bshut\s?(off|down)\b/i,
  /\bgood\s?night\b/i,
  /\bnight\s?night\b/i,
  /\bgoodbye\s+jarvis\b/i,
  /\bgo\s?to\s?sleep\b/i,
  /\bstop\s?listening\b/i,
  /\blog\s?off\b/i,
  /\bsign\s?off\b/i,
];

export const SHUTDOWN_GOODBYE =
  'Goodbye, sir. Powering down. Say "wake up Jarvis" or "hey Jarvis" whenever you need me back.';

/** True when the message is a short, directive closure command. */
export function isShutdownCommand(text: string): boolean {
  if (!text || typeof text !== "string") return false;
  const t = text.trim();
  // Keep it short and directive: a long message containing "bye" mid-word
  // is almost certainly not a shutdown.
  const compact = t.toLowerCase().replace(/[^\w\s]/g, " ").replace(/\s+/g, " ").trim();
  if (compact.length > 60) return false;
  return SHUTDOWN_PATTERNS.some((r) => r.test(t));
}

const CAMERA_QUERY_PATTERNS = [
  /what\s+(can|do)\s+you\s+see/i,
  /can\s+you\s+see/i,
  /describe\s+(what\s+you\s+see|this|the\s+image)/i,
  /what('s|s)\sss+in\sss+(this\sss+)?(picture|image)/i,
  /what\s+do\s+i\s+look\s+like/i,
  /what\s+(am\s+i\s+)?holding/i,
  /show\s+me\s+what\s+you\s+see/i,
];

/** True when the message is a vision question that wants a camera frame. */
export function isCameraQuery(text: string | null | undefined): boolean {
  if (!text || typeof text !== "string") return false;
  const t = text.trim().toLowerCase();
  return (
    CAMERA_QUERY_PATTERNS.some((r) => r.test(t)) ||
    (t.includes("see") && (t.includes("what") || t.includes("describe")))
  );
}

/** Time-of-day greeting used on the welcome screen (old-frontend wording). */
export function timeGreeting(): string {
  const h = new Date().getHours();
  if (h < 12) return "Good morning.";
  if (h < 17) return "Good afternoon.";
  if (h < 22) return "Good evening.";
  return "Burning the midnight oil?";
}

/** Suggested first commands (the classic frontend's welcome chips). */
export const WELCOME_CHIPS: { label: string; msg: string }[] = [
  { label: "What can you do?", msg: "What can you do?" },
  { label: "Open YouTube", msg: "Open YouTube for me" },
  { label: "Fun fact", msg: "Tell me a fun fact" },
  { label: "Play music", msg: "Play some music" },
];
