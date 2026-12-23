"""Monthly firm-level feature aggregation mirroring Luo et al. (PLOS One, Aug 2026) Table 1.

Produces the India core 2-modality panel (Trading + Corporate Announcements):
  Market trading (6):  Mretwd, CAR, TR, Tra/Cir_Market_Cap, Vol, MCCR
  Announcements  (3):  ann_cnt, ann_sent, ann_fog (+ ann_text_cnt, ann_text_coverage, ann_has_text)
Public sentiment (6 Guba columns) is intentionally omitted when no lawful free
historical archive with views/users exists.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import math
import re
from statistics import stdev

from .announcements import (
    SEED_NEGATIVE,
    SEED_POSITIVE,
    compute_gunning_fog,
    compute_sentiment,
    is_periodic_disclosure,
)

SPLIT_RE = re.compile(
    r"(?:split|sub[- ]?division).*?from\s*(?:rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per\s+share)?\s*to\s*(?:rs\.?|inr)?\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
BONUS_RE = re.compile(r"bonus\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
DIVIDEND_RE = re.compile(r"(?:dividend|div).*?(?:rs\.?|inr|re\.?)\s*(\d+(?:\.\d+)?)", re.IGNORECASE)


def parse_corporate_action_adjustment(subject: str) -> dict:
    """Extract split factor, bonus factor, or cash dividend INR from NSE corporate action text.

    price_factor multiplies prior unadjusted prices to make them comparable to post-ex-date prices:
      - 10 -> 2 split: factor = 2/10 = 0.2 (prior prices divided by 5)
      - Bonus 1:1 (1 new for 1 held): factor = 1 / (1 + 1) = 0.5
    """
    text = subject or ""
    split = SPLIT_RE.search(text)
    if split:
        old_fv, new_fv = float(split.group(1)), float(split.group(2))
        if old_fv > 0 and new_fv > 0 and new_fv != old_fv:
            return {"kind": "split", "price_factor": new_fv / old_fv, "dividend_inr": 0.0}
    bonus = BONUS_RE.search(text)
    if bonus:
        new_sh, held_sh = float(bonus.group(1)), float(bonus.group(2))
        if new_sh > 0 and held_sh > 0:
            return {"kind": "bonus", "price_factor": held_sh / (held_sh + new_sh), "dividend_inr": 0.0}
    div = DIVIDEND_RE.search(text)
    if div:
        amt = float(div.group(1))
        if amt >= 0:
            return {"kind": "dividend", "price_factor": 1.0, "dividend_inr": amt}
    return {"kind": "other", "price_factor": 1.0, "dividend_inr": 0.0}


def month_key(iso_date: str) -> str:
    return iso_date[:7]


def _monthly_benchmark_returns(index_rows: list[dict], index_name: str = "NIFTY 500") -> dict[str, float]:
    """Compute month-end-to-month-end simple return for the selected benchmark index."""
    target = index_name.upper()
    month_last: dict[str, tuple[str, float]] = {}
    for row in index_rows:
        if (row.get("index_name") or "").upper() != target:
            continue
        d = row["date"]
        mk = month_key(d)
        if mk not in month_last or d > month_last[mk][0]:
            month_last[mk] = (d, float(row["close"]))
    months = sorted(month_last)
    returns: dict[str, float] = {}
    for prev_m, cur_m in zip(months, months[1:]):
        prev_c = month_last[prev_m][1]
        cur_c = month_last[cur_m][1]
        if prev_c > 0:
            returns[cur_m] = (cur_c - prev_c) / prev_c
    return returns


def _latest_public_pct_by_month(shareholding_rows: list[dict]) -> dict[tuple[str, str], float]:
    """Return latest known public shareholding % (0-100) as of each (isin, YYYY-MM)."""
    by_isin: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for row in shareholding_rows:
        isin = (row.get("isin") or "").strip()
        d = (row.get("date") or "").strip()
        val = row.get("public_val")
        if not isin or not d or val in (None, "", "-"):
            continue
        try:
            pct = float(val)
        except (TypeError, ValueError):
            continue
        if 0.0 < pct <= 100.0:
            by_isin[isin].append((d, pct))
    for isin in by_isin:
        by_isin[isin].sort()
    return by_isin


def _lookup_latest_float_pct(events: list[tuple[str, float]], month_end_date: str) -> float | None:
    best = None
    for d, pct in events:
        if d <= month_end_date:
            best = pct
        else:
            break
    return best


def _resolve_shares_for_month(
    month_end_date: str,
    bar_shares: float | None,
    bar_mcap: float | None,
    close: float,
    anchor_events: list[tuple[str, float, str]],
    ca_events: list[tuple[str, dict]],
) -> tuple[float | None, float | None, str]:
    """Resolve (total_shares, market_cap, shares_source) for a firm-month end.

    Priority:
      1. Daily bar mcap/shares directly from NSE PR/MCAP CSV (mcap_csv_pit).
      2. Latest anchor event with as_of_date <= month_end_date, forward-adjusted
         for intervening splits/bonuses (e.g. xbrl_pit or xbrl_fwd_adjusted).
      3. Earliest anchor event with as_of_date > month_end_date, back-adjusted
         for intervening splits/bonuses (e.g. xbrl_backadjusted, mcap_2026_backadjusted).
    """
    if bar_mcap is not None or bar_shares is not None:
        mcap = bar_mcap if bar_mcap is not None else (bar_shares * close if close > 0 else None)
        shares = bar_shares if bar_shares is not None else (mcap / close if (mcap is not None and close > 0) else None)
        return shares, mcap, "mcap_csv_pit"
    if not anchor_events:
        return None, None, "unavailable"

    def _cum_price_factor(d_start: str, d_end: str) -> float:
        pf = 1.0
        for ex_d, ev in ca_events:
            if d_start < ex_d <= d_end:
                pf *= ev["price_factor"]
        return pf

    prior = [e for e in anchor_events if e[0] <= month_end_date]
    if prior:
        anc_date, anc_shares, anc_src = prior[-1]
        # Only forward-adjust splits/bonuses occurring after anc_date up to month_end_date
        pf = _cum_price_factor(anc_date, month_end_date)
        adj_shares = anc_shares / pf if pf > 0 else anc_shares
        src = anc_src if abs(pf - 1.0) < 1e-9 else f"{anc_src}_adj"
        return adj_shares, adj_shares * close, src

    future = [e for e in anchor_events if e[0] > month_end_date]
    anc_date, anc_shares, anc_src = future[0]
    pf = _cum_price_factor(month_end_date, anc_date)
    # A split 10->2 has price_factor=0.2, so pre-split shares = post-split shares * 0.2
    adj_shares = anc_shares * pf if pf > 0 else anc_shares
    return adj_shares, adj_shares * close, f"{anc_src}_backadjusted"


def build_monthly_panel(
    daily_bars: list[dict],
    index_rows: list[dict],
    corporate_actions: list[dict] | None = None,
    shareholding_rows: list[dict] | None = None,
    announcements: list[dict] | None = None,
    industry_by_isin: dict[str, str] | None = None,
    benchmark_index: str = "NIFTY 500",
    positive_words: frozenset[str] = SEED_POSITIVE,
    negative_words: frozenset[str] = SEED_NEGATIVE,
    canonical_isin_by_isin: dict[str, str] | None = None,
    shares_anchors_by_isin: dict[str, list[tuple[str, float, str]]] | None = None,
) -> list[dict]:
    """Aggregate daily EQ bars + corporate actions + shareholding + announcements into firm-month rows."""
    canon_map = canonical_isin_by_isin or {}

    def _canon(raw_isin: str) -> str:
        s = (raw_isin or "").strip()
        return canon_map.get(s, s)

    mkt_ret = _monthly_benchmark_returns(index_rows, benchmark_index)
    norm_shp = [{**r, "isin": _canon(r.get("isin") or "")} for r in (shareholding_rows or [])]
    shp_by_isin = _latest_public_pct_by_month(norm_shp)
    industry_map = {_canon(k): v for k, v in (industry_by_isin or {}).items()}

    # Organize normalized share-count anchors by canonical ISIN
    anchors_by_isin: dict[str, list[tuple[str, float, str]]] = defaultdict(list)
    for raw_isin, evs in (shares_anchors_by_isin or {}).items():
        c_isin = _canon(raw_isin)
        for d_iso, sh, src in evs:
            if d_iso and sh is not None and float(sh) > 0:
                anchors_by_isin[c_isin].append((d_iso, float(sh), src))
    for c_isin in anchors_by_isin:
        anchors_by_isin[c_isin].sort(key=lambda x: (x[0], 0 if "xbrl" in x[2] else 1))

    # Organize corporate actions by canonical isin
    ca_by_isin: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for ca in corporate_actions or []:
        isin = _canon(ca.get("isin") or "")
        ex_date = (ca.get("ex_date") or "").strip()
        if not isin or not ex_date:
            continue
        parsed = parse_corporate_action_adjustment(ca.get("subject") or "")
        if parsed["price_factor"] != 1.0 or parsed["dividend_inr"] > 0:
            ca_by_isin[isin].append((ex_date, parsed))

    # Organize daily bars by canonical isin -> sorted ascending
    bars_by_isin: dict[str, list[dict]] = defaultdict(list)
    for b in daily_bars:
        isin = _canon(b.get("isin") or "")
        if isin:
            bars_by_isin[isin].append(b)
    for isin in bars_by_isin:
        bars_by_isin[isin].sort(key=lambda r: r["date"])

    # Organize non-periodic announcements by (canonical_isin, YYYY-MM)
    ann_by_key: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for a in announcements or []:
        isin = _canon(a.get("isin") or "")
        ann_date = (a.get("date") or "").strip()
        if not isin or len(ann_date) < 7:
            continue
        if is_periodic_disclosure(a.get("desc"), a.get("text")):
            continue
        ann_by_key[(isin, month_key(ann_date))].append(a)

    panel: list[dict] = []
    for isin in sorted(bars_by_isin):
        bars = bars_by_isin[isin]
        # Aggregate daily bars to month buckets
        month_buckets: dict[str, list[dict]] = defaultdict(list)
        for b in bars:
            month_buckets[month_key(b["date"])].append(b)
        months = sorted(month_buckets)

        # Build adjusted return series and market-cap series
        monthly_state: dict[str, dict] = {}
        for mk in months:
            mb = month_buckets[mk]
            last = mb[-1]
            vol_sum = sum(int(x.get("volume") or 0) for x in mb)
            val_sum = sum(float(x.get("value") or 0.0) for x in mb)
            bar_mcap = float(last["market_cap"]) if last.get("market_cap") not in (None, "") else None
            bar_shares = float(last["shares_outstanding"]) if last.get("shares_outstanding") not in (None, "") else None
            shares, mcap, shares_source = _resolve_shares_for_month(
                last["date"], bar_shares, bar_mcap, float(last["close"]),
                anchors_by_isin.get(isin, []), ca_by_isin.get(isin, []),
            )
            float_pct = _lookup_latest_float_pct(shp_by_isin.get(isin, []), last["date"])
            if shares is not None and float_pct is not None:
                float_shares = shares * (float_pct / 100.0)
                float_mcap = (mcap * (float_pct / 100.0)) if mcap is not None else None
                float_source = "shareholding_public_val"
            elif shares is not None:
                float_shares = shares
                float_mcap = mcap
                float_source = "total_shares_fallback"
            else:
                float_shares = None
                float_mcap = None
                float_source = "unavailable"
            monthly_state[mk] = {
                "last_date": last["date"],
                "symbol": last.get("symbol", ""),
                "close": float(last["close"]),
                "vol_sum": vol_sum,
                "val_sum": val_sum,
                "mcap": mcap,
                "shares": shares,
                "shares_source": shares_source,
                "float_shares": float_shares,
                "float_mcap": float_mcap,
                "float_source": float_source,
            }

        ret_history: list[float | None] = []
        car_running = 0.0
        for idx, mk in enumerate(months):
            st = monthly_state[mk]
            mretwd = None
            mccr = None
            if idx > 0:
                prev_mk = months[idx - 1]
                prev_st = monthly_state[prev_mk]
                # Combine any split/bonus/dividend events with prev_date < ex_date <= cur_date
                price_factor = 1.0
                div_sum = 0.0
                for ex_d, ev in ca_by_isin.get(isin, []):
                    if prev_st["last_date"] < ex_d <= st["last_date"]:
                        price_factor *= ev["price_factor"]
                        div_sum += ev["dividend_inr"]
                adj_prev_close = prev_st["close"] * price_factor
                if adj_prev_close > 0:
                    mretwd = (st["close"] + div_sum - adj_prev_close) / adj_prev_close
                if prev_st["mcap"] is not None and st["mcap"] is not None and prev_st["mcap"] > 0:
                    mccr = (st["mcap"] - prev_st["mcap"]) / prev_st["mcap"]

            ret_history.append(mretwd)

            # Vol: 6-month rolling sample std dev incl. current month, min 3 valid observations
            valid_6 = [r for r in ret_history[max(0, idx - 5): idx + 1] if r is not None]
            vol = float(stdev(valid_6)) if len(valid_6) >= 3 else None

            # CAR: within-stock cumulative sum of (Mretwd - benchmark_monthly_return)
            if mretwd is not None and mk in mkt_ret:
                car_running += (mretwd - mkt_ret[mk])
                car = car_running
            elif mretwd is not None:
                car = car_running
            else:
                car = None

            tr = (100.0 * st["vol_sum"] / st["float_shares"]) if (st["float_shares"] and st["float_shares"] > 0) else None
            tra_cir_mcap = (st["val_sum"] / st["float_mcap"]) if (st["float_mcap"] and st["float_mcap"] > 0) else None

            # Announcement features (non-periodic only)
            anns = ann_by_key.get((isin, mk), [])
            ann_cnt = len(anns)
            sents, fogs = [], []
            for a in anns:
                txt = (a.get("text") or "").strip()
                if not txt:
                    continue
                s = compute_sentiment(txt, positive_words, negative_words)
                f = compute_gunning_fog(txt)
                if s is not None:
                    sents.append(s)
                if f is not None:
                    fogs.append(f)
            ann_text_cnt = len(sents)
            ann_sent = float(sum(sents) / len(sents)) if sents else None
            ann_fog = float(sum(fogs) / len(fogs)) if fogs else None
            ann_text_cov = float(ann_text_cnt / ann_cnt) if ann_cnt > 0 else 0.0

            panel.append({
                "isin": isin,
                "symbol": st["symbol"],
                "month": mk,
                "industry": industry_map.get(isin, "UNKNOWN"),
                "month_end_date": st["last_date"],
                "market_cap": st["mcap"],
                "log_market_cap": math.log(st["mcap"]) if (st["mcap"] and st["mcap"] > 0) else None,
                "shares_source": st["shares_source"],
                "float_source": st["float_source"],
                "ann_cnt": ann_cnt,
                "ann_text_cnt": ann_text_cnt,
                "ann_sent": ann_sent,
                "ann_fog": ann_fog,
                "ann_text_coverage": ann_text_cov,
                "ann_has_text": 1 if ann_text_cnt > 0 else 0,
                "Mretwd": mretwd,
                "CAR": car,
                "TR": tr,
                "Tra/Cir_Market_Cap": tra_cir_mcap,
                "Vol": vol,
                "MCCR": mccr,
            })
    return panel
