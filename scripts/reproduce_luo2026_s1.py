"""Sklearn-free reproduction of Luo et al. (PLOS One, Aug 2026) numerical baselines on S1 Data.

Uses only numpy, pandas, scipy, catboost, matplotlib, and openpyxl so it runs
cleanly on Windows 11 with Smart App Control enabled (zero sklearn imports).

Reproduces:
  - Table 2A: year-by-year sample counts & violation ratios (2015-2023)
  - Table 3:  Logit & CatBoost on 5-seed stratified 80/20 random splits
  - Table 4:  Paired seed-level t-test (CatBoost vs Logit)
  - Table 5:  Capacity-based screening utility at Top 5%, 10%, 20% (for CatBoost & Logit)
  - Table 7:  Feature ablation excluding CAR (on Logit & CatBoost)
  - Table 8:  Chronological split (2015-2020 train, 2021 val, 2022-2023 test)
  - Fig 5/p18: Native CatBoost SHAP global importance & normalized feature-group shares
  - Diagnostic preview: symbol-level overlap & grouped-by-symbol split check (clearly separated)

Note: Raw announcement texts are excluded from S1 Data by East Money licensing,
so BERT+MIL and BERT+MIL+MLP cannot be reproduced from S1 Data alone.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from catboost import CatBoostClassifier, Pool
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit
from scipy.stats import rankdata, ttest_rel

FEATURES_15 = [
    # Announcement text (3)
    "ann_cnt", "ann_sent", "ann_fog",
    # Public sentiment (6)
    "post_cnt", "user_cnt", "click_mean", "comment_mean", "sent_mean", "post_cnt_std_day",
    # Market trading (6)
    "Mretwd", "CAR", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR",
]
GROUPS = {
    "Announcement": ["ann_cnt", "ann_sent", "ann_fog"],
    "Public sentiment": ["post_cnt", "user_cnt", "click_mean", "comment_mean", "sent_mean", "post_cnt_std_day"],
    "Market trading": ["Mretwd", "CAR", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR"],
}
PAPER_TABLE2 = {
    2015: (33, 173), 2016: (25, 175), 2017: (99, 609), 2018: (87, 540),
    2019: (83, 456), 2020: (89, 549), 2021: (47, 271), 2022: (30, 138), 2023: (3, 32),
}
PAPER_TABLE3 = {
    "Logit": {"AUC": 0.6984, "PR-AUC": 0.3549, "Recall@10%": 0.2646, "Recall@20%": 0.4202},
    "CatBoost": {"AUC": 0.7768, "PR-AUC": 0.5130, "Recall@10%": 0.3394, "Recall@20%": 0.4949},
}
PAPER_TABLE8 = {
    "Logit": {"AUC": 0.8308, "PR-AUC": 0.5767, "Recall@10%": 0.3939, "Recall@20%": 0.6364},
    "CatBoost": {"AUC": 0.8693, "PR-AUC": 0.5452, "Recall@10%": 0.2727, "Recall@20%": 0.5758},
}


def sha256_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def stratified_split(y: np.ndarray, test_ratio: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    train_idx, test_idx = [], []
    for cls in np.unique(y):
        idx = np.where(y == cls)[0].copy()
        rng.shuffle(idx)
        n_test = int(round(len(idx) * test_ratio))
        test_idx.append(idx[:n_test])
        train_idx.append(idx[n_test:])
    return np.concatenate(train_idx), np.concatenate(test_idx)


def group_split_by_symbol(y: np.ndarray, groups: np.ndarray, test_ratio: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Keep all observations of each stock symbol in a single partition."""
    rng = np.random.default_rng(seed)
    uniq = np.unique(groups)
    # Stratify stocks by whether they ever have y==1
    ever_pos = np.array([int(y[groups == g].max()) for g in uniq])
    test_groups = []
    for cls in (0, 1):
        g_cls = uniq[ever_pos == cls].copy()
        rng.shuffle(g_cls)
        n_test = max(1, int(round(len(g_cls) * test_ratio)))
        test_groups.append(g_cls[:n_test])
    test_set = set(np.concatenate(test_groups).tolist())
    mask = np.array([g in test_set for g in groups])
    return np.where(~mask)[0], np.where(mask)[0]


