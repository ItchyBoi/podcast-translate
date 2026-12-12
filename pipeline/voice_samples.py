"""Render the same short dialogue with several voice pairs so the listener can pick by ear."""
import subprocess
from pathlib import Path

from . import config, source, tts_gemini

TAG = "voice-samples"

# (label, Mads voice, Jakob voice, use per-speaker styles, extra speech config)
VARIANTS = [
    ("A", "Algenib", "Puck", True, {}),
    ("B", "Charon", "Fenrir", True, {}),
    ("C", "Gacrux", "Sadachbia", True, {}),
    ("D", "Alnilam", "Zubenelgenubi", True, {}),
    ("E", "Algenib", "Puck", True, {"mode": "conversational"}),
    ("F", "Charon", "Fenrir", False, {}),
]


def dialogue(tag="ep-01cb2d1687", n=10):
    txt = source._get(f"https://github.com/{config.REPO}/releases/download/{tag}/{tag}-de.txt").decode("utf-8")
    lines = []
    for b in txt.split("\n\n")[2:]:
        spk, sep, t = b.partition(": ")
        if sep and spk in ("Mads", "Jakob") and 4 <= len(t.split()) <= 40:
            lines.append((spk, t.strip()))
        if len(lines) >= n:
            break
    return lines


def main(work: Path):
    work.mkdir(parents=True, exist_ok=True)
    tts_gemini._tts_models[:] = tts_gemini._models()
    lines = dialogue()
    files, notes = [], []
    base_styles = dict(tts_gemini.STYLES)
    for label, mv, jv, styled, extra in VARIANTS:
        tts_gemini.STYLES.clear()
        if styled:
            tts_gemini.STYLES.update(base_styles)
        tts_gemini.EXTRA_SPEECH_CONFIG.clear()
        tts_gemini.EXTRA_SPEECH_CONFIG.update(extra)
        wav = work / f"sample-{label}.wav"
        try:
            tts_gemini._speak(lines, {"Mads": mv, "Jakob": jv}, wav)
            mp3 = work / f"sample-{label}-{mv}-{jv}.mp3"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), "-b:a", "96k", str(mp3)], check=True)
            files.append(mp3)
            notes.append(f"{label}: OK {mp3.name}")
        except Exception as e:
            notes.append(f"{label}: FAILED {str(e)[:200]}")
    tts_gemini.EXTRA_SPEECH_CONFIG.clear()
    if files:
        r = subprocess.run(["gh", "release", "view", TAG, "--repo", config.REPO], capture_output=True)
        if r.returncode:
            subprocess.run(["gh", "release", "create", TAG, *map(str, files), "--title", "Voice samples",
                            "--notes", "Pick a voice pair", "--repo", config.REPO], check=True)
        else:
            subprocess.run(["gh", "release", "upload", TAG, *map(str, files), "--clobber", "--repo", config.REPO],
                           check=True)
    print(f"::notice title=Voice samples::{' || '.join(notes)}")
