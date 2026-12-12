"""Natural two-person dialogue voices with Gemini TTS (paid, pay-as-you-go, roughly 1-2 EUR per episode).

Gemini speaks up to two named speakers per request, so the conversation is cut into ~3 minute
scenes that contain at most two speakers. Every speaker keeps one fixed voice for the whole episode.
"""
import base64
import io
import subprocess
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from google.genai import types

from . import config, gemini, status

STYLE = "locker und lebendig, wie ein entspanntes Gespräch unter Freunden in einem Podcast"


# Per-speaker delivery, so the hosts also differ in how they talk, not only in timbre.
STYLES = dict(config.GEMINI_HOST_STYLES)
EXTRA_SPEECH_CONFIG: dict = {}   # e.g. {"mode": "conversational"} if the API supports it


class TTSUnavailable(Exception):
    pass


_failures: list[str] = []

# Progress of the current episode, so a stopped run can say how far it got and what it cost.
stats = {"total": 0, "cached": 0, "new": 0, "new_words": 0}
_T0 = time.time()


def _report(force=False, **kw):
    done = stats["cached"] + stats["new"]
    status.update(force=force, voice_scenes_done=f"{done} of {stats['total']}", new_paid_scenes=stats["new"],
                  est_eur_this_run=round(stats["new_words"] / config.WORDS_PER_MINUTE * config.EUR_PER_VOICE_MINUTE, 2),
                  minutes_running=round((time.time() - _T0) / 60), **kw)


def _out_of_time() -> bool:
    return time.time() - _T0 > config.GEMINI_TTS_TIME_BUDGET_MIN * 60


def _lock():
    global _locked
    if not _locked:
        _locked = True
        print(f"::notice title=Gemini voices working::{_tts_models[0]}")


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
    """(model, api_version) combinations to try, best first."""
    names = _model_names()
    return [(m, api) for m in names for api in ("v1beta", None, "gc-v1beta")]


def _model_names():
    listed = []
    try:
        listed = [m.name.removeprefix("models/") for m in gemini.client().models.list()]
    except Exception:
        pass
    extra = sorted((m for m in listed if "tts" in m and m not in config.GEMINI_TTS_MODELS), reverse=True)
    return list(config.GEMINI_TTS_MODELS) + extra


_tts_models: list = []
_locked = False  # set after the first successful scene: never switch voices mid-episode
_gc_client = None


def _speak_gc(model, lines, alias_voice):
    """Classic generateContent TTS on the v1beta API."""
    global _gc_client
    import os
    from google import genai
    if _gc_client is None:
        _gc_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"],
                                  http_options=types.HttpOptions(api_version="v1beta"))
    used = list(dict.fromkeys(a for a, _ in lines))
    def vc(a):
        return types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=alias_voice[a]))
    if len(used) == 1:
        sc = types.SpeechConfig(voice_config=vc(used[0]), language_code="de-DE")
        text = "Lies locker und natürlich vor: " + " ".join(t for _, t in lines)
    else:
        sc = types.SpeechConfig(language_code="de-DE", multi_speaker_voice_config=types.MultiSpeakerVoiceConfig(
            speaker_voice_configs=[types.SpeakerVoiceConfig(speaker=a, voice_config=vc(a)) for a in used]))
        text = ("Lies dieses Podcast-Gespräch locker und lebendig vor, wie zwei Freunde:\n"
                + "\n".join(f"{a}: {t}" for a, t in lines))
    r = _gc_client.models.generate_content(model=model, contents=text, config=types.GenerateContentConfig(
        response_modalities=["AUDIO"], speech_config=sc))
    part = r.candidates[0].content.parts[0].inline_data
    return part.data, part.mime_type


def _speech_config(lines, alias_voice):
    used = list(dict.fromkeys(a for a, _ in lines))
    if len(used) == 1:
        return [{"voice": alias_voice[used[0]], "language": "de-DE"}]
    return {**EXTRA_SPEECH_CONFIG,
            "speakers": [{"speaker": a, "voice": alias_voice[a], "language": "de-DE"} for a in used]}


def _to_wav(data: bytes, mime: str, final: Path):
    """Write atomically, so a hard stop never leaves a broken file in the paid-audio cache."""
    path = final.with_suffix(".part")
    _write_wav(data, mime, path)
    path.replace(final)


def _write_wav(data: bytes, mime: str, path: Path):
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


def _with_deadline(fn, seconds):
    """Run fn but give up after `seconds` even if the connection hangs (the SDK timeout alone did not)."""
    import threading
    box = {}

    def run():
        try:
            box["r"] = fn()
        except Exception as e:
            box["e"] = e

    t = threading.Thread(target=run, daemon=True)  # daemon: a hung call never blocks the exit
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError(f"Gemini voice request timed out after {seconds:.0f}s (hung connection)")
    if "e" in box:
        raise box["e"]
    return box["r"]


