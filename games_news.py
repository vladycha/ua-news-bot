#!/usr/bin/env python3
"""Game / esports news -> Russian (machine translation) -> Discord webhook.
Remembers what was already posted in seen.json (committed back by the workflow)."""
import html, json, os, re, sys, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import http.cookiejar

OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

FEEDS = [
    ("Rust", "https://store.steampowered.com/feeds/news/app/252490/?l=english", 0xCD412B),
    ("CS2", "https://store.steampowered.com/feeds/news/app/730/?l=english", 0xF0A30A),
    ("DayZ", "https://store.steampowered.com/feeds/news/app/221100/?l=english", 0x4C5844),
    ("Dota 2", "https://store.steampowered.com/feeds/news/app/570/?l=english", 0xA72014),
    # Esports news comes from the Cybersport.ru Telegram channel (tg_news.py);
    # HLTV and Sports.ru block GitHub servers.
]
NO_TRANSLATE = {"Киберспорт · Sports.ru"}           # already in Russian
CATEGORY_FILTER = {"Киберспорт · Sports.ru": {"CS 2", "Dota 2"}}  # skip streamers, movies etc.
SEEN_FILE = "seen.json"
MAX_AGE = timedelta(days=3)
PER_FEED = 2          # at most this many new items per feed per run
UA = {"User-Agent": "Mozilla/5.0 (games-news-bot; +github actions)"}


def get(url, timeout=30):
    with OPENER.open(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def _gtx(text, host):
    q = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": "ru", "dt": "t", "q": text})
    data = json.loads(get(f"https://{host}/translate_a/single?" + q))
    return "".join(p[0] for p in data[0] if p and p[0])


def _mymemory(text):
    out = []
    for chunk in re.findall(r".{1,450}(?:\s|$)", text, re.S):
        q = urllib.parse.urlencode({"q": chunk.strip(), "langpair": "Autodetect|ru"})
        res = json.loads(get("https://api.mymemory.translated.net/get?" + q))["responseData"]["translatedText"]
        if "MYMEMORY WARNING" in res.upper():
            raise RuntimeError("mymemory quota")
        out.append(res)
    return " ".join(out)


def translate(text):
    """Russian translation or None if every service failed (caller must not post English)."""
    if not text.strip():
        return text
    for attempt in range(3):
        for fn in (lambda t: _gtx(t, "translate.googleapis.com"),
                   lambda t: _gtx(t, "translate.google.com"), _mymemory):
            try:
                res = fn(text)
                if res and res.strip():
                    return res
            except Exception as e:
                print("translate failed:", e, file=sys.stderr)
        time.sleep(4 * (attempt + 1))
    return None


def clean(raw):
    raw = re.sub(r"<(br|/p|/li)[^>]*>", "\n", raw or "", flags=re.I)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = html.unescape(raw)
    raw = re.sub(r"[ \t]+", " ", raw)
    return re.sub(r"\n\s*\n+", "\n", raw).strip()


def find_image(it):
    for e in it.iter("enclosure"):
        if (e.get("type") or "").startswith("image") and e.get("url"):
            return e.get("url")
    blob = ET.tostring(it, encoding="unicode")
    for pat in (r"<img[^>]+src=[\"']?([^\"' >]+)", r"&lt;img[^&]*?src=[\"']?([^\"' &]+)",
                r"url=\"(https?://[^\"]+\.(?:jpg|jpeg|png|webp)[^\"]*)\""):
        m = re.search(pat, blob, re.I)
        if m:
            return html.unescape(m.group(1))
    return None


def parse_date(t):
    try:
        d = parsedate_to_datetime(t)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def main():
    webhook = os.environ.get("DISCORD_WEBHOOK_URL") or sys.exit("DISCORD_WEBHOOK_URL is not set")
    try:
        seen = set(json.load(open(SEEN_FILE)))
    except Exception:
        seen = set()
    first_run = not seen
    now = datetime.now(timezone.utc)
    embeds = []
    for name, url, color in FEEDS:
        try:
            root = ET.fromstring(get(url))
        except Exception as e:
            print(f"skip {name}: {e}", file=sys.stderr)
            continue
        items = []
        for it in root.iter("item"):
            link = (it.findtext("link") or it.findtext("guid") or "").strip()
            date = parse_date(it.findtext("pubDate") or "")
            cats = CATEGORY_FILTER.get(name)
            if cats and (it.findtext("category") or "").strip() not in cats:
                continue
            if link:
                items.append((date or now, link, it))
        items.sort(key=lambda x: x[0], reverse=True)
        new = [x for x in items if x[1] not in seen and now - x[0] <= MAX_AGE]
        for _, link, _ in items:
            seen.add(link)               # everything currently in the feed counts as seen
        for date, link, it in new[: 1 if first_run else PER_FEED]:
            tr = (lambda s: s) if name in NO_TRANSLATE else translate
            title = tr(clean(it.findtext("title") or ""))
            if title is None:           # translation unavailable: retry on the next run
                seen.discard(link)
                continue
            body = clean(it.findtext("description") or "")
            body = tr(body[:700]) or ""
            time.sleep(1)
            if len(body) > 350:
                body = body[:350].rsplit(" ", 1)[0] + "…"
            e = {"author": {"name": f"{name} — новости" + ("" if name in NO_TRANSLATE else " (перевод автоматический)")},
                 "title": title[:250], "url": link, "color": color}
            if body:
                e["description"] = body
            img = find_image(it)
            if img:
                e["image"] = {"url": img}
            embeds.append(e)
    json.dump(sorted(seen)[-2000:], open(SEEN_FILE, "w"), ensure_ascii=False, indent=0)
    print(f"{len(embeds)} new items")
    for i in range(0, len(embeds), 10):
        body = json.dumps({"embeds": embeds[i:i + 10], "username": "Игровые новости",
                           "allowed_mentions": {"parse": []}}).encode()
        urllib.request.urlopen(urllib.request.Request(
            webhook, data=body, method="POST", headers={"Content-Type": "application/json", **UA}),
            timeout=30).read()


if __name__ == "__main__":
    main()
