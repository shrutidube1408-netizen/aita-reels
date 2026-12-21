"""Settings, all overridable with environment variables (GitHub Actions secrets/vars)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
STATE_FILE = ROOT / "state" / "posted.json"
OUT_DIR = ROOT / "out"


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


# --- story sourcing ---
SUBREDDIT = env("SUBREDDIT", "AmItheAsshole")
REDDIT_USER_AGENT = env("REDDIT_USER_AGENT", "aita-reels/1.0 (daily story reels)")

# --- writing ---
CLAUDE_MODEL = env("CLAUDE_MODEL", "claude-opus-5-5")

# --- voice ---
KOKORO_MODEL = env("KOKORO_MODEL", str(ROOT / "models" / "kokoro-v1.0.onnx"))
KOKORO_VOICES = env("KOKORO_VOICES", str(ROOT / "models" / "voices-v1.0.bin"))
VOICE_FEMALE = env("VOICE_FEMALE", "af_heart")
VOICE_MALE = env("VOICE_MALE", "am_michael")
VOICE_SPEED = float(env("VOICE_SPEED", "1.18"))

# --- video ---
WIDTH, HEIGHT, FPS = 1080, 1920, 30
MAX_SECONDS = float(env("MAX_SECONDS", "58.0"))
MIN_SECONDS = float(env("MIN_SECONDS", "31.0"))

# --- schedule ---
POST_TIMEZONE = env("POST_TIMEZONE", "America/New_York")
POST_HOUR = int(env("POST_HOUR", "18"))
POST_MINUTE = int(env("POST_MINUTE", "0"))

# --- publishing ---
IG_USER_ID = env("IG_USER_ID")
IG_ACCESS_TOKEN = env("IG_ACCESS_TOKEN")
GRAPH_VERSION = env("GRAPH_VERSION", "v24.0")
YT_CLIENT_ID = env("YT_CLIENT_ID")
YT_CLIENT_SECRET = env("YT_CLIENT_SECRET")
YT_REFRESH_TOKEN = env("YT_REFRESH_TOKEN")
YT_PRIVACY = env("YT_PRIVACY", "public")
