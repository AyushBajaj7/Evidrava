# Phase 5 Novelty & Controlled Ablation Results (`expanded-v2`)

**Run folder:** `runs/india-phase5-ablations-01/` (local, gitignored)  
**Script:** [`scripts/run_phase5_ablations.py`](../scripts/run_phase5_ablations.py) · **Date:** `2026-12-23`  
**De-identified Colab bundle:** `data/derived/phase5_bundle/expanded-v2-deid.zip` (`547,596` bytes, gitignored)  
**Motivation:** Directly tests the three flaws diagnosed in [`docs/phase4-results-explained.md`](phase4-results-explained.md) — unbounded cumulative `CAR` (H1), boilerplate & ex-post exchange-query text noise (H2), and India-specific point-in-time structural signals (H3) — plus entity de-identification for Colab `FinBERT+MIL` (H4).

---

## 1. Announcement Hygiene & India Feature Distributions

| Statistic | Count | Share / Enrichment |
| :--- | ---: | :--- |
| Raw non-periodic announcements (`expanded-v2`) | `8,109` | `100.0%` |
| Boilerplate removed (`Trading Window`, `Reg 74(5)`/DP, newspaper pubs, book closure, etc.) | `2,451` | **`30.2%`** |
| Ex-post exchange queries removed (`Price movement`, `Spurt in Volume`, `unsolicited messages`, etc.) | `222` | `2.7%` |
| **Clean strictly ex-ante announcements kept (de-identified)** | **`5,436`** | **`67.0%`** (`1,714/2,340` firm–months) |
| `is_be_bz` (NSE `BE`/`BZ` surveillance series) | `54` pos / `169` ctrl | `13.8%` vs. `8.7%` (**`1.60×`** enriched in violations) |
| `series_downgrade_3m` (`EQ → BE/BZ` in last 3 months) | `40` pos / `119` ctrl | `10.3%` vs. `6.1%` (**`1.68×`** enriched in violations) |
| `exchange_query_cnt` (reactive exchange queries) | `53` pos / `169` ctrl | `0.136` vs. `0.087`/mo (**`1.57×`** enriched) |
| `gov_redflag_cnt` (ex-ante resignations, auditor changes, AGM cancel, etc.) | `38` pos / `233` ctrl | `0.097` vs. `0.119`/mo |
| `float_delta_qoq` non-null (`Δ public_val`) | `2,124 / 2,340` | `90.8%` coverage |

---

## 2. Controlled Ablation Table (`expanded-v2`: `2,340` Rows, `17` Positive ISINs)

| Experiment | Grp Logit AUC | Grp Logit PR-AUC | Grp Logit R@10% | Grp CB AUC | Grp CB PR-AUC | Chrono Logit AUC | Chrono Logit PR-AUC | Chrono Logit R@10% | Chrono CB AUC | Chrono CB PR-AUC | Chrono CB R@10% |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `base_9` (unbounded `CAR`) | **0.7338** | 0.3623 | 0.3124 | 0.6510 | 0.2690 | 0.6531 | 0.2077 | 0.0326 | 0.6484 | 0.2349 | 0.0978 |
| `H1_no_car_8` | 0.6362 | 0.2838 | 0.2313 | 0.6053 | 0.2246 | 0.6218 | 0.2558 | 0.2065 | 0.6245 | 0.2612 | 0.1413 |
| `H1_car_3m` | 0.6547 | 0.3120 | 0.2848 | 0.6286 | 0.2670 | 0.6064 | 0.2722 | 0.1957 | 0.6054 | 0.2698 | 0.1630 |
| `H1_car_6m` | 0.6916 | 0.3908 | 0.3303 | **0.6597** | 0.2991 | 0.5974 | 0.2890 | 0.2065 | 0.6022 | 0.2564 | 0.1413 |
| `H1_car_12m` | 0.6888 | 0.3828 | 0.3237 | 0.6458 | **0.3068** | 0.6402 | **0.3033** | **0.2174** | 0.5846 | 0.2571 | 0.1630 |
| `H2_clean_text_car6m` | 0.6897 | **0.3933** | **0.3416** | 0.6414 | 0.2856 | 0.5656 | 0.2781 | 0.1957 | 0.5570 | 0.2421 | 0.1739 |
| `H2_exante_text_car6m` | 0.6906 | 0.3919 | **0.3416** | 0.6400 | 0.2984 | 0.5671 | 0.2788 | 0.2065 | 0.5485 | 0.2334 | 0.1630 |
| `H3_exante_india_car6m` | 0.6715 | 0.3644 | 0.3146 | 0.6144 | 0.2431 | 0.5975 | 0.2994 | 0.2065 | 0.5979 | **0.2965** | **0.2500** |
| `H3_exante_india_unbounded_car` | 0.7186 | 0.3487 | 0.2714 | 0.6144 | 0.2288 | **0.6601** | 0.2446 | 0.1196 | **0.6673** | 0.2296 | 0.0978 |
| `H3_concurrent_with_queries_car6m` | 0.6664 | 0.3626 | 0.3069 | 0.6107 | 0.2434 | 0.6009 | 0.3010 | 0.1957 | 0.6059 | 0.2862 | 0.1848 |

