"""Thin Gemini wrapper: model fallback, JSON output, retries on rate limits."""
import json
import re
import os
import time

from google import genai
from google.genai import types

from . import config

_client = None
_model = None
_cands = []


def client():
    global _client
    if _client is None:
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise SystemExit("GEMINI_API_KEY is not set (add it as a GitHub secret).")
        _client = genai.Client(api_key=key)
    return _client


def _rank(name):
    """Higher is better: newest version, flash before pro (free tier), lite last."""
    m = re.match(r"gemini-(\d+(?:\.\d+)?)-(flash|pro)(-lite)?(-preview.*|-\d+)?$", name)
    if not m:
        return None
    version = float(m.group(1))
    kind = {"flash": 2, "pro": 1}[m.group(2)] - (1.5 if m.group(3) else 0)
    stable = 0 if m.group(4) else 1
    return (kind, version, stable)


def candidates():
    """Models to try, best first: configured overrides, then everything usable the key can see."""
    listed = []
    try:
        for m in client().models.list():
            name = m.name.removeprefix("models/")
            actions = getattr(m, "supported_actions", None) or []
            if actions and "generateContent" not in actions:
                continue
            listed.append(name)
    except Exception as e:
        print(f"[gemini] could not list models: {e}")
    print(f"::notice title=Gemini models::{', '.join(sorted(listed))}")
    ranked = sorted((n for n in listed if _rank(n)), key=_rank, reverse=True)
    out = []
    for n in [*config.GEMINI_MODELS_OVERRIDE, *ranked, *config.GEMINI_MODELS]:
        if n not in out:
            out.append(n)
    return out


def model():
    global _model, _cands
    if _model is None:
        _cands = candidates()
        _model = _cands[0]
        print(f"::notice title=Gemini model::using {_model}")
    return _model


def _next_model(reason):
    global _model
    i = _cands.index(_model)
    if i + 1 >= len(_cands):
        return False
    _model = _cands[i + 1]
    print(f"[gemini] switching to {_model} ({reason[:120]})")
    return True


def _retry(fn, attempts=8):
    delay, i = 20, 0
    while True:
        try:
            return fn()
        except Exception as e:
            msg = str(e)
            # model gone or its daily quota used up: try the next model (doesn't count as a retry)
            if ("404" in msg or "NOT_FOUND" in msg or "PerDay" in msg) and _model and _next_model(msg):
                continue
            transient = any(s in msg for s in ("429", "RESOURCE_EXHAUSTED", "503", "500", "UNAVAILABLE", "DEADLINE"))
            i += 1
            if not transient or i >= attempts:
                raise
            print(f"[gemini] transient error, retry in {delay}s: {msg[:160]}")
            time.sleep(delay)
            delay = min(delay * 2, 300)


def generate_json(contents, schema, system=None, temperature=0.3):
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
        temperature=temperature,
        system_instruction=system,
    )

    def call():
        r = client().models.generate_content(model=model(), contents=contents, config=cfg)
        if not r.text:
            raise RuntimeError("503 empty response")
        return json.loads(r.text)

    return _retry(call)


def upload_audio(path):
    f = _retry(lambda: client().files.upload(file=str(path)))
    # wait until processed
    for _ in range(60):
        f = client().files.get(name=f.name)
        if getattr(f.state, "name", str(f.state)) != "PROCESSING":
            break
        time.sleep(3)
    return f


def delete_file(f):
    try:
        client().files.delete(name=f.name)
    except Exception:
        pass
