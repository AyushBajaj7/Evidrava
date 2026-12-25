"""Build static, read-only frontend/public/results-data.json from verified local runs.

Contains ONLY aggregate metrics, verified SEBI case summaries (public orders),
and the 78 Phase 4 attention-audit snippets — zero raw market bars, zero private
screening notes, zero external links required.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def classify_attention(desc: str, text: str) -> str:
    combo = f"{desc} {text}".lower()
    if "trading window" in combo:
        return "boilerplate"
    if "74(5)" in combo or "depositories and participants" in combo or "newspaper publication" in combo or "loss of share certificate" in combo or "book closure" in combo:
        return "boilerplate"
    if any(k in combo for k in ("price movement", "spurt in volume", "unsolicited messages", "clarification sought")):
        return "expost_alert"
    if any(k in combo for k in ("resignation", "change in auditors", "change in director", "demise", "cancellation", "letter received from sebi")):
        return "governance"
    return "corporate_update"


def main():
    p4 = json.loads((ROOT / "runs/india-phase4-finbert-01/phase4_results.json").read_text(encoding="utf-8"))
    p5 = json.loads((ROOT / "runs/india-phase5-ablations-01/results.json").read_text(encoding="utf-8"))
    exp2 = json.loads((ROOT / "runs/india-expanded-v2-baseline-01/results.json").read_text(encoding="utf-8"))
    s1 = json.loads((ROOT / "runs/luo2026-s1-repro-01/results.json").read_text(encoding="utf-8"))
    ci = json.loads((ROOT / "runs/grouped-ci-and-types-01/results.json").read_text(encoding="utf-8"))
    tc = json.loads((ROOT / "runs/india-two-clock-01/results.json").read_text(encoding="utf-8"))
    ind_cache = json.loads((ROOT / "data/raw/bse_master/industry_cache.json").read_text(encoding="utf-8"))

    # Positive months per ISIN from expanded-v2 panel
    df = pd.read_csv(ROOT / "data/derived/panel_monthly/expanded-v2/panel_matched.csv")
    pos_counts = df[df["y_in"] == 1].groupby("isin").size().to_dict()

    # Verified SEBI case cards (17 active ISINs in 2015-07..2023-03)
    seen_isin = set()
    cases = []
    with (ROOT / "data/raw/sebi_orders/verified_indian_cohort_v2.csv").open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["include_in_pilot"].strip().lower() != "yes":
                continue
            c_isin = row["isin"].split("|")[-1].strip()
            months = int(pos_counts.get(c_isin, 0))
            if months == 0 or c_isin in seen_isin:
                continue
            seen_isin.add(c_isin)
            sec_info = ind_cache.get(c_isin, {})
            vtype = "Trading manipulation" if row["violation_type"] == "trade_based_pfutp" else "Misleading disclosures / financials"
            cases.append({
                "symbol": row["symbol"].strip(),
                "isin": c_isin,
                "sector": sec_info.get("sector", "Other"),
                "industry": sec_info.get("industry", ""),
                "type": vtype,
                "type_key": "trade" if row["violation_type"] == "trade_based_pfutp" else "info",
                "months": months,
                "window": f"{row['violation_start'][:7]} to {row['violation_end'][:7]}",
                "order_date": row["listing_date"],
                "summary": row["notes"].split(";")[0].strip(),
            })
    cases.sort(key=lambda x: -x["months"])

    # Attention examples (78 test-positive firm-months)
    attn = []
    with (ROOT / "runs/india-phase4-finbert-01/attention_examples.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            cat = classify_attention(r["top_desc"], r["top_text"])
            attn.append({
                "symbol": r["symbol"],
                "isin": r["isin"],
                "month": r["month"],
                "prob": round(float(r["pred_prob"]), 4),
                "weight": round(float(r["top_weight"]), 4),
                "bag_size": int(r["bag_size"]),
                "date": r["top_date"],
                "desc": r["top_desc"],
                "text": r["top_text"],
                "category": cat,
            })
    attn.sort(key=lambda x: -x["prob"])

    # China S1 Table 3/grouped summary (exact from reproduce_luo2026_s1.py output)
    china = {
        "n_rows": 2943,
        "n_pos": 496,
        "random_auc": {
            "Logit": round(s1["table3_random_5seed"]["Logit"]["AUC"]["mean"], 4),
            "CatBoost": round(s1["table3_random_5seed"]["CatBoost"]["AUC"]["mean"], 4),
            "BERT+MIL": 0.8296,
            "BERT+MIL+MLP": 0.8811,
        },
        "grouped_auc": {
            "Logit": round(s1["diagnostic_grouped_by_symbol_5seed"]["Logit"]["AUC"]["mean"], 4),
            "CatBoost": round(s1["diagnostic_grouped_by_symbol_5seed"]["CatBoost"]["AUC"]["mean"], 4),
        },
    }

    # Compact Phase 5 ablation rows
    ablation_labels = {
        "base_9": ("Base model (Luo et al.)", "Original cumulative return score (unbounded CAR) + raw announcements."),
        "H1_car_6m": ("6-month rolling return (CAR_6m)", "Replaces multi-year cumulative return with a fair 6-month window."),
        "H1_car_12m": ("12-month rolling return (CAR_12m)", "Replaces multi-year cumulative return with a 12-month window."),
        "H1_no_car_8": ("No cumulative return (8 features)", "Tests how much models rely on multi-month return buildup."),
        "H2_clean_text_car6m": ("Remove routine boilerplate + CAR_6m", "Drops Trading Window, Reg 74(5), and newspaper copy noise."),
        "H2_exante_text_car6m": ("Strict early-warning only + CAR_6m", "Also removes exchange queries posted after a price spike."),
        "H3_exante_india_car6m": ("+ India signals + CAR_6m", "Adds BE/BZ surveillance flags, downgrades, float drift, and governance counts."),
        "H3_exante_india_unbounded_car": ("+ India signals + Base CAR", "Combines India structural flags with original cumulative CAR."),
    }
    ablations = []
    for key, (label, note) in ablation_labels.items():
        e = p5["experiments"][key]
        ablations.append({
            "key": key,
            "label": label,
            "note": note,
            "grp_logit_auc": round(e["grouped_isin_5seed"]["Logit"]["AUC"], 4),
            "grp_logit_pr": round(e["grouped_isin_5seed"]["Logit"]["PR-AUC"], 4),
            "grp_logit_r10": round(e["grouped_isin_5seed"]["Logit"]["Recall@10%"], 4),
            "grp_cb_auc": round(e["grouped_isin_5seed"]["CatBoost"]["AUC"], 4),
            "grp_cb_pr": round(e["grouped_isin_5seed"]["CatBoost"]["PR-AUC"], 4),
            "chrono_logit_auc": round(e["chronological"]["Logit"]["AUC"], 4),
            "chrono_logit_pr": round(e["chronological"]["Logit"]["PR-AUC"], 4),
            "chrono_logit_r10": round(e["chronological"]["Logit"]["Recall@10%"], 4),
            "chrono_cb_auc": round(e["chronological"]["CatBoost"]["AUC"], 4),
            "chrono_cb_pr": round(e["chronological"]["CatBoost"]["PR-AUC"], 4),
            "chrono_cb_r10": round(e["chronological"]["CatBoost"]["Recall@10%"], 4),
        })

    # SHAP feature importance (plain-English labels for beginners)
    shap_labels = {
        "CAR": ("Cumulative abnormal return (CAR)", "Trading"),
        "TR": ("Share turnover rate (TR)", "Trading"),
        "Vol": ("6-month price volatility", "Trading"),
        "Tra/Cir_Market_Cap": ("Trading value vs. public float", "Trading"),
        "ann_sent": ("Announcement tone (pos/neg)", "Announcements"),
        "ann_cnt": ("Number of announcements", "Announcements"),
        "ann_fog": ("Reading complexity (Fog index)", "Announcements"),
        "MCCR": ("Market value % change", "Trading"),
        "Mretwd": ("Monthly stock return", "Trading"),
    }
    raw_shap = exp2["shap_all9"]["mean_abs_shap"]
    max_shap = max(raw_shap.values()) or 1.0
    shap = [
        {
            "key": k,
            "label": shap_labels.get(k, (k, "Other"))[0],
            "group": shap_labels.get(k, (k, "Other"))[1],
            "value": round(float(v), 4),
            "pct_of_top": round(100.0 * float(v) / max_shap, 1),
        }
        for k, v in sorted(raw_shap.items(), key=lambda kv: -kv[1])
    ]

    def _pack_split(block: dict) -> dict:
        models = {}
        for m, vals in block["models"].items():
            models[m] = {
                "auc": round(vals["AUC"]["mean"], 4),
                "auc_std": round(vals["AUC"]["std"], 4),
                "pr_auc": round(vals["PR-AUC"]["mean"], 4),
                "pr_auc_std": round(vals["PR-AUC"]["std"], 4),
                "r10": round(vals["Recall@10%"]["mean"], 4),
                "r20": round(vals["Recall@20%"]["mean"], 4),
            }
        return {"overlap_pct": round(100.0 * block["test_pos_isin_overlap_mean"], 1), "models": models}

    out = {
        "dataset": {
            "firm_months": 2340,
            "positive_months": 390,
            "control_months": 1950,
            "positive_companies": len(cases),
            "total_companies": int(exp2["n_isins"]),
            "announcements_total": 8109,
            "announcements_clean_exante": int(p5["announcement_filter_stats"]["exante_kept"]),
            "boilerplate_removed": int(p5["announcement_filter_stats"]["boilerplate_removed"]),
            "expost_queries_removed": int(p5["announcement_filter_stats"]["expost_queries_removed"]),
            "daily_bars": 3318568,
            "window": "Jul 2015 – Mar 2023",
            "xbrl_pct": 98.7,
            "size_balance_smd": 0.0042,
        },
        "splits": {
            "random": _pack_split(p4["random_5seed"]),
            "grouped": _pack_split(p4["grouped_isin_5seed"]),
            "chrono": _pack_split(p4["chronological"]),
        },
        "china": china,
        "shap": shap,
        "shap_group_shares": {k: round(100.0 * v, 1) for k, v in exp2["shap_all9"]["normalized_group_shares"].items()},
        "india_signals": p5["india_feature_stats"],
        "ablations": ablations,
        "rigor": {
            "n_splits": ci["n_splits"],
            "china_random": ci["china_s1_15feat"]["random_80_20"],
            "china_grouped": ci["china_s1_15feat"]["grouped_by_symbol_80_20"],
            "india_random": ci["india_expanded_v2_9feat"]["random_80_20"],
            "india_grouped": ci["india_expanded_v2_9feat"]["grouped_by_isin_80_20"],
            "label_counts": ci["label_counts"],
            "lopo_all17": ci["india_expanded_v2_9feat"]["lopo_zero_overlap"]["pooled_all17"],
            "lopo_excl_indusindbk": ci["india_expanded_v2_9feat"]["lopo_zero_overlap"]["pooled_excl_indusindbk_disposed"],
            "lopo_by_type": ci["india_expanded_v2_9feat"]["lopo_zero_overlap"]["by_violation_type_oof"],
        },
        "two_clock": {
            "availability": tc["label_availability_by_cutoff"],
            "calendar_forward": tc["calendar_forward_two_clock"],
            "order_discovery": tc["order_discovery_forward_two_clock"],
        },
        "cases": cases,
        "attention": attn,
    }
    dest = ROOT / "frontend/public/results-data.json"
    dest.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {dest} ({dest.stat().st_size} bytes): {len(cases)} cases, {len(attn)} attention examples, {len(ablations)} ablations")


if __name__ == "__main__":
    main()
