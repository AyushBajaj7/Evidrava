"""Sklearn-free India adaptation baseline inspired by Luo et al. (PLOS One, Aug 2026).

Reuses the exact numpy/scipy/catboost evaluation primitives from scripts/reproduce_luo2026_s1.py
(zero sklearn imports, compatible with Windows 11 Smart App Control).

Evaluates on panel_matched.csv (9 of 15 base-paper features across 2 modalities; no Guba
social sentiment and short NSE/BSE announcement summaries rather than full filings):
  - Feature sets: Trading (6), Trading + Announcements (9), No-CAR ablation (8)
  - Splits:
      1. 5-seed stratified random 80/20 (mirroring Luo et al. Table 3)
      2. Chronological split (configurable cutoff year, default train <= 2019, test >= 2020)
      3. Grouped-by-symbol leave-stocks-out diagnostic preview (5-seed)
  - Native CatBoost TreeSHAP feature importance & modality shares
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

from catboost import Pool
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.reproduce_luo2026_s1 import (
    eval_metrics,
    fit_predict_catboost,
    fit_predict_logit,
    group_split_by_symbol,
    stratified_split,
    summarize_runs,
)

FEATURES_TRADING_6 = ["Mretwd", "CAR", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR"]
FEATURES_ANN_3 = ["ann_cnt", "ann_sent", "ann_fog"]
FEATURES_ALL_9 = FEATURES_ANN_3 + FEATURES_TRADING_6
FEATURES_NO_CAR_8 = [f for f in FEATURES_ALL_9 if f != "CAR"]
GROUPS_INDIA = {"Announcement": FEATURES_ANN_3, "Market trading": FEATURES_TRADING_6}


def run_5seed(df: pd.DataFrame, cols: list[str], seeds: list[int], grouped: bool = False) -> dict:
    X = df[cols].to_numpy(dtype=float)
    y = df["y_in"].to_numpy(dtype=int)
    # Group strictly by canonical ISIN so renamed tickers (e.g. LYCOS->BCG, CROMPGREAV->CGPOWER) never leak across splits
    groups = df["isin"].astype(str).to_numpy()
    logit_runs, cat_runs = [], []
    overlaps = []
    for seed in seeds:
        tr, te = group_split_by_symbol(y, groups, 0.2, seed) if grouped else stratified_split(y, 0.2, seed)
        if len(np.unique(y[tr])) < 2 or len(np.unique(y[te])) < 2:
            continue
        pos_tr_syms = set(groups[tr][y[tr] == 1])
        pos_te_mask = y[te] == 1
        overlap = float(np.mean([s in pos_tr_syms for s in groups[te][pos_te_mask]])) if pos_te_mask.any() else 0.0
        overlaps.append(overlap)
        logit_runs.append(eval_metrics(y[te], fit_predict_logit(X[tr], y[tr], X[te])))
        cat_runs.append(eval_metrics(y[te], fit_predict_catboost(X[tr], y[tr], X[te], seed=seed)))
    return {
        "n_folds_completed": len(logit_runs),
        "test_positive_isin_in_train_pos_mean": float(np.mean(overlaps)) if overlaps else None,
        "Logit": summarize_runs(logit_runs) if logit_runs else None,
        "CatBoost": summarize_runs(cat_runs) if cat_runs else None,
    }


def run_chronological(df: pd.DataFrame, cols: list[str], test_start_month: str) -> dict:
    tr_mask = (df["month"] < test_start_month).to_numpy()
    te_mask = (df["month"] >= test_start_month).to_numpy()
    X = df[cols].to_numpy(dtype=float)
    y = df["y_in"].to_numpy(dtype=int)
    out = {
        "test_start_month": test_start_month,
        "n_train": int(tr_mask.sum()),
        "n_train_pos": int(y[tr_mask].sum()),
        "n_test": int(te_mask.sum()),
        "n_test_pos": int(y[te_mask].sum()),
        "train_pos_isins": sorted(set(df.loc[tr_mask & (df["y_in"] == 1), "isin"])),
        "test_pos_isins": sorted(set(df.loc[te_mask & (df["y_in"] == 1), "isin"])),
        "train_pos_symbols": sorted(set(df.loc[tr_mask & (df["y_in"] == 1), "symbol"])),
        "test_pos_symbols": sorted(set(df.loc[te_mask & (df["y_in"] == 1), "symbol"])),
    }
    if len(np.unique(y[tr_mask])) < 2 or len(np.unique(y[te_mask])) < 2:
        out["status"] = "INSUFFICIENT_CLASS_SUPPORT"
        return out
    out["Logit"] = eval_metrics(y[te_mask], fit_predict_logit(X[tr_mask], y[tr_mask], X[te_mask]))
    out["CatBoost"] = eval_metrics(y[te_mask], fit_predict_catboost(X[tr_mask], y[tr_mask], X[te_mask], seed=42))
    out["status"] = "OK"
    return out


def compute_shap_chart(df: pd.DataFrame, cols: list[str], out_png: Path) -> dict:
    X = df[cols].to_numpy(dtype=float)
    y = df["y_in"].to_numpy(dtype=int)
    _, model, Xt, _ = fit_predict_catboost(X, y, X, seed=42, return_model=True)
    shap_vals = model.get_feature_importance(Pool(Xt, y), type="ShapValues")[:, :-1]
    mean_abs = np.abs(shap_vals).mean(axis=0)
    total = float(mean_abs.sum()) or 1.0
    feat_imp = {c: float(v) for c, v in sorted(zip(cols, mean_abs), key=lambda kv: -kv[1])}
    group_shares = {
        g: float(sum(feat_imp.get(f, 0.0) for f in fs) / total)
        for g, fs in GROUPS_INDIA.items()
    }
    items = sorted(feat_imp.items(), key=lambda kv: kv[1])
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.barh([k for k, _ in items], [v for _, v in items], color="#2563eb")
    ax.set_xlabel("Mean |SHAP value| (CatBoost native TreeSHAP)")
    ax.set_title("India Pilot (9 features): Global CatBoost SHAP Importance")
    fig.tight_layout()
    fig.savefig(out_png, dpi=150)
    plt.close(fig)
    return {"mean_abs_shap": feat_imp, "normalized_group_shares": group_shares}


def main():
    p = argparse.ArgumentParser(description="Run sklearn-free India adaptation baselines on panel_matched.csv")
    p.add_argument("--panel", type=Path, default=Path("data/derived/panel_monthly/pilot-v1/panel_matched.csv"))
    p.add_argument("--test-start-month", default="2020-01")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()

    if args.out.exists():
        raise SystemExit(f"Output exists: {args.out}; choose a new directory.")
    df = pd.read_csv(args.panel)
    seeds = [42, 43, 44, 45, 46]
    args.out.mkdir(parents=True, exist_ok=False)

    results = {
        "kind": "india-replication-baseline",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "panel_path": str(args.panel),
        "panel_sha256": sha256(args.panel.read_bytes()).hexdigest(),
        "n_rows": int(len(df)),
        "n_pos": int(df["y_in"].sum()),
        "n_symbols": int(df["symbol"].nunique()),
        "n_isins": int(df["isin"].nunique()),
        "n_pos_isins": int(df.loc[df["y_in"] == 1, "isin"].nunique()),
        "months_range": [str(df["month"].min()), str(df["month"].max())],
        "note": "India 2-modality adaptation of Luo et al. (2026): 9 of 15 features (Trading + short NSE/BSE announcement summaries; excludes 6 Guba social-sentiment features). Grouping uses canonical ISIN to prevent renamed-ticker leakage.",
        "random_5seed_all9": run_5seed(df, FEATURES_ALL_9, seeds, grouped=False),
        "random_5seed_trading6": run_5seed(df, FEATURES_TRADING_6, seeds, grouped=False),
        "random_5seed_no_car8": run_5seed(df, FEATURES_NO_CAR_8, seeds, grouped=False),
        "grouped_by_symbol_5seed_all9": run_5seed(df, FEATURES_ALL_9, seeds, grouped=True),
        "chronological_all9": run_chronological(df, FEATURES_ALL_9, args.test_start_month),
        "shap_all9": compute_shap_chart(df, FEATURES_ALL_9, args.out / "catboost_shap_importance.png"),
        "research_decision": "NOT_EVALUATED",
    }
    (args.out / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    manifest = {
        "kind": "india-replication-baseline",
        "files": {f.name: sha256(f.read_bytes()).hexdigest() for f in sorted(args.out.iterdir())},
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "n_rows": results["n_rows"],
        "n_pos": results["n_pos"],
        "n_pos_isins": results["n_pos_isins"],
        "random_5seed_all9_logit_auc": results["random_5seed_all9"]["Logit"]["AUC"]["mean"],
        "random_5seed_all9_catboost_auc": results["random_5seed_all9"]["CatBoost"]["AUC"]["mean"],
        "grouped_all9_logit_auc": results["grouped_by_symbol_5seed_all9"]["Logit"]["AUC"]["mean"] if results["grouped_by_symbol_5seed_all9"]["Logit"] else None,
        "grouped_all9_catboost_auc": results["grouped_by_symbol_5seed_all9"]["CatBoost"]["AUC"]["mean"] if results["grouped_by_symbol_5seed_all9"]["CatBoost"] else None,
        "chronological_status": results["chronological_all9"]["status"],
        "shap_group_shares": results["shap_all9"]["normalized_group_shares"],
    }, indent=2))


if __name__ == "__main__":
    main()
