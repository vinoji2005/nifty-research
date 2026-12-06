"""Intraday research on completed underlying candles."""
import csv
import io
import math
import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
STRATEGIES = {
    "orb": "Opening range breakout",
    "retest": "Opening range breakout and retest",
    "prior": "Prior session high/low breakout",
    "vwap": "VWAP crossover with volume confirmation",
    "macd": "MACD crossover with RSI confirmation",
    "supertrend": "SuperTrend (10, 3) reversal",
}
FNO_STRATEGIES = {
    "continuation": "ORB continuation after retest",
    "failed_orb": "Failed breakout reversal",
    "pullback": "Trend pullback continuation",
}
START, END, TRADE_END = 555, 930, 720


def minute(ts):
    return ts.hour * 60 + ts.minute


def parse_csv(content, interval):
    groups = defaultdict(dict)
    for row in csv.DictReader(io.StringIO(content.lstrip("\ufeff"))):
        stamp = datetime.fromisoformat(row["timestamp"])
        if stamp.tzinfo is None:
            raise ValueError("Include a timezone offset on every timestamp.")
        stamp = stamp.astimezone(IST)
        m = minute(stamp)
        if not START <= m < END:
            continue
        if stamp.second or stamp.microsecond or (m - START) % interval:
            raise ValueError("Timestamps must align with the selected candle interval.")
        o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
        v = float(row.get("volume") or 0)
        if not all(map(math.isfinite, (o, h, l, c, v))) or not 0 < l <= min(o,c) <= max(o,c) <= h or v < 0:
            raise ValueError("Invalid OHLC or volume value.")
        day = groups[stamp.date().isoformat()]
        if m in day:
            raise ValueError("Duplicate candle timestamp.")
        day[m] = (m, o, h, l, c, v)
    return {day: [bars[m] for m in sorted(bars)] for day, bars in sorted(groups.items())}


def demo(interval):
    rng = random.Random(314159)
    groups = {}
    day = date(2025, 1, 1)
    price = 23500.0
    while len(groups) < 60:
        if day.weekday() < 5:
            price += rng.uniform(-100, 100)
            rows = []
            drift = rng.choice([-1.2, 0, 1.2])
            for m in range(START, END, interval):
                close = price + rng.gauss(drift * interval, 6 * math.sqrt(interval))
                high = max(price, close) + rng.uniform(0, 5)
                low = min(price, close) - rng.uniform(0, 5)
                rows.append((m, price, high, low, close, rng.randint(100, 1000)))
                price = close
            groups[day.isoformat()] = rows
        day += timedelta(days=1)
    return groups


def signals(bars, boundary, opening, previous):
    """Compute signals in chronological order using data through each candle's close."""
    high, low = opening
    prior_high, prior_low = previous or (None, None)
    fast = slow = bars[0][4]
    smooth = up = down = atr = volume = turnover = 0
    last_close = fast
    histogram = 0
    upper = lower = previous_vwap = None
    trend = pending = 0
    volumes = []
    for i, (m, _, h, l, c, v) in enumerate(bars):
        fast += 2 / 13 * (c - fast)
        slow += 2 / 27 * (c - slow)
        macd = fast - slow
        smooth += 2 / 10 * (macd - smooth)
        histogram, old_histogram = macd - smooth, histogram
        change = c - last_close
        if i:
            weight = 1 / min(i, 14)
            up += weight * (max(change, 0) - up)
            down += weight * (max(-change, 0) - down)
        rsi = 100 * up / (up + down) if up + down else 50
        tr = max(h - l, abs(h - last_close), abs(l - last_close))
        atr += (tr - atr) / min(i + 1, 10)
        mid = (h + l) / 2
        top, bottom = mid + 3 * atr, mid - 3 * atr
        upper = top if upper is None or top < upper or last_close > upper else upper
        lower = bottom if lower is None or bottom > lower or last_close < lower else lower
        old_trend = trend
        trend = (1 if c > upper else -1) if trend <= 0 else (-1 if c < lower else 1)
        volume += v
        turnover += (h + l + c) / 3 * v
        vwap = turnover / volume if volume else None
        avg_volume = sum(volumes[-20:]) / 20 if len(volumes) >= 20 else 0
        volumes.append(v)
        if m >= boundary:
            breakout = 1 if last_close <= high < c else -1 if last_close >= low > c else 0
            if breakout:
                yield i, "orb", breakout
            if pending == 1 and l <= high < c or pending == -1 and h >= low > c:
                yield i, "retest", pending
                pending = 0
            if pending == 1 and c < high or pending == -1 and c > low:
                pending = 0
            if breakout:
                pending = breakout
            if prior_high is not None:
                if last_close <= prior_high < c:
                    yield i, "prior", 1
                if last_close >= prior_low > c:
                    yield i, "prior", -1
            if vwap is not None and previous_vwap is not None and 0 < avg_volume < v:
                if last_close <= previous_vwap and c > vwap:
                    yield i, "vwap", 1
                if last_close >= previous_vwap and c < vwap:
                    yield i, "vwap", -1
            if i >= 25:
                if old_histogram <= 0 < histogram and rsi >= 55:
                    yield i, "macd", 1
                if old_histogram >= 0 > histogram and rsi <= 45:
                    yield i, "macd", -1
            if i >= 10 and trend != old_trend:
                yield i, "supertrend", trend
        last_close, previous_vwap = c, vwap


