"""Offline unit tests for NSE legacy/UDiFF Bhavcopy, MCAP, and index close parsers."""
from datetime import date
import io
import tempfile
from pathlib import Path
import unittest
import zipfile

from evidrava.bhavcopy import (
    bhavcopy_url,
    parse_bhavcopy_file,
    parse_bhavcopy_text,
    parse_index_close_text,
    parse_mcap_text,
    parse_pr_zip_mcap,
)

LEGACY_CSV = """SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,
RELIANCE,EQ,100.0,105.0,99.0,103.5,103.5,100.0,1000,102500.0,02-JAN-2020,50,INE002A01018,
BOND1,N1,1000.0,1001.0,999.0,1000.0,1000.0,1000.0,10,10000.0,02-JAN-2020,2,INE000A00001,
"""

UDIFF_CSV = """TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd
2025-01-02,2025-01-02,CM,NSE,STK,2885,INE002A01018,RELIANCE,EQ,1200.0,1220.0,1190.0,1215.0,1215.0,1205.0,5000,6050000.0,250
2025-01-02,2025-01-02,CM,NSE,STK,9999,INE000A00002,SMECO,SM,50.0,52.0,49.0,51.0,51.0,50.0,200,10000.0,5
"""

MCAP_CSV = """Trade Date,Symbol,Series,Security Name,Category,Last Trade Date,Face Value(Rs.),Issue Size,Close Price/Paid up value(Rs.),Market Cap(Rs.)
02 JAN 2025,RELIANCE,EQ,RELIANCE INDUSTRIES,Listed,02 JAN 2025,10.00,13532472634,1215.00,16441954250310.00
"""

INDEX_2015 = """Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value
CNX Nifty,02-01-2015,8288.70,8410.60,8288.70,8395.45
CNX 500,02-01-2015,6700.00,6790.00,6695.00,6780.10
Other Index,02-01-2015,100.0,101.0,99.0,100.5
"""


class BhavcopyParserTests(unittest.TestCase):
    def test_legacy_and_eq_filter(self):
        rows = parse_bhavcopy_text(LEGACY_CSV, series_filter={"EQ"})
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["date"], "2020-01-02")
        self.assertEqual(r["isin"], "INE002A01018")
        self.assertEqual(r["volume"], 1000)
        self.assertEqual(r["trades"], 50)
        self.assertIsNone(r["shares_outstanding"])

    def test_udiff_with_mcap_join(self):
        mcap = parse_mcap_text(MCAP_CSV)
        rows = parse_bhavcopy_text(UDIFF_CSV, series_filter={"EQ"}, mcap_by_symbol=mcap)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["date"], "2025-01-02")
        self.assertEqual(r["symbol"], "RELIANCE")
        self.assertEqual(r["shares_outstanding"], 13532472634)
        self.assertAlmostEqual(r["market_cap"], 16441954250310.0)

    def test_zip_loading_and_pr_mcap_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "bhav.csv.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("BhavCopy.csv", UDIFF_CSV)
            prpath = Path(tmp) / "PR020125.zip"
            with zipfile.ZipFile(prpath, "w") as zf:
                zf.writestr("MCAP02012025.csv", MCAP_CSV)
                zf.writestr("Readme.txt", "info")
            mcap = parse_pr_zip_mcap(prpath)
            rows = parse_bhavcopy_file(zpath, series_filter={"EQ"}, mcap_by_symbol=mcap)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["shares_outstanding"], 13532472634)

    def test_index_alias_normalization_for_2015(self):
        rows = parse_index_close_text(INDEX_2015, target_indices={"NIFTY 50", "NIFTY 500"})
        self.assertEqual([r["index_name"] for r in rows], ["NIFTY 50", "NIFTY 500"])
        self.assertEqual(rows[0]["date"], "2015-01-02")
        self.assertAlmostEqual(rows[1]["close"], 6780.10)

    def test_bhavcopy_url_switches_on_2024_07_08(self):
        f1, u1 = bhavcopy_url(date(2024, 7, 5))
        f2, u2 = bhavcopy_url(date(2024, 7, 8))
        self.assertEqual(f1, "legacy")
        self.assertIn("cm05JUL2024bhav.csv.zip", u1)
        self.assertEqual(f2, "udiff")
        self.assertIn("20240708_F_0000.csv.zip", u2)

    def test_legacy_two_digit_year_timestamp(self):
        csv_2yr = """SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,
INFY,EQ,800.0,810.0,795.0,805.0,805.0,800.0,500,400000.0,13-Jul-20,25,INE009A01021,
"""
        rows = parse_bhavcopy_text(csv_2yr, series_filter={"EQ"})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], "2020-07-13")

    def test_unrecognized_header_raises(self):
        with self.assertRaisesRegex(ValueError, "Unrecognized Bhavcopy"):
            parse_bhavcopy_text("a,b,c\n1,2,3\n")


if __name__ == "__main__":
    unittest.main()
