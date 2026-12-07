import csv
import io
import json
import math
import sqlite3
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import parse_qs, quote, urlsplit

import global_context
import overview
import live_orb
import option_backtest

from research import analyze, demo, parse_csv, IST

PAGE = Path(__file__).with_name("index.html")
MAX_REQUEST = 20_000_000


def yahoo_csv(interval, symbol="NIFTY", period=None):
    period = period or ("5d" if interval == 1 else "1mo")
    ticker = "^NSEI" if symbol == "NIFTY" else symbol + ".NS"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(ticker, safe='')}?interval={interval}m&range={period}"
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=12) as response:
        chart = json.loads(response.read(3_000_000))["chart"]["result"][0]
    output = io.StringIO()
    columns = ("open", "high", "low", "close", "volume")
    writer = csv.writer(output)
    writer.writerow(("timestamp", *columns))
    candle_values = chart["indicators"]["quote"][0]
    for i, ts in enumerate(chart["timestamp"]):
        values = [candle_values[k][i] for k in columns]
        if all(value is not None for value in values[:4]) and ts + interval * 60 <= datetime.now(IST).timestamp():
            writer.writerow((datetime.fromtimestamp(ts, IST).isoformat(), *values))
    return output.getvalue()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, content, kind):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def result(self, status, obj):
        self.reply(status, json.dumps(obj, allow_nan=False).encode(), "application/json")

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/dashboard.css":
            self.reply(200, PAGE.with_name("dashboard.css").read_bytes(), "text/css; charset=utf-8")
            return
        if url.path in ("/", "/market"):
            page = PAGE if url.path == "/" else PAGE.with_name("market.html")
            self.reply(200, page.read_bytes(), "text/html; charset=utf-8")
            return
        if url.path == "/market-tape.js":
            self.reply(200, PAGE.with_name("market-tape.js").read_bytes(), "text/javascript; charset=utf-8")
            return
        if url.path == "/api/market-tape":
            try:
                with urlopen("http://127.0.0.1:8810/api/sm/live", timeout=5) as response:
                    feed = json.loads(response.read(4_000_001))
                if not feed["time"] or not feed["stocks"]:
                    raise ValueError("Market Lab is still loading")
                fields = ("sym", "name", "from_open", "ltp", "path")
                stocks = [{key: row[key] for key in fields} for row in feed["stocks"]]
                indices = {name: {key: row[key] for key in ("ltp", "from_open", "path", "delay")}
                           for name, row in feed["indices"].items()}
                self.result(200, dict(time=feed["time"], market=feed["market"], stocks=stocks,
                                      indices=indices, sectors=feed["sectors"][:3] + feed["sectors"][-3:]))
            except (OSError, ValueError, KeyError, TypeError):
                self.result(502, {"error": "Market Lab feed unavailable on port 8810."})
            return
        if url.path == "/api/nifty-quote":
            sources = overview.collect({"NSE": overview.nifty_quote,
                                        "Yahoo Finance": lambda: global_context.quote_snapshot("^NSEI")})
            quotes = []
            for source, response in sources.items():
                row = response.get("data")
                if not row or row["last"] is None or not row["asOf"]:
                    continue
                stamp = row["asOf"]
                if source == "NSE":
                    try:
                        stamp = datetime.strptime(stamp, "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST).timestamp()
                    except ValueError:
                        try:
                            stamp = datetime.strptime(stamp, "%d-%b-%Y %H:%M").replace(tzinfo=IST).timestamp()
                        except ValueError:
                            continue
                if stamp <= datetime.now(IST).timestamp() + 60:
                    quotes.append(dict(row, asOf=stamp, source=source))
            self.result(200, {"quote": max(quotes, key=lambda q: q["asOf"], default=None)})
            return
        if url.path == "/api/live-orb":
            try:
                candles = parse_csv(yahoo_csv(5, period="1d"), 5)
                self.result(200, live_orb.snapshot(candles, datetime.now(IST)))
            except (OSError, KeyError, IndexError, TypeError, ValueError, sqlite3.Error):
                self.result(502, {"error": "Live candles or local observation storage unavailable."})
            return
        if url.path == "/api/global":
            self.result(200, global_context.snapshot())
            return
        if url.path in ("/api/market", "/api/company", "/api/structure"):
            symbol = parse_qs(url.query).get("symbol", ["NIFTY"])[0].strip().upper()
            if not overview.SYMBOL.fullmatch(symbol) or (url.path == "/api/company" and symbol == "NIFTY"):
                self.result(400, {"error": "Enter an NSE equity symbol."})
                return
            if url.path == "/api/market":
                result = overview.snapshot(symbol)
            elif url.path == "/api/company":
                result = overview.company(symbol)
            else:
                result = overview.collect({"structure": lambda: overview.structure(symbol)})
            self.result(200, result)
            return
        self.send_error(404)

    def do_POST(self):
        if self.path != "/research":
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/json" or self.headers.get("Origin") not in (
            None, "http://127.0.0.1:8811", "http://localhost:8811"
        ):
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= MAX_REQUEST:
                raise ValueError("Upload a CSV under 20 MB.")
            data = json.loads(self.rfile.read(size))
            interval, opening, holdout = (int(data[k]) for k in ("interval", "opening", "holdout"))
            target, stop, cost = (float(data[k]) for k in ("target", "stop", "cost"))
            if interval not in (1, 5) or opening not in (5, 15, 30) or not 10 <= holdout <= 70:
                raise ValueError("Invalid interval, opening range, or holdout.")
            if not all(math.isfinite(n) for n in (target, stop, cost)) or min(target, stop) <= 0 or cost < 0:
                raise ValueError("Use positive target and stop values and a nonnegative cost.")
            source = data["source"]
            symbol = data.get("symbol", "NIFTY").strip().upper() or "NIFTY"
            fno_only = symbol != "NIFTY"
            if fno_only:
                if not overview.SYMBOL.fullmatch(symbol) or source != "yahoo":
                    raise ValueError("F&O stock research requires an NSE symbol and Yahoo history.")
                try:
                    eligible = overview.is_fno_equity(symbol)
                except (OSError, ValueError, KeyError, TypeError):
                    self.result(502, {"error": "NSE F&O universe unavailable. Stock eligibility could not be verified."})
                    return
                if not eligible:
                    raise ValueError("This symbol is outside the current NSE F&O equity universe.")
            if source == "demo":
                groups = demo(interval)
            elif source == "csv":
                groups = parse_csv(data["csv"], interval)
            elif source == "yahoo":
                try:
                    content = yahoo_csv(interval, symbol)
                except (OSError, ValueError, KeyError, TypeError, IndexError):
                    self.result(502, {"error": "Yahoo did not return candles. Upload a CSV or use the synthetic demo."})
                    return
                groups = parse_csv(content, interval)
            else:
                raise ValueError("Unknown data source.")
            report = analyze(groups, interval, opening, target, stop, cost, holdout, fno_only)
            if data.get("optionsCsv"):
                if source == "demo":
                    raise ValueError("Use historical underlying data with actual option quotes.")
                report["options"] = option_backtest.backtest(
                    report, data["optionsCsv"], interval, int(data["quantity"]), float(data["fee"]), float(data["slippage"])
                )
            self.result(200, dict(report, source=source, symbol=symbol))
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            self.result(400, {"error": str(exc)})


if __name__ == "__main__":
    print("NIFTY Research is running at http://127.0.0.1:8811", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8811), Handler).serve_forever()