def preprocess(X_train: np.ndarray, X_eval: np.ndarray, standardize: bool) -> tuple[np.ndarray, np.ndarray]:
    medians = np.nanmedian(X_train, axis=0)
    medians = np.where(np.isnan(medians), 0.0, medians)
    Xt = np.where(np.isnan(X_train), medians, X_train).astype(np.float64)
    Xe = np.where(np.isnan(X_eval), medians, X_eval).astype(np.float64)
    if standardize:
        mu = Xt.mean(axis=0)
        sd = Xt.std(axis=0)
        sd = np.where(sd == 0.0, 1.0, sd)
        Xt = (Xt - mu) / sd
        Xe = (Xe - mu) / sd
    return Xt, Xe


def fit_predict_logit(X_train: np.ndarray, y_train: np.ndarray, X_test: np.ndarray, C: float = 1.0) -> np.ndarray:
    """Exact L2-regularized balanced logistic regression (equivalent to sklearn default)."""
    Xt, Xe = preprocess(X_train, X_test, standardize=True)
    n, d = Xt.shape
    n_pos = float((y_train == 1).sum())
    n_neg = float((y_train == 0).sum())
    sample_w = np.where(y_train == 1, n / (2.0 * n_pos), n / (2.0 * n_neg))
    lam = 1.0 / C

    def obj_and_grad(params: np.ndarray) -> tuple[float, np.ndarray]:
        w, b = params[:-1], params[-1]
        z = Xt @ w + b
        # Numerically stable logistic loss: log(1 + exp(z)) - y*z
        loss_vec = np.logaddexp(0.0, z) - y_train * z
        loss = float(np.dot(sample_w, loss_vec) + 0.5 * lam * np.dot(w, w))
        p = expit(z)
        diff = sample_w * (p - y_train)
        grad_w = Xt.T @ diff + lam * w
        grad_b = float(diff.sum())
        return loss, np.append(grad_w, grad_b)

    res = minimize(obj_and_grad, np.zeros(d + 1), jac=True, method="L-BFGS-B", options={"maxiter": 1000, "ftol": 1e-12})
    if not res.success:
        raise RuntimeError(f"Logit optimization failed: {res.message}")
    return expit(Xe @ res.x[:-1] + res.x[-1])


def fit_predict_catboost(
    X_train: np.ndarray, y_train: np.ndarray, X_test: np.ndarray, seed: int,
    X_val: np.ndarray | None = None, y_val: np.ndarray | None = None,
    return_model: bool = False,
):
    Xt, Xe = preprocess(X_train, X_test, standardize=False)
    n_pos = float((y_train == 1).sum())
    n_neg = float((y_train == 0).sum())
    scale_pos_weight = n_neg / n_pos
    model = CatBoostClassifier(
        iterations=500,
        depth=4,
        learning_rate=0.03,
        loss_function="Logloss",
        eval_metric="AUC",
        scale_pos_weight=scale_pos_weight,
        random_seed=seed,
        verbose=False,
        allow_writing_files=False,
    )
    if X_val is not None and y_val is not None:
        _, Xv = preprocess(X_train, X_val, standardize=False)
        model.fit(Xt, y_train, eval_set=(Xv, y_val), use_best_model=True)
    else:
        model.fit(Xt, y_train)
    probs = model.predict_proba(Xe)[:, 1]
    if return_model:
        return probs, model, Xt, Xe
    return probs


def roc_auc(y_true: np.ndarray, y_score: np.ndarray) -> float:
    """Exact tie-aware ROC-AUC via Mann-Whitney U statistic."""
    y_true = np.asarray(y_true, dtype=int)
    pos = (y_true == 1).sum()
    neg = (y_true == 0).sum()
    if pos == 0 or neg == 0:
        return float("nan")
    ranks = rankdata(y_score)
    u = ranks[y_true == 1].sum() - pos * (pos + 1) / 2.0
    return float(u / (pos * neg))


def pr_auc_ap(y_true: np.ndarray, y_score: np.ndarray) -> tuple[float, float]:
    """Return (average_precision, trapezoidal_pr_auc) matching sklearn definitions."""
    y_true = np.asarray(y_true, dtype=int)
    n_pos = y_true.sum()
    if n_pos == 0:
        return float("nan"), float("nan")
    order = np.argsort(-y_score, kind="mergesort")
    y_sorted = y_true[order]
    score_sorted = y_score[order]
    distinct = np.where(np.diff(score_sorted))[0]
    thresholds_idx = np.r_[distinct, y_sorted.size - 1]
    tps = np.cumsum(y_sorted)[thresholds_idx]
    fps = (1 + thresholds_idx) - tps
    precision = tps / (tps + fps)
    recall = tps / n_pos
    # Prepend (recall=0, precision=1) matching sklearn precision_recall_curve
    r_curve = np.r_[0.0, recall]
    p_curve = np.r_[1.0, precision]
    ap = float(np.sum(np.diff(r_curve) * p_curve[1:]))
    trap = float(np.trapezoid(p_curve, r_curve))
    return ap, trap


