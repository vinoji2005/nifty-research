"""Market context from public sources, separate from backtest inputs."""
import json
import math
import re
import threading
from statistics import median
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from time import monotonic
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from research import END, IST, START, minute

NSE = "https://www.nseindia.com/api"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart"
SECTORS = ("NIFTY AUTO", "NIFTY BANK", "NIFTY CONSUMER DURABLES", "NIFTY FINANCIAL SERVICES",
           "NIFTY FMCG", "NIFTY HEALTHCARE INDEX", "NIFTY IT", "NIFTY MEDIA", "NIFTY METAL",
           "NIFTY OIL & GAS", "NIFTY PHARMA", "NIFTY PSU BANK", "NIFTY REALTY")
SYMBOL = re.compile(r"[A-Z0-9&-]{1,30}")
CACHE = {}
CACHE_LOCK = threading.Lock()


def fetch(url, ttl=60):
    with CACHE_LOCK:
        cached = CACHE.get(url)
    if cached and monotonic() - cached[0] < ttl:
        return cached[1]
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    with urlopen(Request(url, headers=headers), timeout=9) as response:
        result = json.loads(response.read(4_000_000))
    with CACHE_LOCK:
        if len(CACHE) >= 256:
            CACHE.pop(next(iter(CACHE)))
        CACHE[url] = (monotonic(), result)
    return result


def num(value):
    try:
        parsed = float(str(value).replace(",", ""))
        return parsed if math.isfinite(parsed) else None
    except (ValueError, TypeError):
        return None


def change(current, reference):
    return round((current / reference - 1) * 100, 2) if current is not None and reference else None


def nifty_quote():
    data = fetch(NSE + "/allIndices", ttl=15)
    row = next((row for row in data["data"] if row.get("index") == "NIFTY 50"), {})
    return {"last": num(row.get("last")), "change": num(row.get("percentChange")),
            "asOf": row.get("timestamp") or data.get("timestamp")}


def sectors():
    data = fetch(NSE + "/allIndices")
    by_name = {r["index"].upper(): r for r in data["data"]}
    base = num(by_name["NIFTY 50"].get("percentChange"))
    result = []
    for name in SECTORS:
        row = by_name.get(name)
        if not row:
            continue
        pct = num(row.get("percentChange"))
        result.append({"name": name, "move": pct, "relative": round(pct - base, 2) if pct is not None and base is not None else None,
                       "advances": num(row.get("advances")), "declines": num(row.get("declines"))})
    if not result:
        raise ValueError("No sector snapshots.")
    return {"nifty": base, "asOf": data.get("timestamp"),
            "rows": sorted(result, key=lambda r: r["relative"] if r["relative"] is not None else -math.inf, reverse=True)}


def research_shortlist(rows, as_of):
    """Rank liquid stocks with agreement across two session return measures."""
    liquid_pool = [r["turnover"] for r in rows if r["turnover"] is not None and r["turnover"] > 0]
    if len(liquid_pool) < 10:
        return {"reason": "Insufficient traded-value coverage for a liquidity comparison.", "rows": []}
    cutoff = median(liquid_pool)
    shortlist = []
    for side in (1, -1):
        candidates = []
        for r in rows:
            from_close = r["fromClose"]
            if (r["turnover"] is None or r["turnover"] < cutoff or from_close is None
                    or side * r["fromOpen"] < 0.5 or side * from_close < 0.5):
                continue
            candidates.append({**r, "bias": "Strength" if side == 1 else "Weakness",
                               "agreement": round(min(abs(r["fromOpen"]), abs(from_close)), 2)})
        candidates.sort(key=lambda r: (-r["agreement"], -r["turnover"], r["symbol"]))
        shortlist.extend(candidates[:5])
    return {"asOf": as_of, "turnoverFloor": round(cutoff / 1e7, 2), "rows": shortlist}


def fno_snapshot():
    url = NSE + "/NextApi/apiClient/marketWatchApi?functionName=getIndicesData&symbol=" + quote("SECURITIES IN F&O")
    return fetch(url)["data"]


def is_fno_equity(symbol):
    return any(row.get("series") == "EQ" and row.get("symbol") == symbol
               for row in fno_snapshot()["data"])


def movers():
    data = fno_snapshot()
    rows = []
    for row in data["data"]:
        sym = row.get("symbol", "")
        if row.get("series") != "EQ" or not SYMBOL.fullmatch(sym):
            continue
        last = num(row.get("lastPrice"))
        from_open = change(last, num(row.get("open")))
        if from_open is not None:
            rows.append({"symbol": sym, "name": row.get("companyName") or sym, "last": last,
                         "fromOpen": from_open, "fromClose": num(row.get("pChange")),
                         "turnover": num(row.get("totalTradedValue"))})
    if not rows:
        raise ValueError("No F&O stock snapshots.")
    positives = sorted((r for r in rows if r["fromOpen"] > 0), key=lambda r: -r["fromOpen"])
    negatives = sorted((r for r in rows if r["fromOpen"] < 0), key=lambda r: r["fromOpen"])
    as_of = data.get("timestamp")
    distribution = [0] * 9
    for row in rows:
        bucket = min(8, max(0, math.floor(row["fromOpen"] + 4.5)))
        distribution[bucket] += 1
    return {"asOf": as_of, "count": len(rows), "rows": positives[:10] + negatives[:10],
            "breadth": {"up": len(positives), "down": len(negatives),
                        "flat": len(rows) - len(positives) - len(negatives), "distribution": distribution},
            "shortlist": research_shortlist(rows, as_of)}