def fno_signals(bars, boundary, opening):
    """Emit close-confirmed setups with a structural stop and optional price target."""
    high, low = opening
    midpoint = (high + low) / 2
    breakout = None
    failed = None
    for i in range(3, len(bars)):
        m, _, h, l, close, _ = bars[i]
        if m < boundary:
            continue
        previous = bars[i - 1]
        prior = bars[i - 2]
        if breakout:
            side, extreme = breakout
            level = high if side > 0 else low
            extreme = max(extreme, h) if side > 0 else min(extreme, l)
            if side * (close - level) < 0:
                breakout = None
                failed = (side, extreme)
                continue
            touch = l <= level if side > 0 else h >= level
            if touch and side * (close - level) > 0:
                yield i, "continuation", side, l if side > 0 else h, None
                breakout = None
            else:
                breakout = (side, extreme)
        if failed:
            failed_side, extreme = failed
            level = high if failed_side > 0 else low
            if failed_side * (close - level) >= 0 or failed_side * (close - midpoint) <= 0:
                failed = None
            elif (h >= level if failed_side > 0 else l <= level):
                stop_at = max(extreme, h) if failed_side > 0 else min(extreme, l)
                yield i, "failed_orb", -failed_side, stop_at, midpoint
                failed = None
        if previous[4] <= high < close:
            breakout, failed = (1, h), None
        elif previous[4] >= low > close:
            breakout, failed = (-1, l), None
        # A push sets a higher high and higher low (or the reverse).
        # The middle candle must hold the prior candle's opposite extreme.
        origin = bars[i - 3]
        uptrend = prior[2] > max(high, origin[2]) and prior[3] > origin[3]
        downtrend = prior[3] < min(low, origin[3]) and prior[2] < origin[2]
        inside = previous[3] > prior[3] and previous[2] < prior[2]
        if inside and uptrend and close > max(high, previous[2]):
            yield i, "pullback", 1, previous[3], None
        if inside and downtrend and close < min(low, previous[3]):
            yield i, "pullback", -1, previous[2], None


def simulate(bars, entry_index, side, target, stop, cost):
    entry = bars[entry_index][1]
    for i in range(entry_index, len(bars)):
        m, o, h, l, c, _ = bars[i]
        worst, best = (l, h) if side == 1 else (h, l)
        if side * (o - entry) <= -stop:
            exit_price, reason = o, "Stop gap"
        elif side * (worst - entry) <= -stop:
            exit_price, reason = entry - side * stop, "Stop"
        elif side * (best - entry) >= target:
            exit_price, reason = entry + side * target, "Target"
        elif i == len(bars) - 1:
            exit_price, reason = c, "Session close"
        else:
            continue
        return i, {"side": side, "entryMinute": bars[entry_index][0], "exitMinute": m,
                   "entry": round(entry, 2), "stop": round(entry - side * stop, 2),
                   "target": round(entry + side * target, 2), "exit": round(exit_price, 2), "reason": reason,
                   "net": round(side * (exit_price - entry) - cost, 4)}


def stats(trades):
    net = peak = drawdown = 0
    wins, losses = [], []
    for t in trades:
        value = t["net"]
        if value > 0:
            wins.append(value)
        if value < 0:
            losses.append(value)
        net += value
        peak = max(peak, net)
        drawdown = max(drawdown, peak - net)
    n = len(trades)
    return {"count": n, "winRate": round(100 * len(wins) / n, 1) if n else None,
            "net": round(net, 2), "drawdown": round(drawdown, 2),
            "expectancy": round(net / n, 2) if n else None,
            "avgWin": round(sum(wins) / len(wins), 2) if wins else None,
            "avgLoss": round(sum(losses) / len(losses), 2) if losses else None}


def analyze(groups, interval, opening, target, stop, cost, holdout, fno_only=False):
    expected = list(range(START, TRADE_END, interval))
    boundary = START + opening
    days = {}
    strategies = FNO_STRATEGIES if fno_only else STRATEGIES
    trades = {key: [] for key in strategies}
    previous = None
    for day, bars in groups.items():
        morning = [bar for bar in bars if bar[0] < TRADE_END]
        if [bar[0] for bar in morning] == expected:
            window = [bar for bar in morning if bar[0] < boundary]
            levels = max(b[2] for b in window), min(b[3] for b in window)
            days[day] = {"candles": morning, "range": levels}
            exits = {}
            setups = (fno_signals(morning, boundary, levels) if fno_only else
                      ((i, key, side, None, None) for i, key, side in signals(morning, boundary, levels, previous)))
            for i, strategy, side, stop_at, target_at in setups:
                if i + 1 >= len(morning) or i <= exits.get(strategy, -1):
                    continue
                entry = morning[i + 1][1]
                risk = side * (entry - stop_at) if stop_at is not None else stop
                reward = (side * (target_at - entry) if target_at is not None else 2 * risk) if fno_only else target
                if min(risk, reward) <= 0:
                    continue
                exit_index, trade = simulate(morning, i + 1, side, reward, risk, cost)
                exits[strategy] = exit_index
                trades[strategy].append(dict(trade, date=day))
        previous = None
        if [bar[0] for bar in bars] == list(range(START, END, interval)):
            previous = max(b[2] for b in bars), min(b[3] for b in bars)
    if not days:
        raise ValueError("No sessions contain every candle from 09:15 to noon IST.")
    dates = list(days)
    cutoff = min(len(dates) - 1, max(1, int(len(dates) * (1 - holdout / 100)))) if len(dates) > 1 else 0
    first_test = dates[cutoff]
    return {"days": days, "firstTest": first_test, "trainDays": cutoff,
            "testDays": len(dates) - cutoff, "skipped": len(groups) - len(days),
            "strategies": {key: {"name": name, "train": stats([t for t in trades[key] if t["date"] < first_test]),
                                 "test": stats([t for t in trades[key] if t["date"] >= first_test]), "trades": trades[key]}
                           for key, name in strategies.items()}}
