#!/usr/bin/env python3
"""Public Telegram channel (web preview t.me/s/<name>) -> Discord webhook.
Posts a short excerpt + photo + link to the original. Remembers posted ids in seen_tg.json."""
import html, json, os, re, sys, time, urllib.parse, urllib.request

# (username, title, color, translate to Russian?)
CHANNELS = [("ross_name", "Ross Name 🌍", 0x2AABEE, False),
            # ("insiderukr", "INSIDER UA", 0xFFD500, True),  # disabled
            ("csru_official", "Cybersport.ru · CS2 и Dota 2", 0xF0A30A, False),
            ]
# Per-channel limits and topic filters
CHANNEL_MAX = {"csru_official": 2}            # at most 2 posts per check
CS_RE = re.compile(r"\bcs\s?2?\b|\bкс\b|counter[- ]?strike|мейджор|\bmajor\b|\biem\b|\bblast\b|"
                   r"\bpgl\b|\besl\b|faceit|hltv|donk|m0nesy|s1mple|zywoo|sh1ro|🔫", re.I)
DOTA_RE = re.compile(r"dota|дот[аеуы]|\bti\s?\d|the international|аегис|яторо|yatoro", re.I)
CHANNEL_FILTER = {"csru_official": lambda text: bool(CS_RE.search(text)) and not DOTA_RE.search(text)}
SEEN_FILE = "seen_tg.json"
MAX_PER_RUN = 5
EXCERPT = 450
UA = {"User-Agent": "Mozilla/5.0 (tg-news-bot; +github actions)"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read().decode("utf-8", "replace")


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
    """Russian translation or None if every service failed (caller must not post untranslated)."""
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


def to_text(frag):
    frag = re.sub(r"<br\s*/?>", "\n", frag)
    frag = re.sub(r"<[^>]+>", "", frag)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(frag)).strip()


def parse(page):
    out = []
    for chunk in page.split('data-post="')[1:]:
        post = chunk.split('"', 1)[0]
        m = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', chunk, re.S)
        text = to_text(m.group(1)) if m else ""
        p = re.search(r"tgme_widget_message_photo_wrap[^>]*url\('([^']+)'\)", chunk)
        out.append({"post": post, "text": text, "photo": p.group(1) if p else None})
    return out


def main():
    webhook = os.environ.get("DISCORD_WEBHOOK_URL") or sys.exit("DISCORD_WEBHOOK_URL is not set")
    try:
        seen = set(json.load(open(SEEN_FILE)))
    except Exception:
        seen = set()
    first_run = not seen
    embeds = []
    for name, title, color, tr in CHANNELS:
        try:
            posts = parse(get(f"https://t.me/s/{name}"))
        except Exception as e:
            print(f"skip {name}: {e}", file=sys.stderr)
            continue
        new = [p for p in posts if p["post"] not in seen and (p["text"] or p["photo"])]
        for p in posts:
            seen.add(p["post"])
        flt = CHANNEL_FILTER.get(name)
        if flt:
            new = [p for p in new if flt(p["text"])]
        new = new[-1:] if first_run else new[-CHANNEL_MAX.get(name, MAX_PER_RUN):]
        for p in new:
            text = p["text"]
            if tr:
                text = translate(text[:EXCERPT + 100])
                if text is None:        # translation unavailable: retry on the next run
                    seen.discard(p["post"])
                    continue
                time.sleep(1)
            if len(text) > EXCERPT:
                text = text[:EXCERPT].rsplit(" ", 1)[0] + "…"
            e = {"author": {"name": f"{title} (Telegram)"}, "url": f"https://t.me/{p['post']}",
                 "description": (text + "\n\n" if text else "") + f"[Читать полностью](https://t.me/{p['post']})",
                 "color": color}
            if p["photo"]:
                e["image"] = {"url": p["photo"]}
            embeds.append(e)
    json.dump(sorted(seen)[-1000:], open(SEEN_FILE, "w"), indent=0)
    print(f"{len(embeds)} new posts")
    for i in range(0, len(embeds), 10):
        body = json.dumps({"embeds": embeds[i:i + 10], "username": "Telegram-новости",
                           "allowed_mentions": {"parse": []}}).encode()
        urllib.request.urlopen(urllib.request.Request(
            webhook, data=body, method="POST", headers={"Content-Type": "application/json", **UA}),
            timeout=30).read()


if __name__ == "__main__":
    main()
