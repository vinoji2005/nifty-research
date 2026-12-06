import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import live_orb
import option_backtest
from research import IST


class ExecutionTests(unittest.TestCase):
    def test_live_blocks_gaps_and_excludes_open_bar(self):
        day = "2025-01-06"
        candles = [(m, 100, 105, 95, 100, 0) for m in (555, 560, 565)]
        candles.append((570, 100, 108, 99, 107, 0))
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "observations.db"
            before = live_orb.snapshot({day: candles}, datetime(2025, 1, 6, 9, 34, tzinfo=IST), log)
            self.assertEqual(before["latest"], "09:30")
            after = live_orb.snapshot({day: candles}, datetime(2025, 1, 6, 9, 35, tzinfo=IST), log)
            self.assertEqual(after["status"], "Setup confirmed · CE")
            self.assertEqual(after["firstSeen"], before["firstSeen"])
            missing = live_orb.snapshot({day: candles[1:]}, datetime(2025, 1, 6, 9, 35, tzinfo=IST), log)
            self.assertEqual(missing["status"], "No trade")
            self.assertEqual(missing["missing"], 1)

    def test_quotes_match_same_contract_and_report_missing_coverage(self):
        trade = dict(date="2025-01-06", side=1, entryMinute=575, exitMinute=580, entry=23500)
        report = {"firstTest": trade["date"], "strategies": {"orb": {"trades": [trade, dict(trade, side=-1)]}}}
        data = ("timestamp,expiry,strike,side,bid,ask\n"
                "2025-01-06T09:35:00+05:30,2025-01-09,23500,CE,99,101\n"
                "2025-01-06T09:40:00+05:30,2025-01-09,23500,CE,999,1001\n"
                "2025-01-06T09:45:00+05:30,2025-01-09,23500,CE,110,112\n")
        result = option_backtest.backtest(report, data, 5, 10, 5, 1)["orb"]["test"]
        self.assertEqual((result["count"], result["signals"], result["net"]), (1, 2, 65))
