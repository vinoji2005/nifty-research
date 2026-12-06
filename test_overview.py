import unittest
from datetime import datetime
from unittest.mock import patch

from overview import IST, collect, filings, movers, research_shortlist, sectors, structure_from_bars


class OverviewTests(unittest.TestCase):
    @patch("overview.fetch")
    def test_sector_relative_move(self, fetch):
        fetch.return_value = {"data": [{"index": "NIFTY 50", "percentChange": "0.8"},
                                       {"index": "NIFTY IT", "percentChange": "1.2"},
                                       {"index": "NIFTY BANK", "percentChange": "0.1"}]}
        rows = sectors()["rows"]
        self.assertEqual([(r["name"], r["relative"]) for r in rows], [("NIFTY IT", 0.4), ("NIFTY BANK", -0.7)])

    @patch("overview.fetch")
    def test_movers_use_open_not_prior_close(self, fetch):
        fetch.return_value = {"data": {"data": [
            {"series": "EQ", "symbol": "ABC", "lastPrice": 102, "open": 100, "pChange": -3},
            {"series": "EQ", "symbol": "XYZ", "lastPrice": 90, "open": 100, "pChange": 4},
        ]}}
        self.assertEqual([r["fromOpen"] for r in movers()["rows"]], [2, -10])

    @patch("overview.fetch")
    def test_filings_prefer_consolidated(self, fetch):
        fetch.return_value = [
            {"gfrQuaterEnded": "30-Sep-2026", "gfrConsolidated": "Standalone", "gfrTotalIncome": "900"},
            {"gfrQuaterEnded": "30 Sep 2026", "gfrConsolidated": "Consolidated", "gfrTotalIncome": "1,200"},
        ]
        self.assertEqual(filings("ABC")[0]["income"], 12)

    def test_market_structure_waits_for_confirmation_and_close(self):
        start = int(datetime(2025, 1, 6, 9, 15, tzinfo=IST).timestamp())
        prices = [(10, 9), (11, 10), (15, 13), (12, 11), (13, 12), (16, 14), (17, 16)]
        bars = [(start + i * 300, close, high, 8, close) for i, (high, close) in enumerate(prices)]
        self.assertEqual(structure_from_bars(bars[:4])["events"], [])
        self.assertEqual(structure_from_bars(bars[:6])["events"], [])
        self.assertEqual(structure_from_bars(bars)["events"][0]["time"], start + 1800)

    def test_shortlist_requires_liquidity_and_direction_agreement(self):
        rows = [dict(symbol=str(i), turnover=i * 100, fromOpen=1, fromClose=1) for i in range(1, 11)]
        rows[-1]["fromClose"] = -2
        rows[-2]["fromOpen"] = -2
        rows[-2]["fromClose"] = -1
        rows[-3]["fromClose"] = 0.4
        result = research_shortlist(rows, "snapshot")
        self.assertEqual([(r["symbol"], r["bias"]) for r in result["rows"]],
                         [("7", "Strength"), ("6", "Strength"), ("9", "Weakness")])

    def test_partial_provider_failure_is_isolated(self):
        def offline():
            raise OSError("offline")
        result = collect({"down": offline, "up": lambda: {"ok": True}})
        self.assertIn("error", result["down"])
        self.assertEqual(result["up"]["data"], {"ok": True})
