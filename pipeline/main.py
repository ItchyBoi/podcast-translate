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

from . import budget, config, feed, names, source, status, transcribe, translate, tts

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


def _assets(tag):
    r = subprocess.run(["gh", "release", "view", tag, "--repo", config.REPO, "--json", "assets"],
                       capture_output=True, text=True)
    return None if r.returncode else [a["name"] for a in json.loads(r.stdout)["assets"]]


def _save_early(tag, path, title):
    """Upload intermediate results right away, so a later failure doesn't lose them."""
    try:
        if _assets(tag) is None:
            subprocess.run(["gh", "release", "create", tag, str(path), "--title", title[:120],
                            "--notes", "German AI version (private)", "--repo", config.REPO], check=True)
        else:
            subprocess.run(["gh", "release", "upload", tag, str(path), "--clobber", "--repo", config.REPO],
                           check=True)
    except Exception as e:
        print(f"::warning title=Could not save {path.name}::{e}")


def publish(tag: str, files: list[Path], title: str):
    """Create the episode's release, or overwrite it in place (old audio versions are removed)."""
    existing = _assets(tag)
    if existing is None:
        subprocess.run(["gh", "release", "create", tag, *map(str, files), "--title", title[:120],
                        "--notes", "German AI version (private)", "--repo", config.REPO], check=True)
    else:
        subprocess.run(["gh", "release", "upload", tag, *map(str, files), "--clobber", "--repo", config.REPO],
                       check=True)
        keep = {f.name for f in files}
        for name in existing:
            if (name.endswith(".mp3") or "-translation-v" in name) and name not in keep:
                subprocess.run(["gh", "release", "delete-asset", tag, name, "--yes", "--repo", config.REPO])
    return {f.name: f"https://github.com/{config.REPO}/releases/download/{tag}/{f.name}" for f in files}


def _tag(ep):
    return "ep-" + hashlib.sha1(ep["guid"].encode()).hexdigest()[:10]


