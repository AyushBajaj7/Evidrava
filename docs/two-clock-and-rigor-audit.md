# Two-Clock Label-Availability Test, 50-Split Grouped CIs & Violation-Type Audit

**Date:** `2026-12-25`  
**Runs (tracked in Git):** [`runs/india-two-clock-01/results.json`](../runs/india-two-clock-01/results.json) · [`runs/grouped-ci-and-types-01/results.json`](../runs/grouped-ci-and-types-01/results.json)  
**Scripts:** [`scripts/run_two_clock_experiment.py`](../scripts/run_two_clock_experiment.py) · [`scripts/run_grouped_ci_and_types.py`](../scripts/run_grouped_ci_and_types.py) · [`scripts/download_base_paper_data.py`](../scripts/download_base_paper_data.py)  
**Verified cohort:** [`data/raw/sebi_orders/verified_indian_cohort_v2.csv`](../data/raw/sebi_orders/verified_indian_cohort_v2.csv)  
**Protocol status:** `DRAFT` / `NOT_EVALUATED`

> **Scope & wording:** Our Indian pipeline (`expanded-v2`: `2,340` rows, `9` of `15` features, **no** Eastmoney Guba retail-forum features, and **short NSE/BSE announcement summaries** instead of full Chinese filing bodies) is an **adaptation** of Luo et al. (*PLOS One*, Aug 2026), **not** a full faithful replication. "Reproduction" applies only to running the numerical models on China's released S1 Excel table (`relevant data.xlsx`, `SHA-256: 4ed0074e...29547`).

---

## 1. Two Structural Evaluation Flaws Identified in Luo et al. (2026)

1. **Issuer memorization in random firm–month splits:** Over `50` stratified random 80/20 splits of China S1, **`94.1%`** of positive test firm–months belong to companies that already appear as positive in training (5-seed `42..46`: `90.4%`). In India `expanded-v2`, overlap is **`99.9%`**.
2. **Retrospective label leakage in Table 8 ("temporal" split):** Luo et al. (pp. 4–5) build all positive labels from **CSRC administrative penalty announcements disclosed during `2022–2024`**, yet Table 8 trains on **`2015–2020`** firm–months. At the end of `2020`, **`0.0%` (`0 / 416`)** of those training labels were publicly known.

---

## 2. Fifty-Split Grouped CIs: "CatBoost Loses Its Advantage"

Previous 5-seed snapshots (`seeds = 42..46`) overstated the gap on China (`0.6418` vs. `0.6495`) and showed wide variance on India (`±0.17`). Running **`50` repeated 80/20 splits** (`seeds = 100..149`, exact hyperparameters `iterations=500, depth=4, lr=0.03`) with **Nadeau–Bengio (2003) resampled-CV corrected 95% CIs** fixes that:

### A. China S1 (`2,943` rows, `496` pos, `90` pos symbols, `15` features)

| Split (Overlap) | Logit AUC `[p2.5–97.5]` | CatBoost AUC `[p2.5–97.5]` | Δ(CB − Lg) AUC, NB 95% CI (`p_NB`, win%) | Logit PR-AUC | CatBoost PR-AUC | Δ(CB − Lg) PR-AUC, NB 95% CI (`p_NB`, win%) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Random 80/20** (`94.1%`) | `0.6903 ± 0.0217` `[0.647..0.743]` | **`0.7888 ± 0.0182`** `[0.760..0.822]` | **`+0.0986`** `[+0.076, +0.122]` (`<0.0001`, `100%`) | `0.3641 ± 0.0313` | **`0.5167 ± 0.0375`** | **`+0.1526`** `[+0.114, +0.192]` (`<0.0001`, `100%`) |
| **Grouped-by-Symbol** (`0.0%`) | `0.6514 ± 0.0965` `[0.497..0.797]` | `0.6635 ± 0.0717` `[0.539..0.810]` | **`+0.0121`** `[−0.056, +0.080]` (`0.7214`, `64%`) | `0.3117 ± 0.1666` | `0.3144 ± 0.1362` | **`+0.0027`** `[−0.077, +0.083]` (`0.9469`, `64%`) |

