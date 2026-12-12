"""German speech with one fixed voice per speaker (edge-tts, free)."""
import asyncio
import subprocess
from pathlib import Path

import edge_tts

from . import config

NARRATOR = config.NARRATOR


def assign_voices(speakers: dict[str, str]) -> dict[str, str]:
    voices, male, female = {}, list(config.GUEST_VOICES_MALE), list(config.GUEST_VOICES_FEMALE)
    for name, gender in speakers.items():
        host = next((h for h in config.HOST_VOICES if name.lower().startswith(h.lower())), None)
        if host:
            voices[name] = config.HOST_VOICES[host]
            continue
        pool = female if gender == "f" else male
        if not pool:  # more guests than voices: reuse, rotating
            pool = female if gender == "f" else male
            pool.extend(config.GUEST_VOICES_FEMALE if gender == "f" else config.GUEST_VOICES_MALE)
        voices[name] = pool.pop(0)
    return voices


TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.04,"
        "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.06,areverse")


async def _say(text, voice, path, retries=4):
    name, rate, pitch = voice
    raw = path.with_suffix(".raw.mp3")
    for i in range(retries):
        try:
            await edge_tts.Communicate(text, name, rate=rate, pitch=pitch).save(str(raw))
            if raw.stat().st_size > 0:
                # cut the voice's own leading/trailing silence so the conversation flows
                proc = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-af", TRIM,
                    "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(path))
                await proc.wait()
                if proc.returncode == 0:
                    raw.unlink(missing_ok=True)
                    return
        except Exception as e:
            print(f"[tts] retry {i + 1}: {e}")
            await asyncio.sleep(5 * (i + 1))
    raise RuntimeError(f"TTS failed for segment {path.name}")


async def _render(items, out_dir):
    sem = asyncio.Semaphore(4)

    async def one(i, text, voice):
        async with sem:
            p = out_dir / f"seg_{i:05d}.wav"
            await _say(text, voice, p)
            return p

    return await asyncio.gather(*(one(i, t, v) for i, (t, v) in enumerate(items)))


def _silence(path, ms):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                    "-t", f"{ms / 1000:.3f}", "-c:a", "pcm_s16le", str(path)], check=True)


def synthesize(segments, speakers, intro: str, out_file: Path, work: Path, require_gemini=False):
    if config.TTS_ENGINE == "gemini":
        from . import tts_gemini
        try:
            return tts_gemini.synthesize(segments, speakers, intro, out_file, work)
        except tts_gemini.TTSUnavailable as e:
            if require_gemini:
                raise
            print(f"::warning title=Gemini voices unavailable, using free voices::{e}")
    return synthesize_edge(segments, speakers, intro, out_file, work)


def synthesize_edge(segments, speakers, intro: str, out_file: Path, work: Path):
    voices = assign_voices(speakers)
    print(f"[tts] voices: {voices}")
    seg_dir = work / "tts"
    seg_dir.mkdir(parents=True, exist_ok=True)
    for old in seg_dir.glob("seg_*"):
        old.unlink()
    items = [(intro, NARRATOR)] + [(s["de"], voices.get(s["speaker"], NARRATOR)) for s in segments if s["de"]]
    files = asyncio.run(_render(items, seg_dir))
    pause = seg_dir / "pause.wav"
    _silence(pause, config.PAUSE_MS)
    lst = seg_dir / "list.txt"
    with open(lst, "w") as f:
        for p in files:
            f.write(f"file '{p.resolve()}'\nfile '{pause.resolve()}'\n")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-ac", "1", "-ar", "44100", "-b:a", "64k", str(out_file)], check=True)
    return {k: v[0] for k, v in voices.items()}


def duration_seconds(path: Path) -> int:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return int(float(out.strip()))
