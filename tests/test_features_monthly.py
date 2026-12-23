"""Offline unit tests for corporate announcements and monthly feature aggregation."""
from pathlib import Path
import tempfile
import unittest
import zipfile

from evidrava.announcements import (
    compute_gunning_fog,
    compute_sentiment,
    extract_text_from_attachment,
    is_periodic_disclosure,
)
from evidrava.features_monthly import build_monthly_panel, parse_corporate_action_adjustment


class AnnouncementTests(unittest.TestCase):
    def test_periodic_filter(self):
        self.assertTrue(is_periodic_disclosure("Financial Results - Quarter Ended Dec 2024"))
        self.assertTrue(is_periodic_disclosure("Annual Report 2023-24"))
        self.assertFalse(is_periodic_disclosure("Allotment of Securities"))
        self.assertFalse(is_periodic_disclosure("Press Release - Strategic Acquisition"))

    def test_sentiment_and_fog(self):
        pos_txt = "Strong growth and profit improvement achieved."
        neg_txt = "Adverse investigation allegation penalty loss failure."
        self.assertGreater(compute_sentiment(pos_txt), 0.0)
        self.assertLess(compute_sentiment(neg_txt), 0.0)
        self.assertIsNone(compute_sentiment(""))
        fog = compute_gunning_fog("The company reported strong profitability improvement. Investors reviewed complicated regulatory disclosures.")
        self.assertIsNotNone(fog)
        self.assertGreater(fog, 5.0)

    def test_zip_attachment_text_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "ann.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("notice.txt", "Strong profit expansion announced.")
            extracted = extract_text_from_attachment(zpath)
            self.assertIn("Strong profit expansion", extracted)


