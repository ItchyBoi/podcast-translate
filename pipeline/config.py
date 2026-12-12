"""Central settings. Everything can be overridden with environment variables."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Source podcast (Apple Podcasts id). FEED_URL skips the Apple lookup if set.
APPLE_ID = os.environ.get("APPLE_ID", "1800486690")
FEED_URL = os.environ.get("FEED_URL", "")

# Gemini: first model in this list that the API key can use wins.
# Gemini: by default the newest Flash model the key can use is picked automatically.
# GEMINI_MODEL forces one; the list below is only a last-resort fallback.
GEMINI_MODELS_OVERRIDE = [m for m in [os.environ.get("GEMINI_MODEL", "").strip()] if m]
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3-flash", "gemini-3.5-flash-lite"]

# Quality gate
MIN_SCORE = int(os.environ.get("MIN_SCORE", "8"))       # out of 10
MAX_REWRITES = int(os.environ.get("MAX_REWRITES", "2"))

# Chunking
AUDIO_CHUNK_SECONDS = int(os.environ.get("AUDIO_CHUNK_SECONDS", "600"))
TRANSLATE_CHUNK_WORDS = int(os.environ.get("TRANSLATE_CHUNK_WORDS", "1200"))

# Voices (Microsoft neural voices via edge-tts)
HOST_VOICES = {
    "Mads": "de-DE-FlorianMultilingualNeural",
    "Jakob": "de-DE-ConradNeural",
}
GUEST_VOICES_MALE = ["de-DE-KillianNeural", "de-AT-JonasNeural", "de-CH-JanNeural"]
GUEST_VOICES_FEMALE = ["de-DE-SeraphinaMultilingualNeural", "de-DE-KatjaNeural", "de-DE-AmalaNeural"]
PAUSE_MS = 350

# Output / publishing
STATE_FILE = ROOT / "state.json"
GLOSSARY_FILE = ROOT / "glossary.txt"
FEED_FILE = ROOT / "feed.xml"
WORK_DIR = ROOT / "work"
REPO = os.environ.get("GITHUB_REPOSITORY", "ItchyBoi/podcast-translate")
BRANCH = os.environ.get("FEED_BRANCH", "main")
FEED_PUBLIC_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/feed.xml"
