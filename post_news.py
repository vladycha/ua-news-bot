#!/usr/bin/env python3
"""Daily: pick up to 2 top stories about the war in Ukraine from several RSS feeds
and post them to a Discord channel through a webhook. Python stdlib only."""
import json, os, re, sys, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

FEEDS = {
    "Kyiv Independent": "https://kyivindependent.com/news-archive/rss/",
    "Ukrainska Pravda": "https://www.pravda.com.ua/eng/rss/",
    "BBC News": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "Al Jazeera": "https://www.aljazeera.com/xml/rss/all.xml",
    "Meduza": "https://meduza.io/rss/all",
}
KEYWORDS = re.compile(r"ukrain|украин|україн|kyiv|kiev|киев|київ|zelensk|зеленск|"
                      r"donetsk|донецк|kharkiv|харьков|zaporizh|запорож|kherson|херсон", re.I)
MAX_AGE = timedelta(hours=26)
MAX_POSTS = 2
UA = {"User-Agent": "Mozilla/5.0 (ua-news-bot; +github actions)"}


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return ET.fromstring(r.read())


def parse_date(text):
    try:
        d = parsedate_to_datetime(text)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def collect():
    now = datetime.now(timezone.utc)
    items = []
    for source, url in FEEDS.items():
        try:
            root = fetch(url)
        except Exception as e:
            print(f"skip {source}: {e}", file=sys.stderr)
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
            date = parse_date(it.findtext("pubDate") or "")
            if not title or not link or not date or now - date > MAX_AGE:
                continue
            if KEYWORDS.search(title) or KEYWORDS.search(desc):
                items.append({"source": source, "title": title, "link": link, "date": date})
    return items


def pick(items):
    # Prefer one story per outlet, newest first, so the post is not one-sided.
    items.sort(key=lambda x: x["date"], reverse=True)
    chosen, used = [], set()
    for it in items:
        if it["source"] in used:
            continue
        used.add(it["source"])
        chosen.append(it)
        if len(chosen) == MAX_POSTS:
            break
    return chosen


def post(webhook, chosen):
    lines = ["**🗞 Война в Украине — главное за день**"]
    for it in chosen:
        lines.append(f"• {it['title']}\n  Источник: {it['source']} — <{it['link']}>")
    lines.append("_Заголовки на языке источника, ссылки ведут на оригинал._")
    body = json.dumps({"content": "\n".join(lines), "username": "Новости",
                       "allowed_mentions": {"parse": []}}).encode()
    req = urllib.request.Request(webhook, data=body, method="POST",
                                 headers={"Content-Type": "application/json", **UA})
    urllib.request.urlopen(req, timeout=30).read()


def main():
    webhook = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook:
        sys.exit("DISCORD_WEBHOOK_URL is not set")
    chosen = pick(collect())
    if not chosen:
        print("nothing to post")
        return
    post(webhook, chosen)
    print(f"posted {len(chosen)} items")


if __name__ == "__main__":
    main()
