"""Danish -> German translation with an automated AI quality gate and a name check."""
from . import config, gemini, names

TRANSLATOR = """Du bist ein erfahrener Übersetzer und Radsport-Journalist. Du übersetzt ein dänisches
Podcast-Gespräch ("Lang Distance", Mads Pedersen und Jakob Egholm) ins Deutsche, als Vorlage
für eine deutsche Sprachfassung, die vorgelesen wird.

Regeln:
- Vollständig und inhaltlich treu übersetzen. Nichts weglassen, nichts zusammenfassen, nichts hinzufügen.
- Klingt wie ein natürliches Gespräch unter deutschen Muttersprachlern: gesprochene Sprache, lockerer Ton,
  idiomatisch statt wörtlich. Dänische Redewendungen durch passende deutsche ersetzen.
- Typisch dänische Begriffe, für die es kein echtes deutsches Wort gibt, bleiben DÄNISCH
  (z.B. Kanelsnegl, Brunsviger, Klamphugger, Flødebolle, Hygge, Julefrokost, Smørrebrød, Rødgrød).
  Nicht eindeutschen und nicht umschreiben; höchstens beim ersten Vorkommen ganz kurz erklären,
  wenn der Zusammenhang sonst unklar wäre (z.B. "ein Kanelsnegl, also eine dänische Zimtschnecke").
  Normale Wörter mit klarer deutscher Entsprechung werden dagegen übersetzt.
- Radsport-Fachbegriffe so, wie deutsche Fans und Kommentatoren sie verwenden
  (z.B. Ausreißergruppe, Zeitfahren, Klassiker, Sprintzug, Kapitän, Helfer, Etappe).
- NAMEN VON FAHRERN, PERSONEN UND TEAMS NIEMALS ÜBERSETZEN ODER EINDEUTSCHEN.
  Exakt so schreiben wie im Original (z.B. "Mads Pedersen", "Lidl-Trek", "Søren Kragh Andersen").
- Zahlen, Zeiten und Ergebnisse unverändert übernehmen.
- Für die Sprachausgabe: keine Klammern, keine Emojis, keine Regieanweisungen.
- Jedes Segment bleibt ein Segment mit derselben id und demselben Sprecher.
"""

JUDGE = """Du bist ein strenger deutscher Lektor. Bewerte eine deutsche Übersetzung eines dänischen
Radsport-Podcasts, die später vorgelesen wird. Prüfe:
1. natural (1-10): Klingt das so, wie ein deutscher Muttersprachler in einem lockeren Gespräch reden würde?
   Abzug für wörtliche Übersetzungen, schiefe Redewendungen, falsche Fachbegriffe, steife Schriftsprache.
2. clarity (1-10): Ist der Inhalt und Zusammenhang für einen deutschen Hörer klar verständlich,
   ohne das Original zu kennen? Abzug für unklare Bezüge, fehlenden Kontext, Sinnfehler oder Auslassungen
   gegenüber dem dänischen Original.
3. problems: konkrete Probleme mit Segment-id und einem besseren Formulierungsvorschlag.
Typisch dänische Begriffe ohne deutsche Entsprechung (z.B. Kanelsnegl, Brunsviger, Klamphugger, Hygge)
sollen bewusst dänisch bleiben. Das ist KEIN Fehler.
Sei streng: 8 bedeutet "gut, ein Muttersprachler würde kaum etwas ändern".
"""

SEG_SCHEMA = {
    "type": "object",
    "properties": {
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "text": {"type": "string"}},
                "required": ["id", "text"],
            },
        }
    },
    "required": ["segments"],
}

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "natural": {"type": "integer"},
        "clarity": {"type": "integer"},
        "problems": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["natural", "clarity", "problems"],
}


def chunk_segments(segments):
    chunks, cur, words = [], [], 0
    for i, s in enumerate(segments):
        cur.append({"id": i, "speaker": s["speaker"], "text": s["text"]})
        words += len(s["text"].split())
        if words >= config.TRANSLATE_CHUNK_WORDS:
            chunks.append(cur)
            cur, words = [], 0
    if cur:
        chunks.append(cur)
    return chunks


def _fmt(chunk, key="text"):
    return "\n".join(f"[{s['id']}] {s['speaker']}: {s[key]}" for s in chunk)