def _speak(lines, alias_voice, path: Path):
    """One scene via the Interactions API: every turn is its own text with a speaker annotation."""
    multi = len({a for a, _ in lines}) > 1
    content = []
    for a, t in lines:
        ann = {"type": "speech_metadata", "style": STYLES.get(a, STYLE)}
        if multi:
            ann["speaker"] = a
        content.append({"type": "text", "text": t, "annotations": [ann]})
    delay, tries = 15, 0
    while True:
        if _out_of_time():
            raise TTSUnavailable(f"time budget of {config.GEMINI_TTS_TIME_BUDGET_MIN} min used up")
        model = _tts_models[0]
        try:
            m, api = model
            if api == "gc-v1beta":
                data, mime = _speak_gc(m, lines, alias_voice)
                if isinstance(data, str):
                    data = base64.b64decode(data)
                _to_wav(data, mime or "", path)
                _lock()
                return
            kw = {"api_version": api} if api else {}
            r = _with_deadline(lambda: gemini.client().interactions.create(
                model=m, **kw, timeout=config.GEMINI_TTS_TIMEOUT,
                input=[{"type": "user_input", "content": content}],
                response_format={"type": "audio"},
                generation_config={"speech_config": _speech_config(lines, alias_voice)},
            ), config.GEMINI_TTS_TIMEOUT + 30)
            audio = r.output_audio
            data = audio.data if isinstance(audio.data, bytes) else base64.b64decode(audio.data)
            _to_wav(data, getattr(audio, "mime_type", "") or "", path)
            _lock()
            stats["new"] += 1
            stats["new_words"] += sum(len(t.split()) for _, t in lines)
            return
        except Exception as e:
            msg = str(e)
            transient_ = any(x in msg for x in ("429", "RESOURCE_EXHAUSTED", "500", "503", "UNAVAILABLE",
                                                "DEADLINE", "timed out", "Timeout", "timeout"))
            if not _locked and not transient_ and len(_tts_models) > 1:
                print(f"[tts-gemini] {model} not usable: {msg[:300]}")
                _failures.append(f"{model}: {msg[:160]}")
                _tts_models.pop(0)
                continue
            transient = any(x in msg for x in ("429", "RESOURCE_EXHAUSTED", "500", "503", "UNAVAILABLE",
                                               "DEADLINE", "timed out", "Timeout", "timeout"))
            if not transient or "limit: 0" in msg or "free_tier" in msg:
                raise TTSUnavailable(msg[:500])
            if "PerDay" in msg or "per day" in msg.lower() or "daily" in msg.lower():
                print(f"::error title=Gemini voice DAILY limit reached::{msg[:600]}")
                raise TTSUnavailable("daily limit: " + msg[:400])
            if tries == 0:
                print(f"::warning title=Gemini voice slowed down::{msg[:600]}")
            _report(last_google_problem=msg[:200])
            tries += 1
            if tries > config.GEMINI_TTS_MAX_RETRIES:
                print(f"::error title=Gemini voice gave up (no money wasted on endless retries)::{msg[:600]}")
                raise TTSUnavailable(msg[:500])
            print(f"[tts-gemini] retry {tries} in 30s: {msg[:150]}")
            time.sleep(30)


TRIM = ("silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05,"
        "areverse,silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.15,areverse")


CACHE = config.ROOT / "tts-cache"   # kept between runs by actions/cache


def cache_path(lines, alias_voice):
    import hashlib, json
    used = sorted({a for a, _ in lines})
    key = json.dumps([lines, {a: alias_voice[a] for a in used}, {a: STYLES.get(a, STYLE) for a in used},
                      EXTRA_SPEECH_CONFIG, _tts_models[0] if _tts_models else ""], ensure_ascii=False)
    return CACHE / (hashlib.sha1(key.encode()).hexdigest() + ".wav")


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
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob("*.wav"):  # keep the cache small: drop audio older than 10 days
        if time.time() - old.stat().st_mtime > 10 * 86400:
            old.unlink()
    parts = [[("Sprecherin", intro)]] + scenes(segments, voices)
    print(f"[tts-gemini] {len(parts)} scenes")
    stats.update(total=len(parts), cached=0, new=0, new_words=0)
    stats["cached"] = sum(1 for x in parts if cache_path(x, alias_voice).exists())
    print(f"::notice title=Voice scenes::{len(parts)} scenes, {stats['cached']} already paid and cached")
    _report(force=True, stage="voicing")

    # first scene alone: fails fast if billing isn't enabled
    first = cache_path(parts[0], alias_voice)
    try:
        if not first.exists():
            _speak(parts[0], alias_voice, first)
            print(f"[tts-gemini] scene 0 done after {time.time() - _T0:.0f}s")
    except TTSUnavailable:
        raise
    except Exception as e:
        raise TTSUnavailable(str(e)[:500])

    def job(i):
        p = cache_path(parts[i], alias_voice)
        if p.exists() and p.stat().st_size > 1000:
            print(f"[tts-gemini] scene {i} from cache")
            return p
        _speak(parts[i], alias_voice, p)
        print(f"[tts-gemini] scene {i}/{len(parts) - 1} done after {time.time() - _T0:.0f}s", flush=True)
        _report()
        return p

    try:
        with ThreadPoolExecutor(max_workers=config.GEMINI_TTS_PARALLEL) as ex:
            files = [first] + list(ex.map(job, range(1, len(parts))))
    except TTSUnavailable:
        raise
    except Exception as e:
        raise TTSUnavailable(str(e)[:500])

    _report(force=True, stage="joining audio")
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
