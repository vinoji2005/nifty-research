"""Timestamped global cues used as context for Indian market research."""
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from overview import YAHOO, change, collect, fetch, num

ASSETS = (
    ("brent", "Brent crude futures", "BZ=F", "USD/bbl"),
    ("wti", "WTI crude futures", "CL=F", "USD/bbl"),
    ("inr", "USD/INR", "INR=X", "INR/USD"),
    ("sp", "S&P 500 futures", "ES=F", "index points"),
)


def quote_snapshot(symbol):
    url = f"{YAHOO}/{quote(symbol, safe='')}?interval=5m&range=1d"
    meta = fetch(url)["chart"]["result"][0]["meta"]
    last = num(meta.get("regularMarketPrice"))
    stamp = num(meta.get("regularMarketTime"))
    if last is None or not stamp:
        raise ValueError("Quote or market timestamp missing.")
    return {"last": last, "asOf": stamp, "change": change(last, num(meta.get("chartPreviousClose")))}


def headlines():
    query = urlencode({"q": '("Nifty" OR "RBI" OR "Brent" OR "OPEC") when:3d',
                       "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    request = Request("https://news.google.com/rss/search?" + query, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=8) as response:
        try:
            root = ElementTree.fromstring(response.read(400_000))
        except ElementTree.ParseError as exc:
            raise ValueError("News feed unavailable.") from exc
    items = []
    for item in root.findall("./channel/item"):
        title = item.findtext("title", "").strip()
        link = item.findtext("link", "").strip()
        url = urlsplit(link)
        try:
            stamp = parsedate_to_datetime(item.findtext("pubDate", "")).astimezone(timezone.utc).timestamp()
        except (ValueError, TypeError):
            continue
        if title and url.scheme == "https" and url.netloc == "news.google.com":
            items.append({"title": title, "url": link, "asOf": stamp,
                          "publisher": item.findtext("source", "").strip()})
    if not items:
        raise ValueError("No usable headlines.")
    return sorted(items, key=lambda item: -item["asOf"])[:6]


def snapshot():
    tasks = {key: lambda symbol=symbol: quote_snapshot(symbol) for key, _, symbol, _ in ASSETS}
    result = collect({**tasks, "news": headlines})
    return {"quotes": [{"name": name, "unit": unit, **result[key]} for key, name, _, unit in ASSETS],
            "news": result["news"]}