class MonthlyFeatureTests(unittest.TestCase):
    def test_corporate_action_parser(self):
        sp = parse_corporate_action_adjustment("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share")
        self.assertEqual(sp["kind"], "split")
        self.assertAlmostEqual(sp["price_factor"], 0.2)
        bn = parse_corporate_action_adjustment("Bonus 1:1")
        self.assertEqual(bn["kind"], "bonus")
        self.assertAlmostEqual(bn["price_factor"], 0.5)
        dv = parse_corporate_action_adjustment("Dividend - Rs 5 Per Share")
        self.assertEqual(dv["kind"], "dividend")
        self.assertAlmostEqual(dv["dividend_inr"], 5.0)

    def test_monthly_panel_split_adjustment_vol_car_and_announcements(self):
        daily = [
            # 4 months of a single stock; 1:5 split happens on 2024-02-15
            {"date": "2024-01-31", "isin": "INE001A01010", "symbol": "ALPHA", "close": 100.0, "volume": 1000, "value": 100000.0, "shares_outstanding": 10000, "market_cap": 1000000.0},
            {"date": "2024-02-29", "isin": "INE001A01010", "symbol": "ALPHA", "close": 22.0, "volume": 5000, "value": 110000.0, "shares_outstanding": 50000, "market_cap": 1100000.0},
            {"date": "2024-03-28", "isin": "INE001A01010", "symbol": "ALPHA", "close": 24.2, "volume": 4000, "value": 96800.0, "shares_outstanding": 50000, "market_cap": 1210000.0},
            {"date": "2024-04-30", "isin": "INE001A01010", "symbol": "ALPHA", "close": 21.78, "volume": 3000, "value": 65340.0, "shares_outstanding": 50000, "market_cap": 1089000.0},
        ]
        idx = [
            {"date": "2024-01-31", "index_name": "NIFTY 500", "close": 1000.0},
            {"date": "2024-02-29", "index_name": "NIFTY 500", "close": 1050.0},
            {"date": "2024-03-28", "index_name": "NIFTY 500", "close": 1050.0},
            {"date": "2024-04-30", "index_name": "NIFTY 500", "close": 1029.0},
        ]
        cas = [{"isin": "INE001A01010", "ex_date": "2024-02-15", "subject": "Face Value Split From Rs 10/- Per Share To Rs 2/- Per Share"}]
        shp = [{"isin": "INE001A01010", "date": "2024-01-15", "public_val": 40.0}]
        anns = [
            {"isin": "INE001A01010", "date": "2024-02-10", "desc": "Quarterly Financial Results", "text": "Ignored periodic text"},
            {"isin": "INE001A01010", "date": "2024-02-20", "desc": "Press Release", "text": "Strong growth and profit expansion announced."},
        ]
        rows = build_monthly_panel(
            daily, idx, corporate_actions=cas, shareholding_rows=shp, announcements=anns,
            industry_by_isin={"INE001A01010": "IT"},
        )
        self.assertEqual(len(rows), 4)
        # Month 1: no prior return -> Mretwd, CAR, Vol are None
        self.assertIsNone(rows[0]["Mretwd"])
        self.assertIsNone(rows[0]["Vol"])
        # Month 2: split-adjusted prev close = 100 * 0.2 = 20 -> return = (22 - 20) / 20 = +0.10
        self.assertAlmostEqual(rows[1]["Mretwd"], 0.10, places=6)
        self.assertAlmostEqual(rows[1]["CAR"], 0.05, places=6)  # 0.10 - 0.05 index return
        self.assertEqual(rows[1]["ann_cnt"], 1)  # periodic result filtered out
        self.assertEqual(rows[1]["float_source"], "shareholding_public_val")
        # TR = 100 * 5000 / (50000 * 0.40) = 25.0%
        self.assertAlmostEqual(rows[1]["TR"], 25.0, places=6)
        # Month 4 has 3 valid returns -> Vol populated
        self.assertIsNotNone(rows[3]["Vol"])
        self.assertAlmostEqual(rows[3]["Mretwd"], -0.10, places=6)

    def test_canonical_isin_stitching_and_backadjusted_shares(self):
        # Simulate ARCOTECH: old ISIN before 2017-06-22 split (10 -> 2), new ISIN after,
        # plus future XBRL anchor of 105,000,000 shares as of 2018-06-30.
        daily = [
            {"date": "2017-05-31", "isin": "INEOLD000001", "symbol": "ARC", "close": 500.0, "volume": 1000, "value": 500000.0},
            {"date": "2017-06-30", "isin": "INENEW000002", "symbol": "ARC", "close": 110.0, "volume": 5000, "value": 550000.0},
            {"date": "2017-07-31", "isin": "INENEW000002", "symbol": "ARC", "close": 121.0, "volume": 4000, "value": 484000.0},
        ]
        idx = [
            {"date": "2017-05-31", "index_name": "NIFTY 500", "close": 1000.0},
            {"date": "2017-06-30", "index_name": "NIFTY 500", "close": 1000.0},
            {"date": "2017-07-31", "index_name": "NIFTY 500", "close": 1000.0},
        ]
        cas = [{"isin": "INENEW000002", "ex_date": "2017-06-22", "subject": "Face Value Split From Rs 10/- Per Share To Rs 2/- Per Share"}]
        anchors = {"INENEW000002": [("2018-06-30", 105_000_000.0, "xbrl_pit")]}
        shp = [{"isin": "IN9ALT000003", "date": "2017-03-31", "public_val": 25.0}]
        canon = {"INEOLD000001": "INENEW000002", "IN9ALT000003": "INENEW000002"}
        rows = build_monthly_panel(
            daily, idx, corporate_actions=cas, shareholding_rows=shp,
            canonical_isin_by_isin=canon, shares_anchors_by_isin=anchors,
        )
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["isin"], "INENEW000002")
        self.assertEqual(rows[0]["shares_source"], "xbrl_pit_backadjusted")
        # Pre-split shares = 105M * 0.2 = 21M -> mcap = 21M * 500 = 10.5B
        self.assertAlmostEqual(rows[0]["market_cap"], 21_000_000.0 * 500.0, places=2)
        # Split-adjusted return May -> June = (110 - 100) / 100 = +0.10
        self.assertAlmostEqual(rows[1]["Mretwd"], 0.10, places=6)
        self.assertAlmostEqual(rows[1]["market_cap"], 105_000_000.0 * 110.0, places=2)
        self.assertAlmostEqual(rows[1]["MCCR"], 0.10, places=6)
        self.assertEqual(rows[1]["float_source"], "shareholding_public_val")


if __name__ == "__main__":
    unittest.main()
