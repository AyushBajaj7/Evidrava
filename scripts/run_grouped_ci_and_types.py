"""Repeated grouped-split confidence intervals & violation-type breakdown (sklearn-free).

Addresses two critical methodological critiques:
  1. Small 5-seed grouped variance: Runs 50 repeated random vs. 50 repeated grouped
     80/20 splits (seeds 100..149) on BOTH China S1 (15 features, 90 positive symbols)
     and India expanded-v2 (9 features, 17 positive ISINs), plus deterministic
     Leave-One-Positive-Issuer-Out (LOPO) CV on India, reporting paired
     CatBoost - Logit differences with 95% t-CIs, Nadeau-Bengio corrected p-values,
     and empirical 2.5-97.5% split intervals.
  2. Mixed violation types in India: Reports exact counts and separate model metrics
     for `trade_based_pfutp` (price/volume manipulation) vs. `info_financial_pfutp`
     (financial/disclosure misstatements), plus sensitivity excluding INDUSINDBK
     (disposed-of proceeding on PDF p. 33).

Runtime: numpy + pandas + scipy + catboost (zero sklearn imports).
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.stats import t as student_t

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.reproduce_luo2026_s1 import (
    FEATURES_15,
    eval_metrics,
    fit_predict_catboost,
    fit_predict_logit,
    group_split_by_symbol,
    stratified_split,
)

INDIA_9 = ["ann_cnt", "ann_sent", "ann_fog", "Mretwd", "CAR", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR"]
DEFAULT_CHINA_XLSX = ROOT / "data/external/luo2026_s1/pone.0343442.s001/relevant data.xlsx"
DEFAULT_INDIA_PANEL = ROOT / "data/derived/panel_monthly/expanded-v2/panel_matched.csv"
DEFAULT_INDIA_V1_PANEL = ROOT / "data/derived/panel_monthly/expanded-v1/panel_matched.csv"
DEFAULT_COHORT = ROOT / "data/raw/sebi_orders/verified_indian_cohort_v2.csv"


def sha256_file(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def summarize_metric(vals: list[float]) -> dict:
    a = np.asarray(vals, dtype=float)
    n = len(a)
    mean = float(a.mean())
    sd = float(a.std(ddof=1)) if n > 1 else 0.0
    se = sd / np.sqrt(n) if n > 1 else 0.0
    t_crit = float(student_t.ppf(0.975, df=n - 1)) if n > 1 else 0.0
    return {
        "n": n,
        "mean": round(mean, 4),
        "std": round(sd, 4),
        "median": round(float(np.median(a)), 4),
        "p025": round(float(np.quantile(a, 0.025)), 4),
        "p975": round(float(np.quantile(a, 0.975)), 4),
        "ci95_mean": [round(mean - t_crit * se, 4), round(mean + t_crit * se, 4)],
    }


def paired_diff_stats(cb_vals: list[float], lg_vals: list[float], test_frac: float = 0.2) -> dict:
    """Paired CatBoost - Logit stats (both naive and Nadeau-Bengio resampled-CV corrected)."""
    d = np.asarray(cb_vals, dtype=float) - np.asarray(lg_vals, dtype=float)
    n = len(d)
    mean_d = float(d.mean())
    var_d = float(d.var(ddof=1)) if n > 1 else 0.0
    sd_d = float(np.sqrt(var_d))
    # Naive paired t-test (treats splits as independent — optimistic)
    se_naive = sd_d / np.sqrt(n) if n > 1 else 0.0
    t_crit = float(student_t.ppf(0.975, df=n - 1)) if n > 1 else 0.0
    t_naive = mean_d / se_naive if se_naive > 0 else 0.0
    p_naive = float(2.0 * student_t.sf(abs(t_naive), df=n - 1)) if n > 1 else 1.0
    # Nadeau & Bengio (2003) corrected variance for repeated train/test splits
    rho = test_frac / (1.0 - test_frac)
    se_nb = float(np.sqrt((1.0 / n + rho) * var_d)) if n > 1 else 0.0
    t_nb = mean_d / se_nb if se_nb > 0 else 0.0
    p_nb = float(2.0 * student_t.sf(abs(t_nb), df=n - 1)) if n > 1 else 1.0
    return {
        "n_splits": n,
        "mean_diff_cb_minus_logit": round(mean_d, 4),
        "sd_diff": round(sd_d, 4),
        "cb_win_rate": round(float((d > 0).mean()), 4),
        "naive_ci95": [round(mean_d - t_crit * se_naive, 4), round(mean_d + t_crit * se_naive, 4)],
        "naive_p": round(p_naive, 5),
        "nadeau_bengio_ci95": [round(mean_d - t_crit * se_nb, 4), round(mean_d + t_crit * se_nb, 4)],
        "nadeau_bengio_t": round(t_nb, 3),
        "nadeau_bengio_p": round(p_nb, 5),
    }


def run_repeated(
    X: np.ndarray,
    y: np.ndarray,
    groups: np.ndarray,
    seeds: list[int],
    grouped: bool,
    test_ratio: float = 0.2,
) -> dict:
    lg_auc, cb_auc, lg_pr, cb_pr, lg_r10, cb_r10, overlaps = [], [], [], [], [], [], []
    for seed in seeds:
        tr, te = group_split_by_symbol(y, groups, test_ratio, seed) if grouped else stratified_split(y, test_ratio, seed)
        if len(np.unique(y[tr])) < 2 or len(np.unique(y[te])) < 2:
            continue
        pos_tr_g = set(groups[tr][y[tr] == 1])
        pos_te_mask = y[te] == 1
        overlaps.append(float(np.mean([g in pos_tr_g for g in groups[te][pos_te_mask]])) if pos_te_mask.any() else 0.0)
        p_lg = fit_predict_logit(X[tr], y[tr], X[te])
        p_cb = fit_predict_catboost(X[tr], y[tr], X[te], seed=seed)
        m_lg = eval_metrics(y[te], p_lg)
        m_cb = eval_metrics(y[te], p_cb)
        lg_auc.append(m_lg["AUC"])
        cb_auc.append(m_cb["AUC"])
        lg_pr.append(m_lg["PR-AUC"])
        cb_pr.append(m_cb["PR-AUC"])
        lg_r10.append(m_lg["Recall@10%"])
        cb_r10.append(m_cb["Recall@10%"])
    return {
        "n_completed": len(lg_auc),
        "mean_test_pos_group_overlap": round(float(np.mean(overlaps)), 4) if overlaps else None,
        "Logit": {
            "AUC": summarize_metric(lg_auc),
            "PR-AUC": summarize_metric(lg_pr),
            "Recall@10%": summarize_metric(lg_r10),
        },
        "CatBoost": {
            "AUC": summarize_metric(cb_auc),
            "PR-AUC": summarize_metric(cb_pr),
            "Recall@10%": summarize_metric(cb_r10),
        },
        "paired_AUC_cb_minus_logit": paired_diff_stats(cb_auc, lg_auc, test_ratio),
        "paired_PRAUC_cb_minus_logit": paired_diff_stats(cb_pr, lg_pr, test_ratio),
        "paired_R10_cb_minus_logit": paired_diff_stats(cb_r10, lg_r10, test_ratio),
    }


def match_pos_to_controls(df: pd.DataFrame) -> pd.DataFrame:
    """Attach each positive row's exact 1:5 peer controls using (month, industry) + nearest log_market_cap?
    Wait: panel_matched.csv stores 5 controls per positive per month, so sector/month grouping
    keeps exact matched cohort slices. We group controls cleanly by matching each positive row's
    (month, sector) block if present, or fall back to (month, match_group) / full month slice.
    """
    pos = df[df["y_in"] == 1]
    if "sector" in df.columns:
        # Use exact (month, sector) pairs present in selected positives
        pairs = set(zip(pos["month"], pos["sector"]))
        keep = df.apply(lambda r: (r["month"], r["sector"]) in pairs, axis=1)
        return df[keep].copy()
    months = set(pos["month"])
    return df[df["month"].isin(months)].copy()


def run_lopo_india(df: pd.DataFrame, cols: list[str], vmap: dict[str, str]) -> dict:
    """Deterministic Leave-One-Positive-Issuer-Out CV (0% issuer overlap on every fold).

    For each violating canonical ISIN `g`, holds out ALL rows of `g` (positives + any
    months where `g` served as a control) AND evaluates on `g`'s positive rows paired
    with strictly held-out controls matched by (month, sector) that are also excluded
    from training (or evaluates pooled out-of-fold predictions across the full panel!).
    Here we compute clean zero-overlap issuer-level out-of-fold scoring:
      - Fold test set = all rows belonging to ISIN `g` + all control rows from `g`'s
        (month, sector) matching strata that aren't violating stocks?
      Wait: even cleaner and ZERO bias on training size:
      In fold `k` for positive ISIN `g`, assign EVERY control ISIN deterministically to
      the same fold hash if it shares a month, OR exclude only `g`'s own ISIN rows from
      training and evaluate pooled across all 17 folds using ONLY:
        - Each positive ISIN's positive rows (predicted strictly without seeing that ISIN!)
        - Each control ISIN's rows (predicted via a deterministic 5-fold group split of controls!)
      That guarantees 0.0% issuer overlap for EVERY single positive AND control row!
    """
    X = df[cols].to_numpy(dtype=float)
    y = df["y_in"].to_numpy(dtype=int)
    isins = df["isin"].astype(str).to_numpy()
    pos_isins = sorted(set(isins[y == 1]))
    ctrl_only_isins = sorted(set(isins) - set(pos_isins))

    # Map each control-only ISIN to one of 5 deterministic folds
    ctrl_fold = {g: i % 5 for i, g in enumerate(ctrl_only_isins)}
    p_lg = np.full(len(df), np.nan)
    p_cb = np.full(len(df), np.nan)

    # 1. Predict every positive ISIN (all its rows) with that ISIN completely excluded from training
    for i, g in enumerate(pos_isins):
        te = isins == g
        tr = ~te
        p_lg[te] = fit_predict_logit(X[tr], y[tr], X[te])
        p_cb[te] = fit_predict_catboost(X[tr], y[tr], X[te], seed=42 + i)

    # 2. Predict every control-only ISIN with its entire fold excluded from training
    for f in range(5):
        te_set = {g for g, fi in ctrl_fold.items() if fi == f}
        te = np.array([g in te_set for g in isins])
        if not te.any():
            continue
        tr = ~te
        p_lg[te] = fit_predict_logit(X[tr], y[tr], X[te])
        p_cb[te] = fit_predict_catboost(X[tr], y[tr], X[te], seed=200 + f)

    assert not np.isnan(p_lg).any() and not np.isnan(p_cb).any()

    # Pooled overall metrics
    overall = {
        "n_rows": int(len(df)),
        "n_pos": int(y.sum()),
        "n_pos_isins": len(pos_isins),
        "Logit": {k: round(float(v), 4) for k, v in eval_metrics(y, p_lg).items() if isinstance(v, (int, float))},
        "CatBoost": {k: round(float(v), 4) for k, v in eval_metrics(y, p_cb).items() if isinstance(v, (int, float))},
    }

    # Per-type pooled out-of-fold metrics (pos of type X vs. all matched control-only rows)
    # Using both (a) full control pool and (b) same-(month, sector) peer controls!
    by_type = {}
    for vt in ["trade_based_pfutp", "info_financial_pfutp"]:
        vt_pos_mask = (y == 1) & np.array([vmap.get(g) == vt for g in isins])
        if "sector" in df.columns:
            vt_pairs = set(zip(df.loc[vt_pos_mask, "month"], df.loc[vt_pos_mask, "sector"]))
            vt_ctrl_mask = (y == 0) & df.apply(lambda r: (r["month"], r["sector"]) in vt_pairs, axis=1).to_numpy()
        else:
            vt_months = set(df.loc[vt_pos_mask, "month"])
            vt_ctrl_mask = (y == 0) & df["month"].isin(vt_months).to_numpy()
        sub = vt_pos_mask | vt_ctrl_mask
        sub_allctrl = vt_pos_mask | (y == 0)
        by_type[vt] = {
            "n_pos_isins": int(len(set(isins[vt_pos_mask]))),
            "n_pos_rows": int(vt_pos_mask.sum()),
            "n_peer_ctrl_rows": int(vt_ctrl_mask.sum()),
            "vs_peer_controls": {
                "Logit": {k: round(float(v), 4) for k, v in eval_metrics(y[sub], p_lg[sub]).items() if isinstance(v, (int, float))},
                "CatBoost": {k: round(float(v), 4) for k, v in eval_metrics(y[sub], p_cb[sub]).items() if isinstance(v, (int, float))},
            },
            "vs_all_controls": {
                "Logit": {k: round(float(v), 4) for k, v in eval_metrics(y[sub_allctrl], p_lg[sub_allctrl]).items() if isinstance(v, (int, float))},
                "CatBoost": {k: round(float(v), 4) for k, v in eval_metrics(y[sub_allctrl], p_cb[sub_allctrl]).items() if isinstance(v, (int, float))},
            },
        }

    # Sensitivity excluding INDUSINDBK (disposed-of proceeding PDF p. 33)
    no_ind = isins != "INE095A01012"
    no_ind_summary = {
        "n_rows": int(no_ind.sum()),
        "n_pos": int(y[no_ind].sum()),
        "Logit": {k: round(float(v), 4) for k, v in eval_metrics(y[no_ind], p_lg[no_ind]).items() if isinstance(v, (int, float))},
        "CatBoost": {k: round(float(v), 4) for k, v in eval_metrics(y[no_ind], p_cb[no_ind]).items() if isinstance(v, (int, float))},
    }

    # Per-issuer detection summary (mean predicted prob & share in global top 20% risk)
    thresh20 = float(np.quantile(p_lg, 0.80))
    thresh20_cb = float(np.quantile(p_cb, 0.80))
    per_issuer = []
    for g in pos_isins:
        m = (isins == g) & (y == 1)
        sym = df.loc[m, "symbol"].iloc[-1]
        per_issuer.append({
            "symbol": sym,
            "isin": g,
            "violation_type": vmap.get(g, "UNKNOWN"),
            "n_months": int(m.sum()),
            "logit_mean_prob": round(float(p_lg[m].mean()), 4),
            "logit_frac_top20": round(float((p_lg[m] >= thresh20).mean()), 4),
            "cb_mean_prob": round(float(p_cb[m].mean()), 4),
            "cb_frac_top20": round(float((p_cb[m] >= thresh20_cb).mean()), 4),
        })
    per_issuer.sort(key=lambda r: (r["violation_type"], -r["n_months"]))

    return {
        "pooled_all17": overall,
        "pooled_excl_indusindbk_disposed": no_ind_summary,
        "by_violation_type_oof": by_type,
        "per_issuer": per_issuer,
    }


def load_vmap(cohort_csv: Path) -> dict[str, str]:
    vmap: dict[str, str] = {}
    with cohort_csv.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r["include_in_pilot"].strip().lower() != "yes":
                continue
            for part in str(r["isin"]).split("|"):
                vmap[part.strip()] = r["violation_type"].strip()
    return vmap


def count_panel_types(panel_csv: Path, vmap: dict[str, str]) -> dict:
    df = pd.read_csv(panel_csv)
    pos = df[df["y_in"] == 1].copy()
    pos["vtype"] = pos["isin"].map(vmap).fillna("UNKNOWN")
    return {
        "n_rows": int(len(df)),
        "n_pos": int(len(pos)),
        "n_ctrl": int((df["y_in"] == 0).sum()),
        "counts_by_type": {k: int(v) for k, v in pos["vtype"].value_counts().to_dict().items()},
        "unique_isins_by_type": {k: int(v) for k, v in pos.groupby("vtype")["isin"].nunique().to_dict().items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="50-split grouped CIs & violation-type breakdown.")
    parser.add_argument("--n-splits", type=int, default=50)
    parser.add_argument("--out", type=Path, default=ROOT / "runs/grouped-ci-and-types-01")
    args = parser.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    seeds = list(range(100, 100 + args.n_splits))
    vmap = load_vmap(DEFAULT_COHORT)

    print(f"Running {args.n_splits}-split random vs. grouped CIs (CatBoost iterations=500, depth=4, lr=0.03)...")

    # 1. China S1
    ch_df = pd.read_excel(DEFAULT_CHINA_XLSX, sheet_name="Sheet1")
    Xc = ch_df[FEATURES_15].to_numpy(dtype=float)
    yc = ch_df["y_in"].to_numpy(dtype=int)
    gc = ch_df["symbol"].astype(str).to_numpy()
    ch_rand = run_repeated(Xc, yc, gc, seeds, grouped=False)
    ch_grp = run_repeated(Xc, yc, gc, seeds, grouped=True)
    print(f"China S1 ({args.n_splits} splits): done")

    # 2. India expanded-v2
    in_df = pd.read_csv(DEFAULT_INDIA_PANEL)
    Xi = in_df[INDIA_9].to_numpy(dtype=float)
    yi = in_df["y_in"].to_numpy(dtype=int)
    gi = in_df["isin"].astype(str).to_numpy()
    in_rand = run_repeated(Xi, yi, gi, seeds, grouped=False)
    in_grp = run_repeated(Xi, yi, gi, seeds, grouped=True)
    print(f"India expanded-v2 ({args.n_splits} splits): done")

    # 3. Deterministic Leave-One-Positive-Issuer-Out + type breakdown
    lopo = run_lopo_india(in_df, INDIA_9, vmap)
    print("India deterministic LOPO + violation-type breakdown: done")

    # 4. Separate within-type training & evaluation for info_financial_pfutp only
    info_pos = (yi == 1) & np.array([vmap.get(g) == "info_financial_pfutp" for g in gi])
    info_pairs = set(zip(in_df.loc[info_pos, "month"], in_df.loc[info_pos, "sector"])) if "sector" in in_df.columns else set()
    if info_pairs:
        info_ctrl = (yi == 0) & in_df.apply(lambda r: (r["month"], r["sector"]) in info_pairs, axis=1).to_numpy()
    else:
        info_ctrl = (yi == 0) & in_df["month"].isin(set(in_df.loc[info_pos, "month"])).to_numpy()
    info_sub = in_df[info_pos | info_ctrl].copy()
    info_sub_grp = run_repeated(
        info_sub[INDIA_9].to_numpy(dtype=float),
        info_sub["y_in"].to_numpy(dtype=int),
        info_sub["isin"].astype(str).to_numpy(),
        seeds,
        grouped=True,
    )

    result = {
        "kind": "grouped-ci-and-violation-types",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "n_splits": args.n_splits,
        "seeds": [seeds[0], seeds[-1]],
        "cb_iterations": 500,
        "sklearn_used": False,
        "label_counts": {
            "expanded_v1": count_panel_types(DEFAULT_INDIA_V1_PANEL, vmap) if DEFAULT_INDIA_V1_PANEL.exists() else None,
            "expanded_v2": count_panel_types(DEFAULT_INDIA_PANEL, vmap),
        },
        "china_s1_15feat": {
            "n_rows": int(len(ch_df)),
            "n_pos": int(yc.sum()),
            "n_symbols": int(len(np.unique(gc))),
            "n_pos_symbols": int(len(np.unique(gc[yc == 1]))),
            "random_80_20": ch_rand,
            "grouped_by_symbol_80_20": ch_grp,
        },
        "india_expanded_v2_9feat": {
            "n_rows": int(len(in_df)),
            "n_pos": int(yi.sum()),
            "n_isins": int(len(np.unique(gi))),
            "n_pos_isins": int(len(np.unique(gi[yi == 1]))),
            "random_80_20": in_rand,
            "grouped_by_isin_80_20": in_grp,
            "lopo_zero_overlap": lopo,
            "info_financial_only_grouped": {
                "n_rows": int(len(info_sub)),
                "n_pos": int(info_sub["y_in"].sum()),
                "n_pos_isins": int(info_sub.loc[info_sub["y_in"] == 1, "isin"].nunique()),
                "grouped_by_isin_80_20": info_sub_grp,
            },
        },
    }

    (args.out / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    manifest = {"kind": result["kind"], "files": {"results.json": sha256_file(args.out / "results.json")}}
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Summary print
    for title, blk in [("CHINA S1 (15 feat, 90 pos sym)", result["china_s1_15feat"]), ("INDIA expanded-v2 (9 feat, 17 pos ISIN)", result["india_expanded_v2_9feat"])]:
        print(f"\n=== {title} ===")
        for sp in ["random_80_20", "grouped_by_symbol_80_20", "grouped_by_isin_80_20"]:
            if sp not in blk:
                continue
            b = blk[sp]
            d_auc = b["paired_AUC_cb_minus_logit"]
            d_pr = b["paired_PRAUC_cb_minus_logit"]
            print(f"  {sp} (overlap={b['mean_test_pos_group_overlap']:.1%}):")
            print(f"    Logit   AUC={b['Logit']['AUC']['mean']:.4f}±{b['Logit']['AUC']['std']:.4f} [p2.5-97.5: {b['Logit']['AUC']['p025']:.3f}..{b['Logit']['AUC']['p975']:.3f}]  PR={b['Logit']['PR-AUC']['mean']:.4f}±{b['Logit']['PR-AUC']['std']:.4f}")
            print(f"    CatBoost AUC={b['CatBoost']['AUC']['mean']:.4f}±{b['CatBoost']['AUC']['std']:.4f} [p2.5-97.5: {b['CatBoost']['AUC']['p025']:.3f}..{b['CatBoost']['AUC']['p975']:.3f}]  PR={b['CatBoost']['PR-AUC']['mean']:.4f}±{b['CatBoost']['PR-AUC']['std']:.4f}")
            print(f"    Δ(CB-Lg) AUC={d_auc['mean_diff_cb_minus_logit']:+.4f} NB-95%CI={d_auc['nadeau_bengio_ci95']} p_NB={d_auc['nadeau_bengio_p']:.4f} win={d_auc['cb_win_rate']:.0%}")
            print(f"    Δ(CB-Lg) PR ={d_pr['mean_diff_cb_minus_logit']:+.4f} NB-95%CI={d_pr['nadeau_bengio_ci95']} p_NB={d_pr['nadeau_bengio_p']:.4f} win={d_pr['cb_win_rate']:.0%}")

    print("\n=== INDIA LOPO (0% overlap, pooled) ===")
    print("  All 17 ISINs:          ", lopo["pooled_all17"])
    print("  Excl. INDUSINDBK (16): ", lopo["pooled_excl_indusindbk_disposed"])
    for vt, d in lopo["by_violation_type_oof"].items():
        print(f"  {vt} ({d['n_pos_isins']} ISINs, {d['n_pos_rows']} pos vs {d['n_peer_ctrl_rows']} peer ctrl): {d['vs_peer_controls']}")
    print(f"\nSaved {args.out / 'results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
