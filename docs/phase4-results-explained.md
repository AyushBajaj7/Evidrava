# Phase 4 Results Explained: `BERT+MIL` and `BERT+MIL+MLP` Fusion (India `expanded-v2`)

**Run folder:** `runs/india-phase4-finbert-01/` (local, gitignored)  
**Base paper:** Yuting Luo, Jian Zhang, Changlu Zhang, & Zhichao Ma (2026). *"Risk assessment of stock market manipulation through the fusion of multi-source textual and trading data: Evidence from China's A-share market."* *PLOS One* 21(8): e0343442.  
**Execution:** Google Colab **T4 GPU** (`cuda`) · **Encoder:** frozen `ProsusAI/finbert` (`768`-dim `[CLS]`) · **Date:** `2026-12-23`  
**Status:** China S1 numerical reproduction + Indian **9-feature adaptation** Phases 0–4 complete (see [`two-clock-and-rigor-audit.md`](two-clock-and-rigor-audit.md) for 50-split CIs, violation-type breakdown, and the Two-Clock label-availability experiment). Core Evidrava protocol remains `DRAFT` / `NOT_EVALUATED`.

![India expanded-v2: Random vs. Issuer-Grouped AUC (ProsusAI/finbert)](assets/phase4_comparison.png)

---

## 1. Plain-English Summary of What Happened

We tested all four models from Luo et al. (2026) — **Logit**, **CatBoost**, **BERT+MIL (text-only)**, and **BERT+MIL+MLP (fusion)** — on our Indian NSE/SEBI dataset (`expanded-v2`: **`2,340` matched firm–months**, `390` violating months across **`17` canonical ISINs**, `1,950` matched control months, **`8,109` non-periodic announcements** across `2,009/2,340` = `85.9%` firm–months).

The experiment tells **three clear, unmistakable stories**:

1. **Random splitting creates an illusion of high accuracy.** Under the base paper's random 80/20 firm–month split (`100.0%` of positive test stocks already appear as positives in training), `CatBoost` looks strongest (`0.8085` AUC / `0.4790` PR-AUC), followed by `BERT+MIL+MLP` (`0.7617`), `Logit` (`0.7598`), and `BERT+MIL` (`0.6331`).
2. **When tested on *unseen* companies (`0.0%` issuer overlap), `CatBoost` and `BERT+MIL` lose their random-split advantage** (with wide `±0.11–0.17` SD across these 5 seeds because only `17` violating ISINs exist; see [`two-clock-and-rigor-audit.md`](two-clock-and-rigor-audit.md) for `50`-split Nadeau–Bengio CIs):
   - **`Logit`** stays virtually flat: AUC `0.7598 → 0.7336` (`−0.026`), PR-AUC `0.3731 → 0.3617` (`−0.011`) — **winning every single metric**.
   - **`CatBoost`** drops sharply: AUC `0.8085 → 0.6510` (`−0.158`), PR-AUC `0.4790 → 0.2690` (`−43.8%`).
   - **`BERT+MIL` (text-only)** collapses to **random chance**: AUC `0.6331 → 0.5122` (`−0.121`), PR-AUC `0.2735 → 0.1710` (the class base rate is `1/6 = 0.1667`).
   - **`BERT+MIL+MLP` (fusion)** drops sharply: AUC `0.7617 → 0.6519` (`−0.110`), PR-AUC `0.4168 → 0.2860` (`−31.4%`).
