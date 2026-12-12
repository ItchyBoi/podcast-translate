"""Quick check (about 30 seconds) that the Gemini voices work, before the long run starts."""
import tempfile
from pathlib import Path

from . import config, gemini, tts_gemini


def main():
    if config.TTS_ENGINE != "gemini":
        return
    tts_gemini._tts_models[:] = tts_gemini._models()
    voices = {"Mads": "Algieba", "Jakob": "Puck"}
    lines = [("Mads", "Hej Jakob, wie geht's dir heute?"), ("Jakob", "Gut! Ich hatte schon einen Kanelsnegl.")]
    out = Path(tempfile.mkdtemp()) / "check.wav"
    try:
        tts_gemini._speak(lines, voices, out)
        print(f"::notice title=Gemini voices OK::{tts_gemini._tts_models[0]}, {out.stat().st_size} bytes")
    except Exception as e:
        msg = str(e).replace("\n", " ")[:1500]
        print(f"::warning title=Gemini voices check failed::{tts_gemini._tts_models[0]}: {msg}")


if __name__ == "__main__":
    main()
