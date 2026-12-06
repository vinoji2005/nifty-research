import unittest
from research import analyze, demo, fno_signals, parse_csv, simulate, stats


class ResearchTests(unittest.TestCase):
    def test_csv_normalizes_utc_and_rejects_duplicates(self):
        header = "timestamp,open,high,low,close,volume\n"
        row = "2025-01-06T03:45:00+00:00,100,110,99,105,\n"
        result = parse_csv(header + row, 5)
        self.assertEqual(result["2025-01-06"], [(555, 100, 110, 99, 105, 0)])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parse_csv(header + row * 2, 5)

    def test_ambiguous_bar_favors_stop_and_includes_cost(self):
        _, trade = simulate([(575, 100, 125, 50, 110, 0)], 0, 1, 20, 40, 2)
        self.assertEqual((trade["reason"], trade["net"]), ("Stop", -42))

    def test_gap_can_exceed_stop(self):
        bars = [(575, 100, 110, 95, 103, 0), (580, 50, 59, 45, 53, 0)]
        _, trade = simulate(bars, 0, 1, 20, 40, 2)
        self.assertEqual((trade["reason"], trade["net"]), ("Stop gap", -52))

    def test_chronological_partition(self):
        for interval in (1, 5):
            result = analyze(demo(interval), interval, 15, 20, 40, 2, 30)
            self.assertEqual((result["trainDays"], result["testDays"]), (42, 18))
            for strategy in result["strategies"].values():
                trades = strategy["trades"]
                self.assertGreater(len(trades), 0)
                self.assertEqual(strategy["test"], stats([t for t in trades if t["date"] >= result["firstTest"]]))

    def test_fno_rules_require_close_confirmation(self):
        opening = [(555, 100, 110, 90, 100, 0), (560, 100, 106, 96, 104, 0),
                   (565, 104, 108, 102, 107, 0)]
        push = (570, 107, 116, 106, 114, 0)
        viable = opening + [push, (575, 114, 115, 109, 113, 0)]
        self.assertIn((4, "continuation", 1, 109, None), list(fno_signals(viable, 570, (110, 90))))
        failure = opening + [push, (575, 114, 115, 106, 107, 0), (580, 108, 111, 105, 106, 0)]
        self.assertIn((5, "failed_orb", -1, 116, 100), list(fno_signals(failure, 570, (110, 90))))
        pullback = opening + [push, (575, 114, 115, 111, 112, 0), (580, 112, 118, 112, 117, 0)]
        self.assertIn((5, "pullback", 1, 111, None), list(fno_signals(pullback, 570, (110, 90))))

    def test_missing_bar_excludes_session(self):
        groups = demo(5)
        day = next(iter(groups))
        groups[day].pop(2)
        result = analyze(groups, 5, 15, 20, 40, 2, 30)
        self.assertNotIn(day, result["days"])
        self.assertEqual(result["skipped"], 1)


if __name__ == "__main__":
    unittest.main()
