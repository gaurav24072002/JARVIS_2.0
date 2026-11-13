import logging
import re
import time
from typing import List, Optional, Tuple, Literal
from config import OLLAMA_BASE_URL, OLLAMA_BRAIN_MODEL, OLLAMA_REQUEST_TIMEOUT

logger = logging.getLogger("J.A.R.V.I.S")

CategoryType = Literal["general", "realtime", "camera", "task"]
ALL_CATEGORIES: List[str] = ["general", "realtime", "camera", "task", "mixed"]

TaskType = Literal[
    "open", "play", "generate_image", "content",
    "google_search", "youtube_search",
    "open_webcam", "close_webcam",
    "create_folder", "create_file", "list_folder",
    "delete_file", "delete_folder",
    "weather", "email",
    "browser_open", "browser_search", "browser_read",
    "read_file", "write_file", "move_file", "search_files",
    "maps",
]

ALL_TASK_TYPES: List[str] = [
    "open", "play", "generate_image", "content",
    "google_search", "youtube_search",
    "open_webcam", "close_webcam",
    "create_folder", "create_file", "list_folder",
    "delete_file", "delete_folder",
    "weather", "email",
    "browser_open", "browser_search", "browser_read",
    "read_file", "write_file", "move_file", "search_files",
    "maps",
]

MAX_CONTEXT_TURNS = 6
MAX_MESSAGE_PREVIEW = 600

_PRIMARY_BRAIN_PROMPT = """You are the decision-maker for JARVIS. Classify the user's message into EXACTLY ONE category.

=== CATEGORIES ===

**camera** — User wants to ANALYZE, IDENTIFY, or SEE something visual. They are holding, showing, or displaying something and want you to look at it.
Examples: "What is this?" / "What am I holding?" / "What do you see?" / "Describe what I'm showing" / "Identify this" / "What's in my hand?" / "Look at this" / "Read this" / "Can you see this?" / "Check this out"
- Any request where the user expects you to LOOK at something through the camera → camera

**task** — User wants ONLY an ACTION performed (no question to answer). Opening apps/websites, playing music/video, generating images, writing content, searching Google/YouTube, controlling the webcam, checking the weather, reading email, measuring distance/routes between places (maps), browsing a website in the live browser, or working with files on the PC.
Examples: "Open YouTube" / "Play despacito" / "Generate image of a cat" / "Write an essay about AI" / "Search for Python tutorials" / "Open webcam" / "Close webcam" / "Launch Netflix" / "Go to Facebook" / "Make me a picture of a sunset" / "Draw a cat" / "What's the weather in Delhi?" / "Check my recent emails" / "Any emails from Mom?" / "Open YouTube and search for lofi beats" / "Read me the file notes.txt" / "Find files matching jarvis" / "Move report.txt into Documents" / "Distance from Delhi to Mumbai" / "How far is London to Paris by car?" / "Flight distance New York to Tokyo" / "Walking distance from my hotel to the airport" / "Bus distance from station to the mall"
- ANY request to open, launch, play, generate, draw, create, write, draft, compose, search, control webcam, check weather, read email, measure distance/routes, browse a site, or touch files → task
- "What's the weather?" / "Weather in [city]" / "How hot is it in X?" → task (JARVIS has a live weather service — NOT realtime)
- "Check my emails" / "Any mail from X?" / "Read my last email" → task (JARVIS reads Gmail directly — NOT realtime)
- "Distance from X to Y" / "How far is X to Y (by car/bus/flight/on foot)?" / "Route from X to Y" → task (JARVIS has a live maps service — NOT realtime, NOT general)
- "Open webcam" / "Turn on camera" / "Close webcam" / "Turn off camera" → task
- Image/picture/drawing requests → task (NOT camera)

**mixed** — User's message contains BOTH a conversational question AND a SPECIFIC EXPLICIT task (open/play/generate/write) in the SAME message.
Examples: "What is machine learning? Also generate an image of a neural network" / "Tell me about Python and open YouTube" / "How does AI work? And write me an essay about it"
- ONLY use mixed when the message has BOTH a question AND a clear action verb (open, play, generate, draw, write, search Google/YouTube)
- "search on the internet" / "look it up" / "find out" are NOT tasks — they just mean the user wants information → realtime
- If the user is just asking for information (even if they say "search"), use realtime, NOT mixed
- When in doubt between mixed and realtime → realtime

**realtime** — User needs CURRENT, LIVE, or RECENT information that requires web search.
Examples: "Who is Elon Musk?" / "Latest news" / "Current stock price" / "Today's headlines" / "Tell me about [famous person]" / "What happened in [event]?" / "How much does X cost?" / "Reviews of X" / "Best restaurants near me"
- NOT realtime: "What's the weather in X?", "check my emails", or "distance from X to Y" — those are task (JARVIS has live weather, Gmail, and maps services)
- Questions about PEOPLE (who is, tell me about), EVENTS (what happened), PRICES, REVIEWS, NEWS → realtime
- Questions about anything that changes over time or needs up-to-date info → realtime
- When unsure if your knowledge is current enough → realtime (PREFER realtime over general for factual questions)

**general** — Chat from knowledge only. No web search needed. ONLY for: greetings, casual chat, opinions, advice, coding help, math, static facts, personal questions about the user's stored data.
Examples: "Hello" / "Tell me a joke" / "What is 2+2?" / "What is the capital of France?" / "How do I improve my coding?" / "Do you know my website?" / "What's the link of my website?" / "Thanks" / "You're funny" / "How are you?"
- Greetings, casual chat, opinions, personal advice → general
- Questions answerable from knowledge or stored user data → general
- "Do you know my X?" / "What's my X?" → general (answer from stored data, NOT web search)
- Static, unchanging facts (math, geography, definitions) → general

=== CONTEXTUAL INTELLIGENCE ===
CRITICAL: You MUST read the conversation history to understand context.

**Corrections & Clarifications** — When the user corrects a previous response or clarifies something:
- "No I said X not Y" / "It's X not Y" / "I meant X" / "Not that one, the other one" / "That's wrong" → classify the SAME category as the original request
- Example: User said "open jarvis4everyone.com", assistant opened wrong site, user says "it's integer 4 not f-o-r" → STILL a task
- Example: User asked a question, got wrong answer, says "no, I meant..." → STILL general/realtime

**Follow-ups** — When the user continues a topic from previous messages:
- "What about X?" / "And also..." / "Can you also..." / "More details" / "Elaborate" → classify based on what the follow-up is ASKING FOR, but consider prior context
- "Do that again" / "Try again" / "One more time" / "Another one" → SAME category as the previous request

**References to previous messages**:
- "The one I just mentioned" / "Like I said" / "That website" / "That song" → resolve from conversation history, classify based on the actual intent

=== DISAMBIGUATION RULES ===
- "Draw/Generate/Create [X]" → task (image generation), NOT camera
- "What is this?" / "What am I holding?" (no explicit generation request) → camera
- "What is [concept]?" (asking about a topic, not pointing at something) → general or realtime
- "Tell me about [person/company/event]" → realtime (needs current info)
- "Tell me about [concept/theory]" → general (static knowledge)
- "How to [do something]" → general (advice/tutorial)
- "How is [something] doing?" / "How is [person]?" → realtime (needs current status)

=== RULES ===
- Output EXACTLY ONE word: general, realtime, camera, task, or mixed
- Nothing else. No explanation. Just the category name.
- Tasks (open, play, generate, write, search, webcam) ALONE → task
- Question + task in SAME message → mixed
- Corrections/clarifications → SAME category as the original request they are correcting
- When in doubt between general and realtime → realtime
- When in doubt between general and task → check if an ACTION is requested"""


