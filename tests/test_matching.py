"""Offline unit tests for SEBI interval labeling and 1:5 nearest-neighbor matching."""
import math
import unittest

from evidrava.matching import label_violations, match_controls_1_to_k


class MatchingTests(unittest.TestCase):
    def test_label_and_1_to_5_matching_with_balance(self):
        rows = []
        # 2 positive firm-months + 12 controls in same month & industry
        for i in range(2):
            rows.append({
                "isin": f"INE000A0000{i}", "month": "2022-03", "industry": "PHARMA",
                "market_cap": 1000.0 + i * 20.0, "log_market_cap": math.log(1000.0 + i * 20.0),
            })
        for i in range(12):
            mc = 980.0 + i * 5.0
            rows.append({
                "isin": f"INE100A00{i:03d}", "month": "2022-03", "industry": "PHARMA",
                "market_cap": mc, "log_market_cap": math.log(mc),
            })
        # One unrelated industry control should never be matched
        rows.append({
            "isin": "INE999A00001", "month": "2022-03", "industry": "BANK",
            "market_cap": 1000.0, "log_market_cap": math.log(1000.0),
        })

        episodes = [{"isin": "INE000A00000", "violation_start": "2022-02-15", "violation_end": "2022-04-01"},
                    {"isin": "INE000A00001", "violation_start": "2022-03-01", "violation_end": "2022-03-31"}]
        labeled = label_violations(rows, episodes)
        self.assertEqual(sum(r["y_in"] for r in labeled), 2)

        matched, diag = match_controls_1_to_k(labeled, ratio=5, replace=False)
        self.assertEqual(diag["matched_positives"], 2)
        self.assertEqual(diag["matched_controls"], 10)
        self.assertEqual(diag["unmatched_positives"], 0)
        self.assertEqual(len(matched), 12)
        # No bank row and no reused controls
        self.assertTrue(all(r["industry"] == "PHARMA" for r in matched))
        keys = [(r["isin"], r["month"]) for r in matched]
        self.assertEqual(len(keys), len(set(keys)))

    def test_invalid_episode_interval_raises(self):
        with self.assertRaisesRegex(ValueError, "Invalid episode"):
            label_violations([], [{"isin": "INE000A00000", "violation_start": "2022-05-01", "violation_end": "2022-04-01"}])


if __name__ == "__main__":
    unittest.main()
