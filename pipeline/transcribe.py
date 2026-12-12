"""Danish transcription with speaker labels, done by Gemini in ~10 minute chunks."""
import subprocess
from pathlib import Path

from . import config, gemini

SYSTEM = """Du er en professionel dansk transskribent. Du transskriberer en dansk podcast om cykelsport
("Lang Distance") med værterne Mads Pedersen (professionel cykelrytter, kaldes ofte "Mads" eller "Mads P")
og Jakob Egholm ("Jakob"). Der kan være gæster.

Regler:
- Skriv ordret hvad der bliver sagt på dansk. Ingen opsummering, intet udeladt.
- Fjern kun rene fyldlyde (øh, øhm) og falske starter.
- Skift segment hver gang taleren skifter.
- Taler-navne: brug "Mads" og "Jakob" for værterne. Gæster: brug deres fornavn hvis det nævnes,
  ellers "Gæst 1", "Gæst 2" osv. Brug de samme navne som i tidligere dele (se kontekst).
- Stav navne på ryttere, hold, løb og steder korrekt i deres officielle form (f.eks. "Lidl-Trek",
  "Tadej Pogačar", "Paris-Roubaix"). Brug ordlisten herunder når det passer.
- "names": list alle navne på personer (ryttere, sportsdirektører, gæster osv.) og cykelhold/sponsorhold,
  præcis som du skrev dem. Ikke lande, byer eller almindelige ord.
- "gender" pr. taler: "m", "f" eller "?".
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "speakers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "gender": {"type": "string"}},
                "required": ["name", "gender"],
            },
        },
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"speaker": {"type": "string"}, "text": {"type": "string"}},
                "required": ["speaker", "text"],
            },
        },
        "names": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["speakers", "segments", "names"],
}


def split_audio(src: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-ac", "1", "-ar", "16000", "-b:a", "48k",
         "-f", "segment", "-segment_time", str(config.AUDIO_CHUNK_SECONDS), str(out_dir / "part_%03d.mp3")],
        check=True,
    )
    return sorted(out_dir.glob("part_*.mp3"))


def transcribe(audio: Path, work: Path, glossary: list[str]):
    parts = split_audio(audio, work / "parts")
    speakers: dict[str, str] = {"Mads": "m", "Jakob": "m"}
    segments, names = [], set()
    for i, part in enumerate(parts, 1):
        print(f"[transcribe] part {i}/{len(parts)}")
        tail = "\n".join(f"{s['speaker']}: {s['text']}" for s in segments[-4:])
        context = (
            f"Del {i} af {len(parts)}.\n"
            f"Kendte talere indtil nu: {', '.join(f'{n} ({g})' for n, g in speakers.items())}\n"
            f"Slutningen af forrige del:\n{tail or '(ingen)'}\n\n"
            f"Ordliste (korrekt stavning): {', '.join(glossary[:400])}\n\n"
            "Transskribér denne lyddel."
        )
        f = gemini.upload_audio(part)
        try:
            res = gemini.generate_json([f, context], SCHEMA, system=SYSTEM, temperature=0.1)
        finally:
            gemini.delete_file(f)
        for sp in res["speakers"]:
            speakers.setdefault(sp["name"], sp.get("gender", "?"))
        for s in res["segments"]:
            text = s["text"].strip()
            if not text:
                continue
            speakers.setdefault(s["speaker"], "?")
            if segments and segments[-1]["speaker"] == s["speaker"]:
                segments[-1]["text"] += " " + text
            else:
                segments.append({"speaker": s["speaker"], "text": text})
        names.update(n.strip() for n in res["names"] if n.strip())
    return {"speakers": speakers, "segments": segments, "names": sorted(names)}