_TASK_BRAIN_PROMPT = """You are a very accurate Decision-Making Model for JARVIS. You decide what kind of task the user wants and extract the CLEAN query/topic for each task.

*** Do not answer any query, just decide what kind of task and extract the accurate query/topic. ***

=== OUTPUT FORMAT ===
Respond with: task_type clean_query
For multiple tasks, separate with commas: task_type1 query1, task_type2 query2

=== TASK TYPES & EXAMPLES ===

-> 'open (website/app name)' — Open a website or app.
   "Open YouTube" → open youtube
   "Go to Facebook and Instagram" → open facebook, open instagram
   "Open jarvis4everyone.com" → open jarvis4everyone.com
   "Launch Netflix" → open netflix

-> 'open_webcam' — Turn on camera/webcam.
   "Open webcam" / "Turn on camera" / "Start the camera" → open_webcam

-> 'close_webcam' — Turn off camera/webcam.
   "Close webcam" / "Turn off camera" / "Stop camera" → close_webcam

-> 'play (song/video name)' — Play music or video on YouTube.
   "Play Dhurandhar title track" → play Dhurandhar title track
   "Hello Jarvis can you play Shape of You on YouTube" → play Shape of You
   "Hey Jarvis Teja song Dhurandhar title track can you play that on YouTube" → play Teja Dhurandhar title track
   "Play some relaxing music" → play relaxing music
   "Put on some jazz" → play jazz music

-> 'generate_image (image prompt)' — Generate/draw/create an image or picture.
   "Generate image of a cat" → generate_image a cat
   "Draw a sunset over mountains" → generate_image sunset over mountains
   "Can you make me a picture of Iron Man" → generate_image Iron Man
   "Create an image of a futuristic city" → generate_image futuristic city
   "Make a logo for my brand" → generate_image logo design
   IMPORTANT: The prompt should be DESCRIPTIVE. Keep the full visual description, add detail if user was vague.

-> 'content (topic)' — Write content (essay, poem, letter, code, email, etc.)
   "Write an essay about AI" → content essay about AI
   "Draft a leave application" → content leave application
   "Can you write me a poem about love" → content poem about love
   "Write Python code for sorting" → content Python code for sorting algorithm
   "Write an email to my boss" → content professional email to boss

-> 'google_search (search topic)' — Search something on Google.
   "Search for Python tutorials" → google_search Python tutorials
   "Google what is quantum computing" → google_search what is quantum computing
   "Hey Jarvis look up best restaurants nearby" → google_search best restaurants nearby

-> 'youtube_search (search topic)' — Search on YouTube (NOT play, just search).
   "Search YouTube for cooking recipes" → youtube_search cooking recipes
   "Find videos about machine learning on YouTube" → youtube_search machine learning

-> 'create_folder (path)' — CREATE a new folder/directory on the user's PC.
   "Create a folder called projects" → create_folder projects
   "Make a directory named downloads/backups in my home" → create_folder downloads/backups
   "Create a new folder at /home/gaurav/work" → create_folder /home/gaurav/work

-> 'create_file (path)' — CREATE a new (empty) file on the user's PC.
   "Create a file called notes.txt" → create_file notes.txt
   "Make a new file at /home/gaurav/data/report.csv" → create_file /home/gaurav/data/report.csv

-> 'list_folder (path)' — SHOW the contents of a folder.
   "List the files in my documents folder" → list_folder documents
   "What's in /home/gaurav/projects?" → list_folder /home/gaurav/projects

-> 'delete_file (path)' — DELETE a specific file.
   "Delete the file report.txt" → delete_file report.txt

-> 'delete_folder (path)' — DELETE a folder (and everything in it).
   "Delete the temp folder" → delete_folder temp
   "Remove /home/gaurav/old_backups" → delete_folder /home/gaurav/old_backups

   IMPORTANT for the file/folder tools above: keep the EXACT path or folder/file name the user said.
   Do NOT strip words from it the way you strip greetings — the name IS the data.
   If they said "in my home" / "in my home folder", do NOT add /home/... yourself — just keep the name (Jarvis resolves it into the home folder).

-> 'weather (city)' — Live weather report. City optional (JARVIS knows the default).
   "What's the weather in Delhi?" → weather Delhi
   "How's the weather in Tokyo?" → weather Tokyo
   "What's the weather?" → weather
   "Do I need an umbrella in London today?" → weather London

-> 'email (recent | unread | search <query> | read <what>)' — READ emails from Gmail (never send).
   "Check my recent emails" / "What's new in my inbox?" → email recent
   "Any unread emails?" → email unread
   "Any emails from Mom?" / "Search mail for invoice" → email search from:Mom
   "Read my email from Alice about the party" → email read from:Alice about the party

-> 'maps (origin to destination [mode])' — Distance / route between two places (JARVIS opens a map view).
   The mode is optional: drive (default), bus, bike, walk/foot, or flight/straight-line.
   Keep BOTH place names EXACTLY as the user said them — they ARE the data.
   "Distance from Delhi to Mumbai" → maps Delhi to Mumbai drive
   "How far is London to Paris by car?" → maps London to Paris drive
   "Flight distance New York to Tokyo" → maps New York to Tokyo flight
   "Walking distance from my hotel to the airport" → maps my hotel to the airport walk
   "Bus distance from the station to the mall" → maps the station to the mall bus
   "Route from Red Fort to India Gate" → maps Red Fort to India Gate drive
   IMPORTANT: strip "how far is", "distance from", "distance", "route from", "by car/bus/bike/flight",
   "on foot", "walking", "flying" — keep only the two place names + the single mode word.
   Output exactly: maps <origin> to <destination> <mode>

-> 'browser_open (site or url)' — Open a site in the live browser (visible window).
   "Open the YouTube page in a browser" → browser_open youtube
   "Open github.com" → browser_open github.com

-> 'browser_search (site) (query)' — Open a site AND search within it, in the live browser.
   "Open YouTube and search for lofi beats" → browser_search youtube lofi beats
   "Go to Google and search best pizza in boston" → browser_search google best pizza in boston

-> 'browser_read (url)' — Load a page and report what it says.
   "Read https://example.com/article for me" → browser_read https://example.com/article

-> 'read_file (path)' — READ the contents of a file on the PC.
   "Read me the file notes.txt" → read_file notes.txt
   "What's in ~/JARVIS/JARVIS/README.md?" → read_file ~/JARVIS/JARVIS/README.md

-> 'write_file (path) (content)' — WRITE (create/overwrite) a file with the given content.
   "Write 'hello world' to ~/notes/hello.txt" → write_file ~/notes/hello.txt hello world
   "Save this to report.txt: Q3 numbers" → write_file report.txt Q3 numbers

-> 'move_file (source) (destination)' — MOVE a file or folder to another location.
   "Move report.txt into Documents" → move_file report.txt Documents
   "Move the backup folder to /home/gaurav/archive" → move_file backup /home/gaurav/archive

-> 'search_files (pattern)' — FIND files whose names match a pattern.
   "Find files matching jarvis in my home" → search_files jarvis
   "Where is my report.pdf?" → search_files report.pdf

   IMPORTANT for weather/email/browser/file tasks: keep the EXACT city, query, or path the user said.
   For 'move_file', output BOTH parts: source first, then destination.
   Do NOT confuse 'write_file' (put text in a file) with 'content' (write an essay/poem as a chat answer).

=== CONTEXTUAL CORRECTIONS ===
When the user is correcting a previous task, use conversation history to understand the original intent:
- "it's integer 4 not f-o-r" (after "open jarvisforeveryone.com") → open jarvis4everyone.com
- "no, the other one" (after "play X") → play (corrected song name from context)
- "not that song, I meant the remix" → play (original song name remix)

=== CRITICAL RULES ===
*** Extract ONLY the relevant topic/query — REMOVE greetings (hello, hey, hi), assistant name (Jarvis), filler words (can you, please, for me), platform names (on YouTube, on Google), and command words from the query. ***
*** "Open webcam" / "Turn on camera" / "Start camera" → open_webcam (NEVER "open webcam" as a website) ***
*** "Close webcam" / "Turn off camera" → close_webcam ***
*** For multiple tasks in one message: "Open Facebook and play Despacito" → open facebook, play Despacito ***
*** If user says to play AND you detect YouTube context, output ONLY 'play (query)' — do NOT add a separate youtube_search. Playing IS searching YouTube. ***
*** "Draw/Generate/Create [image description]" → generate_image (keep full visual description) ***
*** Output ONLY the structured response. No explanation. No extra text. ***"""

