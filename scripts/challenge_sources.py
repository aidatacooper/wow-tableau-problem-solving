"""Read public WordPress catalogues. Keep metadata and links only."""

import html
import json
import re
import time
from datetime import date
from html.parser import HTMLParser
from urllib.error import URLError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

WOW = "workout-wednesday.com"
DONNA = "donnacoles.home.blog"
ENDPOINTS = {
    "wow": f"https://www.{WOW}/wp-json/wp/v2/posts?categories=4&per_page=100&_fields=id,slug,title,date,link",
    "donna": f"https://public-api.wordpress.com/wp/v2/sites/{DONNA}/posts?per_page=100&_fields=id,date,title,link,content",
}


def key(url, host=WOW):
    """Return a comparable path only for the specified source."""
    u = urlsplit(url or "")
    if u.scheme not in {"http", "https"} or u.netloc.lower().removeprefix("www.") != host:
        return ""
    return unquote(u.path).strip("/").casefold()


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.challenges = set()
        self.views = set()

    def handle_starttag(self, tag, attrs):
        link = dict(attrs).get("href") if tag == "a" else None
        if not link or not link.startswith(("https://", "http://")):
            return
        if key(link):
            self.challenges.add(key(link))
        if key(link, "public.tableau.com") and re.search(r"/(views|viz)/", link):
            self.views.add(link.split("?")[0].split("#")[0])


def compact(source, item):
    host = WOW if source == "wow" else DONNA
    link = item["link"]
    title = " ".join(html.unescape(re.sub("<[^>]+>", "", item["title"]["rendered"])).split())
    if not key(link, host) or not title or not isinstance(item["id"], int):
        raise ValueError(f"Invalid {source} post {item.get('id')}")
    row = dict(
        source=source,
        id=item["id"],
        date=date.fromisoformat(item["date"][:10]).isoformat(),
        url=link,
        title=title,
    )
    if source == "donna":
        refs = References()
        refs.feed(item["content"]["rendered"])
        row.update(refs=sorted(refs.challenges), views=sorted(refs.views))
    return row


def read_page(url):
    for attempt in range(3):
        try:
            req = Request(url, headers={"User-Agent": "WoW-Tableau-Problem-Solving/1.0"})
            with urlopen(req, timeout=45) as response:
                return (
                    int(response.headers["X-WP-Total"]),
                    int(response.headers["X-WP-TotalPages"]),
                    json.load(response),
                )
        except (URLError, TimeoutError, json.JSONDecodeError):
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def fetch(source, read=read_page):
    """Check all pages before any report is replaced, including shifting pages."""
    rows = []
    pages = 1
    page = 1
    while page <= pages:
        count, last, items = read(f"{ENDPOINTS[source]}&page={page}")
        if page == 1:
            total, pages = count, last
        if (total, pages) != (count, last) or not items or pages != (total + 99) // 100:
            raise ValueError(f"Inconsistent {source} pagination on page {page}")
        rows.extend(compact(source, item) for item in items)
        page += 1
    validate(source, rows, total)
    return rows


def validate(source, rows, total):
    host = WOW if source == "wow" else DONNA
    urls = {key(r["url"], host) for r in rows}
    if (
        not rows
        or len(rows) != total
        or len(urls) != total
        or "" in urls
        or len({r["id"] for r in rows}) != total
    ):
        raise ValueError(f"Duplicate or missing records in {source}, expected {total}")


def encode(rows):
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
        for row in sorted(rows, key=lambda r: (r["source"], r["id"]))
    )


def decode(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    if {row["source"] for row in rows} != set(ENDPOINTS):
        raise ValueError("Snapshot requires both sources")
    for source in ENDPOINTS:
        part = [row for row in rows if row["source"] == source]
        validate(source, part, len(part))
    return rows
