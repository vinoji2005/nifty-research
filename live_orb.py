"""Clock-aware NIFTY ORB observation from completed five-minute candles."""
import sqlite3
from pathlib import Path

from research import minute

LOG = Path(__file__).with_name(".orb-observations.sqlite3")
SIGNAL_CUTOFF = 13 * 60 + 30  # IST, exclusive


def snapshot(groups, now, log=LOG):
    day, m = now.date().isoformat(), minute(now)
    bars = {b[0]: b for b in groups.get(day, []) if b[0] + 5 <= m}
    last = max(bars, default=None)
    age = (now.timestamp() - now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
           - (last + 5) * 60) if last is not None else None
    expected = range(555, min(SIGNAL_CUTOFF, m) - 4, 5)
    missing = [n for n in expected if n not in bars]
    first_seen = None
    if 565 in bars:
        with sqlite3.connect(log) as db:
            db.execute("CREATE TABLE IF NOT EXISTS orb (day TEXT PRIMARY KEY, first_seen TEXT)")
            db.execute("INSERT OR IGNORE INTO orb VALUES (?, ?)", (day, now.isoformat()))
            first_seen = db.execute("SELECT first_seen FROM orb WHERE day = ?", (day,)).fetchone()[0]
    result = dict(status="No trade", reason="Outside the research window", time=now.isoformat(), age=age,
                  latest=None if last is None else f"{(last+5)//60:02d}:{(last+5)%60:02d}",
                  missing=len(missing), firstSeen=first_seen, high=None, low=None, trigger=None, invalidation=None)
    if all(n in bars for n in (555, 560, 565)):
        result.update(high=max(bars[n][2] for n in (555, 560, 565)),
                      low=min(bars[n][3] for n in (555, 560, 565)))
    if now.weekday() >= 5 or not 555 <= m < SIGNAL_CUTOFF:
        return result
    if missing:
        return dict(result, reason="Waiting for missing or delayed completed candles")
    if m < 570:
        return dict(result, reason="Opening range forming")
    high, low = result["high"], result["low"]
    if last >= 570:
        prior, close = bars[last - 5][4], bars[last][4]
        if prior <= high < close:
            return dict(result, status="Setup confirmed · CE", reason="Completed 5-minute close crossed the opening high",
                        trigger=high, invalidation=high)
        if prior >= low > close:
            return dict(result, status="Setup confirmed · PE", reason="Completed 5-minute close crossed the opening low",
                        trigger=low, invalidation=low)
    close = bars[last][4]
    if low < close < high:
        return dict(result, status="CE watch" if high - close <= close - low else "PE watch",
                    reason="Price is inside the range. Watch the nearer boundary for a closing cross.")
    return dict(result, reason="No fresh opening-range cross on the latest candle")