**Honest takeaway on China:** CatBoost does **not** fall below Logit on China when evaluated properly — it **loses its advantage**. Its `+0.099` AUC / `+0.153` PR-AUC random-split lead (`p_NB < 0.0001`, `100%` win rate) collapses into a **statistical tie** (`+0.012` AUC, `p_NB = 0.72`; `+0.003` PR-AUC, `p_NB = 0.95`).

### B. India `expanded-v2` (`2,340` rows, `390` pos, `17` pos ISINs, `9` features)

| Split (Overlap) | Logit AUC `[p2.5–97.5]` | CatBoost AUC `[p2.5–97.5]` | Δ(CB − Lg) AUC, NB 95% CI (`p_NB`, win%) | Logit PR-AUC | CatBoost PR-AUC | Δ(CB − Lg) PR-AUC, NB 95% CI (`p_NB`, win%) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Random 80/20** (`99.9%`) | `0.7432 ± 0.0250` `[0.700..0.787]` | **`0.8060 ± 0.0181`** `[0.772..0.836]` | **`+0.0627`** `[+0.044, +0.082]` (`<0.0001`, `100%`) | `0.3529 ± 0.0352` | **`0.4794 ± 0.0465`** | **`+0.1264`** `[+0.084, +0.169]` (`<0.0001`, `98%`) |
| **Grouped-by-ISIN** (`0.0%`) | **`0.6403 ± 0.1601`** `[0.285..0.838]` | `0.5426 ± 0.1304` `[0.248..0.728]` | **`−0.0977`** `[−0.195, −0.0001]` (`0.0498`, `20%`) | **`0.2570 ± 0.1390`** | `0.1897 ± 0.0810` | **`−0.0673`** `[−0.149, +0.015]` (`0.1053`, `24%`) |

*Note on the earlier 5-seed snapshot (`42..46`):* Those 5 seeds happened to be an unusually favorable draw for India grouped CV (`0.734 / 0.651` AUC vs. the 50-split mean `0.640 / 0.543` AUC). Because only `17` violating issuers exist, each 20% grouped test fold contains `3–4` issuers, giving wide empirical 95% intervals (`0.285–0.838`).

---

## 3. Indian Label Composition & Separate Violation-Type Results

A reviewer can legitimately reject calling an undifferentiated dataset "manipulation detection" when most positive months are financial/disclosure misstatements rather than trade-based manipulation.

### A. Exact Composition

| Panel | Total Rows | Controls | `info_financial_pfutp` (Disclosure/Financial) | `trade_based_pfutp` (Price/Volume) |
| :--- | ---: | ---: | ---: | ---: |
| `expanded-v1` (`2015-07..2021-04`) | `1,878` | `1,565` | **`248` (`79.2%`)** across `11` ISINs | `65` (`20.8%`) across `4` ISINs |
| `expanded-v2` (`2015-07..2023-03`) | `2,340` | `1,950` | **`305` (`78.2%`)** across `11` ISINs | `85` (`21.8%`) across `6` ISINs |

**PDF-audit disclosure (`INDUSINDBK`, `NSE-ORD-015`):** Re-reading page 33 of the signed order (`2022-10-31`) showed the adjudication proceedings against journalist Ms. Ishita Guha were **disposed of**. It accounts for `1` row (`2019-04`); excluding it leaves deterministic LOPO unchanged (`Logit 0.6856 → 0.6872`, `CatBoost 0.5535 → 0.5542`). It should be formally excluded in `expanded-v3`.

### B. Deterministic Leave-One-Positive-Issuer-Out (0.0% Overlap, Pooled)

Each violating ISIN is scored with **all** its rows excluded from training; control-only ISINs are scored via a deterministic 5-fold issuer split (`0.0%` overlap on both positives and controls).

| Subset (vs. same-`(month, sector)` peer controls) | Pos ISINs / Months | Peer Ctrls | Logit AUC | Logit PR-AUC | Logit R@10% | Logit R@20% | CatBoost AUC | CatBoost PR-AUC | CatBoost R@10% | CatBoost R@20% |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **All `expanded-v2`** | `17 / 390` | `1,950` | **`0.6856`** | `0.2756` | `18.7%` | `38.2%` | `0.5535` | `0.1893` | `10.3%` | `22.6%` |
| Excl. `INDUSINDBK` (disposed of) | `16 / 389` | `1,950` | **`0.6872`** | `0.2759` | `18.8%` | `38.3%` | `0.5542` | `0.1892` | `10.3%` | `22.6%` |
| **`trade_based_pfutp` only** | `6 / 85` | `1,225` | **`0.6330`** | `0.0997` | `17.6%` | `38.8%` | `0.4800` | `0.0826` | `12.9%` | `22.4%` |
| **`info_financial_pfutp` only** | `11 / 305` | `1,950` | **`0.6994`** | `0.2411` | `20.7%` | `40.7%` | `0.5698` | `0.1558` | `10.2%` | `22.6%` |

