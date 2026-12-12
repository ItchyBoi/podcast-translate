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

# Voices (Microsoft neural voices via edge-tts): (voice, speed, pitch).
# The two hosts get clearly different voices AND pitches so they are easy to tell apart.
HOST_VOICES = {
    "Mads": ("de-DE-ConradNeural", "+8%", "-6Hz"),           # deeper
    "Jakob": ("de-AT-JonasNeural", "+10%", "+14Hz"),        # brighter, Austrian accent
}
GUEST_VOICES_MALE = [("de-DE-KillianNeural", "+8%", "+4Hz"), ("de-CH-JanNeural", "+8%", "+0Hz"),
                     ("de-DE-FlorianMultilingualNeural", "+8%", "-2Hz")]
GUEST_VOICES_FEMALE = [("de-DE-SeraphinaMultilingualNeural", "+8%", "+0Hz"), ("de-DE-KatjaNeural", "+8%", "+0Hz"),
                       ("de-DE-AmalaNeural", "+8%", "+0Hz")]
NARRATOR = ("de-DE-KatjaNeural", "+0%", "+0Hz")
PAUSE_MS = 180  # gap between speakers after trimming the voices' own silence

# Output / publishing
STATE_FILE = ROOT / "state.json"
GLOSSARY_FILE = ROOT / "glossary.txt"
FEED_FILE = ROOT / "feed.xml"
WORK_DIR = ROOT / "work"
REPO = os.environ.get("GITHUB_REPOSITORY", "ItchyBoi/podcast-translate")
BRANCH = os.environ.get("FEED_BRANCH", "main")
FEED_PUBLIC_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/feed.xml"

# Voice engine: "gemini" (natural dialogue, paid ~1-2 EUR/episode, needs billing on the Gemini key)
# or "edge" (free Microsoft voices). If Gemini TTS isn't available, the run falls back to "edge".
TTS_ENGINE = os.environ.get("TTS_ENGINE", "gemini")
GEMINI_TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-tts-preview", "gemini-3.1-flash-tts-preview",
                     "gemini-2.5-flash-preview-tts", "gemini-omni-flash-preview"]
GEMINI_TTS_PARALLEL = int(os.environ.get("GEMINI_TTS_PARALLEL", "2"))
GEMINI_TTS_MAX_RETRIES = int(os.environ.get("GEMINI_TTS_MAX_RETRIES", "2"))
GEMINI_TTS_TIMEOUT = float(os.environ.get("GEMINI_TTS_TIMEOUT", "180"))  # seconds per scene request
# Stop starting new voice scenes after this many minutes; paid scenes stay cached and the next run continues.
GEMINI_TTS_TIME_BUDGET_MIN = float(os.environ.get("GEMINI_TTS_TIME_BUDGET_MIN", "50"))
WORDS_PER_MINUTE = 150
GEMINI_HOST_VOICES = {"Mads": "Algenib", "Jakob": "Puck"}   # deep & gravelly vs. bright & upbeat: easy to tell apart
GEMINI_HOST_STYLES = {
    "Mads": "ruhig, trocken und entspannt, eher tief und langsam, wie ein Profi-Radfahrer, der locker erzählt",
    "Jakob": "schnell, energiegeladen und verschmitzt, lacht viel, wie ein witziger Moderator",
}
GEMINI_GUEST_MALE = ["Zubenelgenubi", "Sadachbia", "Umbriel", "Iapetus"]
GEMINI_GUEST_FEMALE = ["Sulafat", "Leda", "Aoede", "Despina"]
GEMINI_NARRATOR = "Kore"

# Money guard (counted by the pipeline itself, per day in German time)
MAX_FULL_VOICINGS_PER_DAY = int(os.environ.get("MAX_FULL_VOICINGS_PER_DAY", "1"))
DAILY_BUDGET_EUR = float(os.environ.get("DAILY_BUDGET_EUR", "3"))
EUR_PER_VOICE_MINUTE = 0.03   # conservative estimate for Gemini voices
EUR_PER_FULL_TRANSLATION = 0.40  # transcription + translation + checks, conservative
