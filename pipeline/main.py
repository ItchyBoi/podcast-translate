"""Daily run: find new episodes, dub them into German, publish, update the feed.

Usage:
  python -m pipeline.main            # process new episodes (first run: only the latest one)
  python -m pipeline.main --guid X   # (re)process one specific episode
"""
import argparse
import calendar
import hashlib
import html
import json
import re
import subprocess
import time
from pathlib import Path

from . import config, feed, names, source, transcribe, translate, tts

MAX_PER_RUN = 1  # one hour of audio per run keeps us well inside free limits and the 6h job limit


def load_state():
    if config.STATE_FILE.exists():
        return json.loads(config.STATE_FILE.read_text(encoding="utf-8"))
    return {"seen": [], "published": [], "show": {}}


def save_state(state):
    config.STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _plain(text):
    return html.unescape(re.sub(r"<[^>]+>", " ", text or "")).strip()


def quality_note(report):
    weak = [r for r in report if not r["passed"]]
    avg_n = sum(r["natural"] for r in report) / len(report)
    avg_c = sum(r["clarity"] for r in report) / len(report)
    note = f"KI-Qualitätscheck: Natürlichkeit {avg_n:.1f}/10, Verständlichkeit {avg_c:.1f}/10."
    if weak:
        parts = ", ".join(f"Abschnitt {r['chunk']}/{len(report)}" for r in weak)
        note += f" Schwächer bewertet: {parts}."
    else:
        note += " Alle Abschnitte bestanden."
    return note


def write_transcript(path: Path, ep, segments, report):
    lines = [ep["title"], quality_note(report), ""]
    lines += [f"{s['speaker']}: {s['de']}" for s in segments]
    path.write_text("\n\n".join(lines), encoding="utf-8")


def publish(tag: str, files: list[Path], title: str):
    # a failed earlier run may have left a release behind
    subprocess.run(["gh", "release", "delete", tag, "--yes", "--cleanup-tag", "--repo", config.REPO],
                   capture_output=True)
    subprocess.run(["gh", "release", "create", tag, *map(str, files), "--title", title[:120],
                    "--notes", "German AI version (private)", "--repo", config.REPO], check=True)
    return {f.name: f"https://github.com/{config.REPO}/releases/download/{tag}/{f.name}" for f in files}


def process(ep, show, state):
    tag = "ep-" + hashlib.sha1(ep["guid"].encode()).hexdigest()[:10]
    work = config.WORK_DIR / tag
    work.mkdir(parents=True, exist_ok=True)
    print(f"\n=== {ep['title']} ({tag}) ===")

    src = source.download(ep["audio"], work / "original.mp3")
    glossary = names.load_glossary()

    t_path = work / "transcript_da.json"
    if t_path.exists():
        transcript = json.loads(t_path.read_text(encoding="utf-8"))
    else:
        transcript = transcribe.transcribe(src, work, glossary)
        t_path.write_text(json.dumps(transcript, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[main] {len(transcript['segments'])} segments, speakers: {transcript['speakers']}")

    segments, report = translate.translate(transcript)
    (work / "translation.json").write_text(json.dumps({"segments": segments, "report": report},
                                                      ensure_ascii=False, indent=1), encoding="utf-8")

    mp3 = work / f"{tag}-de.mp3"
    txt = work / f"{tag}-de.txt"
    write_transcript(txt, ep, segments, report)
    intro = f"{show['title']}. Deutsche KI-Fassung. {ep['title']}."
    voices = tts.synthesize(segments, transcript["speakers"], intro, mp3, work)

    urls = publish(tag, [mp3, txt], ep["title"])
    desc = (f"{quality_note(report)}\nTranskript: {urls[txt.name]}\n"
            f"Stimmen: {', '.join(f'{k} = {v}' for k, v in voices.items())}\n\n{_plain(ep['summary'])}")
    state["published"].append({
        "guid": ep["guid"], "title": ep["title"], "description": desc,
        "pub_ts": int(calendar.timegm(ep["published_parsed"])) if ep["published_parsed"] else int(time.time()),
        "audio_url": urls[mp3.name], "bytes": mp3.stat().st_size, "seconds": tts.duration_seconds(mp3),
        "image": ep["image"], "quality": report,
    })
    names.save_glossary(transcript["names"])
    print(f"[main] done: {urls[mp3.name]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--guid")
    args = ap.parse_args()

    state = load_state()
    show, episodes = source.load()
    state["show"] = show
    if not episodes:
        raise SystemExit("No episodes in source feed.")

    if args.guid:
        todo = [e for e in episodes if e["guid"] == args.guid]
        state["published"] = [p for p in state["published"] if p["guid"] != args.guid]
    elif not state["seen"]:
        # first run: only the latest episode, older ones are skipped for good
        todo = [episodes[0]]
        state["seen"] = [e["guid"] for e in episodes[1:]]
    else:
        todo = [e for e in reversed(episodes) if e["guid"] not in state["seen"]][:MAX_PER_RUN]

    if not todo:
        print("No new episodes.")
    for ep in todo:
        process(ep, show, state)
        if ep["guid"] not in state["seen"]:
            state["seen"].append(ep["guid"])
        save_state(state)

    feed.write(show, state["published"])
    save_state(state)


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:
        import os, traceback
        if os.environ.get("GITHUB_ACTIONS") and not isinstance(e, KeyboardInterrupt):
            tb = traceback.format_exc()[-3000:].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::error title=Pipeline failed::{tb}")
        raise
