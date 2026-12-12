"""Quick quality test: dub only the first few minutes of the latest episode and publish it
as a separate "TEST" item in the feed. Gemini listens to the result and rates it before publishing."""
import json
import subprocess
import time
from pathlib import Path

from . import config, gemini, names, source, translate, tts

TAG = "preview"

AUDIO_JUDGE = """Du bist ein kritischer deutscher Hörer und bewertest eine KI-vertonte Podcast-Folge.
Bewerte streng auf einer Skala von 1 bis 10:
- distinct_voices: Kann man die Sprecher sofort an der Stimme auseinanderhalten, ohne nachzudenken?
  (1 = klingen wie dieselbe Person, 10 = völlig unterschiedliche Stimmen)
- natural_speech: Klingt es wie ein echtes, lockeres Gespräch unter Freunden?
  (1 = jemand liest stockend von einem Zettel ab, 10 = wie ein echter Podcast)
- pronunciation: Werden deutsche Wörter und Namen richtig ausgesprochen?
problems: konkrete Probleme mit ungefährer Zeitangabe (mm:ss)."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "distinct_voices": {"type": "integer"},
        "natural_speech": {"type": "integer"},
        "pronunciation": {"type": "integer"},
        "speaker_count_heard": {"type": "integer"},
        "problems": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["distinct_voices", "natural_speech", "pronunciation", "speaker_count_heard", "problems"],
}


def judge_audio(mp3: Path) -> dict:
    f = gemini.upload_audio(mp3)
    try:
        return gemini.generate_json([f, "Bewerte diese Aufnahme."], JUDGE_SCHEMA, system=AUDIO_JUDGE,
                                    temperature=0.0)
    finally:
        gemini.delete_file(f)


def run(state, show, episodes, minutes: float, work: Path):
    from .main import _tag, _plain, quality_note
    ep = episodes[0]
    tag = _tag(ep)
    work.mkdir(parents=True, exist_ok=True)
    url = f"https://github.com/{config.REPO}/releases/download/{tag}/{tag}-transcript-da.json"
    transcript = json.loads(source._get(url))

    # ~140 spoken Danish words per minute
    limit, words, segs = minutes * 140, 0, []
    for s in transcript["segments"]:
        segs.append(s)
        words += len(s["text"].split())
        if words >= limit:
            break
    part = {**transcript, "segments": segs}
    print(f"[preview] {len(segs)} segments, ~{words} Danish words")

    segments, report = translate.translate(part)
    meta = translate.translate_meta(ep["title"], _plain(ep["summary"]), names.load_glossary())

    version = state.get("preview", {}).get("version", 0) + 1
    mp3 = work / f"preview-v{version}.mp3"
    voices = tts.synthesize(segments, transcript["speakers"], f"Test. {meta['title']}.", mp3, work,
                            require_gemini=config.TTS_ENGINE == "gemini")
    from . import budget
    budget.add(state, voice_minutes=tts.duration_seconds(mp3) / 60)
    verdict = judge_audio(mp3)
    print(f"::notice title=Preview audio check::{json.dumps(verdict, ensure_ascii=False)[:1500]}")

    txt = work / f"preview-v{version}.txt"
    txt.write_text("\n\n".join([meta["title"], quality_note(report)] +
                               [f"{s['speaker']}: {s['de']}" for s in segments]), encoding="utf-8")
    r = subprocess.run(["gh", "release", "view", TAG, "--repo", config.REPO, "--json", "assets"],
                       capture_output=True, text=True)
    if r.returncode:
        subprocess.run(["gh", "release", "create", TAG, str(mp3), str(txt), "--title", "Quality test",
                        "--notes", "Short test dubs", "--repo", config.REPO], check=True)
    else:
        subprocess.run(["gh", "release", "upload", TAG, str(mp3), str(txt), "--clobber", "--repo", config.REPO],
                       check=True)
        for a in json.loads(r.stdout)["assets"]:
            if a["name"].startswith("preview-v") and a["name"] not in (mp3.name, txt.name):
                subprocess.run(["gh", "release", "delete-asset", TAG, a["name"], "--yes", "--repo", config.REPO])
    base = f"https://github.com/{config.REPO}/releases/download/{TAG}/"
    probs = "\n".join(f"- {p}" for p in verdict["problems"][:8])
    state["preview"] = {
        "guid": f"preview#v{version}", "version": version,
        "title": f"TEST {version}: {meta['title']} (erste {int(minutes)} Min.)",
        "description": (f"Hör-Check durch KI: Stimmen unterscheidbar {verdict['distinct_voices']}/10, "
                        f"natürlich {verdict['natural_speech']}/10, Aussprache {verdict['pronunciation']}/10.\n"
                        f"{quality_note(report)}\nStimmen: {', '.join(f'{k} = {v}' for k, v in voices.items())}\n"
                        f"Transkript: {base + txt.name}\n\n{probs}"),
        "pub_ts": int(time.time()), "audio_url": base + mp3.name, "bytes": mp3.stat().st_size,
        "seconds": tts.duration_seconds(mp3), "image": ep["image"], "verdict": verdict,
    }
