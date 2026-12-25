"""Phase 5 novelty & controlled ablation suite on India expanded-v2 (sklearn-free).

Tests four targeted hypotheses directly motivated by the Phase 4 audit
(docs/phase4-results-explained.md):
  H1 (Bounded CAR):       Unbounded cumulative CAR vs. rolling CAR_3m/6m/12m vs. no-CAR.
  H2 (Text Hygiene):      Raw announcements vs. boilerplate-stripped (removes Trading Window,
                          Reg 74(5)/DP certs, newspaper publications, etc.) vs. strictly
                          ex-ante (also removes reactive Price movement / Spurt in Volume /
                          unsolicited messages / Clarification Sought queries).
  H3 (India Signals):     Point-in-time NSE surveillance-series (BE/BZ), EQ->BE/BZ downgrade
                          flag, quarterly public-float drift (delta public_val), and
                          ex-ante governance/auditor/KMP resignation counts.
  H4 (Colab De-ID Text):  Exports data/derived/phase5_bundle/expanded-v2-deid.zip with
                          boilerplate removed and "<Company Name>" masked to "[COMPANY]".

Runs locally (zero GPU, zero network calls) using cached data/raw/ and
data/derived/panel_monthly/expanded-v2/.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys
import zipfile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidrava.announcements import (
    SEED_NEGATIVE,
    SEED_POSITIVE,
    compute_gunning_fog,
    compute_sentiment,
    is_periodic_disclosure,
)
from evidrava.bhavcopy import parse_bhavcopy_file, parse_index_close_text
from scripts.build_indian_panel import (
    _iso_from_dmy_mon,
    load_announcements,
    load_shareholding,
    load_symbol_change_map,
)
from scripts.reproduce_luo2026_s1 import (
    eval_metrics,
    fit_predict_catboost,
    fit_predict_logit,
    group_split_by_symbol,
    stratified_split,
    summarize_runs,
)

BOILERPLATE_RE = re.compile(
    r"(trading\s+window|reg(?:ulation)?\.?\s*74\s*\(5\)|depositories\s+and\s+participants|"
    r"copy\s+of\s+newspaper\s+publication|loss\s+of\s+share\s+certificate|"
    r"book\s+closure|record\s+date|postal\s+ballot|e-?voting|voting\s+results|"
    r"scrutinizer|notice\s+of\s+agm|annual\s+general\s+meeting|intimation\s+of\s+board\s+meeting|"
    r"duplicate\s+share\s+certificate|investor\s+complaints?\s+under\s+reg|"
    r"compliance\s+certificate\s+under\s+reg(?:ulation)?\.?\s*40)",
    re.IGNORECASE,
)
EXPOST_QUERY_RE = re.compile(
    r"(price\s+movement|movement\s+in\s+price|spurt\s+in\s+volume|volume\s+spurt|"
    r"unsolicited\s+(?:messages?|sms)|clarification\s+sought|"
    r"increase\s+in\s+volume|rumou?r\s+verification|news\s+verification)",
    re.IGNORECASE,
)
GOV_REDFLAG_RE = re.compile(
    r"(resignation|change\s+in\s+auditors?|auditor\s+(?:resign|cessation)|"
    r"cessation\s+of\s+(?:director|md|ceo|cfo|company\s+secretary|kmp)|"
    r"change\s+in\s+director|cancellation\s+of.*agm|demise\s+of|"
    r"forensic\s+audit|show\s+cause|penalty|sebi\s+order|default\s+in\s+payment|"
    r"insolvency|cirp|nclt)",
    re.IGNORECASE,
)
LEAD_IN_RE = re.compile(
    r"^(?:[A-Z0-9&.\-\s]{2,80}\s*[:\-]\s*)?.*?\bhas\s+informed\s+the\s+Exchange\s+(?:regarding|about|that)\s+",
    re.IGNORECASE,
)
SEEDS = [42, 43, 44, 45, 46]
BASE_9 = ["ann_cnt", "ann_sent", "ann_fog", "Mretwd", "CAR", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR"]


def is_boilerplate(desc: str, text: str) -> bool:
    return bool(BOILERPLATE_RE.search(f"{desc} {text[:250]}"))


def is_expost_query(desc: str, text: str) -> bool:
    return bool(EXPOST_QUERY_RE.search(f"{desc} {text[:300]}"))


def is_gov_redflag(desc: str, text: str) -> bool:
    return bool(GOV_REDFLAG_RE.search(f"{desc} {text[:300]}"))


def deidentify_text(text: str, company_names: list[str], symbols: list[str]) -> str:
    cleaned = " ".join((text or "").split())
    cleaned = LEAD_IN_RE.sub("", cleaned)
    # Mask explicit company names (longest first) and ticker symbols
    for name in sorted({n.strip() for n in company_names if len(n.strip()) >= 4}, key=len, reverse=True):
        cleaned = re.sub(re.escape(name), "[COMPANY]", cleaned, flags=re.IGNORECASE)
        base = re.sub(r"\b(?:limited|ltd\.?|private|pvt\.?|india)\b", "", name, flags=re.IGNORECASE).strip(" ,.")
        if len(base) >= 5:
            cleaned = re.sub(r"\b" + re.escape(base) + r"\b", "[COMPANY]", cleaned, flags=re.IGNORECASE)
    for sym in sorted({s.strip() for s in symbols if len(s.strip()) >= 3}, key=len, reverse=True):
        cleaned = re.sub(r"\b" + re.escape(sym) + r"\b", "[TICKER]", cleaned, flags=re.IGNORECASE)
    return " ".join(cleaned.split())


def load_series_by_isin_month(
    nse_dir: Path,
    target_isins: set[str],
    canon_map: dict[str, str],
) -> dict[tuple[str, str], str]:
    """Scan cached legacy Bhavcopy ZIPs to record month-end series (EQ/BE/BZ/SM) per canonical ISIN."""
    out: dict[tuple[str, str], tuple[str, str]] = {}  # (canon_isin, YYYY-MM) -> (date, series)
    bdir = nse_dir / "bhavcopy" / "legacy"
    for zp in sorted(bdir.glob("*.zip")):
        rows = parse_bhavcopy_file(zp, series_filter={"EQ", "BE", "BZ", "SM", "ST"})
        for r in rows:
            c_isin = canon_map.get(r["isin"], r["isin"])
            if c_isin not in target_isins:
                continue
            key = (c_isin, r["date"][:7])
            if key not in out or r["date"] >= out[key][0]:
                out[key] = (r["date"], r["series"])
    return {k: v[1] for k, v in out.items()}


def compute_rolling_car(panel_full: pd.DataFrame, nse_dir: Path) -> pd.DataFrame:
    """Compute exact rolling excess returns CAR_3m, CAR_6m, CAR_12m from panel_full."""
    idx_rows = []
    for cp in sorted((nse_dir / "indices").glob("*.csv")):
        idx_rows.extend(parse_index_close_text(cp.read_text(encoding="utf-8-sig"), target_indices={"NIFTY 500"}))
    month_last: dict[str, tuple[str, float]] = {}
    for r in idx_rows:
        mk = r["date"][:7]
        if mk not in month_last or r["date"] > month_last[mk][0]:
            month_last[mk] = (r["date"], float(r["close"]))
    months = sorted(month_last)
    mkt_ret = {cm: (month_last[cm][1] - month_last[pm][1]) / month_last[pm][1] for pm, cm in zip(months, months[1:]) if month_last[pm][1] > 0}

    pf = panel_full[["isin", "month", "Mretwd"]].copy().sort_values(["isin", "month"])
    pf["ex_ret"] = pf["Mretwd"] - pf["month"].map(mkt_ret)
    for w in (3, 6, 12):
        pf[f"CAR_{w}m"] = pf.groupby("isin")["ex_ret"].transform(lambda s: s.rolling(w, min_periods=1).sum())
    return pf[["isin", "month", "CAR_3m", "CAR_6m", "CAR_12m"]]


def compute_float_drift(shp_rows: list[dict], canon_map: dict[str, str], target_keys: set[tuple[str, str]]) -> dict[tuple[str, str], float | None]:
    """Compute point-in-time quarterly change in public shareholding % (public_val)."""
    by_isin: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for r in shp_rows:
        raw_isin = (r.get("isin") or "").strip()
        c_isin = canon_map.get(raw_isin, raw_isin)
        d = r.get("date", "")
        val = r.get("public_val")
        if not c_isin or not d or val in (None, "", "-"):
            continue
        try:
            pct = float(val)
        except (TypeError, ValueError):
            continue
        if 0.0 < pct <= 100.0:
            by_isin[c_isin].append((d, pct))
    # Dedupe by date per ISIN keeping last
    dedup: dict[str, list[tuple[str, float]]] = {}
    for isin, evs in by_isin.items():
        m = {d: p for d, p in sorted(evs)}
        dedup[isin] = sorted(m.items())

    out: dict[tuple[str, str], float | None] = {}
    for isin, mk in target_keys:
        cutoff = f"{mk}-31"
        prior = [p for d, p in dedup.get(isin, []) if d <= cutoff]
        if len(prior) >= 2:
            out[(isin, mk)] = float(prior[-1] - prior[-2])
        else:
            out[(isin, mk)] = None
    return out


def eval_feature_set(df: pd.DataFrame, cols: list[str], chrono_start: str = "2021-01") -> dict:
    X = df[cols].to_numpy(dtype=float)
    y = df["y_in"].to_numpy(dtype=int)
    groups = df["isin"].astype(str).to_numpy()
    months = df["month"].astype(str).to_numpy()

    def _run_cv(grouped: bool):
        l_runs, c_runs = [], []
        for s in SEEDS:
            tr, te = group_split_by_symbol(y, groups, 0.2, s) if grouped else stratified_split(y, 0.2, s)
            if len(np.unique(y[tr])) < 2 or len(np.unique(y[te])) < 2:
                continue
            l_runs.append(eval_metrics(y[te], fit_predict_logit(X[tr], y[tr], X[te])))
            c_runs.append(eval_metrics(y[te], fit_predict_catboost(X[tr], y[tr], X[te], seed=s)))
        return {
            "Logit": {k: summarize_runs(l_runs)[k]["mean"] for k in ("AUC", "PR-AUC", "Recall@10%", "Recall@20%")},
            "CatBoost": {k: summarize_runs(c_runs)[k]["mean"] for k in ("AUC", "PR-AUC", "Recall@10%", "Recall@20%")},
        }

    tr_c = months < chrono_start
    te_c = months >= chrono_start
    chrono = {
        "Logit": {k: eval_metrics(y[te_c], fit_predict_logit(X[tr_c], y[tr_c], X[te_c]))[k] for k in ("AUC", "PR-AUC", "Recall@10%", "Recall@20%")},
        "CatBoost": {k: eval_metrics(y[te_c], fit_predict_catboost(X[tr_c], y[tr_c], X[te_c], seed=42))[k] for k in ("AUC", "PR-AUC", "Recall@10%", "Recall@20%")},
    }
    return {"features": cols, "random_5seed": _run_cv(False), "grouped_isin_5seed": _run_cv(True), "chronological": chrono}


def main():
    p = argparse.ArgumentParser(description="Run Phase 5 novelty ablations and export de-identified Colab bundle")
    p.add_argument("--panel-dir", type=Path, default=Path("data/derived/panel_monthly/expanded-v2"))
    p.add_argument("--nse-dir", type=Path, default=Path("data/raw/nse_bhavcopy"))
    p.add_argument("--bse-dir", type=Path, default=Path("data/raw/bse_master"))
    p.add_argument("--ann-dir", type=Path, default=Path("data/raw/nse_announcements"))
    p.add_argument("--out", type=Path, default=Path("runs/india-phase5-ablations-01"))
    p.add_argument("--bundle-out", type=Path, default=Path("data/derived/phase5_bundle/expanded-v2-deid"))
    args = p.parse_args()

    if args.out.exists():
        raise SystemExit(f"Output exists: {args.out}; choose a new directory.")

    df = pd.read_csv(args.panel_dir / "panel_matched.csv")
    panel_full = pd.read_csv(args.panel_dir / "panel_full.csv")
    target_isins = set(df["isin"].astype(str))
    target_keys = set(zip(df["isin"].astype(str), df["month"].astype(str)))

    # Build canonical ISIN + company name lookups
    sym_change = load_symbol_change_map(args.nse_dir / "master")
    sym_to_canon: dict[str, str] = {}
    names_by_isin: dict[str, list[str]] = defaultdict(list)
    syms_by_isin: dict[str, list[str]] = defaultdict(list)
    with (args.nse_dir / "master" / "EQUITY_L.csv").open(encoding="utf-8-sig", newline="") as f:
        for raw in csv.DictReader(f):
            row = {k.strip(): (v or "").strip() for k, v in raw.items()}
            sym = row.get("SYMBOL", "").upper()
            isin = row.get("ISIN NUMBER", "")
            nm = row.get("NAME OF COMPANY", "")
            if sym and isin:
                sym_to_canon[sym_change.get(sym, sym)] = isin
                names_by_isin[isin].append(nm)
                syms_by_isin[isin].append(sym)
    for isin, sym in zip(df["isin"].astype(str), df["symbol"].astype(str)):
        su = sym.upper()
        sym_to_canon.setdefault(sym_change.get(su, su), isin)
        syms_by_isin[isin].append(su)

    shp_rows = load_shareholding(args.nse_dir)
    canon_map: dict[str, str] = {}
    for r in shp_rows:
        su = (r.get("symbol") or "").upper()
        if su in sym_change:
            su = sym_change[su]
        if su in sym_to_canon and r.get("isin"):
            canon_map[r["isin"]] = sym_to_canon[su]
    for isin in target_isins:
        canon_map.setdefault(isin, isin)

    # 1. Rolling CAR (H1)
    rcar = compute_rolling_car(panel_full, args.nse_dir)
    df = df.merge(rcar, on=["isin", "month"], how="left")

    # 2. NSE surveillance series BE/BZ & downgrade flag (H3)
    print("Scanning cached Bhavcopy series for target ISINs...", flush=True)
    series_map = load_series_by_isin_month(args.nse_dir, target_isins, canon_map)
    full_keys = sorted(series_map)
    prev_series_by_isin: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for (isin, mk), ser in series_map.items():
        prev_series_by_isin[isin].append((mk, ser))
    downgrade_map: dict[tuple[str, str], int] = {}
    for isin, seq in prev_series_by_isin.items():
        seq.sort()
        for i, (mk, ser) in enumerate(seq):
            if ser in ("BE", "BZ"):
                recent_eq = any(seq[j][1] == "EQ" for j in range(max(0, i - 3), i))
                downgrade_map[(isin, mk)] = 1 if recent_eq else 0
            else:
                downgrade_map[(isin, mk)] = 0
    df["series"] = [series_map.get((i, m), "EQ") for i, m in zip(df["isin"], df["month"])]
    df["is_be_bz"] = df["series"].isin(["BE", "BZ"]).astype(int)
    df["series_downgrade_3m"] = [downgrade_map.get((i, m), 0) for i, m in zip(df["isin"], df["month"])]

    # 3. Quarterly public-float drift (H3)
    float_drift = compute_float_drift(shp_rows, canon_map, target_keys)
    df["float_delta_qoq"] = [float_drift.get((i, m)) for i, m in zip(df["isin"], df["month"])]

    # 4. Announcement hygiene + ex-post query separation + governance counts + de-id bundle (H2/H4)
    anns = load_announcements(args.ann_dir, args.bse_dir / "active_equities.json")
    clean_bags: dict[tuple[str, str], list[dict]] = defaultdict(list)
    exante_bags: dict[tuple[str, str], list[dict]] = defaultdict(list)
    gov_cnt: dict[tuple[str, str], int] = defaultdict(int)
    query_cnt: dict[tuple[str, str], int] = defaultdict(int)
    deid_records: list[dict] = []
    seen_rec: set[tuple[str, str, str, str]] = set()
    n_raw = n_boiler = n_query = n_kept = 0

    for a in anns:
        if is_periodic_disclosure(a.get("desc"), a.get("text")):
            continue
        ns = sym_change.get((a.get("symbol") or "").upper(), (a.get("symbol") or "").upper())
        c_isin = sym_to_canon.get(ns, a.get("isin", ""))
        mk = (a.get("date") or "")[:7]
        if (c_isin, mk) not in target_keys:
            continue
        desc = " ".join((a.get("desc") or "").split())
        text = " ".join((a.get("text") or "").split())
        if not text:
            continue
        dk = (c_isin, a["date"], desc, text[:160])
        if dk in seen_rec:
            continue
        seen_rec.add(dk)
        n_raw += 1

        if is_boilerplate(desc, text):
            n_boiler += 1
            continue
        is_q = is_expost_query(desc, text)
        clean_bags[(c_isin, mk)].append({"desc": desc, "text": text})
        if is_q:
            n_query += 1
            query_cnt[(c_isin, mk)] += 1
        else:
            n_kept += 1
            exante_bags[(c_isin, mk)].append({"desc": desc, "text": text})
            if is_gov_redflag(desc, text):
                gov_cnt[(c_isin, mk)] += 1
            deid_txt = deidentify_text(text, names_by_isin.get(c_isin, []), syms_by_isin.get(c_isin, []))
            if deid_txt:
                deid_records.append({
                    "isin": c_isin,
                    "symbol": a.get("symbol", ""),
                    "month": mk,
                    "date": a["date"],
                    "desc": desc,
                    "text": deid_txt,
                })

    def _agg_text(bags_map: dict[tuple[str, str], list[dict]], prefix: str):
        cnts, sents, fogs = [], [], []
        for i, m in zip(df["isin"], df["month"]):
            b = bags_map.get((i, m), [])
            cnts.append(len(b))
            sv = [compute_sentiment(x["text"], SEED_POSITIVE, SEED_NEGATIVE) for x in b]
            fv = [compute_gunning_fog(x["text"]) for x in b]
            sv = [v for v in sv if v is not None]
            fv = [v for v in fv if v is not None]
            sents.append(float(sum(sv) / len(sv)) if sv else np.nan)
            fogs.append(float(sum(fv) / len(fv)) if fv else np.nan)
        df[f"{prefix}_cnt"] = cnts
        df[f"{prefix}_sent"] = sents
        df[f"{prefix}_fog"] = fogs

    _agg_text(clean_bags, "ann_clean")
    _agg_text(exante_bags, "ann_exante")
    df["gov_redflag_cnt"] = [gov_cnt.get((i, m), 0) for i, m in zip(df["isin"], df["month"])]
    df["exchange_query_cnt"] = [query_cnt.get((i, m), 0) for i, m in zip(df["isin"], df["month"])]

    # Save enriched panel & run ablations
    args.out.mkdir(parents=True, exist_ok=False)
    df.to_csv(args.out / "panel_matched_phase5.csv", index=False)

    experiments = {
        "base_9": BASE_9,
        "H1_no_car_8": [f for f in BASE_9 if f != "CAR"],
        "H1_car_3m": [f if f != "CAR" else "CAR_3m" for f in BASE_9],
        "H1_car_6m": [f if f != "CAR" else "CAR_6m" for f in BASE_9],
        "H1_car_12m": [f if f != "CAR" else "CAR_12m" for f in BASE_9],
        "H2_clean_text_car6m": ["ann_clean_cnt", "ann_clean_sent", "ann_clean_fog", "Mretwd", "CAR_6m", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR"],
        "H2_exante_text_car6m": ["ann_exante_cnt", "ann_exante_sent", "ann_exante_fog", "Mretwd", "CAR_6m", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR"],
        "H3_exante_india_car6m": [
            "ann_exante_cnt", "ann_exante_sent", "ann_exante_fog",
            "Mretwd", "CAR_6m", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR",
            "is_be_bz", "series_downgrade_3m", "float_delta_qoq", "gov_redflag_cnt",
        ],
        "H3_exante_india_unbounded_car": [
            "ann_exante_cnt", "ann_exante_sent", "ann_exante_fog",
            "Mretwd", "CAR", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR",
            "is_be_bz", "series_downgrade_3m", "float_delta_qoq", "gov_redflag_cnt",
        ],
        "H3_concurrent_with_queries_car6m": [
            "ann_exante_cnt", "ann_exante_sent", "ann_exante_fog",
            "Mretwd", "CAR_6m", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR",
            "is_be_bz", "series_downgrade_3m", "float_delta_qoq", "gov_redflag_cnt",
            "exchange_query_cnt",
        ],
    }

    print("Running Phase 5 ablation experiments...", flush=True)
    results = {}
    for name, cols in experiments.items():
        results[name] = eval_feature_set(df, cols)
        g_l = results[name]["grouped_isin_5seed"]["Logit"]["AUC"]
        g_c = results[name]["grouped_isin_5seed"]["CatBoost"]["AUC"]
        ch_l = results[name]["chronological"]["Logit"]["AUC"]
        ch_c = results[name]["chronological"]["CatBoost"]["AUC"]
        print(f"  {name:34s} | Grp Logit={g_l:.4f} CB={g_c:.4f} | Chrono Logit={ch_l:.4f} CB={ch_c:.4f}", flush=True)

    summary = {
        "kind": "india-phase5-ablations",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "panel_rows": int(len(df)),
        "n_pos": int(df["y_in"].sum()),
        "n_pos_isins": int(df.loc[df["y_in"] == 1, "isin"].nunique()),
        "announcement_filter_stats": {
            "raw_nonperiodic": n_raw,
            "boilerplate_removed": n_boiler,
            "expost_queries_removed": n_query,
            "exante_kept": n_kept,
            "deid_records_exported": len(deid_records),
        },
        "india_feature_stats": {
            "is_be_bz_pos": int(df.loc[df["y_in"] == 1, "is_be_bz"].sum()),
            "is_be_bz_ctrl": int(df.loc[df["y_in"] == 0, "is_be_bz"].sum()),
            "series_downgrade_3m_pos": int(df.loc[df["y_in"] == 1, "series_downgrade_3m"].sum()),
            "series_downgrade_3m_ctrl": int(df.loc[df["y_in"] == 0, "series_downgrade_3m"].sum()),
            "float_delta_qoq_nonnull": int(df["float_delta_qoq"].notna().sum()),
            "gov_redflag_pos_sum": int(df.loc[df["y_in"] == 1, "gov_redflag_cnt"].sum()),
            "gov_redflag_ctrl_sum": int(df.loc[df["y_in"] == 0, "gov_redflag_cnt"].sum()),
            "exchange_query_pos_sum": int(df.loc[df["y_in"] == 1, "exchange_query_cnt"].sum()),
            "exchange_query_ctrl_sum": int(df.loc[df["y_in"] == 0, "exchange_query_cnt"].sum()),
        },
        "experiments": results,
        "research_decision": "NOT_EVALUATED",
    }
    (args.out / "results.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    manifest = {
        "kind": "india-phase5-ablations",
        "files": {f.name: sha256(f.read_bytes()).hexdigest() for f in sorted(args.out.iterdir())},
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Export de-identified, boilerplate-stripped, ex-ante Colab bundle
    if args.bundle_out.exists():
        shutil.rmtree(args.bundle_out)
    args.bundle_out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(args.out / "panel_matched_phase5.csv", args.bundle_out / "panel_matched.csv")
    deid_records.sort(key=lambda r: (r["isin"], r["month"], r["date"], r["desc"]))
    jsonl_path = args.bundle_out / "ann_texts_matched.jsonl"
    with jsonl_path.open("w", encoding="utf-8", newline="\n") as f:
        for rec in deid_records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    cov = len({(r["isin"], r["month"]) for r in deid_records})
    b_manifest = {
        "kind": "phase5-deid-exante-bundle",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "matched_firm_months": int(len(df)),
        "matched_firm_months_with_text": cov,
        "text_coverage_ratio": round(cov / len(df), 4),
        "total_announcements": len(deid_records),
        "files": {
            "panel_matched.csv": sha256((args.bundle_out / "panel_matched.csv").read_bytes()).hexdigest(),
            "ann_texts_matched.jsonl": sha256(jsonl_path.read_bytes()).hexdigest(),
        },
        "note": "De-identified ([COMPANY]/[TICKER]), boilerplate-filtered, and strictly ex-ante (reactive exchange queries removed) for Phase 5 FinBERT+MIL Colab test.",
    }
    (args.bundle_out / "manifest.json").write_text(json.dumps(b_manifest, indent=2) + "\n", encoding="utf-8")
    zip_path = args.bundle_out.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fp in sorted(args.bundle_out.iterdir()):
            zf.write(fp, arcname=fp.name)
    print(f"Saved de-identified Phase 5 bundle: {zip_path} ({zip_path.stat().st_size} bytes, {len(deid_records)} ex-ante announcements, {cov}/{len(df)} firm-months)")


if __name__ == "__main__":
    main()
