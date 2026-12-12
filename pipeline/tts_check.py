"""Quick check (about 30 seconds) that the Gemini voices work, before the long run starts."""
import tempfile
from pathlib import Path

from . import config, gemini, tts_gemini


def main():
    if config.TTS_ENGINE != "gemini":
        return
    try:
        rows = []
        for m in gemini.client().models.list():
            n = m.name.removeprefix("models/")
            if any(k in n for k in ("tts", "audio", "speech", "omni", "live")):
                rows.append(f"{n} {getattr(m, 'supported_actions', '')}")
        print(f"::notice title=Audio models visible::{' | '.join(rows) or 'none'}")
    except Exception as e:
        print(f"::notice title=Model list failed::{e}")
    tts_gemini._tts_models[:] = tts_gemini._models()
    voices = {"Mads": "Algieba", "Jakob": "Puck"}
    lines = [("Mads", "Hej Jakob, wie geht's dir heute?"), ("Jakob", "Gut! Ich hatte schon einen Kanelsnegl.")]
    out = Path(tempfile.mkdtemp()) / "check.wav"
    try:
        tts_gemini._speak(lines, voices, out)
        print(f"::notice title=Gemini voices OK::{tts_gemini._tts_models[0]}, {out.stat().st_size} bytes")
        tts_gemini._locked = False  # the real run picks again
    except Exception as e:
        msg = str(e).replace("\n", " ")[:1500]
        tried = " || ".join(tts_gemini._failures)[:3000]
        print(f"::warning title=Gemini voices check failed::LAST {tts_gemini._tts_models[0]}: {msg} || TRIED {tried}")


if __name__ == "__main__":
    main()
