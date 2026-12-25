# Base Paper Reproduction (China S1) & Indian Adaptation (9 Features): Luo et al. (PLOS One, Aug 2026)

**Base Paper:** Yuting Luo, Jian Zhang, Changlu Zhang, and Zhichao Ma (2026). *"Risk assessment of stock market manipulation through the fusion of multi-source textual and trading data: Evidence from China's A-share market."* *PLOS One* 21(8): e0343442. Published August 7, 2026. DOI: [`10.1371/journal.pone.0343442`](https://doi.org/10.1371/journal.pone.0343442) · PMID: `42566414` · PMCID: `PMC13450784`.

> **Scope & wording notice:** Phases 0–1 reproduce the numerical models on China's released S1 Excel table (`15` features; announcement texts unavailable). Phases 2–4 build an **Indian market adaptation** — **`9` of `15` features** (no Eastmoney Guba retail-forum features) using **short NSE/BSE announcement summaries** rather than full corporate filings. For the **Two-Clock point-in-time label-availability test, 50-split Nadeau–Bengio CIs, and `trade_based` vs. `info_financial` violation breakdown**, see [`docs/two-clock-and-rigor-audit.md`](two-clock-and-rigor-audit.md). Research decision status in Evidrava core remains `NOT_EVALUATED` and protocol remains `DRAFT`.

---

## 1. Environment Setup (Isolated ML Environment)

Do **not** install ML/NLP packages into `.venv-pilot` or `.venv-design`.

```powershell
# Use Python 3.12 (matches .venv-pilot, .venv-design, and CI)
python -m venv .venv-ml
.\.venv-ml\Scripts\python.exe -m pip install -r requirements-ml.txt
```

Phase 4 NLP/Fusion (`torch`, `transformers`) can be installed later into `.venv-ml` (CPU or CUDA wheel for the local NVIDIA Quadro T1000 4 GB GPU).

---

## 2. Phase 0 Free-Data Depth Probe Findings (2026-12-22)

Raw metadata record: [`pilot/access/probe_replication_sources_2026-12-22.json`](../pilot/access/probe_replication_sources_2026-12-22.json) (reproducible via [`pilot/access/probe_replication_sources.py`](../pilot/access/probe_replication_sources.py)).

| Data Source | Tested Range | Result | Key Schema / Coverage Findings |
| :--- | :--- | :--- | :--- |
| **NSE Bhavcopy** (legacy + UDiFF) | 2012–2025 | **HTTP 200** (prior probe, 2026-11-07) | Legacy pre-`2024-07-08`, UDiFF from `2024-07-08` onward. Includes `ISIN`, OHLC, volume, turnover value. |
| **NSE Index Daily Close** (`ind_close_all_DDMMYYYY.csv`) | 2015, 2020, 2025 | **HTTP 200** (47 / 79 / 129 indices) | In Jan 2015, Nifty benchmarks appear under pre-rebrand names (`CNX Nifty`, `CNX 500`); 2020+ use `Nifty 50` and `Nifty 500`. |
| **NSE Equity Master & Nifty 500 List** (`EQUITY_L.csv`, `ind_nifty500list.csv`) | Current snapshot | **HTTP 200** (2,657 / 500 rows) | Provides `SYMBOL`, `ISIN`, `SERIES`, `DATE OF LISTING`, `FACE VALUE`, `Industry` (Nifty 500). Combine with `namechange.csv` and `symbolchange.csv` for historical mapping. |
| **NSE PR Daily Bundle** (`PRDDMMYY.zip`) | 2020, 2025 | **HTTP 200** | `PR020125.zip` includes `MCAP02012025.csv` with `Issue Size`, `Close Price`, and `Market Cap(Rs.)`. `PR020120.zip` did **not** contain an `MCAP*.csv` member (`mcap02012020.csv` returned 404). |
| **NSE Corporate Announcements API** | 2015, 2020, 2024 | **HTTP 200** (319 / 690 / 2,038 records per 5-day window) | Fields include `symbol`, `sm_isin`, `smIndustry`, `desc`, `an_dt`, `exchdisstime`, `attchmntText`, `attchmntFile`. **Note:** 2015 attachments can be `.zip` archives (not only `.pdf`) and `attFileSize` can be `null`. |
| **NSE Shareholding Pattern Master API** | 2015–2024 | **0 rows in Q1 2015; HTTP 200 from Q1 2016** (1,576–2,202 rows/quarter) | Provides `isin`, `industry` (sometimes `'-'` in early years), `pr_and_prgrp` (promoter %), `public_val` (public float %), `broadcastDate`, and **XBRL XML links** (`SHP_*_WEB.xml`) from 2019 onward. |
| **NSE Corporate Actions API** | 2015, 2020 | **HTTP 200** (7 / 8 records per 15-day window) | Provides `isin`, `exDate`, `recDate`, `subject`, `faceVal` for split/bonus/dividend return adjustments. |
| **BSE Announcements & Sector Header APIs** | 2019–2020 / active master | **HTTP 200** (`5,170` equities; `85` `VISHAL` filings) | Earlier 2020 NSE-style probe returned `{}`; BSE's `ListofScripData/w` + `ComHeadernew/w` + `AnnSubCategoryGetData/w` (<=1 yr window) resolved all 12 AMFI/BSE Macro Sectors and `Permitted`-category stock filings (`VISHAL`). |
| **NSE Shareholding XBRL & Corporate Actions (`index=sme`)** | 2018 Q2–2021 Q2 / 2015–2026 | **HTTP 200** | `SHP_*.xml` begins Q2 2018 (`NumberOfShares [ShareholdingPatternI]`) and provides exact share counts before `MCAP*.csv` (Feb 2024+). Emerge SME bonuses (e.g., `AKG` `07-Dec-2020` `BONUS 3:5`) live under `?index=sme`, not `?index=equities`. |
| **GDELT Doc 2.0 API** (optional news proxy) | 2024 | **HTTP 429** (`Too Many Requests`) | Rate-limited shared endpoint; keep optional and excluded from core replication pipeline. |

### Practical Cohort Window Implication
Because free NSE shareholding data (`public_val` / `pr_and_prgrp`) starts in **Q1 2016** (post-SEBI LODR 2015), a clean Indian panel window with all free trading + float + disclosure + corporate-action inputs is **2016–2025** (with **2015** available for 6-month volatility warm-up and announcements/returns).

---

## 3. China (Base Paper) → India Replication Mapping

| Luo et al. (2026) Variable | Base Paper Source | Indian Equivalent | Notes |
| :--- | :--- | :--- | :--- |
| `Y_{i,t}` (label) | CSRC penalties (2022–2024 disclosures → 2015–2023 firm–months) | SEBI PFUTP / price-manipulation orders (`smid=2`, `smid=6`) | Store in separate `data/raw/sebi_orders/` cohort; do **not** modify `working/screening_30.csv`. |
| `1:5` control match | Exact `(month, industry)` + NN `log(mcap)` | Exact `(month, NSE sector/industry)` + NN `log(mcap)` | Report `SMD < 0.1` balance diagnostics (mirroring Table 2B). |
| `Mretwd` | CSMAR monthly div-reinvested return | NSE Bhavcopy `EQ` monthly close-to-close return + corporate-action adjustment | Handle `2024-07-08` legacy→UDiFF switch. |
| `CAR` | Within-stock cumsum of `(Mretwd − mkt_ret)` | Within-stock cumsum of `(Mretwd − Nifty 500 return)` | Match both `CNX 500` (pre-Nov 2015) and `Nifty 500` (post-Nov 2015). |
| `TR` | Monthly volume / circulating shares | Monthly volume / `(Issue Size × public_val/100)` | Document `total_listed_shares` fallback if pre-2019 `Issue Size` requires alternate derivation. |
| `Tra/Cir_Market_Cap` | Monthly trading value / circulating mcap | Sum daily turnover value / float market cap | Same caveat as `TR`. |
| `Vol` | 6-month rolling std of `Mretwd` (min 3 valid months) | Identical formula | Exact parity. |
| `MCCR` | Monthly % change in total market cap | Identical formula | Adjust across splits/bonuses. |
| `ann_cnt` | Non-periodic corporate announcements | Ad-hoc NSE corporate announcements (excl. periodic results/annual reports) | Handle both `.pdf` and `.zip` attachments. |
| `ann_sent` | Chinese financial sentiment lexicon (Eq. 1) | Loughran–McDonald Financial Sentiment Dictionary (Eq. 1) | English gold-standard counterpart. |
| `ann_fog` | Chinese-adapted Fog `ASL + CWR` (Eq. 2) | Standard English Gunning Fog `0.4 × (ASL + 100 × CWR)` | Paper explicitly adapted English Fog. |
| `BERT+MIL` | Frozen Chinese `RoBERTa-wwm-ext` `[CLS]` + attention MIL | Frozen `roberta-base` or `ProsusAI/finbert` `[CLS]` + attention MIL | Document >512-token handling (truncation vs. chunk-mean). |
| 6 Guba sentiment features (`post_cnt`, `user_cnt`, `click_mean`, `comment_mean`, `sent_mean`, `post_cnt_std_day`) | Eastmoney Guba retail forum | **Unavailable freely for 2016–2025 with view/user counts** | Primary run uses **2 modalities (Trading + Disclosures)** without fabricating missing forum metrics. |

---

## 4. Phase 1 Inputs & Local Environment Notes

### A. S1 Data (`relevant data.xlsx`) — Verified
- **File:** `data/external/luo2026_s1/pone.0343442.s001/relevant data.xlsx` (670,629 bytes, gitignored)
- **SHA-256:** `4ed0074ee6fed9b76f152679bf1d01e8e5efac1c97f9a87368ffdea655129547`
- **Source:** PMC supplementary ZIP `https://pmc.ncbi.nlm.nih.gov/articles/instance/13450784/bin/pone.0343442.s001.zip`
- **Schema:** `Sheet1`, **2,943 rows × 21 columns** (`496` positives, `2,447` negatives, `865` unique stocks; **exact Table 2A match** across every year 2015–2023).
- **Missing values:** `ann_sent` (165), `ann_fog` (165), `Vol` (65), `MCCR` (29) — imputed using training-split medians only.

### B. Windows 11 Smart App Control Finding (`.venv-ml`)
On `2026-12-22`, verification of `.venv-ml` (Python 3.12.14) showed:
- **Loaded cleanly:** `numpy 2.5.5`, `pandas 2.3.3`, `scipy 1.18.1`, `catboost 1.2.10`, `matplotlib 3.11.2`, `openpyxl 3.1.5`, `pypdf 6.21.4`.
- **Blocked by Windows Security (Smart App Control):** unsigned compiled `.pyd` binaries inside `scikit-learn 1.10.0` (`_seq_dataset.cp312-win_amd64.pyd`, `_argkmin.cp312-win_amd64.pyd`). Because `shap` imports `sklearn.linear_model`, `shap` is blocked transitively.
- **Resolution used for Phase 1:** `scripts/reproduce_luo2026_s1.py` runs **100% sklearn-free** locally (exact L2 balanced Logit via `scipy.optimize.minimize`, exact Mann–Whitney ROC-AUC, exact AP/trapezoidal PR-AUC, exact `CatBoost`, and native CatBoost TreeSHAP) without modifying Windows Security. For Phase 4 (`torch`/`transformers`), use Google Colab / Kaggle (free T4 GPU) or WSL2 if needed.

---

## 5. Reproduction Results Table (Phase 1 Completed, Phase 4 Pending)

Reproduction output: `runs/luo2026-s1-repro-01/` (`results.json`, `catboost_shap_importance.png`, `manifest.json`). Script: [`scripts/reproduce_luo2026_s1.py`](../scripts/reproduce_luo2026_s1.py).

### A. Table 3 — 5-Seed Stratified Random 80/20 Split (`seeds = 42..46`)

| Dataset | Model | AUC | PR-AUC (AP) | Recall@10% | Recall@20% | Notes |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| China (Paper Table 3) | Logit (num) | 0.6984 ± 0.0268 | 0.3549 ± 0.0329 | 0.2646 ± 0.0374 | 0.4202 ± 0.0332 | Unpublished seeds |
| **China (S1 Repro)** | **Logit (num)** | **0.6579 ± 0.0222** | **0.3318 ± 0.0377** | **0.2485 ± 0.0169** | **0.3778 ± 0.0273** | Exact L2 balanced Logit |
| China (Paper Table 3) | CatBoost (num) | 0.7768 ± 0.0389 | 0.5130 ± 0.0562 | 0.3394 ± 0.0382 | 0.4949 ± 0.0647 | Unpublished seeds |
| **China (S1 Repro)** | **CatBoost (num)** | **0.7647 ± 0.0257** | **0.4803 ± 0.0299** | **0.3172 ± 0.0291** | **0.4929 ± 0.0550** | Matches within 1 SD |
| China (Paper Table 3) | BERT+MIL (text) | 0.8296 ± 0.0286 | 0.6464 ± 0.0464 | 0.4384 ± 0.0444 | 0.6323 ± 0.0402 | Raw texts not in S1 |
| China (Paper Table 3) | BERT+MIL+MLP (fusion) | 0.8811 ± 0.0063 | 0.6943 ± 0.0158 | 0.4545 ± 0.0294 | 0.6788 ± 0.0166 | Raw texts not in S1 |
| India Pilot (`pilot-v2`, 9 feats, 5 pos stocks) | Logit (num, 5-seed random) | 0.7861 ± 0.0791 | 0.5491 ± 0.1211 | 0.3692 ± 0.0843 | 0.5692 ± 0.0877 | 98.46% same-stock overlap |
| India Pilot (`pilot-v2`, 9 feats, 5 pos stocks) | CatBoost (num, 5-seed random) | 0.8661 ± 0.0566 | 0.6384 ± 0.1003 | 0.4154 ± 0.1032 | 0.6154 ± 0.1439 | 98.46% same-stock overlap |
| **India Expanded (`expanded-v1`, 9 feats, 15 pos ISINs)** | **Logit (num, 5-seed random)** | **0.7709 ± 0.0324** | **0.4115 ± 0.0689** | **0.2889 ± 0.0739** | **0.5429 ± 0.0554** | `100.0%` same-ISIN overlap |
| **India Expanded (`expanded-v1`, 9 feats, 15 pos ISINs)** | **CatBoost (num, 5-seed random)** | **0.8241 ± 0.0218** | **0.5044 ± 0.0564** | **0.3524 ± 0.0455** | **0.6095 ± 0.0509** | `100.0%` same-ISIN overlap |
| **India Expanded v2 (`expanded-v2`, 9 feats, 17 pos ISINs)** | **Logit (num, 5-seed random)** | **0.7285 ± 0.0328** | **0.3341 ± 0.0381** | **0.2179 ± 0.0157** | **0.4487 ± 0.0435** | `99.7%` same-ISIN overlap |
| **India Expanded v2 (`expanded-v2`, 9 feats, 17 pos ISINs)** | **CatBoost (num, 5-seed random)** | **0.7949 ± 0.0296** | **0.4559 ± 0.0446** | **0.2974 ± 0.0319** | **0.4974 ± 0.0597** | `99.7%` same-ISIN overlap |
| **India Expanded v2 (Colab T4, `ProsusAI/finbert`)** | **BERT+MIL (text-only, random)** | **0.6331 ± 0.0499** | **0.2735 ± 0.0577** | **0.1897 ± 0.0378** | **0.3359 ± 0.0604** | Drops to **`0.5122`** grouped! |
| **India Expanded v2 (Colab T4, `ProsusAI/finbert`)** | **BERT+MIL+MLP (fusion, random)** | **0.7617 ± 0.0537** | **0.4168 ± 0.0490** | **0.2923 ± 0.0378** | **0.4872 ± 0.0647** | Chrono `2021-01+`: **`0.6553`** |

### B. Table 8 — Chronological Split (`2015–2020` train: 2,502 / 416 pos; `2021` val: 271 / 47 pos; `2022–2023` test: 170 / 33 pos)

| Model | AUC | PR-AUC (AP) | Recall@10% | Recall@20% |
| :--- | ---: | ---: | ---: | ---: |
| Logit (Paper Table 8) | 0.8308 | 0.5767 | 0.3939 | 0.6364 |
| **Logit (S1 Repro)** | **0.8308** | **0.5767** | **0.3939** | **0.6364** |
| CatBoost (Paper Table 8) | 0.8693 | 0.5452 | 0.2727 | 0.5758 |
| **CatBoost w/ 2021 val (S1 Repro)** | **0.8677** | **0.6451** | **0.4242** | **0.6364** |
| CatBoost no val (S1 Repro) | 0.8664 | 0.6421 | 0.4242 | 0.6061 |

*`Logit` reproduces Table 8 **to 0.0000 on all four metrics**, confirming exact parity of imputation, scaling, optimization, and metric computation. CatBoost's AUC matches within `0.0016` (difference in PR-AUC/R@K reflects the tiny 33-positive test set and minor seed/catboost-version differences).*

### C. SHAP Group Shares (CatBoost, Normalized across 15 Features)

| Source | Announcement | Public sentiment | Market trading |
| :--- | ---: | ---: | ---: |
| Paper (p. 18) | 0.178 | 0.318 | 0.504 |
| **S1 Repro** | **0.1789** | **0.3288** | **0.4924** |

### D. Diagnostic Preview (Beyond Base Paper — Motivation for Later Phase)

On S1 Data (`90` positive stocks averaging `5.51` violating months each, max `51` months for one stock; `41` stocks appearing in both positive and negative rows):
- In the paper's random 80/20 firm–month split, **90.36%** of positive test stocks **already appeared as positives in training**.
- When split strictly **grouped by stock symbol** (zero same-stock leakage across train/test):
  - **Logit (grouped 5-seed):** AUC `0.6495 ± 0.0523`, PR-AUC `0.2979 ± 0.1408`, R@10% `0.2000 ± 0.1425`, R@20% `0.3691 ± 0.1115`
  - **CatBoost (grouped 5-seed):** AUC `0.6418 ± 0.0497` (`−0.1229`), PR-AUC `0.2830 ± 0.1306` (`−0.1973`, **−41%**), R@10% `0.1969 ± 0.1123`, R@20% `0.3261 ± 0.1069` — **CatBoost loses its advantage** once same-stock leakage is removed (a statistical tie with `Logit`, confirmed across `50` splits in [`two-clock-and-rigor-audit.md`](two-clock-and-rigor-audit.md): `0.6635` vs. `0.6514`, `p_NB = 0.72`).

---

## 6. Phase 3 India Pilot Adaptation (`pilot-v2`, Completed 2026-12-22)

**Pipeline:** [`scripts/fetch_nse_bhavcopy.py`](../scripts/fetch_nse_bhavcopy.py) → [`scripts/enrich_india_metadata.py`](../scripts/enrich_india_metadata.py) → [`scripts/fetch_announcements.py`](../scripts/fetch_announcements.py) → [`scripts/build_indian_panel.py`](../scripts/build_indian_panel.py) → [`scripts/run_india_baseline.py`](../scripts/run_india_baseline.py).

**Outputs:** `data/derived/panel_monthly/pilot-v2/` (gitignored raw/derived panel) and `runs/india-pilot-baseline-01/` (`results.json`, `catboost_shap_importance.png`, `manifest.json`).

### A. Verified Pilot Cohort & Panel Summary (`2015-07-01` → `2021-04-30`)
- **SEBI cohort (`data/raw/sebi_orders/verified_indian_pilot_cohort.csv`):** `6` included PFUTP orders across `5` NSE stocks = **`64` positive firm–months** (`ARCOTECH`: 32, `VAKRANGEE`: 20, `VISHAL`: 7, `AKG`: 4, `INDUSINDBK`: 1).
- **Universe loaded:** `1,439` Bhavcopy ZIPs (`2,385,279` `EQ/BE/SM` daily bars, `0` parse errors), `1,434` index close CSVs, `38,848` shareholding rows, `28,053` corporate actions (mainboard + SME), `32,644` announcements (NSE + BSE for `VISHAL`), `2,535` ISINs mapped across the 12 AMFI/BSE Macro Sectors, `1,433` parsed Shareholding XBRL filings.
- **1:5 matched dataset (`panel_matched.csv`):** **`384` rows** (`64` positives, `320` controls, `115` unique symbols, `0` unmatched, `0` under-matched) from `122,298` full firm–months.
- **Balance (`|SMD| < 0.1`):** `log_market_cap` pos `23.6209` vs. ctrl `23.5422` (**SMD = `0.0509`**); `market_cap` pos `₹6,115 Cr` vs. ctrl `₹5,599 Cr` (**SMD = `0.0425`**).
- **Completeness & provenance:** `ann_cnt`/`TR`/`Tra/Cir_Market_Cap` `384/384`; `Mretwd`/`CAR`/`MCCR` `381/384`; `Vol` `365/384`; `ann_sent`/`ann_fog` `317/384` (`82.6%`); `0` extreme return outliers (`Mretwd > 2.0` or `< -0.6`). Shares anchored to exact XBRL on **`345/384` rows (`89.8%`: `64` `xbrl_pit` + `281` `xbrl_pit_backadjusted`)**, `32` `mcap_2024_backadjusted`, `7` `mcap_2026_backadjusted` (`VISHAL`); float from `shareholding_public_val` on `328/384` (`85.4%`).

### B. India Pilot Baseline Results (`panel_sha256: 2a57d856...eb327`)

| Experiment (9 feats unless noted) | Model | AUC | PR-AUC (AP) | Recall@10% | Recall@20% | Notes |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| Random 80/20 (5-seed, all 9) | Logit | 0.7861 ± 0.0791 | 0.5491 ± 0.1211 | 0.3692 ± 0.0843 | 0.5692 ± 0.0877 | `98.46%` test pos stocks in train |
| Random 80/20 (5-seed, all 9) | CatBoost | 0.8661 ± 0.0566 | 0.6384 ± 0.1003 | 0.4154 ± 0.1032 | 0.6154 ± 0.1439 | `98.46%` test pos stocks in train |
| Random 80/20 (5-seed, trading 6) | Logit / CatBoost | 0.7938 / 0.8651 | 0.5882 / 0.5938 | 0.4000 / 0.3846 | 0.5385 / 0.6154 | Trading-only baseline |
| Random 80/20 (5-seed, no `CAR`, 8) | Logit / CatBoost | 0.7938 / 0.7913 | 0.5454 / 0.5201 | 0.3692 / 0.3077 | 0.5692 / 0.4615 | CatBoost AUC `−0.0748`, PR-AUC `−0.1183` |
| Grouped-by-symbol (5-seed, all 9) | Logit | 0.3219 ± 0.2062 | 0.1176 ± 0.0668 | 0.0100 ± 0.0224 | 0.0525 ± 0.0868 | `0%` stock overlap |
| Grouped-by-symbol (5-seed, all 9) | CatBoost | 0.4152 ± 0.1151 | 0.1487 ± 0.1077 | 0.0363 ± 0.0650 | 0.0688 ± 0.1092 | **`−77%` PR-AUC collapse** |
| Chronological (`2020-01+`, 66 / 11 pos) | Logit / CatBoost | 0.3868 / 0.3421 | 0.1748 / 0.1313 | 0.0909 / 0.0000 | 0.0909 / 0.0000 | Disjoint stocks (`AKG`/`VISHAL` vs. train) |

- **SHAP modality parity with China S1:** India CatBoost SHAP group shares are **`0.2594` Announcement / `0.7406` Market trading** — matching China S1 renormalized without Guba sentiment (`0.1789 / (0.1789 + 0.4924) = 0.2665` / `0.7335`) within **`0.007`**.
- **Top India SHAP features:** `TR` (`0.872`), `Tra/Cir_Market_Cap` (`0.605`), `CAR` (`0.595`), `Vol` (`0.549`), `ann_fog` (`0.402`), `ann_cnt` (`0.325`), `ann_sent` (`0.314`), `Mretwd` (`0.191`), `MCCR` (`0.161`).
- **Interpretation caution:** With only `5` positive stocks, random-split accuracy (`0.8661`) is dominated by stock identity memorization (`98.46%` overlap), and unseen-stock generalization (`grouped` / `chronological`) cannot succeed until the SEBI cohort is expanded well beyond `5` stocks (target: `30–90+` verified NSE orders).

### C. Real-World NSE Data Quirks Handled
1. **Two-digit year Bhavcopy date:** `2020-07-13` legacy CSV uses `'13-Jul-20'` (`_parse_legacy_date` in `evidrava/bhavcopy.py`).
2. **Pre-2024 missing `MCAP*.csv`:** `PR*.zip` lacks `MCAP*.csv` prior to Feb 2024 (`NSE/CMTR/60423`); solved via Shareholding XBRL (`2018_Q2+`) + corporate-action back-adjustment + `PR181226.zip` fallback with explicit `shares_source` column.
3. **ISIN changes & `IN9*` shareholding ISINs:** `ARCOTECH` split (`INE574I01027` → `INE574I01035`) and `INDUSINDBK` (`IN9095A01010`/`IN9095A01036` in SHP vs. `INE095A01012` in Bhavcopy) stitched via canonical ISIN mapping.
4. **NSE Emerge SME corporate actions:** `AKG`'s `07-Dec-2020` `BONUS 3:5` is absent from `?index=equities` and required caching `?index=sme` (`sme_2015.json`–`sme_2026.json`).
5. **`Permitted` category stock (`VISHAL`):** Absent from NSE announcements/SHP APIs; recovered via BSE `AnnSubCategoryGetData/w` (`85` filings) and `PR181226.zip` (`247,610,003` shares).
6. **Renamed tickers:** `9` historical control tickers resolved via `symbolchange.csv` plus `PHILIPCARB` → `PCBL` (only `INTEGRA` and `ADI` had no announcement records).

---

## 7. Expanded 15-Stock India Cohort (`expanded-v1`, Completed 2026-12-23)

Expanded SEBI enforcement discovery across **`1,776` WTM (`smid=2`, `2019–2026`) and AO (`smid=6`) listings**, matching `208` NSE-listed orders, downloading `56` curated flagship PDFs (`data/raw/sebi_orders/expanded_cohort/`), and inspecting exact investigation-period & holding passages (`data/raw/sebi_orders/verified_indian_cohort_v2.csv`).

**Outputs:** `data/derived/panel_monthly/expanded-v1/` (gitignored) and `runs/india-expanded-baseline-01/` (`results.json`, `catboost_shap_importance.png`, `manifest.json`).

### A. Verified Cohort & Panel Summary (`2015-07` → `2021-04`)
- **Active verified NSE PFUTP issuers (`15` canonical ISINs, `313` positive firm–months):**
  - *`trade_based_pfutp` (`65` months):* `ARCOTECH` (32), `VAKRANGEE` (22), `VISHAL` (7), `AKG` (4).
  - *`info_financial_pfutp` (`248` months):* `BCG`/`LYCOS` (57), `CGPOWER`/`CROMPGREAV` (51), `ONELIFECAP` (37), `SECURKLOUD`/`8KMILES` (34), `SEYAIND` (21), `URJA` (17), `RAJESHEXPO` (13), `RHFL` (12), `COFFEEDAY` (4), `INDUSINDBK` (1), `ROHLTD` (1).
  - *Queued for future `2021–2023` Bhavcopy extension:* `MOKSH` (`2021-05..2022-03`), `AKASH` (`2021-11..2022-07`), `ROHLTD` (`2021-04..2022-03`).
  - *Excluded after PDF inspection:* `ASIANTILES` (`no violation`), `BEDMUTHA` (`not established`), `TORNTPOWER` (`Sec 15G` insider trading), `TIJARIA`/`PATANJALI` (`disposed of`), `ELITECON` (absent from NSE 2016–2021 sample), plus the `5` pilot exclusions.
- **1:5 matched panel (`panel_matched.csv`):** **`1,878` rows** (`313` pos + `1,565` ctrl across **`359` canonical ISINs** / `368` historical symbols, `0` unmatched, `0` under-matched) — `64%` of Luo et al.'s `2,943`-row China S1 dataset.
- **Balance (`|SMD| < 0.1`):** `log_market_cap` pos `22.5799` vs. ctrl `22.5625` (**SMD = `0.0084`**); `market_cap` pos `₹3,082 Cr` vs. ctrl `₹2,883 Cr` (**SMD = `0.0307`**).
- **Completeness & provenance:** `98,292` corporate announcements loaded (`367/367` symbols fetched + `ZFCVINDIA` & `SEPC`), `ann_sent`/`ann_fog` non-null **`1,585/1,878` (`84.4%`: `83.1%` pos vs. `84.7%` ctrl)**; `4,771` parsed XBRL filings (`1,844/1,878` = **`98.2%`** XBRL-anchored: `1,018` `xbrl_pit` + `826` `xbrl_pit_backadjusted`; `27` `mcap_2024_backadjusted`; `7` `mcap_2026_backadjusted`); float from `shareholding_public_val` on `1,742/1,878` (`92.8%`).
- **Extreme-return audit:** `3` rows with `Mretwd > 2.0` or `< -0.6` — all real events (`CROMPGREAV` `2016-03` `-62.4%` consumer demerger, `8KMILES` `2018-10` `-64.3%` scandal crash, `SCAPDVR` `2020-06` `+283.3%` ₹6.6 Cr micro-cap rebound).
- **Leakage guard:** [`scripts/run_india_baseline.py`](../scripts/run_india_baseline.py) groups strictly by **canonical `isin`** so renamed tickers (`LYCOS`→`BCG`, `CROMPGREAV`→`CGPOWER`, `8KMILES`→`SECURKLOUD`) never split across train and test.

### B. Expanded Baseline Results vs. China S1 Data

| Experiment | Model | AUC | PR-AUC (AP) | Recall@10% | Recall@20% | Notes |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| Random 80/20 (5-seed, all 9) | Logit | 0.7709 ± 0.0324 | 0.4115 ± 0.0689 | 0.2889 ± 0.0739 | 0.5429 ± 0.0554 | `100.0%` ISIN overlap |
| Random 80/20 (5-seed, all 9) | CatBoost | 0.8241 ± 0.0218 | 0.5044 ± 0.0564 | 0.3524 ± 0.0455 | 0.6095 ± 0.0509 | `100.0%` ISIN overlap |
| Random 80/20 (5-seed, trading 6) | Logit / CatBoost | 0.7653 / 0.8153 | 0.4051 / 0.4964 | 0.2889 / 0.3429 | 0.5206 / 0.5651 | Trading-only |
| Random 80/20 (5-seed, no `CAR`, 8) | Logit / CatBoost | 0.6760 / 0.6872 | 0.3404 / 0.3146 | 0.2381 / 0.2127 | 0.4000 / 0.3556 | CatBoost PR-AUC **`−37.6%`** |
| **Grouped-by-ISIN (5-seed, all 9)** | **Logit** | **0.6439 ± 0.1349** | **0.2738 ± 0.1675** | **0.2401 ± 0.1491** | **0.3605 ± 0.1960** | **`0%` issuer overlap** |
| **Grouped-by-ISIN (5-seed, all 9)** | **CatBoost** | **0.5758 ± 0.1462** | **0.1961 ± 0.1003** | **0.1719 ± 0.1552** | **0.2911 ± 0.1790** | **`−61.1%` PR-AUC; loses advantage** |
| Chronological (`2020-01+`, 378 / 63 pos) | Logit / CatBoost | 0.6893 / 0.6795 | 0.2848 / 0.3453 | 0.1905 / 0.2381 | 0.3968 / 0.4286 | `4/8` test ISINs in train |

- **Cross-country finding (revised with 50-split CIs):** On **both** China S1 (`n = 2,943`, `90` positive stocks) and India `expanded-v1` (`n = 1,878`, `15` positive ISINs), `CatBoost` clearly beats `Logit` under random firm–month splits, yet **loses its advantage once issuer overlap is eliminated** — on China `50`-split grouped CV, `CatBoost` (`0.6635`) and `Logit` (`0.6514`) are a statistical tie (`p_NB = 0.72`). See [`two-clock-and-rigor-audit.md`](two-clock-and-rigor-audit.md).
- **SHAP shares (`expanded-v1` CatBoost):** **`0.1921` Announcement / `0.8079` Market trading** (`CAR` dominates at `0.9306`, >2× #2 `TR` at `0.4226`, followed by `Vol` `0.3492`, `Tra/Cir_Market_Cap` `0.3243`, `ann_sent` `0.2272`, `ann_fog` `0.1580`, `ann_cnt` `0.1422`, `Mretwd` `0.1078`, `MCCR` `0.0834`).
- **Remaining limitations:** `15` positive ISINs still gives wide grouped-CV std (`±0.14`); `248/313` positive months are `info_financial_pfutp` vs. `65` `trade_based_pfutp`; `human_independent_audit` remains `PENDING`; core protocol remains `DRAFT` / `NOT_EVALUATED`.

---

## 8. Phase 4 (`BERT+MIL` & `BERT+MIL+MLP` Fusion) — Colab / Kaggle Package

Because Windows 11 Smart App Control blocks unsigned local `.pyd` files (`scikit-learn` / `shap`), Phase 4 runs cleanly on a free **Google Colab T4 GPU** (or Kaggle GPU) with zero Windows Security changes.

- **Notebook:** [`notebooks/phase4_bert_mil_fusion.ipynb`](../notebooks/phase4_bert_mil_fusion.ipynb) — adaptation of Luo et al. (2026) Eqs. (3)–(7) to `9` Indian features + short announcement summaries: frozen `ProsusAI/finbert` (toggleable to `roberta-base`) `[CLS]` (`768`-dim) + attention-based MIL (`attn_dim = 128`) + structured branch (`Linear(9 → 64) → ReLU`) + fusion head (`Linear(832 → 128) → ReLU → Linear(128 → 1)`), `AdamW(lr=2e-3)`, `20` epochs, `BCEWithLogitsLoss(pos_weight=n_neg/n_pos)`. Compares `Logit`, `CatBoost`, `BERT+MIL`, and `BERT+MIL+MLP` across 5-seed random 80/20, 5-seed canonical-ISIN grouped 80/20, and chronological `2020-01+`, exporting `phase4_results.json`, `phase4_comparison.png`, and `attention_examples.csv`.
- **Bundle exporter:** [`scripts/export_phase4_bundle.py`](../scripts/export_phase4_bundle.py) (`--zip` produces `data/derived/phase4_bundle/expanded-v1.zip`, `463,879` bytes, gitignored, SHA-256 verified inside the notebook: `1,878` matched firm–months, `1,585` with text = `84.4%`, `6,113` deduplicated non-periodic announcements, max bag size = `24`).
- **Quickstart:**
  1. Open `notebooks/phase4_bert_mil_fusion.ipynb` in Google Colab (Runtime → Change runtime type → **T4 GPU**), run all cells, and upload `data/derived/phase4_bundle/expanded-v1.zip` when prompted.
  2. Download `phase4_results.json`, `phase4_comparison.png`, and `attention_examples.csv` into `runs/india-phase4-finbert-01/` and record metrics in Section 5A.
- **Text-depth caveat:** Phase 4a uses cached NSE/BSE announcement summary text (`attchmntText` / `HEADLINE`, median `163` chars); an optional Phase 4b can run `fetch_announcements.py --download-attachments` for full PDF body extraction using the exact same exporter and notebook.

---

## 9. Extended 17-Stock India Cohort (`expanded-v2`, `2015-07` → `2023-03`, Completed 2026-12-23)

Extended NSE Bhavcopy, `ind_close_all`, and Shareholding Pattern downloads through **`2023-03-31`** (`+966` files; `3,318,568` daily bars, `1,912` index dates, `58,738` shareholding rows, `115,307` announcements, `7,378` cached XBRL filings), plus `2021-05`–`2023-03` announcements (`151/151`, `0` empty, `0` failed) and XBRL delta (`2,607/2,628`). Mapped NSE-only `MOKSH` (`Consumer Discretionary`) and `AKASH` (`Industrials`) in [`scripts/enrich_india_metadata.py`](../scripts/enrich_india_metadata.py).

**Outputs:** `data/derived/panel_monthly/expanded-v2/` (`gitignored`), `runs/india-expanded-v2-baseline-01/` (`results.json`, `catboost_shap_importance.png`, `manifest.json`), and `data/derived/phase4_bundle/expanded-v2.zip` (**`576,930` bytes**, `8,109` deduplicated non-periodic announcements, **`2,009/2,340` = `85.9%`** firm–months with text, median `157` chars).

- **1:5 matched panel (`panel_matched.csv`):** **`2,340` rows** (`390` positives + `1,950` controls across **`452` canonical ISINs** / `463` historical symbols, `0` unmatched, `0` under-matched) — **`80%` of Luo et al.'s `2,943`-row Chinese dataset**.
- **New/extended positives vs. `expanded-v1`:** `MOKSH` (`11`), `AKASH` (`9`), `ROHLTD` (`1 → 12`), `ONELIFECAP` (`37 → 60`), `RAJESHEXPO` (`13 → 36`).
- **Balance & provenance:** `log_market_cap` SMD = **`0.0042`** (`22.4640` vs. `22.4545`); `market_cap` SMD = **`0.0206`**; **`2,310/2,340` (`98.7%`)** XBRL-anchored share counts (`1,482` `xbrl_pit` + `826` `xbrl_pit_backadjusted` + `2` `xbrl_pit_adj`; `23` `mcap_2024_backadjusted`; `7` `mcap_2026_backadjusted`); float from `shareholding_public_val` on **`2,207/2,340` (`94.3%`)**.

| Experiment (`expanded-v2`, 9 feats unless noted) | Model | AUC | PR-AUC (AP) | Recall@10% | Recall@20% | Notes |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| Random 80/20 (5-seed, all 9) | Logit | 0.7285 ± 0.0328 | 0.3341 ± 0.0381 | 0.2179 ± 0.0157 | 0.4487 ± 0.0435 | `99.7%` ISIN overlap |
| Random 80/20 (5-seed, all 9) | CatBoost | 0.7949 ± 0.0296 | 0.4559 ± 0.0446 | 0.2974 ± 0.0319 | 0.4974 ± 0.0597 | `99.7%` ISIN overlap |
| Random 80/20 (5-seed, trading 6) | Logit / CatBoost | 0.7290 / 0.7971 | 0.3270 / 0.4569 | 0.2154 / 0.2923 | 0.4359 / 0.4897 | Trading-only |
| Random 80/20 (5-seed, no `CAR`, 8) | Logit / CatBoost | 0.6387 / 0.6863 | 0.2932 / 0.3424 | 0.2282 / 0.2256 | 0.3641 / 0.3846 | CatBoost PR-AUC **`−24.9%`** |
| **Grouped-by-ISIN (5-seed, all 9)** | **Logit** | **0.7338 ± 0.1279** | **0.3623 ± 0.1381** | **0.3124 ± 0.2473** | **0.4627 ± 0.2758** | **`0%` issuer overlap** |
| **Grouped-by-ISIN (5-seed, all 9)** | **CatBoost** | **0.6510 ± 0.1690** | **0.2690 ± 0.1246** | **0.2267 ± 0.1871** | **0.3730 ± 0.2426** | **Wide `±0.17` SD; see 50-split CI** |
| Chronological (`2021-01+`, 552 / 92 pos) | Logit / CatBoost | 0.6531 / 0.6484 | 0.2077 / 0.2349 | 0.0326 / 0.0978 | 0.2283 / 0.2500 | `4/7` test ISINs in train |

- **SHAP shares (`expanded-v2` CatBoost):** **`0.2193` Announcement / `0.7807` Market trading** (`CAR` `0.8219`, `TR` `0.4247`, `Vol` `0.3407`, `Tra/Cir_Market_Cap` `0.3193`, `ann_sent` `0.2315`, `ann_cnt` `0.1847`, `ann_fog` `0.1584`, `MCCR` `0.0820`, `Mretwd` `0.0570`).
- **Consistent 3-dataset finding (revised with 50-split CIs):** Across China S1 (`n = 2,943`), India `expanded-v1` (`n = 1,878`), and India `expanded-v2` (`n = 2,340`), **`CatBoost` clearly beats `Logit` on random firm–month splits, yet loses its advantage once issuer overlap is removed.** On China S1 (`50` splits), grouped `CatBoost` (`0.6635`) and `Logit` (`0.6514`) are a statistical tie (`p_NB = 0.72`). On India `expanded-v2` (`50` splits), `CatBoost` scores lower (`0.5426` vs. `0.6403`, `p_NB = 0.0498`, wide spread `[0.25..0.84]`). See [`two-clock-and-rigor-audit.md`](two-clock-and-rigor-audit.md).
- **Violation-type & `INDUSINDBK` disclosure:** In `expanded-v2`, `305/390` (`78.2%`) positive months are `info_financial_pfutp` (`11` ISINs) vs. `85/390` (`21.8%`) `trade_based_pfutp` (`6` ISINs). `NSE-ORD-015` (`INDUSINDBK`, `1` row) was disposed of on PDF p. 33 and flagged for exclusion in `expanded-v3`.

---

## 10. Phase 4 Completed Results (`ProsusAI/finbert`, Colab T4 GPU, 2026-12-23)

Full explained report, per-fold breakdown, embedded comparison chart, and attention audit: [`docs/phase4-results-explained.md`](phase4-results-explained.md).

**Run folder:** `runs/india-phase4-finbert-01/` (`phase4_results.json`, `phase4_comparison.png`, `attention_examples.csv`, `expanded-v2.zip`, `manifest.json`). Executed cleanly on Google Colab T4 (`cuda`) with `ProsusAI/finbert` (frozen `[CLS]`, `8,109` announcements across `2,009/2,340` non-empty firm–month bags). All four models were evaluated on identical splits using `scikit-learn` + `catboost` + `torch`.

| Split (Issuer Overlap) | Model | AUC | PR-AUC (AP) | Recall@10% | Recall@20% |
| :--- | :--- | ---: | ---: | ---: | ---: |
| **Random 80/20** (`100.0%`, Table 3 parity) | Logit (num) | 0.7598 ± 0.0353 | 0.3731 ± 0.0567 | 0.2513 ± 0.0421 | 0.4692 ± 0.0592 |
| **Random 80/20** (`100.0%`, Table 3 parity) | CatBoost (num) | **0.8085 ± 0.0391** | **0.4790 ± 0.0805** | **0.3436 ± 0.0554** | **0.5385 ± 0.0893** |
| **Random 80/20** (`100.0%`, Table 3 parity) | BERT+MIL (text) | 0.6331 ± 0.0499 | 0.2735 ± 0.0577 | 0.1897 ± 0.0378 | 0.3359 ± 0.0604 |
| **Random 80/20** (`100.0%`, Table 3 parity) | BERT+MIL+MLP (fusion) | 0.7617 ± 0.0537 | 0.4168 ± 0.0490 | 0.2923 ± 0.0378 | 0.4872 ± 0.0647 |
| **Grouped-by-ISIN** (`0.0%` overlap) | **Logit (num)** | **0.7336 ± 0.1281** | **0.3617 ± 0.1380** | **0.3124 ± 0.2473** | **0.4650 ± 0.2749** |
| **Grouped-by-ISIN** (`0.0%` overlap) | CatBoost (num) | 0.6510 ± 0.1690 | 0.2690 ± 0.1246 | 0.2267 ± 0.1871 | 0.3730 ± 0.2426 |
| **Grouped-by-ISIN** (`0.0%` overlap) | BERT+MIL (text) | **0.5122 ± 0.0456** | **0.1710 ± 0.0926** | 0.1353 ± 0.0435 | 0.2312 ± 0.0933 |
| **Grouped-by-ISIN** (`0.0%` overlap) | BERT+MIL+MLP (fusion) | 0.6519 ± 0.1117 | 0.2860 ± 0.1059 | 0.2344 ± 0.1538 | 0.3634 ± 0.1761 |
| **Chronological `2021-01+`** (`65.2%` overlap) | Logit (num) | 0.6531 | 0.2077 | 0.0326 | 0.2283 |
| **Chronological `2021-01+`** (`65.2%` overlap) | CatBoost (num) | 0.6484 | 0.2349 | 0.0978 | 0.2500 |
| **Chronological `2021-01+`** (`65.2%` overlap) | BERT+MIL (text) | 0.6231 | 0.2393 | 0.1413 | 0.2500 |
| **Chronological `2021-01+`** (`65.2%` overlap) | **BERT+MIL+MLP (fusion)** | **0.6553** | **0.2562** | **0.1739** | **0.3261** |

### Key Scientific Takeaways (Completing the Base-Paper Replication)
1. **Simple `Logit` wins every metric under zero-overlap issuer evaluation (`0.0%` overlap):** `Logit` achieves `0.7336` AUC / `0.3617` PR-AUC / `0.3124` R@10% / `0.4650` R@20%, beating `CatBoost` (`0.6510`), `BERT+MIL+MLP` (`0.6519`), and `BERT+MIL` (`0.5122`).
2. **Text-only `BERT+MIL` collapses to chance on unseen issuers:** Random-split `0.6331` AUC (`0.2735` PR-AUC) drops to **`0.5122` AUC / `0.1710` PR-AUC** (vs. `0.1667` class base rate) under `0%` issuer overlap — consistent with summary-text boilerplate and company-name memorization.
3. **Fusion wins on the overlapping-issuer chronological split (`2021-01+`, `65.2%` overlap):** `BERT+MIL+MLP` achieves the highest AUC (`0.6553`), PR-AUC (`0.2562`), R@10% (`0.1739`, >5× `Logit`'s `0.0326`), and R@20% (`0.3261`).
4. **Qualitative attention audit (`attention_examples.csv`, `78` test-positive firm–months):**
   - *Genuine risk signals surfaced:* `ONELIFECAP 2021-11` (`p=0.7971, w=0.972`: `"Circulation of unsolicited messages"`), `ONELIFECAP 2022-07` (`p=0.7009, w=0.795`: MD resignation), `ONELIFECAP 2021-08` (`p=0.5544, w=0.995`: auditor change), `RAJESHEXPO 2022-12` (`p=0.6038, w=1.000`: MD resignation), `MOKSH 2022-01` (`p=0.6787`: price movement), `AKASH 2022-07` (`p=0.7098`: price movement), `RAJESHEXPO 2022-01` (`p=0.4736`: spurt in volume).
   - *Two concrete targets for Phase 5 novelty experiments:* (a) **Boilerplate / entity-name leakage** (every summary starts with `"<Company Name> has informed..."`; routine `Trading Window` closures dominate `22/78` top-attended slots); (b) **Ex-post exchange-query contamination** (`Price movement` / `Spurt in Volume` / `unsolicited messages` filings react *after* abnormal trading, motivating a strict point-in-time ablation).

> **Milestone status:** Phases 0–1 (China S1 numerical reproduction, `n = 2,943`), Phases 2–4 (**Indian 9-feature adaptation**, `n = 2,340`, all 4 model families), Phase 5 ablations, **50-split grouped CIs + violation-type audit**, and the **Two-Clock point-in-time label-availability experiment** are complete. Evidrava's core protocol remains `DRAFT` and research decision remains `NOT_EVALUATED`.
