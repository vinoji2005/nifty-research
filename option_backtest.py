"""Replay long options from user-supplied, timestamped bid/ask snapshots."""
import csv
import io
import math
from collections import defaultdict
from datetime import date, datetime

from research import IST, minute, stats


def backtest(report, content, interval, quantity, fee, slippage):
    if quantity < 1 or not all(math.isfinite(x) and x >= 0 for x in (fee, slippage)):
        raise ValueError("Use positive quantity and finite, nonnegative fees and slippage.")
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if not {"timestamp", "expiry", "strike", "side", "bid", "ask"} <= set(reader.fieldnames or []):
        raise ValueError("Options CSV requires timestamp,expiry,strike,side,bid,ask.")
    quotes = defaultdict(dict)
    for row in reader:
        stamp = datetime.fromisoformat(row["timestamp"])
        if stamp.tzinfo is None:
            raise ValueError("Option quote timestamps require a timezone offset.")
        stamp = stamp.astimezone(IST)
        expiry = date.fromisoformat(row["expiry"]).isoformat()
        strike, bid, ask = (float(row[key]) for key in ("strike", "bid", "ask"))
        side = row["side"].strip().upper()
        if (side not in ("CE", "PE") or not all(map(math.isfinite, (strike, bid, ask)))
                or strike <= 0 or not 0 < bid <= ask):
            raise ValueError("Invalid strike, option side, bid or ask.")
        if stamp.second or stamp.microsecond:
            continue
        book = quotes[stamp.date().isoformat(), minute(stamp), side]
        if (expiry, strike) in book:
            raise ValueError("Duplicate option quote for the same contract and timestamp.")
        book[expiry, strike] = (bid, ask)

    def replay(trades):
        fills = []
        for trade in trades:
            day = trade["date"]
            side = "CE" if trade["side"] == 1 else "PE"
            entry = quotes.get((day, trade["entryMinute"], side), {})
            candidates = [key for key in entry if key[0] >= day]
            if not candidates:
                continue
            key = min(candidates, key=lambda k: (k[0], abs(k[1] - trade["entry"]), k[1]))
            # Underlying OHLC only identifies the exit bar. Use its close time.
            exit_book = quotes.get((day, trade["exitMinute"] + interval, side), {})
            if key not in exit_book:
                continue
            buy = entry[key][1] + slippage
            sell = max(0, exit_book[key][0] - slippage)
            fills.append({"net": (sell - buy) * quantity - fee})
        return dict(stats(fills), signals=len(trades))

    first = report["firstTest"]
    return {key: {period: replay([t for t in strategy["trades"] if (t["date"] >= first) == test])
                  for period, test in (("train", False), ("test", True))}
            for key, strategy in report["strategies"].items()}