def _translate(chunk, prev_de, glossary, feedback=None, previous=None):
    prompt = (
        f"Namen, die unverändert bleiben müssen: {', '.join(glossary)}\n\n"
        f"Vorheriger deutscher Abschnitt (nur Kontext):\n{prev_de or '(Anfang der Folge)'}\n\n"
        f"Dänisches Original:\n{_fmt(chunk)}\n"
    )
    if feedback:
        prompt += (
            f"\nDeine vorherige Übersetzung:\n{_fmt(previous, 'de')}\n\n"
            f"Ein Lektor hat diese Probleme gefunden. Überarbeite die gesamte Übersetzung und behebe sie:\n"
            + "\n".join(f"- {p}" for p in feedback)
        )
    res = gemini.generate_json(prompt, SEG_SCHEMA, system=TRANSLATOR, temperature=0.4)
    by_id = {s["id"]: s["text"].strip() for s in res["segments"]}
    out = []
    for s in chunk:
        out.append({**s, "de": by_id.get(s["id"], "")})
    return out


def _judge(translated):
    pairs = "\n\n".join(f"[{s['id']}] {s['speaker']}\nDA: {s['text']}\nDE: {s['de']}" for s in translated)
    return gemini.generate_json(pairs, JUDGE_SCHEMA, system=JUDGE, temperature=0.0)


def _evaluate(translated, glossary):
    problems = []
    for s in translated:
        if not s["de"]:
            problems.append(f"[{s['id']}] Segment fehlt in der Übersetzung.")
            continue
        miss = names.missing_names(s["text"], s["de"], glossary)
        if miss:
            problems.append(f"[{s['id']}] Diese Namen müssen exakt so vorkommen: {', '.join(miss)}")
    verdict = _judge(translated)
    score = min(verdict["natural"], verdict["clarity"])
    problems += verdict["problems"]
    names_ok = not any("Namen müssen" in p or "fehlt" in p for p in problems)
    return score, names_ok, problems, verdict


def translate(transcript):
    glossary = sorted(set(names.load_glossary()) | set(transcript["names"]), key=len, reverse=True)
    chunks = chunk_segments(transcript["segments"])
    result, report, prev_de = [], [], ""
    for ci, chunk in enumerate(chunks, 1):
        best, attempt, feedback, translated = None, 0, None, None
        while True:
            translated = _translate(chunk, prev_de, glossary, feedback, translated)
            score, names_ok, problems, verdict = _evaluate(translated, glossary)
            print(f"[translate] chunk {ci}/{len(chunks)} attempt {attempt + 1}: "
                  f"natural={verdict['natural']} clarity={verdict['clarity']} names_ok={names_ok}")
            key = (names_ok, score)
            if best is None or key > best[0]:
                best = (key, translated, verdict, problems)
            if (score >= config.MIN_SCORE and names_ok) or attempt >= config.MAX_REWRITES:
                break
            feedback, attempt = problems, attempt + 1
        (names_ok, score), translated, verdict, problems = best
        report.append({
            "chunk": ci, "natural": verdict["natural"], "clarity": verdict["clarity"],
            "names_ok": names_ok, "passed": score >= config.MIN_SCORE and names_ok,
            "rewrites": attempt, "first_segment": chunk[0]["id"],
        })
        result += translated
        prev_de = _fmt(translated[-6:], "de")
    return result, report


META_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "description": {"type": "string"}},
    "required": ["title", "description"],
}


def translate_meta(title: str, description: str, glossary) -> dict:
    """German title and show notes for the podcast app."""
    prompt = (
        f"Namen, die unverändert bleiben müssen: {', '.join(glossary)}\n\n"
        "Übersetze Titel und Beschreibung dieser dänischen Podcast-Folge ins Deutsche. "
        "Der Titel soll kurz und griffig bleiben wie im Original (Wortspiele sinngemäß übertragen). "
        "Die Beschreibung natürlich und locker, vollständig, ohne HTML.\n\n"
        f"Titel: {title}\n\nBeschreibung:\n{description}"
    )
    return gemini.generate_json(prompt, META_SCHEMA, system=TRANSLATOR, temperature=0.4)