*Within-type grouped 50-split check (`info_financial_pfutp` only, `11` ISINs, `n = 2,255`):* `Logit` AUC `0.6957 ± 0.1337` vs. `CatBoost` `0.6049 ± 0.1258` (`Δ = −0.0908`, NB 95% CI `[−0.200, +0.018]`, `p_NB = 0.1004`).

**Read this honestly:** Detection is **weaker on trade-based manipulation (`0.633` Logit / `0.480` CatBoost AUC)** than on financial/disclosure violations (`0.699` / `0.570` AUC). On unseen trade-based cases, CatBoost performs at random chance.

### C. Ready-to-Audit Trade-Based PFUTP Expansion Queue (for `expanded-v3`)

Scanning our cached SEBI listings (`ao-trading-activities-2020-2026`, `wtm-all-*`, `scrip-*`) and probing official SEBI PDFs identified candidate trade-based orders for manual verification before building `expanded-v3`:
- `VIKASECO` (`INE806A01020`, NSE since `2011-12-12`) — AO dated `2023-07-27`, IP `2021-03-01` to `2021-10-12` (needs final disposition check on PDF before inclusion).
- `DEN` (`INE947J01015`, NSE since `2009-11-24`) — AO dated `2024-06-28`, `pen=True` (needs exact IP extraction).
- `COSYN / TERASOFT` (`TERASOFT`: `INE482B01010`, NSE since `2016-12-29`) — AO dated `2023-05-31`, `pfutp=True, pen=True` (note earlier `NSE-ORD-013` was pre-NSE-listing `2016-03..2016-05`; verify whether `2023-05-31` covers post-`2016-12` months!).
- `SWANENERGY` (now `SWANCORP`, `INE665A01038`) — AO dated `2022-04-27`, `pfutp=True` (timed out on probe; retry PDF fetch).
- `SECURCRED` (`2024-06-13` interim, `2025-09-03` final) — verify NSE Emerge/Mainboard Bhavcopy presence.

---

## 4. Two-Clock Point-in-Time Label-Availability Experiment (India `expanded-v2`)

Every one of the `19` included SEBI order dates in `verified_indian_cohort_v2.csv` was **verified directly against the signed PDF signature block** on `2026-12-25` (all `19/19` matched `listing_date` exactly).

### A. How Many Labels Were Actually Public at Each Cutoff?

| Cutoff `T` | Public ISINs (`/ 17`) | Trade / Info Public | Pre-`T` Labels Public / Eventual | Share Public | China S1 Parallel |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **`2020-12-31`** | **`0 / 17`** | `0 / 0` | **`0 / 298`** | **`0.0%`** | **`0.0%`** (CSRC orders issued `2022–2024`) |
| `2021-12-31` | `1 / 17` | `1 / 0` | `22 / 347` | `6.3%` | — |
| `2022-06-30` | `3 / 17` | `2 / 1` | `71 / 371` | `19.1%` | — |
| `2022-12-31` | `6 / 17` | `2 / 4` | `157 / 384` | `40.9%` | — |
| `2023-03-31` | `7 / 17` | `2 / 5` | `161 / 390` | `41.3%` | — |
| `2023-12-31` | `10 / 17` | `4 / 6` | `229 / 390` | `58.7%` | — |
| `2024-12-31` | `12 / 17` | `4 / 8` | `253 / 390` | `64.9%` | — |
| `2025-06-30` | `14 / 17` | `4 / 10` | `334 / 390` | `85.6%` | — |
| `2026-12-31` | `17 / 17` | `6 / 11` | `390 / 390` | `100.0%` | — |

### B. Calendar-Forward Two-Clock (`train month <= T`, `test month > T`, `base_9`)

