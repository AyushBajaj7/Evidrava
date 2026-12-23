"""SEBI firm-month violation labeling and 1:5 nearest-neighbor matching (Luo et al. Sec. 4.2.1).

Each violating firm-month is matched with up to `ratio` (default 5) non-violating
firm-months in the exact same (month, industry) minimizing |log(mcap_c) - log(mcap_v)|.
Reports standardized mean differences (SMD) for balance verification (|SMD| < 0.1).
"""
from __future__ import annotations

from collections import defaultdict
import math


def _month_in_interval(month: str, start_date: str, end_date: str) -> bool:
    return start_date[:7] <= month <= end_date[:7]


def label_violations(panel_rows: list[dict], episodes: list[dict]) -> list[dict]:
    """Attach y_in in {0, 1} to firm-month rows from verified episode intervals.

    Each episode dict must provide: isin, violation_start (YYYY-MM-DD), violation_end (YYYY-MM-DD).
    """
    intervals_by_isin: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for ep in episodes:
        isin = (ep.get("isin") or "").strip()
        s = (ep.get("violation_start") or "").strip()
        e = (ep.get("violation_end") or "").strip()
        if not isin or len(s) < 7 or len(e) < 7 or s > e:
            raise ValueError(f"Invalid episode interval: {ep!r}")
        intervals_by_isin[isin].append((s, e))

    labeled: list[dict] = []
    for row in panel_rows:
        isin = row["isin"]
        mk = row["month"]
        is_pos = any(_month_in_interval(mk, s, e) for s, e in intervals_by_isin.get(isin, []))
        labeled.append({**row, "y_in": 1 if is_pos else 0})
    return labeled


def _smd(pos_vals: list[float], neg_vals: list[float]) -> float | None:
    if len(pos_vals) < 2 or len(neg_vals) < 2:
        return None
    mu1 = sum(pos_vals) / len(pos_vals)
    mu0 = sum(neg_vals) / len(neg_vals)
    v1 = sum((x - mu1) ** 2 for x in pos_vals) / (len(pos_vals) - 1)
    v0 = sum((x - mu0) ** 2 for x in neg_vals) / (len(neg_vals) - 1)
    pooled = math.sqrt((v1 + v0) / 2.0)
    if pooled == 0.0:
        return 0.0
    return float((mu1 - mu0) / pooled)


def match_controls_1_to_k(
    labeled_rows: list[dict],
    ratio: int = 5,
    replace: bool = False,
) -> tuple[list[dict], dict]:
    """Match each y_in=1 firm-month to up to `ratio` controls in the same (month, industry).

    Returns (matched_rows, diagnostics).
    """
    positives = [r for r in labeled_rows if r.get("y_in") == 1 and r.get("log_market_cap") is not None]
    positives.sort(key=lambda r: (r["month"], r.get("industry", ""), r["isin"]))

    neg_pool: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in labeled_rows:
        if r.get("y_in") == 0 and r.get("log_market_cap") is not None:
            neg_pool[(r["month"], r.get("industry", ""))].append(r)

    used_controls: set[tuple[str, str]] = set()
    matched_pos: list[dict] = []
    matched_neg: list[dict] = []
    under_matched = 0
    unmatched = 0

    for pos in positives:
        key = (pos["month"], pos.get("industry", ""))
        candidates = [
            c for c in neg_pool.get(key, [])
            if replace or (c["isin"], c["month"]) not in used_controls
        ]
        target_log_mc = float(pos["log_market_cap"])
        candidates.sort(key=lambda c: (abs(float(c["log_market_cap"]) - target_log_mc), c["isin"]))
        chosen = candidates[:ratio]
        if not chosen:
            unmatched += 1
            continue
        if len(chosen) < ratio:
            under_matched += 1
        matched_pos.append(pos)
        for c in chosen:
            matched_neg.append(c)
            if not replace:
                used_controls.add((c["isin"], c["month"]))

    pos_log_mc = [float(r["log_market_cap"]) for r in matched_pos]
    neg_log_mc = [float(r["log_market_cap"]) for r in matched_neg]
    pos_mc = [float(r["market_cap"]) for r in matched_pos if r.get("market_cap") is not None]
    neg_mc = [float(r["market_cap"]) for r in matched_neg if r.get("market_cap") is not None]

    smd_log_mc = _smd(pos_log_mc, neg_log_mc)
    smd_mc = _smd(pos_mc, neg_mc)

    diagnostics = {
        "ratio_requested": ratio,
        "with_replacement": replace,
        "total_positives_input": len(positives),
        "matched_positives": len(matched_pos),
        "matched_controls": len(matched_neg),
        "unmatched_positives": unmatched,
        "under_matched_positives": under_matched,
        "balance": {
            "log_market_cap": {
                "pos_mean": round(sum(pos_log_mc) / len(pos_log_mc), 4) if pos_log_mc else None,
                "ctrl_mean": round(sum(neg_log_mc) / len(neg_log_mc), 4) if neg_log_mc else None,
                "smd": round(smd_log_mc, 4) if smd_log_mc is not None else None,
                "balanced_below_0_1": (abs(smd_log_mc) < 0.1) if smd_log_mc is not None else None,
            },
            "market_cap": {
                "pos_mean": round(sum(pos_mc) / len(pos_mc), 2) if pos_mc else None,
                "ctrl_mean": round(sum(neg_mc) / len(neg_mc), 2) if neg_mc else None,
                "smd": round(smd_mc, 4) if smd_mc is not None else None,
                "balanced_below_0_1": (abs(smd_mc) < 0.1) if smd_mc is not None else None,
            },
        },
    }
    return matched_pos + matched_neg, diagnostics
