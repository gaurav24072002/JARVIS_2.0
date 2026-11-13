CATEGORY_GENERAL = "general"
CATEGORY_REALTIME = "realtime"
CATEGORY_CAMERA = "camera"
CATEGORY_TASK = "task"
CATEGORY_MIXED = "mixed"
INTENT_OPEN = "open"
INTENT_PLAY = "play"
INTENT_CAMERA = "camera"
INTENT_OPEN_WEBCAM = "open webcam"
INTENT_CLOSE_WEBCAM = "close webcam"
INTENT_GENERATE_IMAGE = "generate image"
INTENT_CONTENT = "content"
INTENT_GOOGLE_SEARCH = "google search"
INTENT_YOUTUBE_SEARCH = "youtube search"
INTENT_SYSTEM = "system"
INTENT_CHAT = "chat"
# --- MCP-backed intents (browser / filesystem / weather / gmail) ---
INTENT_WEATHER = "weather"
INTENT_EMAIL = "email"
INTENT_BROWSER_OPEN = "browser_open"
INTENT_BROWSER_SEARCH = "browser_search"
INTENT_BROWSER_READ = "browser_read"
INTENT_FS_READ = "read_file"
INTENT_FS_WRITE = "write_file"
INTENT_FS_MOVE = "move_file"
INTENT_FS_SEARCH = "search_files"
INTENT_MAPS = "maps"

MCP_INTENTS = {
    INTENT_WEATHER, INTENT_EMAIL,
    INTENT_BROWSER_OPEN, INTENT_BROWSER_SEARCH, INTENT_BROWSER_READ,
    INTENT_FS_READ, INTENT_FS_WRITE, INTENT_FS_MOVE, INTENT_FS_SEARCH,
    INTENT_MAPS,
}

# Server to use for each MCP intent.
INTENT_TO_SERVER = {
    INTENT_WEATHER: "weather",
    INTENT_EMAIL: "gmail",
    INTENT_BROWSER_OPEN: "browser",
    INTENT_BROWSER_SEARCH: "browser",
    INTENT_BROWSER_READ: "browser",
    INTENT_FS_READ: "filesystem",
    INTENT_FS_WRITE: "filesystem",
    INTENT_FS_MOVE: "filesystem",
    INTENT_FS_SEARCH: "filesystem",
    INTENT_MAPS: "maps",
}

HEAVY_INTENTS = {INTENT_GENERATE_IMAGE, INTENT_CONTENT}

INSTANT_INTENTS = {
    INTENT_OPEN, INTENT_PLAY, INTENT_CAMERA,
    INTENT_OPEN_WEBCAM, INTENT_CLOSE_WEBCAM,
    INTENT_GOOGLE_SEARCH, INTENT_YOUTUBE_SEARCH,
    INTENT_SYSTEM,
}

ROUTE_TO_INTENT = {
    "open": INTENT_OPEN,
    "play": INTENT_PLAY,
    "camera": INTENT_CAMERA,
    "open_webcam": INTENT_OPEN_WEBCAM,
    "close_webcam": INTENT_CLOSE_WEBCAM,
    "generate_image": INTENT_GENERATE_IMAGE,
    "content": INTENT_CONTENT,
    "google_search": INTENT_GOOGLE_SEARCH,
    "youtube_search": INTENT_YOUTUBE_SEARCH,
    "create_folder": INTENT_SYSTEM,
    "create_file": INTENT_SYSTEM,
    "list_folder": INTENT_SYSTEM,
    "delete_file": INTENT_SYSTEM,
    "delete_folder": INTENT_SYSTEM,
    "weather": INTENT_WEATHER,
    "email": INTENT_EMAIL,
    "maps": INTENT_MAPS,
    "browser_open": INTENT_BROWSER_OPEN,
    "browser_search": INTENT_BROWSER_SEARCH,
    "browser_read": INTENT_BROWSER_READ,
    "read_file": INTENT_FS_READ,
    "write_file": INTENT_FS_WRITE,
    "move_file": INTENT_FS_MOVE,
    "search_files": INTENT_FS_SEARCH,
    "general": INTENT_CHAT,
    "realtime": INTENT_CHAT,
}