*Random 80/20 metrics are stored in `runs/india-phase5-ablations-01/results.json`; main decisions above use zero-overlap Grouped-by-ISIN (5-seed) and forward Chronological `2021-01+`.*

---

## 3. Key Findings (What Improved & What Did Not)

1. **H1 — Bounded rolling `CAR` fixes top-of-queue screening collapse:**
   - Unbounded cumulative `CAR` (`base_9`) had higher ROC-AUC (`0.7338` grp / `0.6531` chrono), **yet terribly miscalibrated forward top-10% screening (`Chrono Logit R@10% = 0.0326`)**.
   - Replacing unbounded `CAR` with **`CAR_6m`** raises **Grouped `Logit` PR-AUC `0.3623 → 0.3908`**, **Grouped `CatBoost` PR-AUC `0.2690 → 0.2991`**, and **Chronological `Logit` PR-AUC `0.2077 → 0.2890` (`+39%`) / `R@10%` `0.0326 → 0.2065` (`6.3×`)**.
   - **`CAR_12m`** reaches the highest **Chronological `Logit` PR-AUC (`0.3033`, `+46%`)** and **`R@10%` (`0.2174`, `6.7×`)**.
2. **H2 — Removing boilerplate & ex-post exchange queries preserves or lifts zero-overlap precision:**
   - Filtering `2,451` boilerplate filings (`30.2%`) achieves the **highest zero-overlap `Logit` PR-AUC (`0.3933`) and `R@10%` (`0.3416`)**.
   - Additionally removing all `222` ex-post exchange-query filings (`H2_exante_text_car6m`) keeps **`0.3919` PR-AUC / `0.3416` `R@10%`** — showing screening quality does **not** depend on reactive `Price movement` / `Spurt in Volume` alerts.
3. **H3 — India-specific structural features boost forward chronological screening, but overfit tiny unseen-issuer folds:**
   - `is_be_bz` (`1.60×`) and `series_downgrade_3m` (`1.68×`) are clearly enriched in violating months.
   - `H3_exante_india_car6m` delivers the **best forward Chronological `CatBoost` PR-AUC (`0.2965`, `+26%` vs. `base_9`) and `R@10%` (`0.2500`, `2.6×` vs. `base_9`)**, and `H3_exante_india_unbounded_car` delivers the **best Chronological AUC (`0.6673` `CatBoost`, `0.6601` `Logit` — surpassing Colab's `BERT+MIL+MLP` `0.6553`)**.
   - **Honest tradeoff:** Under zero-overlap Grouped-by-ISIN with only `17` positive issuers, adding 4 extra sparse features hurts variance (`Logit` AUC `0.6906 → 0.6715`, `CatBoost` `0.6400 → 0.6144`). Keep the compact `H2_exante_text_car6m` model as the unseen-issuer baseline until more SEBI issuers are added.

---

## 4. Ready Next Test (H4 — Colab `FinBERT+MIL` on De-Identified Ex-Ante Text)

Run the existing [`notebooks/phase4_bert_mil_fusion.ipynb`](../notebooks/phase4_bert_mil_fusion.ipynb) on Google Colab T4 GPU uploading **`data/derived/phase5_bundle/expanded-v2-deid.zip`** (`547,596` bytes, `5,436` ex-ante `[COMPANY]`/`[TICKER]`-masked announcements) to test whether stripping boilerplate and company names lifts `BERT+MIL` above its Phase 4 `0.5122` unseen-issuer AUC.
