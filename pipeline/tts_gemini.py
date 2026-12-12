"""Natural two-person dialogue voices with Gemini TTS (paid, pay-as-you-go, roughly 1-2 EUR per episode).

Gemini speaks up to two named speakers per request, so the conversation is cut into ~3 minute
scenes that contain at most two speakers. Every speaker keeps one fixed voice for the whole episode.
"""
import io
import subprocess
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from google.genai import types

from . import config, gemini

STYLE = ("Lies das folgende Gespräch als lockeren, lebendigen deutschen Podcast vor. "
         "Zwei gute Freunde reden entspannt miteinander: natürliches Sprechtempo, echte Betonung, "
         "kleine Pausen, Lachen wo es passt. Namen von Radfahrern und Teams so aussprechen, wie es "
         "deutsche Radsport-Kommentatoren tun. Hier ist das Gespräch:")


class TTSUnavailable(Exception):
    pass


def assign_voices(speakers: dict[str, str]):
    """speaker name -> (alias used in the prompt, Gemini voice)."""
    out, n_guest = {}, 0
    male, female = list(config.GEMINI_GUEST_MALE), list(config.GEMINI_GUEST_FEMALE)
    for name, gender in speakers.items():
        host = next((h for h in config.GEMINI_HOST_VOICES if name.lower().startswith(h.lower())), None)
        if host:
            out[name] = (host, config.GEMINI_HOST_VOICES[host])
            continue
        n_guest += 1
        pool = female if gender == "f" else male
        if not pool:
            pool.extend(config.GEMINI_GUEST_FEMALE if gender == "f" else config.GEMINI_GUEST_MALE)
        out[name] = (f"Gast{n_guest}", pool.pop(0))
    return out


def scenes(segments, voices, max_words=450):
    """Consecutive segments with at most two speakers and ~3 minutes of speech each."""
    out, cur, spk, words = [], [], set(), 0
    for s in segments:
        if not s["de"]:
            continue
        alias = voices[s["speaker"]][0]
        w = len(s["de"].split())
        if cur and (len(spk | {alias}) > 2 or words + w > max_words):
            out.append(cur)
            cur, spk, words = [], set(), 0
        cur.append((alias, s["de"]))
        spk.add(alias)
        words += w
    if cur:
        out.append(cur)
    return out


def _models():
    listed = []
    try:
        listed = [m.name.removeprefix("models/") for m in gemini.client().models.list()]
    except Exception:
        pass
    found = [m for m in config.GEMINI_TTS_MODELS if not listed or m in listed]
    extra = sorted((m for m in listed if "tts" in m and m not in found and "lite" not in m), reverse=True)
    return found + extra + [m for m in config.GEMINI_TTS_MODELS if m not in found]


_tts_models: list[str] = []


def _speech_config(lines, alias_voice):
    used = list(dict.fromkeys(a for a, _ in lines))
    if len(used) == 1:
        return types.SpeechConfig(voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=alias_voice[used[0]])))
    return types.SpeechConfig(multi_speaker_voice_config=types.MultiSpeakerVoiceConfig(
        speaker_voice_configs=[
            types.SpeakerVoiceConfig(speaker=a, voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=alias_voice[a])))
            for a in used]))


def _to_wav(data: bytes, mime: str, path: Path):
    if data[:4] == b"RIFF":
        path.write_bytes(data)
        return
    rate = 24000
    if "rate=" in (mime or ""):
        rate = int(mime.split("rate=")[1].split(";")[0])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data)


def _speak(lines, alias_voice, path: Path):
    used = list(dict.fromkeys(a for a, _ in lines))
    text = STYLE + "\n\n" + "\n".join(f"{a}: {t}" if len(used) > 1 else t for a, t in lines)
    cfg = types.GenerateContentConfig(response_modalities=["AUDIO"],
                                      speech_config=_speech_config(lines, alias_voice))
    delay, tries = 15, 0
    while True:
        model = _tts_models[0]
        try:
            r = gemini.client().models.generate_content(model=model, contents=text, config=cfg)
            part = r.candidates[0].content.parts[0].inline_data
            _to_wav(part.data, part.mime_type, path)
            return
        except Exception as e:
            msg = str(e)
            if ("404" in msg or "NOT_FOUND" in msg or "not supported" in msg) and len(_tts_models) > 1:
                print(f"[tts-gemini] {model} not usable, trying {_tts_models[1]}")
                _tts_models.pop(0)
                continue
            if "limit: 0" in msg or "free_tier" in msg or "PERMISSION_DENIED" in msg or "billing" in msg.lower():
                raise TTSUnavailable(msg[:300])
            tries += 1
            if tries > 6:
                raise
            print(f"[tts-gemini] retry in {delay}s: {msg[:150]}")
            time.sleep(delay)
            delay = min(delay * 2, 240)


TRIM = ("silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05,"
        "areverse,silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.15,areverse")


def synthesize(segments, speakers, intro, out_file: Path, work: Path):
    global _tts_models
    voices = assign_voices(speakers)
    alias_voice = {a: v for a, v in voices.values()}
    alias_voice["Sprecherin"] = config.GEMINI_NARRATOR
    print(f"[tts-gemini] voices: { {k: v[1] for k, v in voices.items()} }")
    _tts_models = _models()
    print(f"::notice title=Gemini TTS model::{_tts_models[0]}")

    d = work / "gtts"
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.wav"):
        old.unlink()
    parts = [[("Sprecherin", intro)]] + scenes(segments, voices)
    print(f"[tts-gemini] {len(parts)} scenes")

    # first scene alone: fails fast if billing isn't enabled
    _speak(parts[0], alias_voice, d / "s0000.wav")

    def job(i):
        p = d / f"s{i:04d}.wav"
        _speak(parts[i], alias_voice, p)
        print(f"[tts-gemini] scene {i}/{len(parts) - 1}")
        return p

    with ThreadPoolExecutor(max_workers=config.GEMINI_TTS_PARALLEL) as ex:
        files = [d / "s0000.wav"] + list(ex.map(job, range(1, len(parts))))

    trimmed = []
    for p in files:
        t = p.with_name(p.stem + "_t.wav")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(p), "-af", TRIM, "-ac", "1",
                        "-ar", "24000", "-c:a", "pcm_s16le", str(t)], check=True)
        trimmed.append(t)
    pause = d / "pause.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                    "-t", "0.35", "-c:a", "pcm_s16le", str(pause)], check=True)
    lst = d / "list.txt"
    lst.write_text("".join(f"file '{p.resolve()}'\nfile '{pause.resolve()}'\n" for p in trimmed))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-ac", "1", "-ar", "44100", "-b:a", "64k", str(out_file)], check=True)
    return {k: f"Gemini {v[1]}" for k, v in voices.items()}