3. **On the forward chronological split (`2021-01+`, where `65.2%` of positive test rows come from issuers already seen before 2021), fusion wins.** `BERT+MIL+MLP` achieves the highest AUC (`0.6553`), PR-AUC (`0.2562`), Recall@10% (`0.1739`, >5× `Logit`'s `0.0326`), and Recall@20% (`0.3261`) — showing that announcement embeddings *do* help when tracking **ongoing** risk in known firms, even though summary text alone cannot yet generalize to **brand-new** unseen firms.

---

## 2. How to Read the Metrics

| Metric | Plain-English Meaning | Random-Guess Baseline (`1:5` matched) |
| :--- | :--- | ---: |
| **AUC (ROC-AUC)** | Probability a randomly chosen violating month scores higher than a randomly chosen clean month. | `0.5000` |
| **PR-AUC (Average Precision)** | Ranking quality focused on the minority violating class (stricter than ROC-AUC under imbalance). | `0.1667` (`390 / 2,340`) |
| **Recall@10%** | Fraction of all true violating months caught if a regulator can only investigate the top `10%` highest-risk alerts. | `0.1000` |
| **Recall@20%** | Fraction of all true violating months caught if a regulator investigates the top `20%` highest-risk alerts. | `0.2000` |
| **Issuer Overlap** | Share of positive test rows whose **company (`ISIN`)** also appeared as a positive row in training. | `0%` = strict generalization test |

---

## 3. Complete Quantitative Results (`phase4_results.json`)

### A. Aggregate Metrics Across All 3 Evaluation Protocols

| Split (Issuer Overlap) | Model | AUC | PR-AUC (AP) | Recall@10% | Recall@20% |
| :--- | :--- | ---: | ---: | ---: | ---: |
| **Random 80/20** (`100.0%`, 5-seed) | Logit (num) | 0.7598 ± 0.0353 | 0.3731 ± 0.0567 | 0.2513 ± 0.0421 | 0.4692 ± 0.0592 |
| **Random 80/20** (`100.0%`, 5-seed) | **CatBoost (num)** | **0.8085 ± 0.0391** | **0.4790 ± 0.0805** | **0.3436 ± 0.0554** | **0.5385 ± 0.0893** |
| **Random 80/20** (`100.0%`, 5-seed) | BERT+MIL (text) | 0.6331 ± 0.0499 | 0.2735 ± 0.0577 | 0.1897 ± 0.0378 | 0.3359 ± 0.0604 |
| **Random 80/20** (`100.0%`, 5-seed) | BERT+MIL+MLP (fusion) | 0.7617 ± 0.0537 | 0.4168 ± 0.0490 | 0.2923 ± 0.0378 | 0.4872 ± 0.0647 |
| **Grouped-by-ISIN** (`0.0%`, 5-seed) | **Logit (num)** | **0.7336 ± 0.1281** | **0.3617 ± 0.1380** | **0.3124 ± 0.2473** | **0.4650 ± 0.2749** |
| **Grouped-by-ISIN** (`0.0%`, 5-seed) | CatBoost (num) | 0.6510 ± 0.1690 | 0.2690 ± 0.1246 | 0.2267 ± 0.1871 | 0.3730 ± 0.2426 |
| **Grouped-by-ISIN** (`0.0%`, 5-seed) | BERT+MIL (text) | 0.5122 ± 0.0456 | 0.1710 ± 0.0926 | 0.1353 ± 0.0435 | 0.2312 ± 0.0933 |
| **Grouped-by-ISIN** (`0.0%`, 5-seed) | BERT+MIL+MLP (fusion) | 0.6519 ± 0.1117 | 0.2860 ± 0.1059 | 0.2344 ± 0.1538 | 0.3634 ± 0.1761 |
| **Chronological `2021-01+`** (`65.2%`) | Logit (num) | 0.6531 | 0.2077 | 0.0326 | 0.2283 |
| **Chronological `2021-01+`** (`65.2%`) | CatBoost (num) | 0.6484 | 0.2349 | 0.0978 | 0.2500 |
| **Chronological `2021-01+`** (`65.2%`) | BERT+MIL (text) | 0.6231 | 0.2393 | 0.1413 | 0.2500 |
| **Chronological `2021-01+`** (`65.2%`) | **BERT+MIL+MLP (fusion)** | **0.6553** | **0.2562** | **0.1739** | **0.3261** |

### B. Random → Grouped Drop (Quantifying Stock-Identity Leakage)

| Model | Random AUC | Grouped AUC | Δ AUC | Random PR-AUC | Grouped PR-AUC | Δ PR-AUC |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Logit** | 0.7598 | **0.7336** | **`−0.0262`** | 0.3731 | **0.3617** | **`−3.0%`** |
| **CatBoost** | 0.8085 | 0.6510 | `−0.1575` | 0.4790 | 0.2690 | `−43.8%` |
| **BERT+MIL** | 0.6331 | 0.5122 | `−0.1209` | 0.2735 | 0.1710 | `−37.5%` |
| **BERT+MIL+MLP** | 0.7617 | 0.6519 | `−0.1098` | 0.4168 | 0.2860 | `−31.4%` |

### C. Seed-by-Seed AUC (Why Grouped Variance Is Wide)

| Seed | Rand Logit | Rand CatBoost | Rand BERT+MIL | Rand Fusion | Grp Logit | Grp CatBoost | Grp BERT+MIL | Grp Fusion |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `42` | 0.7710 | 0.8073 | 0.6176 | 0.7164 | 0.5541 | 0.5276 | 0.4761 | 0.4692 |
| `43` | 0.7380 | 0.8137 | 0.6780 | 0.7730 | 0.8517 | 0.8532 | 0.4804 | 0.7269 |
| `44` | 0.7818 | 0.8454 | 0.6332 | 0.8100 | 0.8559 | 0.8133 | 0.4841 | 0.7534 |
| `45` | 0.7979 | 0.8322 | 0.6787 | 0.8133 | 0.7396 | 0.4937 | 0.5429 | 0.6717 |
| `46` | 0.7104 | 0.7440 | 0.5581 | 0.6957 | 0.6667 | 0.5673 | 0.5776 | 0.6381 |

Notice **why** grouped CV has `±0.11–0.17` SD: with `17` positive issuers, each `20%` grouped test fold holds out only **`3–4` unique violating companies**. On seeds `43` and `44` (easier typologies), `Logit` exceeds `0.85` AUC; on seed `42` (harder unseen typologies), *every* model drops near `0.47–0.55` AUC. Expanding the SEBI issuer count further remains the cleanest way to shrink that variance.

---

## 4. Side-by-Side: China Base Paper (Luo et al. 2026) vs. India `expanded-v2`

| Model | China Paper Table 3 (Random AUC) | China S1 Repro (Grouped AUC) | India `expanded-v2` (Random AUC) | India `expanded-v2` (Grouped AUC) |
| :--- | ---: | ---: | ---: | ---: |
| Logit (num) | 0.6984 | **0.6495** | 0.7598 | **0.7336** |
| CatBoost (num) | 0.7768 | 0.6418 | **0.8085** | 0.6510 |
| BERT+MIL (text) | 0.8296 | *(texts unavailable)* | 0.6331 | 0.5122 |
| BERT+MIL+MLP (fusion) | **0.8811** | *(texts unavailable)* | 0.7617 | 0.6519 |

**Why is China's `BERT+MIL` higher (`0.8296` vs. `0.6331`)?** Three concrete reasons:
1. **Text depth:** China used **full Chinese corporate announcement bodies**; our Phase 4a bundle uses **NSE/BSE summary snippets (`attchmntText` / `HEADLINE`, median `157` chars)** — full PDF extraction is planned for Phase 4b.
2. **Missing Guba modality in India:** China's fusion vector included `6` Eastmoney Guba retail forum variables (which accounted for `~32%` of SHAP importance); India uses `2` free modalities (`9` features).
3. **Issuer memorization in random splits:** Even in China S1, `94.1%` of positive test firm–months belong to companies already positive in training (`50` splits; `90.4%` on `5` seeds). Once that overlap is removed, **`CatBoost` loses its advantage**: on China S1 `50`-split grouped CV it ties `Logit` (`0.6635` vs. `0.6514`, `p_NB = 0.72`), and on India `expanded-v2` `50`-split grouped CV it scores lower (`0.5426` vs. `0.6403`, `p_NB = 0.0498`, wide spread). Note also that `305/390` (`78.2%`) Indian positive months are `info_financial_pfutp` disclosures rather than `trade_based_pfutp` (`85/390`).

---

## 5. Attention Audit (`attention_examples.csv`, `78` Test-Positive Firm–Months)

Distribution across the `7` violating issuers active in `2021-01`–`2023-03`: `ONELIFECAP` (`23`), `RAJESHEXPO` (`20`), `MOKSH` (`11`), `ROHLTD` (`11`), `AKASH` (`8`), `AKG` (`3`), `SEYAIND` (`2`).

### Breakdown of What Attention Focused On (`top_desc` / `top_text`)

| Category | Count (`/ 78`) | Share | Implication |
| :--- | ---: | ---: | :--- |
| **`Trading Window` / `Closure of trading window`** | **`22`** | **`28.2%`** | Pure quarterly calendar boilerplate (`w ≈ 1.0`) — drags scores down (`0.1658–0.2100`) and starves real events of attention. |
| **Reg 74(5) / DP Certificates** | `7` | `9.0%` | Routine depository compliance boilerplate. |
| **Exchange Queries & Unsolicited-Message Alerts** | `6` | `7.7%` | **Ex-post surveillance reactions** (`Price movement`, `Spurt in Volume`, `unsolicited messages`) — informative for concurrent risk, **not** early-warning corporate intent. |
| **Governance / KMP / Auditor Events** | `6` | `7.7%` | Genuine red-flag disclosures (MD resignations, auditor change, compliance-officer demise, AGM cancellation). |

### Notable Examples

- **Highest-scoring test positives (real signals & ex-post alerts):**
  - `ONELIFECAP 2021-11` (`p = 0.7971, w = 0.9720`): *"Circulation of unsolicited messages with regard to the securities of the Company"*
  - `AKASH 2022-07` (`p = 0.7098, w = 0.5330`): *"AKASH : Significant movement in price has been observed"*
  - `ONELIFECAP 2022-07` (`p = 0.7009, w = 0.7952`): *"resignation of Pandoo Naig as Managing Director"*
  - `MOKSH 2022-01` (`p = 0.6787, w = 0.5379`): *"Significant movement in price has been observed in Moksh Ornaments Limited"*
  - `RAJESHEXPO 2022-12` (`p = 0.6038, w = 1.0000`): *"resignation of Prashant Mehta as Managing Director"*
  - `ONELIFECAP 2021-08` (`p = 0.5544, w = 0.9947`): *"Change in Auditors of the company"*
- **Lowest-scoring test positives (dominated by `Trading Window` / routine boilerplate):**
  - `RAJESHEXPO 2023-02` (`p = 0.1476, w = 1.0000`): *"Loss of Share Certificates"*
  - `MOKSH 2022-03` (`p = 0.1658, w = 1.0000`): *"Closure of trading window"*
  - `ROHLTD 2022-03` (`p = 0.1981, w = 1.0000`): *"Closure of trading window"*
  - `ONELIFECAP 2022-03` (`p = 0.1992, w = 1.0000`): *"Closure of trading window"*
  - `AKASH 2022-06` (`p = 0.2100, w = 1.0000`): *"Closure of trading window"*

---

## 6. Provenance & Reproducibility

| Artifact | SHA-256 |
| :--- | :--- |
| `phase4_results.json` | `611cc2e68fea7ba125e65873e54d8faa8d2597d24399c5508bfe9be0bd1fbb6e` |
| `attention_examples.csv` | `6e98071112936eabff04cb5fda01b2154d6636c410b802a90094c0633e22b87a` |
| `phase4_comparison.png` | `46ed494da5e37e4b26412f2e1cfb6e035d8d178cf0634a200ceefef33fdc9d74` |
| `expanded-v2.zip` | `d9b963b466b9105646bcbbaac933e58687b26291ee49ddd3db4c403496c54060` |

**Hyperparameters (exact match to Luo et al. pp. 11–13):** `max_len = 512`, `attn_dim = 128`, `struct_proj = 64`, `hidden_dim = 128`, `epochs = 20`, `AdamW lr = 2e-3`, `BCEWithLogitsLoss(pos_weight = n_neg/n_pos)`, `seeds = [42, 43, 44, 45, 46]`, `CHRONO_TEST_START = "2021-01"`.

*(Minor note: in Colab, `scikit-learn`'s `LogisticRegression` gave random AUC `0.7598` vs. `0.7285` from our local `scipy` L2 balanced solver due to solver/penalty-scaling defaults; grouped AUC matches closely: `0.7336` vs. `0.7338`, and chronological AUC is identical: `0.6531` vs. `0.6531`.)*

---

## 7. How This Directly Motivates Phase 5 (Novelty & Improvements)

Every proposed improvement directly addresses a flaw **measured above**, not guessed:

1. **Bounded point-in-time `CAR` (H1 audit):** Replace unbounded cumulative `CAR` with rolling `CAR_3m`, `CAR_6m`, `CAR_12m` vs. no-`CAR` to eliminate cumulative-path leakage.
2. **Boilerplate stripping & entity de-identification:** Filter routine `Trading Window`, `Reg 74(5)` / DP Certificate, and `Copy of Newspaper Publication` noise (`37%+` of top-attended slots), and mask `"<Company Name>" → "[COMPANY]"` before encoding.
3. **Ex-post exchange-query ablation:** Measure performance with vs. without reactive `Price movement` / `Spurt in Volume` / `unsolicited messages` filings.
4. **India-specific point-in-time structural signals:** Add NSE `BE`/`BZ` surveillance-series flags, `EQ → BE/BZ` transitions, quarterly public-float drift (`Δ public_val`), and governance/KMP/auditor-resignation counts under **strict zero-overlap issuer-grouped + chronological evaluation**.
