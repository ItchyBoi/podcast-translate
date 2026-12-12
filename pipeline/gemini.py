"""Thin Gemini wrapper: model fallback, JSON output, retries on rate limits."""
import json
import os
import time

from google import genai
from google.genai import types

from . import config

_client = None
_model = None


def client():
    global _client
    if _client is None:
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise SystemExit("GEMINI_API_KEY is not set (add it as a GitHub secret).")
        _client = genai.Client(api_key=key)
    return _client


def model():
    """Pick the first configured model the key has access to."""
    global _model
    if _model:
        return _model
    available = set()
    try:
        for m in client().models.list():
            available.add(m.name.removeprefix("models/"))
    except Exception as e:  # listing can fail; fall back to first entry
        print(f"[gemini] could not list models: {e}")
    for name in config.GEMINI_MODELS:
        if not available or name in available:
            _model = name
            break
    else:
        _model = config.GEMINI_MODELS[-1]
    print(f"[gemini] using model {_model}")
    return _model


def _retry(fn, attempts=8):
    delay = 20
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:
            msg = str(e)
            transient = any(s in msg for s in ("429", "RESOURCE_EXHAUSTED", "503", "500", "UNAVAILABLE", "DEADLINE"))
            if not transient or i == attempts - 1:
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