def recover_from_release(ep, state):
    """If an earlier run published the episode but could not save the feed, reuse its release."""
    tag = _tag(ep)
    r = subprocess.run(["gh", "release", "view", tag, "--repo", config.REPO, "--json", "assets"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return False
    assets = {a["name"]: a for a in json.loads(r.stdout)["assets"]}
    mp3, txt = assets.get(f"{tag}-de.mp3"), assets.get(f"{tag}-de.txt")
    if not mp3 or not txt:
        return False
    base = f"https://github.com/{config.REPO}/releases/download/{tag}/"
    try:
        note = source._get(base + txt["name"]).decode("utf-8").split("\n\n")[1]
    except Exception:
        note = ""
    state["published"].append({
        "guid": ep["guid"], "title": ep["title"],
        "description": f"{note}\nTranskript: {base + txt['name']}",
        "pub_ts": int(calendar.timegm(ep["published_parsed"])) if ep["published_parsed"] else int(time.time()),
        "audio_url": base + mp3["name"], "bytes": mp3["size"], "seconds": int(mp3["size"] * 8 / 64000),
        "image": ep["image"], "quality": [],
    })
    print(f"[main] recovered {tag} from existing release")
    return True


def process(ep, show, state, version=1):
    tag = _tag(ep)
    if not budget.allow_full(state, translate=True):
        return False
    work = config.WORK_DIR / tag
    work.mkdir(parents=True, exist_ok=True)
    print(f"\n=== {ep['title']} ({tag}) ===")

    src = source.download(ep["audio"], work / "original.mp3")
    glossary = names.load_glossary()

    t_path = work / f"{tag}-transcript-da.json"
    if not t_path.exists() and f"{tag}-transcript-da.json" in (_assets(tag) or []):
        # reuse the Danish transcript from an earlier run (saves time and quota)
        t_path.write_bytes(source._get(f"https://github.com/{config.REPO}/releases/download/{tag}/{t_path.name}"))
        print("[main] reusing earlier Danish transcript")
    if t_path.exists():
        transcript = json.loads(t_path.read_text(encoding="utf-8"))
    else:
        transcript = transcribe.transcribe(src, work, glossary)
        t_path.write_text(json.dumps(transcript, ensure_ascii=False, indent=1), encoding="utf-8")
        _save_early(tag, t_path, ep["title"])
    print(f"[main] {len(transcript['segments'])} segments, speakers: {transcript['speakers']}")

    tr_path = work / f"{tag}-translation-v{version}.json"
    if not tr_path.exists() and tr_path.name in (_assets(tag) or []):
        # an earlier attempt of this same version got this far: reuse its translation
        tr_path.write_bytes(source._get(f"https://github.com/{config.REPO}/releases/download/{tag}/{tr_path.name}"))
        print("[main] reusing translation from an earlier attempt")
    if tr_path.exists():
        saved = json.loads(tr_path.read_text(encoding="utf-8"))
        segments, report = saved["segments"], saved["report"]
    else:
        segments, report = translate.translate(transcript)
        tr_path.write_text(json.dumps({"segments": segments, "report": report}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
        _save_early(tag, tr_path, ep["title"])

    mp3 = work / (f"{tag}-de.mp3" if version == 1 else f"{tag}-de-v{version}.mp3")
    txt = work / f"{tag}-de.txt"
    write_transcript(txt, ep, segments, report)
    intro = f"{show['title']}. Deutsche KI-Fassung. {ep['title']}."
    voices = tts.synthesize(segments, transcript["speakers"], intro, mp3, work)

    urls = publish(tag, [mp3, txt, t_path], ep["title"])
    desc = (f"{quality_note(report)}\nTranskript: {urls[txt.name]}\n"
            f"Stimmen: {', '.join(f'{k} = {v}' for k, v in voices.items())}")
    # replace this episode in the feed; a new guid per version makes podcast apps fetch the new audio
    state["published"] = [p for p in state["published"] if p["guid"].split("#v")[0] != ep["guid"]]
    state["published"].append({
        "guid": ep["guid"] + (f"#v{version}" if version > 1 else ""), "version": version,
        "title": ep["title"], "description": desc,
        "pub_ts": int(calendar.timegm(ep["published_parsed"])) if ep["published_parsed"] else int(time.time()),
        "audio_url": urls[mp3.name], "bytes": mp3.stat().st_size, "seconds": tts.duration_seconds(mp3),
        "image": ep["image"], "quality": report,
    })
    names.save_glossary(transcript["names"])
    budget.add(state, voice_minutes=tts.duration_seconds(mp3) / 60, translate=True, full=True)
    print(f"[main] done: {urls[mp3.name]}")
    return True


def add_german_meta(state, episodes):
    """Translate title + show notes of every published episode that doesn't have them yet."""
    by_guid = {e["guid"]: e for e in episodes}
    glossary = names.load_glossary()
    for entry in state["published"]:
        if entry.get("title_de"):
            continue
        src = by_guid.get(entry["guid"].split("#v")[0])
        if not src:
            continue
        try:
            meta = translate.translate_meta(src["title"], _plain(src["summary"]), glossary)
        except Exception as e:
            print(f"::warning title=Title translation failed::{e}")
            continue
        entry["title_de"], entry["summary_de"] = meta["title"].strip(), meta["description"].strip()
        entry["description"] = entry["description"].split("\n\n")[0]  # drop old Danish show notes
        print(f"[meta] {src['title']} -> {entry['title_de']}")


REVOICE_FILE = config.ROOT / "revoice.txt"   # new audio only, from the German transcript
REBUILD_FILE = config.ROOT / "rebuild.txt"   # new translation + audio (Danish transcript is reused)


def _wanted(path, state):
    wanted = {l.strip() for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")}
    latest = max(state["published"], key=lambda e: e["pub_ts"]) if state["published"] else None
    return [e for e in list(state["published"])
            if "all" in wanted or e["guid"].split("#v")[0] in wanted or ("latest" in wanted and e is latest)]


def revoice(entry, show, state):
    """Re-make only the audio of a published episode from its German transcript (no AI calls)."""
    tag = "ep-" + hashlib.sha1(entry["guid"].split("#v")[0].encode()).hexdigest()[:10]
    work = config.WORK_DIR / tag
    work.mkdir(parents=True, exist_ok=True)
    base = f"https://github.com/{config.REPO}/releases/download/{tag}/"
    blocks = source._get(base + f"{tag}-de.txt").decode("utf-8").split("\n\n")
    segments, speakers = [], {}
    for b in blocks[2:]:
        spk, sep, text = b.partition(": ")
        if not sep or not text.strip() or len(spk) > 30:
            continue
        speakers.setdefault(spk, "?")
        segments.append({"speaker": spk, "de": text.strip()})
    print(f"[revoice] {tag}: {len(segments)} segments, speakers {list(speakers)}")
    if not budget.allow_full(state, minutes_estimate=entry.get("seconds", 3600) / 60):
        return False
    version = entry.get("version", 1) + 1
    mp3 = work / f"{tag}-de-v{version}.mp3"
    try:
        tts.synthesize(segments, speakers, f"{show['title']}. Deutsche KI-Fassung. {entry['title']}.", mp3, work,
                       require_gemini=config.TTS_ENGINE == "gemini")
    except Exception as e:
        from . import tts_gemini as g
        st = g.stats
        budget.add(state, voice_minutes=st["new_words"] / config.WORDS_PER_MINUTE)
        status.update(force=True, stage="paused, continues next run", reason=str(e)[:300])
        print(f"::warning title=Re-voice paused, episode unchanged::{st['cached'] + st['new']} of {st['total']} "
              f"scenes ready ({st['new']} new this run, cached for next run). Reason: {str(e)[:300]}")
        return False  # keep the marker: the next run continues from the cached scenes
    publish(tag, [mp3], entry["title"])
    # new file name + new guid so podcast apps download the new audio instead of a cached copy
    entry["version"] = version
    entry["audio_url"] = base + mp3.name
    entry["guid"] = entry["guid"].split("#v")[0] + f"#v{version}"
    entry["bytes"] = mp3.stat().st_size
    entry["seconds"] = tts.duration_seconds(mp3)
    entry["revoiced"] = int(time.time())
    budget.add(state, voice_minutes=entry["seconds"] / 60, full=True)
    status.update(force=True, stage=f"done: v{version} published")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--guid")
    args = ap.parse_args()

    state = load_state()
    status.update(force=True, stage="starting")
    status.start_heartbeat(hard_limit_min=config.GEMINI_TTS_TIME_BUDGET_MIN + 15)
    show, episodes = source.load()
    state["show"] = show
    if not episodes:
        raise SystemExit("No episodes in source feed.")

    preview_file = config.ROOT / "preview.txt"
    if preview_file.exists():
        from . import preview
        vals = [l.strip() for l in preview_file.read_text().splitlines() if l.strip() and not l.startswith("#")]
        minutes = float(vals[0]) if vals and vals[0].replace(".", "").isdigit() else 5
        preview.run(state, show, episodes, minutes, config.WORK_DIR / "preview")
        preview_file.unlink()
        save_state(state)

    samples = config.ROOT / "samples.txt"
    if samples.exists():
        from . import voice_samples
        voice_samples.main(config.WORK_DIR / "samples")
        samples.unlink()

    if REBUILD_FILE.exists() or REVOICE_FILE.exists():
        state.pop("preview", None)  # the full episode replaces the short test
    if REBUILD_FILE.exists():
        by_guid = {e["guid"]: e for e in episodes}
        done = True
        for entry in _wanted(REBUILD_FILE, state):
            ep = by_guid.get(entry["guid"].split("#v")[0])
            if ep:
                done = process(ep, show, state, version=entry.get("version", 1) + 1) and done
                save_state(state)
        if done:
            REBUILD_FILE.unlink()
    if REVOICE_FILE.exists():
        done = True
        for entry in _wanted(REVOICE_FILE, state):
            done = revoice(entry, show, state) and done
        if done:
            REVOICE_FILE.unlink()
        save_state(state)

    if args.guid:
        todo = [e for e in episodes if e["guid"] == args.guid]
        prev = [p.get("version", 1) for p in state["published"] if p["guid"].split("#v")[0] == args.guid]
    elif not state["seen"]:
        # first run: only the latest episode, older ones are skipped for good
        todo = [episodes[0]]
        state["seen"] = [e["guid"] for e in episodes[1:]]
    else:
        todo = [e for e in reversed(episodes) if e["guid"] not in state["seen"]][:MAX_PER_RUN]

    if not todo:
        print("No new episodes.")
    for ep in todo:
        if args.guid:
            process(ep, show, state, version=max(prev) + 1 if prev else 1)
        elif not recover_from_release(ep, state):
            if not process(ep, show, state):
                continue  # money guard: try again tomorrow
        if ep["guid"] not in state["seen"]:
            state["seen"].append(ep["guid"])
        save_state(state)

    add_german_meta(state, episodes)
    from . import artwork
    try:
        art = artwork.ensure(show.get("image", ""))
    except Exception as e:
        print(f"::warning title=Artwork::{e}")
        art = show.get("image", "")
    items = state["published"] + ([state["preview"]] if state.get("preview") else [])
    feed.write({**show, "image": art}, [{**e, "image": art} for e in items])
    save_state(state)
    status.update(force=True, run_finished=status._data["updated"])


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:
        import os, traceback
        if os.environ.get("GITHUB_ACTIONS") and not isinstance(e, KeyboardInterrupt):
            tb = traceback.format_exc()[-3000:].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::error title=Pipeline failed::{tb}")
        raise