def chart(symbol, interval, span):
    result = fetch(f"{YAHOO}/{quote(symbol, safe='')}?interval={interval}&range={span}")["chart"]["result"][0]
    bars = []
    price = result["indicators"]["quote"][0]
    current = datetime.now(IST)
    now = current.timestamp()
    for ts, o, h, l, c in zip(result["timestamp"], *(price[k] for k in ("open", "high", "low", "close"))):
        if any(n is None for n in (o, h, l, c)) or (interval == "5m" and ts + 300 > now):
            continue
        if interval == "1d" and datetime.fromtimestamp(ts, IST).date() == current.date() and minute(current) < END:
            continue
        bars.append((ts, o, h, l, c))
    if not bars:
        raise ValueError("No completed candles.")
    return result["meta"], bars


def structure_from_bars(bars):
    regular = [(datetime.fromtimestamp(b[0], IST), b) for b in bars]
    regular = [(stamp, bar) for stamp, bar in regular if START <= minute(stamp) < END]
    if not regular:
        raise ValueError("No regular session candles.")
    session = regular[-1][0].date()
    rows = [bar for stamp, bar in regular if stamp.date() == session]
    high = low = None
    events = []
    for i, (ts, _, _, _, close) in enumerate(rows):
        if i >= 4 and ts - rows[i - 4][0] == 1200:
            pivot = rows[i - 2]
            neighbors = rows[i - 4:i - 2] + rows[i - 1:i + 1]
            if all(pivot[2] > b[2] for b in neighbors):
                high = {"level": pivot[2], "time": pivot[0], "broken": False}
            if all(pivot[3] < b[3] for b in neighbors):
                low = {"level": pivot[3], "time": pivot[0], "broken": False}
        for pivot, side in ((high, 1), (low, -1)):
            if pivot and not pivot["broken"] and side * (close - pivot["level"]) > 0:
                pivot["broken"] = True
                events.append({"time": ts, "side": "Above swing high" if side == 1 else "Below swing low",
                               "level": pivot["level"], "close": close})
    return {"session": str(session), "asOf": rows[-1][0] + 300, "high": high, "low": low, "events": events[-8:][::-1],
            "candles": rows}


def structure(symbol):
    _, bars = chart("^NSEI" if symbol == "NIFTY" else symbol + ".NS", "5m", "5d")
    return structure_from_bars(bars)


def filings(symbol):
    url = NSE + "/NextApi/apiClient/GetQuoteApi?functionName=getIntegratedFilingData&symbol=" + quote(symbol)
    rows = fetch(url, 900)
    if not isinstance(rows, list):
        raise ValueError("Unexpected filings payload.")
    by_date = {}
    for row in rows:
        raw = str(row.get("gfrQuaterEnded") or "")
        for pattern in ("%d %b %Y", "%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d-%b-%y", "%d/%m/%Y"):
            try:
                day = datetime.strptime(raw, pattern).date().isoformat()
                break
            except ValueError:
                continue
        else:
            continue
        income, profit, eps = (num(row.get(k)) for k in ("gfrTotalIncome", "gfrNetProLoss", "gfrErnPerShare"))
        if income is None and profit is None and eps is None:
            continue
        kind = row.get("gfrConsolidated") or "Unspecified"
        consolidated = kind.strip().lower() == "consolidated"
        current = by_date.get(day)
        if current is None or (consolidated and current["basis"].strip().lower() != "consolidated"):
            source = urlsplit(row.get("gfrXbrlFname") or "")
            filing_url = source.geturl() if (source.scheme == "https" and
                source.netloc in {"nsearchives.nseindia.in", "nsearchives.nseindia.com"} and
                source.path.startswith("/corporate/")) else None
            by_date[day] = {"date": day, "basis": kind, "url": filing_url,
                            "income": round(income / 100, 2) if income is not None else None,
                            "profit": round(profit / 100, 2) if profit is not None else None, "eps": eps}
    if not by_date:
        raise ValueError("No quarterly filings returned.")
    return [by_date[k] for k in sorted(by_date, reverse=True)[:8]]


def company_price(symbol):
    meta, bars = chart(symbol + ".NS", "1d", "1y")
    closes = [b[4] for b in bars]
    return {"name": meta.get("longName") or meta.get("shortName") or symbol, "date": str(datetime.fromtimestamp(bars[-1][0], IST).date()),
            "close": closes[-1], "return20": change(closes[-1], closes[-21]) if len(closes) >= 21 else None,
            "return60": change(closes[-1], closes[-61]) if len(closes) >= 61 else None,
            "sma50": round(sum(closes[-50:]) / 50, 2) if len(closes) >= 50 else None}


def collect(tasks):
    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        futures = {name: pool.submit(call) for name, call in tasks.items()}
        objects = {}
        for name, future in futures.items():
            try:
                objects[name] = {"data": future.result()}
            except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                objects[name] = {"error": "Source unavailable or returned no usable data."}
    return objects


def snapshot(symbol):
    return collect({"sectors": sectors, "movers": movers, "structure": lambda: structure(symbol)})


def company(symbol):
    return collect({"price": lambda: company_price(symbol), "filings": lambda: filings(symbol)})
