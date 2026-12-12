"""Rider/team name glossary and the 'names must survive translation' check."""
import re

from . import config


def load_glossary() -> list[str]:
    if not config.GLOSSARY_FILE.exists():
        return []
    lines = config.GLOSSARY_FILE.read_text(encoding="utf-8").splitlines()
    return [l.strip() for l in lines if l.strip() and not l.startswith("#")]


def save_glossary(new_names):
    existing = load_glossary()
    known = set(existing)
    added = [n for n in new_names if n not in known and 2 < len(n) < 60]
    if added:
        with open(config.GLOSSARY_FILE, "a", encoding="utf-8") as f:
            for n in sorted(added):
                f.write(n + "\n")
        print(f"[names] glossary +{len(added)}: {', '.join(sorted(added)[:20])}")
    return added


def _contains(text: str, name: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


def names_in(text: str, candidates) -> set[str]:
    found = {n for n in candidates if _contains(text, n)}
    # drop names that are only part of a longer found name ("Pedersen" inside "Mads Pedersen" is fine)
    return found


def missing_names(source: str, target: str, candidates) -> list[str]:
    """Names that appear in the Danish source but not unchanged in the German text."""
    return sorted(n for n in names_in(source, candidates) if not _contains(target, n))
