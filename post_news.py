#!/usr/bin/env python3
"""Daily: one story about the war in Ukraine from a Ukrainian and one from a Russian source
and post them to a Discord channel through a webhook. Python stdlib only."""
import json, os, re, sys, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

# Two sides. Feeds of one side are merged; the newest story (preferably with a picture) wins.
SIDES = [
    ("🇺🇦 Украинский источник", {
        "Ukrainska Pravda": "https://www.pravda.com.ua/eng/rss/",
        "Kyiv Independent": "https://kyivindependent.com/news-archive/rss/",
    }),
    ("🇷🇺 Российский источник", {
        "Интерфакс": "https://www.interfax.ru/rss.asp",
        "Коммерсантъ": "https://www.kommersant.ru/RSS/news.xml",
        "РБК": "https://rssexport.rbc.ru/rbcnews/news/30/full.rss",
        "РИА Новости": "https://ria.ru/export/rss2/archive/index.xml",
    }),
]
NO_LINK = {"РИА Новости"}  # blocked for readers in Latvia: show title and source, no link
MRSS = "{http://search.yahoo.com/mrss/}"
KEYWORDS = re.compile(r"ukrain|украин|україн|kyiv|kiev|киев|київ|zelensk|зеленск|"
                      r"donetsk|донецк|kharkiv|харьков|zaporizh|запорож|kherson|херсон", re.I)
MAX_AGE = timedelta(hours=26)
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


def find_image(it):
    for e in it.iter("enclosure"):
        if (e.get("type") or "").startswith("image") and e.get("url"):
            return e.get("url")
    for tag in ("content", "thumbnail"):
        for e in it.iter(MRSS + tag):
            if e.get("url") and (e.get("medium") in (None, "image") or (e.get("type") or "").startswith("image")):
                return e.get("url")
    html = (it.findtext("description") or "") + (it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or "")
    m = re.search(r"<img[^>]+src=[\"']([^\"']+)", html)
    return m.group(1) if m else None


def collect_side(feeds):
    now = datetime.now(timezone.utc)
    items = []
    for source, url in feeds.items():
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
                items.append({"source": source, "title": title, "link": link, "date": date,
                              "image": find_image(it)})
    # newest first, but prefer a story that has a picture
    items.sort(key=lambda x: (x["image"] is not None, x["date"]), reverse=True)
    return items[0] if items else None


def collect():
    return [(label, collect_side(feeds)) for label, feeds in SIDES]


def download(url, referer):
    """Fetch the picture ourselves: some sites refuse Discord's image proxy."""
    try:
        req = urllib.request.Request(url, headers={**UA, "Referer": referer})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read(8_000_001)
        return data if 0 < len(data) <= 8_000_000 else None
    except Exception as e:
        print(f"image download failed: {e}", file=sys.stderr)
        return None


def post(webhook, picked):
    embeds, files = [], []
    for label, it in picked:
        if not it:
            continue
        e = {"author": {"name": f"{label} — {it['source']}"}, "title": it["title"][:250],
             "color": 0x0057B7 if "🇺🇦" in label else 0xD52B1E}
        if it["source"] not in NO_LINK:
            e["url"] = it["link"]
        if it["image"]:
            data = download(it["image"], it["link"])
            if data:
                name = f"news{len(files)}.jpg"
                files.append((name, data))
                e["image"] = {"url": f"attachment://{name}"}
            else:
                e["image"] = {"url": it["image"]}
        embeds.append(e)
    payload = json.dumps({
        "content": "**🗞 Война в Украине — одна новость с каждой стороны**\n"
                   "_Заголовки на языке источника. Это позиции источников, а не проверенные факты._",
        "embeds": embeds, "username": "Новости", "allowed_mentions": {"parse": []}})
    boundary = "----newsbot7d9c"
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\n"
             f"Content-Type: application/json\r\n\r\n{payload}\r\n".encode()]
    for i, (name, data) in enumerate(files):
        parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[{i}]\"; "
                      f"filename=\"{name}\"\r\nContent-Type: image/jpeg\r\n\r\n").encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(webhook, data=b"".join(parts), method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}", **UA})
    urllib.request.urlopen(req, timeout=60).read()


def main():
    webhook = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook:
        sys.exit("DISCORD_WEBHOOK_URL is not set")
    picked = collect()
    for label, it in picked:
        print(label, it and (it["source"], it["image"], it["link"]))
    if not any(it for _, it in picked):
        print("nothing to post")
        return
    post(webhook, picked)
    print(f"posted {sum(1 for _, it in picked if it)} items")


if __name__ == "__main__":
    main()