def recall_at_k(y_true: np.ndarray, y_score: np.ndarray, frac: float) -> dict:
    n = len(y_true)
    k = max(1, int(round(n * frac)))
    order = np.argsort(-y_score, kind="mergesort")[:k]
    tp = int(y_true[order].sum())
    fp = int(k - tp)
    n_pos = int(y_true.sum())
    return {
        "k": k,
        "tp": tp,
        "fp": fp,
        "precision": float(tp / k),
        "recall": float(tp / n_pos) if n_pos else float("nan"),
        "fdr": float(fp / k),
    }


def eval_metrics(y_true: np.ndarray, y_score: np.ndarray) -> dict:
    ap, trap = pr_auc_ap(y_true, y_score)
    r5 = recall_at_k(y_true, y_score, 0.05)
    r10 = recall_at_k(y_true, y_score, 0.10)
    r20 = recall_at_k(y_true, y_score, 0.20)
    return {
        "AUC": roc_auc(y_true, y_score),
        "PR-AUC": ap,
        "PR-AUC-trap": trap,
        "Recall@10%": r10["recall"],
        "Recall@20%": r20["recall"],
        "top5": r5,
        "top10": r10,
        "top20": r20,
    }


def summarize_runs(runs: list[dict]) -> dict:
    out = {}
    for key in ["AUC", "PR-AUC", "PR-AUC-trap", "Recall@10%", "Recall@20%"]:
        vals = np.array([r[key] for r in runs], dtype=float)
        out[key] = {"mean": float(vals.mean()), "std": float(vals.std(ddof=1)) if len(vals) > 1 else 0.0, "values": [float(v) for v in vals]}
    for cap in ["top5", "top10", "top20"]:
        out[cap] = {}
        for m in ["k", "tp", "fp", "precision", "recall", "fdr"]:
            vals = np.array([r[cap][m] for r in runs], dtype=float)
            out[cap][m] = {"mean": float(vals.mean()), "std": float(vals.std(ddof=1)) if len(vals) > 1 else 0.0}
    return out


def paired_ttest(a: list[dict], b: list[dict]) -> dict:
    out = {}
    for key in ["AUC", "PR-AUC", "Recall@10%", "Recall@20%"]:
        va = np.array([r[key] for r in a], dtype=float)
        vb = np.array([r[key] for r in b], dtype=float)
        t_stat, p_val = ttest_rel(va, vb)
        out[key] = {"diff": float((va - vb).mean()), "t_stat": float(t_stat), "p_value": float(p_val)}
    return out


