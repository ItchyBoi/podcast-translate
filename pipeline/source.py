"""Find the source feed and its episodes."""
import json
import urllib.request

import feedparser

from . import config

UA = {"User-Agent": "podcast-de-pipeline/1.0"}


def _get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def feed_url():
    if config.FEED_URL:
        return config.FEED_URL
    data = json.loads(_get(f"https://itunes.apple.com/lookup?id={config.APPLE_ID}&entity=podcast"))
    url = data["results"][0]["feedUrl"]
    print(f"[source] feed: {url}")
    return url


def load():
    """Return (show_info, episodes newest first)."""
    parsed = feedparser.parse(_get(feed_url()))
    show = {
        "title": parsed.feed.get("title", "Podcast"),
        "author": parsed.feed.get("author", ""),
        "image": (parsed.feed.get("image") or {}).get("href", ""),
        "link": parsed.feed.get("link", ""),
    }
    episodes = []
    for e in parsed.entries:
        audio = next((l["href"] for l in e.get("links", []) if l.get("rel") == "enclosure"), None)
        if not audio:
            continue
        episodes.append({
            "guid": e.get("id") or audio,
            "title": e.get("title", ""),
            "summary": e.get("summary", ""),
            "published": e.get("published", ""),
            "published_parsed": tuple(e.published_parsed) if e.get("published_parsed") else None,
            "audio": audio,
            "image": (e.get("image") or {}).get("href", "") or show["image"],
        })
    episodes.sort(key=lambda x: x["published_parsed"] or (), reverse=True)
    return show, episodes


def download(url, dest):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=600) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    return dest