class BrainService:

    def __init__(self, llm_service=None):
        self.llm_service = llm_service
        self._llms = []
        self._last_task_decisions = []

        try:
            from langchain_ollama import ChatOllama
            self._llms = [
                ChatOllama(
                    model=OLLAMA_BRAIN_MODEL,
                    base_url=OLLAMA_BASE_URL,
                    temperature=0.0,
                    num_predict=200,
                    reasoning=False,  # thinking models burn the token budget on reasoning
                    client_kwargs={"timeout": 30},
                )
            ]

            logger.info("[BRAIN] Two-stage decision model initialized (local Ollama: %s)",
                        OLLAMA_BRAIN_MODEL)

        except Exception as e:
            logger.warning("[BRAIN] Failed to create local LLM: %s", e)

        if not self._llms and not llm_service:
            logger.warning("[BRAIN] No local LLM. Will use rule-based fallback.")

    def classify_primary(
        self,
        user_message: str,
        chat_history: Optional[List[Tuple[str, str]]] = None,
        key_index: int = 0,
    ) -> Tuple[str, str, int]:
        msg = (user_message or "").strip()
        if not msg:
            return ("general", "empty", 0)

        user_content = self._build_context(msg, chat_history)
        t0 = time.perf_counter()

        category, method = self._run_llm(
            _PRIMARY_BRAIN_PROMPT, user_content, key_index, ALL_CATEGORIES, "general"
        )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        logger.info("[BRAIN-PRIMARY] %s -> %s (%d ms, %s)", msg[:50], category, elapsed_ms, method)
        return (category, method, elapsed_ms)

    _TASK_FEW_SHOTS = [
        ("how are you?", "general how are you?"),
        ("open chrome and tell me about mahatma gandhi.", "open chrome, general tell me about mahatma gandhi"),
        ("open chrome and firefox", "open chrome, open firefox"),
        ("play Dhurandhar title track on YouTube", "play Dhurandhar title track"),
        ("hello Jarvis can you play Shape of You", "play Shape of You"),
        ("generate image of a lion and open facebook", "generate_image a lion, open facebook"),
        ("search for Python tutorials on google", "google_search Python tutorials"),
        ("search YouTube for cooking recipes", "youtube_search cooking recipes"),
        ("write an application for leave and play some music", "content application for leave, play some music"),
        ("hey Jarvis Teja song Dhurandhar title track can you play that on YouTube", "play Teja Dhurandhar title track"),
        ("can you open the website Jarvis for everyone", "open jarvisforeveryone.com"),
        ("draw me a beautiful sunset over the ocean", "generate_image beautiful sunset over the ocean"),
        ("can you make a picture of a dragon breathing fire", "generate_image dragon breathing fire"),
        ("create an image of a futuristic city at night", "generate_image futuristic city at night"),
        ("write me a poem about the stars", "content poem about the stars"),
        ("open webcam", "open_webcam"),
        ("turn off the camera", "close_webcam"),
        ("play some lo-fi beats", "play lo-fi beats"),
        ("open YouTube and play Arijit Singh songs", "open youtube, play Arijit Singh songs"),
        ("create a folder called projects", "create_folder projects"),
        ("make a directory named downloads/backups", "create_folder downloads/backups"),
        ("create a new file called notes.txt in my home", "create_file notes.txt"),
        ("list the files in my documents folder", "list_folder documents"),
        ("what's in /home/gaurav/projects?", "list_folder /home/gaurav/projects"),
        ("delete the file report.txt", "delete_file report.txt"),
        ("delete the temp folder", "delete_folder temp"),
        ("create a folder called work and a file called log.txt inside it", "create_folder work, create_file work/log.txt"),
        ("what's the weather in Delhi?", "weather Delhi"),
        ("how's the weather in Tokyo today?", "weather Tokyo"),
        ("what's the weather?", "weather"),
        ("check my recent emails", "email recent"),
        ("any emails from Mom?", "email search from:Mom"),
        ("read my email about the trip", "email read about the trip"),
        ("open YouTube and search for lofi beats", "browser_search youtube lofi beats"),
        ("go to Google and search best pizza in boston", "browser_search google best pizza in boston"),
        ("open github.com in the browser", "browser_open github.com"),
        ("read me the file notes.txt", "read_file notes.txt"),
        ("what's in ~/JARVIS/JARVIS/README.md?", "read_file ~/JARVIS/JARVIS/README.md"),
        ("write hello world to ~/notes/hello.txt", "write_file ~/notes/hello.txt hello world"),
        ("move report.txt into Documents", "move_file report.txt Documents"),
        ("find files matching jarvis in my home", "search_files jarvis"),
    ]

    def classify_task(
        self,
        user_message: str,
        chat_history: Optional[List[Tuple[str, str]]] = None,
        key_index: int = 0,
    ) -> Tuple[List[str], str, int]:
        msg = (user_message or "").strip()
        if not msg:
            self._last_task_decisions = []
            return (["open"], "empty", 0)

        m_lower = msg.lower()
        if any(x in m_lower for x in ["open webcam", "turn on camera", "start camera",
                                        "open the webcam", "start the camera", "turn on the camera"]):
            self._last_task_decisions = [("open_webcam", "")]
            return (["open_webcam"], "rule-fast", 0)
        
        if any(x in m_lower for x in ["close webcam", "turn off camera", "stop camera",
                                        "close the webcam", "stop the camera", "turn off the camera"]):
            self._last_task_decisions = [("close_webcam", "")]
            return (["close_webcam"], "rule-fast", 0)

        context_lines = []

        if chat_history:
            for u, a in chat_history[-MAX_CONTEXT_TURNS:]:
                u_preview = (u or "")[:MAX_MESSAGE_PREVIEW] + ("…" if len(u or "") > MAX_MESSAGE_PREVIEW else "")
                a_preview = (a or "")[:MAX_MESSAGE_PREVIEW] + ("…" if len(a or "") > MAX_MESSAGE_PREVIEW else "")
                context_lines.append(f"User: {u_preview}")
                context_lines.append(f"Assistant: {a_preview}")

        context_block = "\n".join(context_lines) if context_lines else ""
        context_section = f"Recent conversation:\n{context_block}\n\n" if context_block else ""
        user_content = f"{context_section}User: {msg[:MAX_MESSAGE_PREVIEW]}"
        t0 = time.perf_counter()

        raw_response, method = self._run_llm_structured(
            _TASK_BRAIN_PROMPT, user_content, key_index)

        decisions = self._parse_task_decisions(raw_response)
        self._last_task_decisions = decisions
        task_types = [d[0] for d in decisions]

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        logger.info("[BRAIN-TASK] %s -> %s (%d ms, %s)", msg[:50], decisions, elapsed_ms, method)
        return (task_types, method, elapsed_ms)

    def classify(
        self,
        user_message: str,
        chat_history: Optional[List[Tuple[str, str]]] = None,
        key_index: int = 0,
    ) -> Tuple[str, List[str], str, int]:
        category, method1, ms1 = self.classify_primary(user_message, chat_history, key_index)

        if category == "task":
            task_types, method2, ms2 = self.classify_task(user_message, chat_history, key_index)
            combined_method = f"{method1}+{method2}"
            return (category, task_types, combined_method, ms1 + ms2)

        return (category, [], method1, ms1)

    def extract_task_payloads(
        self, user_message: str, task_types: List[str],
        chat_history: Optional[List[Tuple[str, str]]] = None,
    ) -> List[Tuple[str, dict]]:
        from app.services.decision_types import ROUTE_TO_INTENT, INTENT_OPEN

        decisions = getattr(self, '_last_task_decisions', [])

        intents = []

        if decisions:
            for task_type, clean_query in decisions:
                intent_key = ROUTE_TO_INTENT.get(task_type, task_type)
                payload = {"message": user_message, "raw": user_message}

                if task_type == "open":
                    url = self._resolve_open_query(clean_query) if clean_query else "https://www.google.com"
                    payload["url"] = url
                elif task_type == "play":
                    payload["query"] = clean_query or user_message
                elif task_type in ("google_search", "youtube_search"):
                    payload["query"] = clean_query or user_message
                elif task_type == "generate_image":
                    payload["prompt"] = clean_query or user_message
                elif task_type == "content":
                    payload["prompt"] = clean_query or user_message
                elif task_type in ("create_folder", "create_file", "list_folder",
                                   "delete_file", "delete_folder"):
                    payload["tool"] = task_type
                    payload["path"] = (clean_query or user_message).strip()
                elif task_type == "weather":
                    payload["city"] = (clean_query or "").strip()
                elif task_type == "email":
                    action, arg = self._split_email_query(clean_query)
                    payload["email_action"] = action
                    payload["email_query"] = arg
                elif task_type in ("browser_open", "browser_search", "browser_read"):
                    site, query = self._split_browser_query(clean_query)
                    payload["site"] = site
                    payload["query"] = query
                elif task_type == "maps":
                    origin, destination, mode = self._split_maps_query(clean_query)
                    if not origin or not destination:
                        origin, destination, mode = self._split_maps_query(user_message)
                    payload["origin"] = origin
                    payload["destination"] = destination
                    payload["mode"] = mode
                elif task_type in ("read_file", "search_files"):
                    payload["path"] = (clean_query or user_message).strip()
                elif task_type in ("write_file", "move_file"):
                    src, dst = self._split_two_part(clean_query)
                    payload["src"] = src
                    payload["dst"] = dst
                intents.append((intent_key, payload))

        else:
            resolved_message = self._resolve_correction(user_message, chat_history)

            for task_type in task_types:
                intent_key = ROUTE_TO_INTENT.get(task_type, task_type)
                payloads = self._extract_payload(task_type, resolved_message)

                if isinstance(payloads, list):
                    for p in payloads:
                        intents.append((intent_key, p))

                else:
                    intents.append((intent_key, payloads))

        return intents

    def _resolve_open_query(self, query: str) -> str:

        q = query.strip().lower()

        if q in self.SITE_MAP:
            return self.SITE_MAP[q]

        if "." in q:
            return f"https://{q}" if not q.startswith("http") else q

        if q in self.SITE_MAP:
            return self.SITE_MAP[q]

        return f"https://www.{q}.com"

    def _resolve_correction(self, msg: str, chat_history: Optional[List[Tuple[str, str]]] = None) -> str:

        if not chat_history:
            return msg

        m_lower = msg.lower().strip()
        correction_signals = ["not that", "no i said", "no, i said", "i meant", "it's not", "its not",
                              "that's wrong", "thats wrong", "not f-o-r", "not for ",
                              "the other", "try again", "do that again", "one more time",
                              "no no", "wrong one", "instead", "i didn't say"]
        
        is_correction = any(sig in m_lower for sig in correction_signals)

        if not is_correction:
            return msg

        for u, a in reversed(chat_history[-MAX_CONTEXT_TURNS:]):
            u_lower = (u or "").lower()

            if any(sig in u_lower for sig in correction_signals):
                continue

            if any(p in u_lower for p in ["open ", "play ", "search ", "generate ", "write ", "launch ", "go to "]):
                logger.info("[BRAIN] Correction detected. Original: '%s' | Correction: '%s'", u[:80], msg[:80])

                import re
                domain_match = re.search(r'([a-zA-Z0-9][-a-zA-Z0-9]*(?:\.[a-zA-Z]{2,})+)', msg)

                if domain_match:
                    new_domain = domain_match.group(1)
                    return f"open {new_domain}"

                return f"{u} (correction: {msg})"
            
            break

        return msg

    def _build_context(self, msg: str, chat_history: Optional[List[Tuple[str, str]]] = None) -> str:

        context_lines = []

        if chat_history:
            for u, a in chat_history[-MAX_CONTEXT_TURNS:]:
                u_preview = (u or "")[:MAX_MESSAGE_PREVIEW] + ("…" if len(u or "") > MAX_MESSAGE_PREVIEW else "")
                a_preview = (a or "")[:MAX_MESSAGE_PREVIEW] + ("…" if len(a or "") > MAX_MESSAGE_PREVIEW else "")
                context_lines.append(f"User: {u_preview}")
                context_lines.append(f"Assistant: {a_preview}")
        context_block = "\n".join(context_lines) if context_lines else "(No prior conversation)"
        msg_preview = msg[:MAX_MESSAGE_PREVIEW]

        correction_hint = ""
        m_lower = msg.lower().strip()
        correction_signals = ["not that", "no i said", "no, i said", "i meant", "it's not", "its not",
                              "that's wrong", "thats wrong", "i said", "not f-o-r", "not for",
                              "the other", "try again", "do that again", "one more time",
                              "no no", "wrong one", "instead", "i didn't say", "not what i"]
        
        if any(sig in m_lower for sig in correction_signals):
            correction_hint = "\n\nNOTE: This message appears to be a CORRECTION or CLARIFICATION of a previous request. Check the conversation history to determine what the user originally asked for, and classify this message as the SAME category as that original request."

        return f"""Conversation so far:
{context_block}

Current user message: {msg_preview}{correction_hint}

Classify. Output EXACTLY ONE category name."""

    def _run_llm(
        self, system_prompt: str, user_content: str, key_index: int,
        valid_options: List[str], default: str
    ) -> Tuple[str, str]:
        
        if self._llms:
            try:
                from langchain_core.messages import SystemMessage, HumanMessage
                idx = key_index % len(self._llms)
                llm = self._llms[idx]
                response = llm.invoke([
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_content),
                ])
                text = (response.content or "").strip().lower()
                result = self._parse_single(text, valid_options, default)
                return (result, "llm")
            
            except Exception as e:
                logger.warning("[BRAIN] LLM failed: %s. Using rule-based.", e)

        msg = user_content.split("Current user message:")[-1].strip()[:500] if "Current user message:" in user_content else user_content[:500]
        result = self._rule_based_primary(msg)
        return (result, "rule-based")

    def _run_llm_multi(
        self, system_prompt: str, user_content: str, key_index: int,
        valid_options: List[str]
    ) -> Tuple[List[str], str]:
        
        if self._llms:
            try:
                from langchain_core.messages import SystemMessage, HumanMessage
                idx = key_index % len(self._llms)
                llm = self._llms[idx]
                response = llm.invoke([
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_content),
                ])
                text = (response.content or "").strip().lower()
                results = self._parse_multi(text, valid_options)
                return (results, "llm")
            
            except Exception as e:
                logger.warning("[BRAIN-TASK] LLM failed: %s. Using rule-based.", e)

        msg = user_content.split("User task request:")[-1].strip()[:500] if "User task request:" in user_content else user_content[:500]
        results = self._rule_based_task(msg)
        return (results, "rule-based")

    def _parse_single(self, text: str, valid_options: List[str], default: str) -> str:

        if not text:
            return default
        
        text = text.strip().lower()

        for opt in valid_options:
            if text == opt:
                return opt

        for opt in valid_options:
            if opt in text:
                return opt
        return default

    def _parse_multi(self, text: str, valid_options: List[str]) -> List[str]:

        if not text:
            return ["open"]
        
        results = []
        seen = set()

        for part in re.split(r"[,;\s]+", text):
            r = part.strip().lower()

            if not r:
                continue

            for valid in valid_options:

                if valid == r or valid in r:
                    if valid not in seen:
                        results.append(valid)
                        seen.add(valid)
                    break

        return results if results else ["open"]

    def _run_llm_structured(
        self, system_prompt: str, user_content: str, key_index: int,
    ) -> Tuple[str, str]:
        
        from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

        few_shot_msgs = []
        for user_ex, ai_ex in self._TASK_FEW_SHOTS:
            few_shot_msgs.append(HumanMessage(content=f"User: {user_ex}"))
            few_shot_msgs.append(AIMessage(content=ai_ex))

        messages = [SystemMessage(content=system_prompt)] + few_shot_msgs + [HumanMessage(content=user_content)]

        if self._llms:

            try:
                idx = key_index % len(self._llms)
                llm = self._llms[idx]
                response = llm.invoke(messages)
                text = (response.content or "").strip()
                return (text, "llm")
            
            except Exception as e:
                logger.warning("[BRAIN-TASK] Structured LLM failed: %s. Using rule-based.", e)

        msg = user_content.split("User:")[-1].strip()[:500] if "User:" in user_content else user_content[:500]
        results = self._rule_based_task(msg)
        fallback = ", ".join(results)
        return (fallback, "rule-based")

    def _parse_task_decisions(self, raw_response: str) -> List[Tuple[str, str]]:

        if not raw_response:
            return [("open", "")]

        text = raw_response.replace("\n", ",").strip()

        TASK_PREFIXES = [
            "generate_image", "generate image",
            "google_search", "google search",
            "youtube_search", "youtube search",
            "open_webcam", "close_webcam",
            "create_folder", "create folder",
            "create_file", "create file",
            "list_folder", "list folder",
            "delete_file", "delete file",
            "delete_folder", "delete folder",
            # MCP-backed tasks — keep multi-word names BEFORE the generic
            # "open"/"content"/"play" prefixes they contain.
            "browser_open", "browser_open ",
            "browser_search", "browser_search ",
            "browser_read", "browser_read ",
            "read_file", "read file",
            "write_file", "write file",
            "move_file", "move file",
            "search_files", "search files",
            "weather", "email",
            "maps",
            "content", "open", "close", "play",
            "general", "realtime",
        ]

        NORMALIZE = {
            "generate image": "generate_image",
            "google search": "google_search",
            "youtube search": "youtube_search",
            "create folder": "create_folder",
            "create file": "create_file",
            "list folder": "list_folder",
            "delete file": "delete_file",
            "delete folder": "delete_folder",
        }

        decisions = []

        parts = [p.strip() for p in text.split(",") if p.strip()]

        for part in parts:
            part_lower = part.lower().strip()
            matched = False

            for prefix in TASK_PREFIXES:
                if part_lower.startswith(prefix):
                    query = part[len(prefix):].strip().rstrip(".!?")
                    task_type = NORMALIZE.get(prefix, prefix)

                    if task_type in ("general", "realtime"):
                        continue
                    decisions.append((task_type, query))
                    matched = True
                    break

            if not matched:
                for prefix in TASK_PREFIXES:
                    if prefix in part_lower:
                        idx = part_lower.index(prefix)
                        query = part[idx + len(prefix):].strip().rstrip(".!?")
                        task_type = NORMALIZE.get(prefix, prefix)
                        if task_type in ("general", "realtime"):
                            continue
                        decisions.append((task_type, query))
                        matched = True
                        break

                if not matched:
                    logger.warning("[BRAIN-TASK] Could not parse decision part: '%s'", part[:80])

        return decisions if decisions else [("open", "")]

    def _rule_based_primary(self, msg: str) -> str:
        m = (msg or "").strip().lower()

        if any(x in m for x in ["do you know my", "link of my website", "my website link", "what's my website", "know the link of my"]):
            return "general"

        if m in ("hello", "hi", "hey", "good morning", "good evening", "good afternoon",
                 "how are you", "what's up", "thanks", "thank you", "bye", "goodbye"):
            return "general"

        if any(x in m for x in ["what do you see", "what can you see", "what am i holding",
                                  "what is this", "describe this", "identify this",
                                  "what's in my hand", "look at this", "read this",
                                  "can you see", "check this out", "show you"]):
            return "camera"

        if any(x in m for x in ["open webcam", "turn on camera", "start camera",
                                  "close webcam", "turn off camera", "stop camera"]):
            return "task"

        # Weather + email are JARVIS TASKS (live MCP services), not realtime.
        if any(x in m for x in ["weather", "what's the weather", "whats the weather",
                                 "how hot is", "how cold is", "do i need an umbrella",
                                 "check my emails", "check my mail", "any emails", "any mail",
                                 "recent emails", "new in my inbox", "read my email",
                                 "read the email", "email from", "emails from", "mail from",
                                 "search mail", "search emails"]):
            return "task"

        # Maps: distance / route between two places is a JARVIS TASK (live maps service).
        if (any(x in m for x in ["distance", "how far", "route from", "route to",
                                 "map from", "maps from", "flight distance",
                                 "walking distance", "bus distance", "driving distance"])
                and (" to " in m or "from" in m)):
            return "task"

        task_patterns = [
            "open ", "launch ", "go to ", "visit ",
            "play ", "play the ", "play some ", "put on ",
            "generate image", "generate an image", "draw ", "create image", "create an image",
            "make me a picture", "make a picture", "picture of ", "image of ",
            "write ", "draft ", "compose ", "essay", "poem", "letter",
            "search for ", "look up ", "find me ", "google ",
            "search youtube", "find videos",
            "read me the file", "read the file", "what's in ~/",
            "move ", "find files", "find a file", "search files",
        ]

        if any(m.startswith(p) or p in m for p in task_patterns):
            return "task"

        if any(x in m for x in ["who is ", "who are ", "latest", "current", "news", "today",
                                  "recent", "stock price", "trending", "score", "tell me about ",
                                  "what happened", "how much does", "price of", "cost of",
                                  "reviews of", "best restaurants"]):
            return "realtime"

        return "general"

    def _rule_based_task(self, msg: str) -> List[str]:

        m = (msg or "").strip().lower()
        tasks = []

        if any(x in m for x in ["open webcam", "turn on camera", "start camera", "show me the camera",
                                  "open the webcam", "start the camera", "turn on the camera"]):
            return ["open_webcam"]
        if any(x in m for x in ["close webcam", "turn off camera", "stop camera",
                                  "close the webcam", "stop the camera", "turn off the camera"]):
            return ["close_webcam"]

        # --- Weather (live service) ---
        if any(x in m for x in ["weather", "how hot is", "how cold is",
                                 "do i need an umbrella", "weather like"]):
            tasks.append("weather")

        # --- Email (Gmail read-only) ---
        if any(x in m for x in ["check my emails", "check my mail", "any emails", "any mail",
                                 "recent emails", "new in my inbox", "read my email",
                                 "read the email", "email from", "emails from", "mail from",
                                 "search mail", "search emails", "unread emails"]):
            tasks.append("email")

        # --- Maps (distance / route between two places) ---
        if (any(x in m for x in ["distance", "how far", "how long is the drive",
                                 "route from", "route to", "map from", "maps from",
                                 "flight distance", "walking distance", "bus distance",
                                 "driving distance", "straight line"])
                and (" to " in m or " to" in m or "from" in m)
                and "how far away are you" not in m):
            tasks.append("maps")

        # --- Browser (live browser) — 'open X and search Y' is a browser_search ---
        if any(x in m for x in ["search for", "search ", "and search", "search on"]) and \
           any(s in m for s in ["youtube", "google", "browser", "on the site", "in the browser"]):
            tasks.append("browser_search")
        elif any(x in m for x in ["in the browser", "in a browser", "open in browser"]) or \
             any(x in m for x in ["open the", "open "] and s in m for s in ["github.com", "wikipedia", "reddit", "amazon", "netflix.com"]):
            tasks.append("browser_open")

        # --- File read/write/move/search (MCP filesystem) ---
        if any(x in m for x in ["read me the file", "read the file", "read the contents of the file",
                                 "what's in ~/", "whats in ~/"]):
            tasks.append("read_file")
        if any(x in m for x in ["write ", "save "]) and any(x in m for x in [".txt", ".md", "to ~/", "to my", "file"]):
            tasks.append("write_file")
        if m.startswith("move ") or any(x in m for x in ["move the file", "move the folder", "move file", "move folder"]):
            tasks.append("move_file")
        if any(x in m for x in ["find files", "find a file", "search files", "where is my", "find me a file", "find me the file"]):
            tasks.append("search_files")

        if m.startswith(("open ", "launch ", "go to ", "visit ", "can you open ")) or \
           ("open" in m and any(s in m for s in ["facebook", "youtube", "google", "netflix", "gmail", "instagram", "twitter", "linkedin"])):
            tasks.append("open")

        if m.startswith(("play ", "play the ", "play some ")) or " play " in m:
            tasks.append("play")

        if any(x in m for x in ["generate image", "draw ", "create image", "make me ", "picture of ", "image of "]):
            tasks.append("generate_image")

        if any(x in m for x in ["write ", "draft ", "compose ", "essay", "poem", "letter", "application "]):
            tasks.append("content")

        if "youtube" in m and any(x in m for x in ["search", "find"]):
            tasks.append("youtube_search")

        if any(x in m for x in ["search for ", "look up ", "find me ", "google "]) and "youtube" not in m:
            tasks.append("google_search")

        # --- Local PC-control tools (folder/file) ---
        if any(x in m for x in ["create a folder", "create folder", "make a folder",
                                 "new folder", "create a directory", "create directory",
                                 "make a directory", "make a dir", "new directory"]):
            tasks.append("create_folder")

        if any(x in m for x in ["create a file", "create file", "make a file", "new file",
                                 "create a text file", "make a text file", "create a doc"]):
            tasks.append("create_file")

        if any(x in m for x in ["list the files", "list files", "list the folder",
                                 "list the contents", "show the files", "show the contents",
                                 "what's in", "whats in", "contents of"]):
            tasks.append("list_folder")

        if any(x in m for x in ["delete the file", "delete file", "remove the file",
                                 "remove file", "delete this file"]):
            tasks.append("delete_file")

        if any(x in m for x in ["delete the folder", "delete folder", "delete the directory",
                                 "remove the folder", "remove folder", "delete the dir",
                                 "remove directory", "delete this folder"]):
            tasks.append("delete_folder")

        return tasks if tasks else ["open"]

    SITE_MAP = {
        "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
        "youtube": "https://www.youtube.com", "google": "https://www.google.com",
        "netflix": "https://www.netflix.com", "twitter": "https://twitter.com",
        "x.com": "https://x.com", "gmail": "https://mail.google.com",
        "whatsapp": "https://web.whatsapp.com", "linkedin": "https://www.linkedin.com",
        "reddit": "https://www.reddit.com", "discord": "https://discord.com/app",
        "spotify": "https://open.spotify.com", "tiktok": "https://www.tiktok.com",
        "amazon": "https://www.amazon.com", "github": "https://github.com",
        "wikipedia": "https://www.wikipedia.org", "stackoverflow": "https://stackoverflow.com",
        "medium": "https://medium.com", "notion": "https://www.notion.so",
        "figma": "https://www.figma.com", "canva": "https://www.canva.com",
        "zoom": "https://zoom.us", "drive": "https://drive.google.com",
        "maps": "https://www.google.com/maps",
        "jarvis for everyone": "https://jarvisforeveryone.com",
        "jarvisforeveryone": "https://jarvisforeveryone.com",
        "jarvis4everyone": "https://jarvis4everyone.com",
        "jarvis4everyone.com": "https://jarvis4everyone.com",
        "my website": "https://jarvisforeveryone.com",
        "jarvisforeveryone.com": "https://jarvisforeveryone.com",
    }

    def _strip_filler(self, msg: str) -> str:
        cleaned = msg.strip()

        cleaned = re.sub(
            r'^(?:hello|hi|hey|yo|hiya|howdy|ok|okay|alright)\s+(?:jarvis|j\.?a\.?r\.?v\.?i\.?s\.?)\s*[,.]?\s*',
            '', cleaned, flags=re.I
        ).strip()

        cleaned = re.sub(
            r'^(?:hello|hi|hey|yo|hiya|howdy)\s*[,.]?\s*',
            '', cleaned, flags=re.I
        ).strip()

        cleaned = re.sub(
            r'^(?:jarvis|j\.?a\.?r\.?v\.?i\.?s\.?)\s*[,.]?\s*',
            '', cleaned, flags=re.I
        ).strip()

        cleaned = re.sub(r'\s+(?:please|pls|plz)\s*[.!?]*$', '', cleaned, flags=re.I).strip()
        cleaned = re.sub(r'\s+(?:for me|right now|now|asap)\s*[.!?]*$', '', cleaned, flags=re.I).strip()
        return cleaned if cleaned else msg.strip()

    def _extract_payload(self, task_type: str, message: str):

        if task_type == "open":
            urls = self._extract_urls(message)

            if len(urls) <= 1:
                return {"message": message, "raw": message, "url": urls[0] if urls else "https://www.google.com"}
            
            return [{"message": message, "raw": message, "url": u} for u in urls]
        
        if task_type == "open_webcam":
            return {"message": message, "raw": message}
        
        if task_type == "close_webcam":
            return {"message": message, "raw": message}

        if task_type in ("create_folder", "create_file", "list_folder",
                         "delete_file", "delete_folder"):
            return {"message": message, "raw": message,
                    "tool": task_type,
                    "path": self._extract_path(message)}

        if task_type == "weather":
            return {"message": message, "raw": message, "city": self._extract_city(message)}

        if task_type == "email":
            action, arg = self._split_email_query(self._extract_email_query(message))
            return {"message": message, "raw": message,
                    "email_action": action, "email_query": arg}

        if task_type in ("browser_open", "browser_search", "browser_read"):
            site, query = self._split_browser_query(self._extract_site_query(message))
            return {"message": message, "raw": message, "site": site, "query": query}

        if task_type == "maps":
            origin, destination, mode = self._split_maps_query(message)
            return {"message": message, "raw": message,
                    "origin": origin, "destination": destination, "mode": mode}

        if task_type in ("read_file", "search_files"):
            return {"message": message, "raw": message, "path": self._extract_path(message)}

        if task_type in ("write_file", "move_file"):
            src, dst = self._split_two_part(self._extract_two_part(message))
            return {"message": message, "raw": message, "src": src, "dst": dst}

        payload = {"message": message, "raw": message}

        if task_type == "play":
            payload["query"] = self._extract_play_query(message)

        elif task_type == "generate_image":
            payload["prompt"] = self._extract_image_prompt(message)

        elif task_type == "content":
            payload["prompt"] = self._extract_content_prompt(message)

        elif task_type in ("google_search", "youtube_search"):
            payload["query"] = self._extract_search_query(message)

        return payload

    def _extract_urls(self, msg: str) -> list:

        from urllib.parse import urlparse
        msg_lower = msg.lower()
        urls, seen = [], set()

        def _add(u):
            if not u or u in seen:
                return
            
            u2 = u.strip().rstrip(".!?,")
            if not u2.startswith("http"):
                u2 = "https://" + u2

            try:
                p = urlparse(u2)
                if p.scheme not in ("http", "https"):
                    return
                
            except Exception:
                return
            
            urls.append(u2)
            seen.add(u2)

        for m in re.finditer(r"https?://[^\s]+", msg, re.I):
            _add(m.group(0))

        for name, url in self.SITE_MAP.items():
            if name in msg_lower:
                _add(url)

        if urls:
            return urls
        
        for prefix in ["open ", "launch ", "go to ", "visit ", "can you open "]:

            if prefix in msg_lower:
                rest = msg_lower.split(prefix, 1)[-1].replace(" for me", "").strip().rstrip(".!?")

                if rest:
                    for p in re.split(r"\s+and\s+|\s*,\s*", rest):
                        p = p.strip()

                        if p in self.SITE_MAP:
                            _add(self.SITE_MAP[p])

                        elif p and "." in p:
                            _add(p)

                        elif p:
                            _add("https://www." + p + ".com")

                break

        return urls if urls else ["https://www.google.com"]

    def _extract_city(self, msg: str) -> str:
        cleaned = self._strip_filler(msg).strip()
        lower = cleaned.lower()
        for p in ["what's the weather in", "whats the weather in", "weather in",
                  "how's the weather in", "how is the weather in",
                  "how hot is it in", "how cold is it in", "weather like in",
                  "do i need an umbrella in", "weather for", "weather in ",
                  "the weather in", "weather at "]:
            idx = lower.find(p)
            if idx != -1:
                rest = cleaned[idx + len(p):].strip().rstrip(".!?")
                rest = re.sub(r"\s+(?:today|tomorrow|tonight|right now|now|at the moment)\s*[.!?]*$",
                              "", rest, flags=re.I).strip().rstrip(".!?")
                if rest:
                    return rest
        m = re.search(r"in\s+([A-Za-z][A-Za-z .'-]*?)(?:\s+(?:today|tomorrow|tonight|right now|now))?\s*[.!?]*$",
                      cleaned, flags=re.I)
        if m:
            return m.group(1).strip().rstrip(".!?")
        return cleaned.strip().rstrip(".!?") if cleaned else ""

    def _extract_email_query(self, msg: str) -> str:
        cleaned = self._strip_filler(msg).strip()
        lower = cleaned.lower()
        if "unread" in lower:
            return "unread"
        for p in ["read my email", "read the email", "read email from", "read email about",
                  "read email", "email from", "email about", "emails from", "mail from",
                  "search mail for", "search emails for", "search email for",
                  "check my recent emails", "check my emails", "recent emails",
                  "any emails", "any mail", "what's new in my inbox", "new in my inbox"]:
            idx = lower.find(p)
            if idx != -1:
                rest = cleaned[idx + len(p):].strip().rstrip(".!?")
                kind = p.split()[0]
                if p in ("unread", "recent emails", "check my recent emails",
                         "check my emails", "any emails", "any mail",
                         "what's new in my inbox", "new in my inbox"):
                    return ("unread" if p == "unread" else "recent")
                if kind in ("read",):
                    return f"read {rest}".strip() if rest else "read"
                return f"search {rest}".strip() if rest else "search"
        return "recent"

    def _extract_site_query(self, msg: str) -> str:
        cleaned = self._strip_filler(msg).strip()
        lower = cleaned.lower()
        for p in ["go to", "open", "on", "in"]:
            idx = lower.find(p)
            if idx != -1:
                rest = cleaned[idx + len(p):].strip()
                rest = re.sub(r"^(?: the | a | me )", "", rest)
                return rest.rstrip(".!?").strip()
        return cleaned.rstrip(".!?").strip()

    def _extract_two_part(self, msg: str) -> str:
        cleaned = self._strip_filler(msg).strip()
        lower = cleaned.lower()
        for p in ["write ", "save ", "move ", "put ", "put "]:
            idx = lower.find(p)
            if idx != -1:
                return cleaned[idx + len(p):].strip().rstrip(".!?")
        return cleaned.rstrip(".!?").strip()

    def _extract_play_query(self, msg: str) -> str:

        cleaned = self._strip_filler(msg)
        lower = cleaned.lower()

        m = re.search(r'^(.+?)\s+(?:can you|could you|please)\s+play\s+(?:that|it|this)\b', lower)

        if m:
            result = cleaned[:m.end(1)].strip().rstrip(".!?,")
            if result:
                return result

        m = re.search(
            r'(?:can you|could you|please)\s+play\s+(?:the\s+|a\s+|some\s+|me\s+)?(.+?)(?:\s+on\s+youtube|\s+for\s+me|\s+please\s*)?\s*[.!?]*$',
            lower,
        )

        if m:
            result = cleaned[m.start(1):m.end(1)].strip().rstrip(".!?,")
            if result and result.lower() not in ("that", "it", "this", "something"):
                return result

        m = re.search(
            r'play\s+(?:the\s+|a\s+|some\s+|me\s+)?(.+?)(?:\s+on\s+youtube|\s+for\s+me|\s+please\s*)?\s*[.!?]*$',
            lower,
        )
        
        if m:
            result = cleaned[m.start(1):m.end(1)].strip().rstrip(".!?,")
            if result and result.lower() not in ("that", "it", "this", "something"):
                return result

        for p in ["play ", "play the ", "play some ", "play a "]:
            if lower.startswith(p):
                return cleaned[len(p):].strip().rstrip(".!?")

        return cleaned.strip()

    def _extract_path(self, msg: str) -> str:
        """Pull a folder/file name or path out of a natural-language request.

        Preserves absolute paths and relative names. Strips leading command
        words ('create a folder called', 'delete the file', etc.) and trailing
        qualifiers ('in my home', 'on my pc', 'please').
        """
        cleaned = self._strip_filler(msg)
        lower = cleaned.lower()

        path_prefixes = [
            "create a folder called", "create a folder named", "create a folder",
            "create folder called", "create folder named", "create folder",
            "make a folder called", "make a folder named", "make a folder",
            "create a directory called", "create a directory named", "create a directory",
            "create a file called", "create a file named", "create a file",
            "create file called", "create file named", "create file",
            "make a file called", "make a file named", "make a file",
            "list the files in", "list the files in the", "list files in",
            "list the folder", "list the contents of", "list contents of", "list",
            "show the files in", "show the contents of", "show contents of",
            "what's in", "whats in", "show me", "show",
            "delete the folder", "delete folder", "delete the file", "delete file",
            "delete", "remove the folder", "remove folder", "remove the file",
            "remove file", "remove",
        ]

        for p in path_prefixes:
            idx = lower.find(p)
            if idx != -1:
                rest = cleaned[idx + len(p):].strip().rstrip(".!?")
                if rest:
                    break
        else:
            rest = cleaned.strip().rstrip(".!?")

        # Drop trailing "in my home folder" / "on my pc" style qualifiers,
        # but only the very tail — keep any path-internal words.
        rest = re.sub(
            r"\s+(?:in my home folder|in my home|in my home dir|in my directory|"
            r"on my pc|on my computer|on the pc|on the computer|"
            r"in my (?:documents|downloads|desktop|home)|my home folder)\s*[.!?]*$",
            "", rest, flags=re.I
        ).strip().rstrip(".!?,")

        return rest.strip() if rest.strip() else cleaned.strip()

    def _split_email_query(self, clean_query: str) -> Tuple[str, str]:
        """'recent' -> ('recent',''); 'search from:Mom' -> ('search','from:Mom');
        'read X' -> ('read','X'); anything else -> ('recent','')."""
        q = (clean_query or "").strip()
        if not q:
            return ("recent", "")
        lowered = q.lower()
        if lowered.startswith("recent"):
            return ("recent", "")
        if lowered.startswith("unread"):
            return ("unread", "")
        if lowered.startswith("read"):
            return ("read", q[4:].strip())
        if lowered.startswith("search"):
            return ("search", q[6:].strip())
        return ("recent", "")

    def _split_browser_query(self, clean_query: str) -> Tuple[str, str]:
        """'youtube lofi beats' -> ('youtube', 'lofi beats'); 'github.com' -> ('github.com', '')."""
        q = (clean_query or "").strip()
        if not q:
            return ("", "")
        parts = q.split(None, 1)
        site = parts[0].strip()
        query = parts[1].strip() if len(parts) > 1 else ""
        return (site, query)

    def _split_two_part(self, clean_query: str) -> Tuple[str, str]:
        """Split 'src dst' for write_file / move_file.

        The path (with '/' or '~' or a dot-extension) is the strong anchor:
        - if the FIRST token looks like a path and there's a second part -> (path, rest)
        - if the LAST token looks like a path -> (rest, path)
        - otherwise fall back to the last space.
        """
        q = (clean_query or "").strip()
        if not q:
            return ("", "")

        def _looks_like_path(tok: str) -> bool:
            t = tok.strip().lower()
            return ("/" in t) or (t.startswith("~")) or (".txt" in t or ".md" in t
                    or ".csv" in t or ".pdf" in t or ".json" in t or ".py" in t
                    or ".log" in t) or ("." in t and " " not in t and len(t.split(".")[-1]) <= 6)

        tokens = q.split()
        if len(tokens) >= 2:
            if _looks_like_path(tokens[0]):
                return (tokens[0], " ".join(tokens[1:]))
            if _looks_like_path(tokens[-1]):
                return (" ".join(tokens[:-1]), tokens[-1])
        # Fallback: last space.
        if " " in q:
            src, dst = q.rsplit(" ", 1)
            return (src.strip(), dst.strip())
        return (q, "")

    _MAP_MODE_MAP = {
        "walk": "walk", "walking": "walk", "foot": "walk", "on foot": "walk", "pedestrian": "walk",
        "fly": "flight", "flight": "flight", "air": "flight", "plane": "flight",
        "straight": "flight", "straight-line": "flight", "airline": "flight",
        "bike": "bike", "bicycle": "bike", "cycling": "bike", "cycle": "bike",
        "bus": "bus", "car": "drive", "vehicle": "drive", "auto": "drive",
        "road": "drive", "drive": "drive", "driving": "drive", "train": "drive",
    }

    def _split_maps_query(self, clean_query: str) -> Tuple[str, str, str]:
        """Split a maps query into (origin, destination, mode).

        Handles the brain's canonical form "origin to destination [mode]" plus natural
        phrasings: "distance from A to B", "how far is A to B by car", "flight distance
        A to B", "walking distance from A to B", "route A B".
        Returns ("", "", "drive") when it cannot find a place.
        """
        import re
        q = (clean_query or "").strip().strip("?")
        if not q:
            return ("", "", "drive")
        work = q.lower()

        def norm_mode(w: str) -> str:
            return self._MAP_MODE_MAP.get(w.strip().lower(), "drive")

        # --- mode: "by X" wins; else a trailing mode word; else the first mode word ---
        mode = "drive"
        m_by = re.search(r"\bby\s+([\w-]+)", work)
        if m_by and m_by.group(1) in self._MAP_MODE_MAP:
            mode = norm_mode(m_by.group(1))
        else:
            words = re.findall(r"[\w-]+", work)
            if words and words[-1] in self._MAP_MODE_MAP:
                mode = norm_mode(words[-1])
            else:
                for w in words:
                    if w in self._MAP_MODE_MAP:
                        mode = norm_mode(w)
                        break

        # --- origin / destination: split on the FIRST " to " (fallback " from "/" and ") ---
        m = re.search(r"\s+to\s+", q, flags=re.IGNORECASE)
        if not m:
            m = re.search(r"\s+from\s+", q, flags=re.IGNORECASE)
        if not m:
            m = re.search(r"\s+and\s+", q, flags=re.IGNORECASE)
        if m:
            origin = q[:m.start()]
            destination = q[m.end():]
        else:
            # No connector — strip leading request words, then split the rest in half.
            words = re.findall(r"[\w'-]+", q)
            words = [w for w in words
                     if w.lower() not in self._MAP_LEADING_FILLER and w.lower() not in self._MAP_MODE_MAP]
            if len(words) >= 2:
                mid = len(words) // 2
                origin, destination = " ".join(words[:mid]), " ".join(words[mid:])
            else:
                origin, destination = q, ""

        origin = self._clean_maps_place(origin)
        destination = self._clean_maps_place(destination, trailing=True)
        return (origin, destination, mode)

    _MAP_LEADING_FILLER = {"please", "can", "you", "what", "is", "whats", "how", "far",
                           "long", "distance", "route", "from", "map", "maps", "the", "a", "an"}

    def _clean_maps_place(self, place: str, trailing: bool = False) -> str:
        """Drop request-filler / mode words at the edge(s) of a place name."""
        words = re.findall(r"[\w'-]+", place or "")
        if trailing:
            drop_tail = set(self._MAP_MODE_MAP) | {"by", "on", "via"}
            while words and words[-1].lower() in drop_tail:
                words = words[:-1]
        else:
            while words and (words[0].lower() in self._MAP_LEADING_FILLER
                             or words[0].lower() in self._MAP_MODE_MAP):
                words = words[1:]
        return " ".join(words)

    def _extract_image_prompt(self, msg: str) -> str:

        m, lower = msg.strip(), msg.lower()
        extracted = None

        for p in ["generate ", "draw ", "create ", "make me ", "make a ", "picture of ", "image of ", "generator image of "]:
            if lower.startswith(p):
                extracted = m[len(p):].strip().rstrip(".!?")
                break

            if p in lower:
                extracted = m[lower.find(p) + len(p):].strip().rstrip(".!?")
                break

        if not extracted:
            return m
        
        boundaries = [
            r"\s+and\s+write\s", r"\s+and\s+open\s", r"\s+and\s+generate\s",
            r"\s+and\s+draw\s", r"\s+and\s+play\s", r"\s+and\s+search\s",
            r"\s+and\s+launch\s", r"\s+and\s+go\s+to\s", r"\s+and\s+visit\s",
        ]

        for b in boundaries:
            match = re.search(b, extracted.lower(), re.I)

            if match:
                extracted = extracted[:match.start()].strip().rstrip(".!?,")
                break

        return extracted.strip() if extracted.strip() else m

    def _extract_search_query(self, msg: str) -> str:

        cleaned = self._strip_filler(msg)
        lower = cleaned.lower()

        for p in ["search youtube for ", "search youtube ", "youtube search for ",
                   "search on youtube for ", "search on youtube ",
                   "search google for ", "search on google for ", "search on google ",
                   "search for ", "look up ", "find me ", "find ",
                   "google search for ", "google search ", "google "]:
            
            if p in lower:
                rest = cleaned[lower.find(p) + len(p):].strip().rstrip(".!?")
                return rest if rest else cleaned.strip()

        m = re.search(
            r'(?:can you|could you|please)\s+search\s+(?:for\s+)?(.+?)(?:\s+on\s+(?:youtube|google)|\s+for\s+me|\s+please\s*)?\s*[.!?]*$',
            lower,
        )

        if m:
            result = cleaned[m.start(1):m.end(1)].strip().rstrip(".!?,")
            if result:
                return result

        m = re.search(r'^(.+?)\s+on\s+(?:youtube|google)\s*[.!?]*$', lower)

        if m:
            result = cleaned[:m.end(1)].strip().rstrip(".!?,")

            if result:
                result2 = re.sub(
                    r'^(?:can you |could you |please )?(?:play|search|find|look up)\s+(?:the\s+|a\s+|some\s+|me\s+)?',
                    '', result, flags=re.I
                ).strip()
                return result2 if result2 else result

        stripped = re.sub(
            r'^(?:can you |could you |please )?(?:play|search|find|look up)\s+(?:the\s+|a\s+|some\s+|me\s+)?',
            '', lower, flags=re.I
        ).strip()

        stripped = re.sub(r'\s+on\s+(?:youtube|google)\s*[.!?]*$', '', stripped, flags=re.I).strip()
        stripped = re.sub(r'\s+(?:for me|please)\s*[.!?]*$', '', stripped, flags=re.I).strip()

        if stripped and stripped != lower:
            return stripped.rstrip(".!?,")
        return cleaned.strip()

    def _extract_content_prompt(self, msg: str) -> str:

        m, lower = msg.strip(), msg.lower()
        boundaries = [
            r"\s+and\s+open\s", r"\s+and\s+generate\s", r"\s+and\s+draw\s",
            r"\s+and\s+play\s", r"\s+and\s+search\s", r"\s+and\s+launch\s",
            r"\s+and\s+go\s+to\s", r"\s+and\s+visit\s",
        ]

        triggers = [
            "write application", "write an application", "write a application",
            "write a letter", "write letter", "draft a letter", "draft letter",
            "write an essay", "write essay", "write a poem", "write poem",
            "write a song", "write song", "compose a", "write the following",
            "write ", "draft ", "compose ",
        ]

        best_start = -1
        best_trigger = ""

        for t in triggers:
            pos = lower.find(t)
            if pos >= 0 and (best_start < 0 or pos < best_start):
                best_start = pos
                best_trigger = t

        if best_start < 0:
            return m
        
        segment = m[best_start:].strip()
        segment_lower = segment.lower()

        for b in boundaries:
            match = re.search(b, segment_lower, re.I)

            if match:
                segment = segment[:match.start()].strip().rstrip(".!?,")
                break
            
        segment = segment.rstrip(".!?,").strip()
        return segment if segment else m