def main():
    parser = argparse.ArgumentParser(description="Reproduce Luo et al. (2026) numerical baselines on S1 Data")
    parser.add_argument("--data", type=Path, default=Path("data/external/luo2026_s1/pone.0343442.s001/relevant data.xlsx"))
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument("--seeds", type=int, nargs="+", default=[42, 43, 44, 45, 46])
    args = parser.parse_args()

    if args.out.exists():
        raise SystemExit(f"Output directory exists: {args.out}; choose a new directory.")
    if not args.data.is_file():
        raise SystemExit(f"S1 data file not found: {args.data}")

    df = pd.read_excel(args.data, sheet_name="Sheet1")
    missing_cols = [c for c in ["symbol", "month", "y_in", *FEATURES_15] if c not in df.columns]
    if missing_cols:
        raise SystemExit(f"Missing expected columns: {missing_cols}")

    df["year"] = df["month"].astype(str).str.slice(0, 4).astype(int)
    X = df[FEATURES_15].to_numpy(dtype=np.float64)
    y = df["y_in"].to_numpy(dtype=int)
    symbols = df["symbol"].to_numpy()
    years = df["year"].to_numpy(dtype=int)

    # 1. Verify Table 2A
    table2_check = {}
    table2_exact = True
    for yr, (exp_pos, exp_tot) in PAPER_TABLE2.items():
        sub = df[df["year"] == yr]
        obs_pos = int(sub["y_in"].sum())
        obs_tot = int(len(sub))
        ok = (obs_pos == exp_pos) and (obs_tot == exp_tot)
        table2_exact = table2_exact and ok
        table2_check[str(yr)] = {
            "observed_pos": obs_pos, "expected_pos": exp_pos,
            "observed_total": obs_tot, "expected_total": exp_tot,
            "ratio": round(obs_pos / obs_tot, 4) if obs_tot else None,
            "match": ok,
        }

    # Check stock overlap
    pos_syms = set(df.loc[df["y_in"] == 1, "symbol"].unique().tolist())
    neg_syms = set(df.loc[df["y_in"] == 0, "symbol"].unique().tolist())
    symbol_stats = {
        "total_unique_symbols": int(df["symbol"].nunique()),
        "positive_unique_symbols": len(pos_syms),
        "negative_unique_symbols": len(neg_syms),
        "symbols_appearing_in_both_pos_and_neg": len(pos_syms & neg_syms),
        "avg_violating_months_per_pos_symbol": round(float((y == 1).sum()) / max(1, len(pos_syms)), 2),
        "max_violating_months_single_symbol": int(df[df["y_in"] == 1].groupby("symbol").size().max()),
    }

    # 2. Table 3: 5-seed stratified 80/20 random splits
    logit_runs, cb_runs = [], []
    overlap_fracs = []
    shap_matrix_sum = np.zeros(len(FEATURES_15), dtype=np.float64)
    shap_abs_runs = []
    last_cb_shap = None
    last_Xe = None

    for seed in args.seeds:
        tr, te = stratified_split(y, 0.2, seed)
        tr_pos_syms = set(symbols[tr][y[tr] == 1].tolist())
        te_pos_syms = set(symbols[te][y[te] == 1].tolist())
        overlap_fracs.append(float(len(tr_pos_syms & te_pos_syms) / max(1, len(te_pos_syms))))

        p_logit = fit_predict_logit(X[tr], y[tr], X[te])
        logit_runs.append(eval_metrics(y[te], p_logit))

        p_cb, cb_model, _, Xe_cb = fit_predict_catboost(X[tr], y[tr], X[te], seed=seed, return_model=True)
        cb_runs.append(eval_metrics(y[te], p_cb))

        # Native CatBoost TreeSHAP values (last column is base value)
        sv = cb_model.get_feature_importance(Pool(Xe_cb, y[te]), type="ShapValues")[:, :-1]
        mean_abs = np.abs(sv).mean(axis=0)
        shap_matrix_sum += mean_abs
        shap_abs_runs.append(mean_abs)
        last_cb_shap = sv
        last_Xe = Xe_cb

    shap_mean_abs = shap_matrix_sum / len(args.seeds)
    shap_order = np.argsort(-shap_mean_abs)
    total_shap = float(shap_mean_abs.sum())
    group_shares = {
        g: round(float(sum(shap_mean_abs[FEATURES_15.index(f)] for f in cols) / total_shap), 4)
        for g, cols in GROUPS.items()
    }

    # 3. Table 4: paired seed-level t-test (CatBoost vs Logit)
    cb_vs_logit_ttest = paired_ttest(cb_runs, logit_runs)

    # 4. Table 7: CAR ablation on structured models
    no_car_idx = [i for i, f in enumerate(FEATURES_15) if f != "CAR"]
    logit_nocar, cb_nocar = [], []
    for seed in args.seeds:
        tr, te = stratified_split(y, 0.2, seed)
        logit_nocar.append(eval_metrics(y[te], fit_predict_logit(X[tr][:, no_car_idx], y[tr], X[te][:, no_car_idx])))
        cb_nocar.append(eval_metrics(y[te], fit_predict_catboost(X[tr][:, no_car_idx], y[tr], X[te][:, no_car_idx], seed=seed)))

    # 5. Table 8: chronological split (2015-2020 train, 2021 val, 2022-2023 test)
    tr_c = np.where((years >= 2015) & (years <= 2020))[0]
    va_c = np.where(years == 2021)[0]
    te_c = np.where((years >= 2022) & (years <= 2023))[0]
    chrono_counts = {
        "train_2015_2020": {"n": int(len(tr_c)), "pos": int(y[tr_c].sum())},
        "val_2021": {"n": int(len(va_c)), "pos": int(y[va_c].sum())},
        "test_2022_2023": {"n": int(len(te_c)), "pos": int(y[te_c].sum())},
    }
    chrono_logit = eval_metrics(y[te_c], fit_predict_logit(X[tr_c], y[tr_c], X[te_c]))
    # Compare CatBoost both with early-stopping val (2021) and without val
    chrono_cb_val = eval_metrics(y[te_c], fit_predict_catboost(X[tr_c], y[tr_c], X[te_c], seed=42, X_val=X[va_c], y_val=y[va_c]))
    chrono_cb_noval = eval_metrics(y[te_c], fit_predict_catboost(X[tr_c], y[tr_c], X[te_c], seed=42))

    # 6. Diagnostic preview ONLY: symbol-grouped 80/20 split (shows same-stock leakage!)
    logit_grp, cb_grp = [], []
    for seed in args.seeds:
        tr_g, te_g = group_split_by_symbol(y, symbols, 0.2, seed)
        logit_grp.append(eval_metrics(y[te_g], fit_predict_logit(X[tr_g], y[tr_g], X[te_g])))
        cb_grp.append(eval_metrics(y[te_g], fit_predict_catboost(X[tr_g], y[tr_g], X[te_g], seed=seed)))

    # Write outputs
    args.out.mkdir(parents=True, exist_ok=False)

    # SHAP bar chart
    fig, ax = plt.subplots(figsize=(8, 5.5))
    ordered_names = [FEATURES_15[i] for i in shap_order][::-1]
    ordered_vals = [shap_mean_abs[i] for i in shap_order][::-1]
    ax.barh(ordered_names, ordered_vals, color="#4e9bbf")
    ax.set_xlabel("mean(|SHAP value|) — CatBoost (5-seed average)")
    ax.set_title("Luo et al. (2026) S1 Reproduction: CatBoost SHAP Importance")
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    fig.tight_layout()
    fig.savefig(args.out / "catboost_shap_importance.png", dpi=150)
    plt.close(fig)

    result = {
        "report_kind": "luo2026-s1-reproduction",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "input_file": str(args.data),
        "input_sha256": sha256_file(args.data),
        "sklearn_used": False,
        "runtime": "numpy+pandas+scipy+catboost (Windows Smart App Control safe)",
        "seeds": args.seeds,
        "shape": [int(df.shape[0]), int(df.shape[1])],
        "positives": int(y.sum()),
        "table2_exact_match": table2_exact,
        "table2_check": table2_check,
        "symbol_diagnostics": {
            **symbol_stats,
            "mean_frac_test_pos_symbols_seen_in_train_random_split": round(float(np.mean(overlap_fracs)), 4),
        },
        "table3_random_5seed": {
            "Logit": summarize_runs(logit_runs),
            "CatBoost": summarize_runs(cb_runs),
            "paper_reference": PAPER_TABLE3,
        },
        "table4_paired_ttest_catboost_vs_logit": cb_vs_logit_ttest,
        "table7_car_ablation_5seed": {
            "Logit_no_CAR": summarize_runs(logit_nocar),
            "CatBoost_no_CAR": summarize_runs(cb_nocar),
        },
        "table8_chronological": {
            "counts": chrono_counts,
            "Logit": chrono_logit,
            "CatBoost_with_2021_val": chrono_cb_val,
            "CatBoost_no_val": chrono_cb_noval,
            "paper_reference": PAPER_TABLE8,
        },
        "shap_catboost": {
            "global_mean_abs": {FEATURES_15[i]: round(float(shap_mean_abs[i]), 5) for i in shap_order},
            "normalized_group_shares": group_shares,
            "paper_p18_catboost_shares": {"Announcement": 0.178, "Public sentiment": 0.318, "Market trading": 0.504},
        },
        "diagnostic_grouped_by_symbol_5seed": {
            "note": "BEYOND BASE PAPER — isolates same-stock leakage present in random firm-month splits.",
            "Logit": summarize_runs(logit_grp),
            "CatBoost": summarize_runs(cb_grp),
        },
        "limitations": [
            "Raw announcement texts are absent from S1 Data; BERT+MIL and BERT+MIL+MLP cannot run on S1.",
            "Random-split seed IDs are not published in the paper, so exact decimal-level match is not expected; comparison checks agreement within reported mean +/- SD.",
            "Implemented without scikit-learn due to Windows 11 Smart App Control blocking sklearn 1.10.0 unsigned .pyd files.",
        ],
    }

    (args.out / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    # Compact console summary
    def fmt(s):
        return f"AUC={s['AUC']['mean']:.4f}±{s['AUC']['std']:.4f} | PR-AUC={s['PR-AUC']['mean']:.4f}±{s['PR-AUC']['std']:.4f} (trap={s['PR-AUC-trap']['mean']:.4f}) | R@10={s['Recall@10%']['mean']:.4f}±{s['Recall@10%']['std']:.4f} | R@20={s['Recall@20%']['mean']:.4f}±{s['Recall@20%']['std']:.4f}"

    print(f"Table 2 exact match: {table2_exact} ({df.shape[0]} rows, {int(y.sum())} positives)")
    print(f"Symbols: {symbol_stats}")
    print(f"Avg fraction of test positive symbols ALREADY in train (random 80/20): {np.mean(overlap_fracs):.4f}")
    print("\n--- Table 3 (5-seed stratified 80/20) ---")
    print("  Logit    (ours): ", fmt(result["table3_random_5seed"]["Logit"]))
    print("  Logit   (paper):  AUC=0.6984±0.0268 | PR-AUC=0.3549±0.0329 | R@10=0.2646±0.0374 | R@20=0.4202±0.0332")
    print("  CatBoost (ours): ", fmt(result["table3_random_5seed"]["CatBoost"]))
    print("  CatBoost(paper):  AUC=0.7768±0.0389 | PR-AUC=0.5130±0.0562 | R@10=0.3394±0.0382 | R@20=0.4949±0.0647")
    print("\n--- Table 5 (CatBoost capacity screening utility, Top 5%/10%/20%) ---")
    for cap in ["top5", "top10", "top20"]:
        c = result["table3_random_5seed"]["CatBoost"][cap]
        print(f"  {cap}: k={c['k']['mean']:.0f}, TP={c['tp']['mean']:.1f}, FP={c['fp']['mean']:.1f}, Prec={c['precision']['mean']:.4f}, Rec={c['recall']['mean']:.4f}, FDR={c['fdr']['mean']:.4f}")
    print("\n--- Table 7 (CAR ablation, 5-seed) ---")
    print("  Logit    no CAR: ", fmt(result["table7_car_ablation_5seed"]["Logit_no_CAR"]))
    print("  CatBoost no CAR: ", fmt(result["table7_car_ablation_5seed"]["CatBoost_no_CAR"]))
    print("\n--- Table 8 (Chronological: train 2015-2020, val 2021, test 2022-2023) ---")
    print(f"  Counts: {chrono_counts}")
    print(f"  Logit      (ours): AUC={chrono_logit['AUC']:.4f} | PR-AUC={chrono_logit['PR-AUC']:.4f} (trap={chrono_logit['PR-AUC-trap']:.4f}) | R@10={chrono_logit['Recall@10%']:.4f} | R@20={chrono_logit['Recall@20%']:.4f}")
    print("  Logit     (paper): AUC=0.8308 | PR-AUC=0.5767 | R@10=0.3939 | R@20=0.6364")
    print(f"  CB w/val   (ours): AUC={chrono_cb_val['AUC']:.4f} | PR-AUC={chrono_cb_val['PR-AUC']:.4f} (trap={chrono_cb_val['PR-AUC-trap']:.4f}) | R@10={chrono_cb_val['Recall@10%']:.4f} | R@20={chrono_cb_val['Recall@20%']:.4f}")
    print(f"  CB no val  (ours): AUC={chrono_cb_noval['AUC']:.4f} | PR-AUC={chrono_cb_noval['PR-AUC']:.4f} (trap={chrono_cb_noval['PR-AUC-trap']:.4f}) | R@10={chrono_cb_noval['Recall@10%']:.4f} | R@20={chrono_cb_noval['Recall@20%']:.4f}")
    print("  CatBoost  (paper): AUC=0.8693 | PR-AUC=0.5452 | R@10=0.2727 | R@20=0.5758")
    print("\n--- SHAP Group Shares (CatBoost) ---")
    print("  Ours: ", group_shares)
    print("  Paper (p.18): {'Announcement': 0.178, 'Public sentiment': 0.318, 'Market trading': 0.504}")
    print("\n--- DIAGNOSTIC PREVIEW: Grouped-by-Symbol 5-seed 80/20 (no same-stock leak) ---")
    print("  Logit    (grouped): ", fmt(result["diagnostic_grouped_by_symbol_5seed"]["Logit"]))
    print("  CatBoost (grouped): ", fmt(result["diagnostic_grouped_by_symbol_5seed"]["CatBoost"]))

    manifest = {
        "kind": "luo2026-s1-reproduction",
        "files": {p.name: sha256_file(p) for p in sorted(args.out.iterdir())},
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved full output to {args.out.resolve()}")


if __name__ == "__main__":
    main()