| Cutoff `T` (pub / hidden / test pos) | Hindsight Logit / CB AUC | Two-Clock `censored` Logit / CB AUC | Two-Clock `realtime_neg` Logit / CB AUC |
| :--- | ---: | ---: | ---: |
| **`2020-12-31`** (`0` / `298` / `92`) | `0.6531` / `0.6484` | **IMPOSSIBLE (`0` pos)** | **IMPOSSIBLE (`0` pos)** |
| **`2021-12-31`** (`22` / `325` / `43`) | `0.6782` / `0.7177` | `0.3468` / `0.5217` | `0.3388` / `0.5090` |
| **`2022-06-30`** (`71` / `300` / `19`) | `0.7324` / `0.7657` | `0.3922` / `0.5640` | `0.3856` / `0.5828` |
| **`2022-12-31`** (`157` / `227` / `6`*) | `0.6667` / `0.7389` | `0.6500` / `0.8222` | `0.6556` / `0.7833` |

*\*Only `6` test positives remain in `2023-01..2023-03`, so `2022-12-31` has very wide uncertainty.*

### C. Order-Discovery Forward (Predicting Brand-New Orders Issued Strictly After `T`, `base_9`)

This is the **strongest, highest-sample Two-Clock result** (`137–165` future positive months across `5–8` newly announced orders). It exposes **Positive-Unlabeled (PU) contamination**: in live surveillance at time `T`, unannounced future violators sit inside the training `y = 0` pool.

| Cutoff `T` (`pub → future` ISINs / mo) | `censored` Logit AUC (PR) | `realtime_neg` Logit AUC (PR) | `censored` CatBoost AUC (PR) | `realtime_neg` CatBoost AUC (PR) |
| :--- | ---: | ---: | ---: | ---: |
| `2022-06-30` (`3 → 14`, `71 → 319`) | `0.3746` (`0.214`) | `0.3422` (`0.198`) | `0.4807` (`0.251`) | `0.4438` (`0.214`) |
| `2022-12-31` (`6 → 11`, `157 → 233`) | `0.6094` (`0.254`) | `0.5022` (`0.205`) | `0.4799` (`0.209`) | `0.4130` (`0.158`) |
| `2023-06-30` (`9 → 8`, `225 → 165`) | **`0.7542`** (`0.266`) | **`0.7452`** (`0.256`) | `0.6382` (`0.215`) | **`0.5257`** (`0.140`) |
| `2023-12-31` (`10 → 7`, `229 → 161`) | **`0.7598`** (`0.265`) | **`0.7571`** (`0.259`) | `0.6310` (`0.198`) | **`0.5213`** (`0.137`) |
| `2024-12-31` (`12 → 5`, `253 → 137`) | **`0.7707`** (`0.245`) | **`0.7604`** (`0.233`) | `0.5939` (`0.172`) | **`0.4772`** (`0.110`) |

**Why this matters ("answer to there is nothing new"):**
- Under real-time PU-contaminated labels (`realtime_neg`), **Logit loses only `0.003–0.010` AUC** at `2023-06..2024-12` (`0.760 → 0.757`, `0.771 → 0.760`).
- **CatBoost drops `0.110–0.117` AUC and `−31%` to `−36%` PR-AUC** (`0.594 → 0.477`, **below random chance!**) because high-capacity trees memorize the exact feature signatures of *not-yet-sanctioned* violators mislabeled as `y = 0`.
- With `CAR_6m` (Phase 5 bounded CAR), the exact same pattern holds at `2024-12-31`: `Logit` `0.686 → 0.676` vs. `CatBoost` `0.552 → 0.459`.

---

## 5. Reproducibility Assets Now Tracked in Git

- **Base-paper S1 downloader & checksum verifier:** [`scripts/download_base_paper_data.py`](../scripts/download_base_paper_data.py) (`--verify-only` confirms `SHA-256: 4ed0074e...29547`).
- **Verified Indian cohort CSV:** [`data/raw/sebi_orders/verified_indian_cohort_v2.csv`](../data/raw/sebi_orders/verified_indian_cohort_v2.csv) (`6 KB`, un-ignored via `.gitignore`).
- **Compact run results:** `runs/*/results.json`, `phase4_results.json`, `attention_examples.csv`, `manifest.json`, and summary PNGs (raw Bhavcopy ZIPs, `expanded-v2.zip`, and `panel_matched_phase5.csv` stay gitignored).
