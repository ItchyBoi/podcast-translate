"""Daily money guard: the pipeline counts its own (estimated) spend and refuses to go over the limit."""
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config


def _today(state):
    day = datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d")
    usage = state.setdefault("usage", {})
    for old in [d for d in usage if d < day][:-7]:
        usage.pop(old)
    return usage.setdefault(day, {"full_voicings": 0, "est_eur": 0.0})


def allow_full(state, minutes_estimate=60, translate=False) -> bool:
    t = _today(state)
    cost = minutes_estimate * config.EUR_PER_VOICE_MINUTE + (config.EUR_PER_FULL_TRANSLATION if translate else 0)
    if t["full_voicings"] >= config.MAX_FULL_VOICINGS_PER_DAY:
        print(f"::warning title=Money guard::Already {t['full_voicings']} full episode(s) voiced today, "
              f"limit is {config.MAX_FULL_VOICINGS_PER_DAY}. Waiting until tomorrow.")
        return False
    if t["est_eur"] + cost > config.DAILY_BUDGET_EUR:
        print(f"::warning title=Money guard::Today ~{t['est_eur']:.2f} EUR + ~{cost:.2f} EUR would exceed "
              f"the daily budget of {config.DAILY_BUDGET_EUR:.2f} EUR. Waiting until tomorrow.")
        return False
    return True


def add(state, voice_minutes=0.0, translate=False, full=False):
    t = _today(state)
    t["est_eur"] = round(t["est_eur"] + voice_minutes * config.EUR_PER_VOICE_MINUTE
                         + (config.EUR_PER_FULL_TRANSLATION if translate else 0), 2)
    if full:
        t["full_voicings"] += 1
    print(f"::notice title=Estimated spend today::~{t['est_eur']:.2f} EUR, "
          f"{t['full_voicings']} full voicing(s)")
