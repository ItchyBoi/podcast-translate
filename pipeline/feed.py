"""Write the private podcast feed (feed.xml) that Apple Podcasts follows by URL."""
from email.utils import format_datetime
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from . import config


def _hms(sec: int) -> str:
    return f"{sec // 3600:d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _title(e):
    t = e.get("title_de") or e["title"]
    # version number in the title, so you can see in the app which version you have
    return t if e["guid"].startswith("preview") else f"{t} · v{e.get('version', 1)}"


def _desc(e):
    parts = [e.get("summary_de", ""), e["description"], f"Originaltitel: {e['title']}" if e.get("title_de") else ""]
    return "\n\n".join(p for p in parts if p)


def write(show: dict, episodes: list[dict]):
    now = format_datetime(datetime.now(timezone.utc))
    items = []
    for e in sorted(episodes, key=lambda x: x["pub_ts"], reverse=True):
        pub = format_datetime(datetime.fromtimestamp(e["pub_ts"], timezone.utc))
        items.append(f"""    <item>
      <title>{escape(_title(e))}</title>
      <description>{escape(_desc(e))}</description>
      <guid isPermaLink="false">{escape(e['guid'])}</guid>
      <pubDate>{pub}</pubDate>
      <enclosure url="{escape(e['audio_url'])}" length="{e['bytes']}" type="audio/mpeg"/>
      <itunes:duration>{_hms(e['seconds'])}</itunes:duration>
      <itunes:image href="{escape(e.get('image') or show.get('image', ''))}"/>
      <itunes:explicit>true</itunes:explicit>
    </item>""")
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
  <channel>
    <title>{escape(show['title'])} (Deutsch, KI)</title>
    <link>{escape(show.get('link') or config.FEED_PUBLIC_URL)}</link>
    <language>de</language>
    <description>Private deutsche KI-Fassung von {escape(show['title'])}. Nur zum persönlichen Hören.</description>
    <itunes:author>{escape(show.get('author', ''))}</itunes:author>
    <itunes:image href="{escape(show.get('image', ''))}"/>
    <itunes:explicit>true</itunes:explicit>
    <itunes:block>Yes</itunes:block>
    <lastBuildDate>{now}</lastBuildDate>
{chr(10).join(items)}
  </channel>
</rss>
"""
    config.FEED_FILE.write_text(xml, encoding="utf-8")
