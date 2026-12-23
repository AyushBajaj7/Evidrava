"""Build the 1:5 matched Indian firm-month panel mirroring Luo et al. (2026) Table 1 & 2B.

Inputs (all cached under data/raw/):
  - data/raw/nse_bhavcopy/
      bhavcopy/{legacy,udiff}/*.csv.zip
      indices/*.csv
      pr/*.zip (incl. optional 2026-12-18.zip MCAP fallback for Permitted/non-XBRL stocks)
      shareholding/*.json
      corp_actions/*.json (2015..2026 for split/bonus share back-adjustment)
      master/{EQUITY_L.csv, symbolchange.csv, ind_niftytotalmarket_list.csv, ind_nifty500list.csv}
      derived_meta/xbrl_shares_cache.json (optional exact XBRL total shares)
  - data/raw/bse_master/industry_cache.json (optional AMFI/BSE macro sectors)
  - data/raw/nse_announcements/
      metadata/*.json (NSE corporate announcements)
      bse_metadata/*.json (BSE corporate announcements, e.g. Permitted-to-trade VISHAL)
      attachments/ (optional extracted PDF/ZIP full texts)
  - data/raw/sebi_orders/verified_indian_pilot_cohort.csv

Outputs (under --out, e.g. data/derived/panel_monthly/pilot-v1/):
  - panel_full.csv
  - panel_matched.csv
  - matched_symbols.txt (unique symbols in panel_matched.csv for targeted Stage-2 downloads)
  - summary.json
  - manifest.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidrava.announcements import extract_text_from_attachment, load_loughran_mcdonald_csv, SEED_NEGATIVE, SEED_POSITIVE
from evidrava.bhavcopy import parse_bhavcopy_file, parse_index_close_text, parse_pr_zip_mcap
from evidrava.features_monthly import build_monthly_panel
from evidrava.matching import label_violations, match_controls_1_to_k

NIFTY_TO_MACRO_SECTOR = {
    "Automobile and Auto Components": "Consumer Discretionary",
    "Capital Goods": "Industrials",
    "Chemicals": "Commodities",
    "Construction": "Industrials",
    "Construction Materials": "Commodities",
    "Consumer Durables": "Consumer Discretionary",
    "Consumer Services": "Consumer Discretionary",
    "Diversified": "Diversified",
    "Fast Moving Consumer Goods": "Fast Moving Consumer Goods",
    "Financial Services": "Financial Services",
    "Forest Materials": "Commodities",
    "Healthcare": "Healthcare",
    "Information Technology": "Information Technology",
    "Media Entertainment & Publication": "Consumer Discretionary",
    "Metals & Mining": "Commodities",
    "Oil Gas & Consumable Fuels": "Energy",
    "Power": "Utilities",
    "Realty": "Consumer Discretionary",
    "Services": "Services",
    "Telecommunication": "Telecommunication",
    "Textiles": "Consumer Discretionary",
    "Utilities": "Utilities",
}


def _iso_from_dmy_mon(text: str) -> str:
    text = (text or "").strip()
    if not text or text == "-":
        return ""
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def load_symbol_change_map(master_dir: Path) -> dict[str, str]:
    """Map legacy NSE symbols to latest symbol where available."""
    out: dict[str, str] = {}
    sc = master_dir / "symbolchange.csv"
    if not sc.is_file():
        return out
    with sc.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.reader(f):
            if len(row) >= 3:
                old_s, new_s = row[1].strip().upper(), row[2].strip().upper()
                if old_s and new_s and old_s != new_s and "SYMBOL" not in old_s:
                    out[old_s] = new_s
    # Resolve chains safely with cycle guard
    resolved: dict[str, str] = {}
    for k in out:
        cur = k
        seen = {cur}
        while cur in out and out[cur] not in seen:
            cur = out[cur]
            seen.add(cur)
        resolved[k] = cur
    return resolved


def load_daily_bars(nse_dir: Path, series_set: set[str], start_date: str | None = None, end_date: str | None = None) -> tuple[list[dict], dict[str, dict[str, dict]]]:
    pr_dir = nse_dir / "pr"
    pr_cache: dict[str, dict] = {}
    if pr_dir.is_dir():
        for zp in sorted(pr_dir.glob("*.zip")):
            pr_cache[zp.stem] = parse_pr_zip_mcap(zp)

    bars: list[dict] = []
    for fmt in ("legacy", "udiff"):
        bdir = nse_dir / "bhavcopy" / fmt
        if not bdir.is_dir():
            continue
        for zp in sorted(bdir.glob("*.zip")):
            date_stem = zp.name.split(".")[0]
            if start_date and date_stem < start_date:
                continue
            if end_date and date_stem > end_date:
                continue
            mcap_map = pr_cache.get(date_stem)
            bars.extend(parse_bhavcopy_file(zp, series_filter=series_set, mcap_by_symbol=mcap_map))
    return bars, pr_cache


def load_indices(nse_dir: Path, benchmark: str) -> list[dict]:
    idir = nse_dir / "indices"
    rows: list[dict] = []
    if not idir.is_dir():
        return rows
    for cp in sorted(idir.glob("*.csv")):
        rows.extend(parse_index_close_text(cp.read_text(encoding="utf-8-sig"), target_indices={benchmark}))
    return rows


def load_shareholding(nse_dir: Path) -> list[dict]:
    sdir = nse_dir / "shareholding"
    rows: list[dict] = []
    if not sdir.is_dir():
        return rows
    for jp in sorted(sdir.glob("*.json")):
        data = json.loads(jp.read_text(encoding="utf-8"))
        for r in data if isinstance(data, list) else []:
            isin = (r.get("isin") or "").strip()
            sym = (r.get("symbol") or "").strip().upper()
            d_iso = _iso_from_dmy_mon(r.get("date") or "")
            if (isin or sym) and d_iso:
                rows.append({"isin": isin, "symbol": sym, "date": d_iso, "public_val": r.get("public_val")})
    return rows


def load_corporate_actions(nse_dir: Path) -> list[dict]:
    cdir = nse_dir / "corp_actions"
    rows: list[dict] = []
    if not cdir.is_dir():
        return rows
    for jp in sorted(cdir.glob("*.json")):
        data = json.loads(jp.read_text(encoding="utf-8"))
        for r in data if isinstance(data, list) else []:
            isin = (r.get("isin") or "").strip()
            sym = (r.get("symbol") or "").strip().upper()
            ex_iso = _iso_from_dmy_mon(r.get("exDate") or "")
            if (isin or sym) and ex_iso:
                rows.append({"isin": isin, "symbol": sym, "ex_date": ex_iso, "subject": r.get("subject") or ""})
    return rows


def load_announcements(ann_dir: Path, bse_active_path: Path | None = None) -> list[dict]:
    mdir = ann_dir / "metadata"
    adir = ann_dir / "attachments"
    rows: list[dict] = []
    if mdir.is_dir():
        for jp in sorted(mdir.glob("*.json")):
            data = json.loads(jp.read_text(encoding="utf-8"))
            for r in data if isinstance(data, list) else []:
                isin = (r.get("sm_isin") or "").strip()
                sym = (r.get("symbol") or "").strip().upper()
                an_dt = (r.get("sort_date") or "").strip()[:10]
                if not (isin or sym) or len(an_dt) != 10:
                    continue
                text = (r.get("attchmntText") or "").strip()
                att_url = (r.get("attchmntFile") or "").strip()
                if att_url and att_url != "-":
                    fname = Path(att_url.split("?")[0]).name
                    local_att = adir / sym / fname
                    if local_att.is_file():
                        try:
                            extracted = extract_text_from_attachment(local_att)
                            if extracted:
                                text = extracted
                        except Exception:
                            pass
                rows.append({"isin": isin, "symbol": sym, "date": an_dt, "desc": r.get("desc") or "", "text": text})

    # Optional BSE announcements (e.g. Permitted-to-trade stocks like VISHAL)
    bdir = ann_dir / "bse_metadata"
    if bdir.is_dir():
        scrip_to_isin: dict[str, tuple[str, str]] = {}
        if bse_active_path and bse_active_path.is_file():
            for r in json.loads(bse_active_path.read_text(encoding="utf-8")):
                sc = str(r.get("SCRIP_CD") or "").strip()
                isin = (r.get("ISIN_NUMBER") or "").strip()
                sid = (r.get("scrip_id") or "").strip().upper()
                if sc and isin:
                    scrip_to_isin[sc] = (isin, sid)
        for jp in sorted(bdir.glob("*.json")):
            data = json.loads(jp.read_text(encoding="utf-8"))
            for r in data if isinstance(data, list) else []:
                sc = str(r.get("SCRIP_CD") or "").strip()
                isin, sym = scrip_to_isin.get(sc, ("", ""))
                an_dt = (r.get("NEWS_DT") or r.get("DT_TM") or "").strip()[:10]
                if not isin or len(an_dt) != 10:
                    continue
                desc = " - ".join(x for x in ((r.get("CATEGORYNAME") or "").strip(), (r.get("SUBCATNAME") or "").strip(), (r.get("NEWSSUB") or "").strip()) if x)
                text = (r.get("HEADLINE") or r.get("MORE") or r.get("NEWSSUB") or "").replace("<BR>", " ").strip()
                rows.append({"isin": isin, "symbol": sym, "date": an_dt, "desc": desc, "text": text})
    return rows


def build_canonical_isin_map(
    nse_dir: Path,
    daily_bars: list[dict],
    shp_rows: list[dict],
    ca_rows: list[dict],
    ann_rows: list[dict],
    sym_change: dict[str, str],
) -> tuple[dict[str, str], dict[str, str]]:
    """Map legacy/alternate ISINs (e.g. ARCOTECH split ISIN, INDUSINDBK IN9*) to canonical ISIN."""
    def _norm_sym(s: str) -> str:
        u = (s or "").strip().upper()
        return sym_change.get(u, u)

    sym_to_canon: dict[str, str] = {}
    eq_path = nse_dir / "master" / "EQUITY_L.csv"
    if eq_path.is_file():
        with eq_path.open(encoding="utf-8-sig", newline="") as f:
            for raw in csv.DictReader(f):
                row = {k.strip(): (v or "").strip() for k, v in raw.items()}
                sym = _norm_sym(row.get("SYMBOL", ""))
                isin = row.get("ISIN NUMBER", "")
                if sym and isin:
                    sym_to_canon[sym] = isin

    # Latest Bhavcopy date ISIN per symbol fills delisted/missing EQUITY_L symbols
    latest_by_sym: dict[str, tuple[str, str]] = {}
    for b in daily_bars:
        sym = _norm_sym(b.get("symbol", ""))
        d = b.get("date", "")
        isin = (b.get("isin") or "").strip()
        if sym and isin and (sym not in latest_by_sym or d >= latest_by_sym[sym][0]):
            latest_by_sym[sym] = (d, isin)
    for sym, (_, isin) in latest_by_sym.items():
        sym_to_canon.setdefault(sym, isin)

    canon_map: dict[str, str] = {}
    for src_rows in (daily_bars, shp_rows, ca_rows, ann_rows):
        for r in src_rows:
            sym = _norm_sym(r.get("symbol", ""))
            isin = (r.get("isin") or "").strip()
            if sym in sym_to_canon and isin:
                canon_map[isin] = sym_to_canon[sym]
    return canon_map, sym_to_canon


def load_sector_map(nse_dir: Path, bse_dir: Path, canon_map: dict[str, str]) -> dict[str, str]:
    sector_map: dict[str, str] = {}
    # 1. BSE + Nifty merged cache produced by enrich_india_metadata.py
    cache_path = bse_dir / "industry_cache.json"
    if cache_path.is_file():
        for isin, rec in json.loads(cache_path.read_text(encoding="utf-8")).items():
            sec = (rec.get("sector") or "").strip()
            if sec and sec != "UNKNOWN":
                sector_map[canon_map.get(isin, isin)] = sec

    # 2. Always overlay official Nifty Total Market macro-sector directly
    for fn in ("ind_nifty500list.csv", "ind_niftytotalmarket_list.csv"):
        p = nse_dir / "master" / fn
        if p.is_file():
            with p.open(encoding="utf-8-sig", newline="") as f:
                for raw in csv.DictReader(f):
                    row = {k.strip(): (v or "").strip() for k, v in raw.items()}
                    isin = row.get("ISIN Code", "")
                    ind = row.get("Industry", "")
                    if isin and ind:
                        sector_map[canon_map.get(isin, isin)] = NIFTY_TO_MACRO_SECTOR.get(ind, ind)
    return sector_map


def load_shares_anchors(
    nse_dir: Path,
    pr_cache: dict[str, dict[tuple[str, str], dict]],
    sym_to_canon: dict[str, str],
    sym_change: dict[str, str],
) -> dict[str, list[tuple[str, float, str]]]:
    def _norm_sym(s: str) -> str:
        u = (s or "").strip().upper()
        return sym_change.get(u, u)

    anchors: dict[str, list[tuple[str, float, str]]] = {}
    # 1. Exact point-in-time XBRL share counts (2018_Q2 onward)
    xbrl_path = nse_dir / "derived_meta" / "xbrl_shares_cache.json"
    if xbrl_path.is_file():
        for rec in json.loads(xbrl_path.read_text(encoding="utf-8")).values():
            sym = _norm_sym(rec.get("symbol", ""))
            tot = rec.get("total_shares")
            d_iso = rec.get("as_of_date", "")
            c_isin = sym_to_canon.get(sym)
            if c_isin and tot and d_iso:
                anchors.setdefault(c_isin, []).append((d_iso, float(tot), "xbrl_pit"))

    # 2. PR bundle MCAP*.csv anchor fallback (e.g. 2026-12-18 for Permitted stocks like VISHAL)
    for d_stem, mcap_map in sorted(pr_cache.items()):
        tag = f"mcap_{d_stem[:4]}"
        seen_sym: set[str] = set()
        for (sym, _series), vals in mcap_map.items():
            ns = _norm_sym(sym)
            if ns in seen_sym:
                continue
            sh = vals.get("shares_outstanding")
            c_isin = sym_to_canon.get(ns)
            if c_isin and sh and sh > 0:
                anchors.setdefault(c_isin, []).append((d_stem, float(sh), tag))
                seen_sym.add(ns)
    return anchors


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description="Build 1:5 matched Indian firm-month panel")
    parser.add_argument("--nse-dir", type=Path, default=Path("data/raw/nse_bhavcopy"))
    parser.add_argument("--bse-dir", type=Path, default=Path("data/raw/bse_master"))
    parser.add_argument("--ann-dir", type=Path, default=Path("data/raw/nse_announcements"))
    parser.add_argument("--cohort", type=Path, default=Path("data/raw/sebi_orders/verified_indian_pilot_cohort.csv"))
    parser.add_argument("--series", nargs="+", default=["EQ", "BE", "SM"])
    parser.add_argument("--benchmark", default="NIFTY 500")
    parser.add_argument("--start-date", help="Optional ISO start date filter for Bhavcopy")
    parser.add_argument("--end-date", help="Optional ISO end date filter for Bhavcopy")
    parser.add_argument("--match-ratio", type=int, default=5)
    parser.add_argument("--lexicon-csv", type=Path, help="Optional official Loughran-McDonald Master Dictionary CSV")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.out.exists():
        raise SystemExit(f"Output exists: {args.out}; choose a new directory.")

    if args.lexicon_csv:
        pos_w, neg_w, lex_name = load_loughran_mcdonald_csv(args.lexicon_csv)
    else:
        pos_w, neg_w, lex_name = SEED_POSITIVE, SEED_NEGATIVE, "built-in LM-style seed lexicon"

    sym_change = load_symbol_change_map(args.nse_dir / "master")
    daily, pr_cache = load_daily_bars(args.nse_dir, {s.upper() for s in args.series}, args.start_date, args.end_date)
    indices = load_indices(args.nse_dir, args.benchmark)
    shp_rows = load_shareholding(args.nse_dir)
    cas = load_corporate_actions(args.nse_dir)
    anns = load_announcements(args.ann_dir, args.bse_dir / "active_equities.json")

    canon_map, sym_to_canon = build_canonical_isin_map(args.nse_dir, daily, shp_rows, cas, anns, sym_change)
    sector_map = load_sector_map(args.nse_dir, args.bse_dir, canon_map)
    shares_anchors = load_shares_anchors(args.nse_dir, pr_cache, sym_to_canon, sym_change)

    episodes: list[dict] = []
    with args.cohort.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("include_in_pilot", "yes").strip().lower() != "yes":
                continue
            for isin_tok in row["isin"].split("|"):
                isin_tok = isin_tok.strip()
                if isin_tok:
                    episodes.append({
                        "isin": canon_map.get(isin_tok, isin_tok),
                        "violation_start": row["violation_start"].strip(),
                        "violation_end": row["violation_end"].strip(),
                    })

    panel = build_monthly_panel(
        daily, indices, corporate_actions=cas, shareholding_rows=shp_rows,
        announcements=anns, industry_by_isin=sector_map, benchmark_index=args.benchmark,
        positive_words=pos_w, negative_words=neg_w,
        canonical_isin_by_isin=canon_map, shares_anchors_by_isin=shares_anchors,
    )
    labeled = label_violations(panel, episodes)
    matched, match_diag = match_controls_1_to_k(labeled, ratio=args.match_ratio, replace=False)

    matched_syms = sorted({(r.get("symbol") or "").strip().upper() for r in matched if r.get("symbol")})

    args.out.mkdir(parents=True, exist_ok=False)
    write_csv(args.out / "panel_full.csv", labeled)
    write_csv(args.out / "panel_matched.csv", matched)
    (args.out / "matched_symbols.txt").write_text("\n".join(matched_syms) + ("\n" if matched_syms else ""), encoding="utf-8")

    # Feature & provenance diagnostics on matched panel
    shares_src_counts = dict(Counter(r.get("shares_source", "unavailable") for r in matched))
    float_src_counts = dict(Counter(r.get("float_source", "unavailable") for r in matched))
    pos_by_sym = dict(Counter(r["symbol"] for r in matched if r["y_in"] == 1))
    summary = {
        "kind": "indian-monthly-panel",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "benchmark_index": args.benchmark,
        "series_included": sorted({s.upper() for s in args.series}),
        "sector_taxonomy": "AMFI/BSE 12 macro sectors (Nifty Total Market 22->12 + BSE ComHeadernew)",
        "lexicon_used": lex_name,
        "daily_bars_loaded": len(daily),
        "index_rows_loaded": len(indices),
        "shareholding_rows_loaded": len(shp_rows),
        "corp_actions_loaded": len(cas),
        "announcements_loaded": len(anns),
        "sector_mapped_isins": len(sector_map),
        "shares_anchor_isins": len(shares_anchors),
        "cohort_episodes": len(episodes),
        "panel_full_rows": len(labeled),
        "panel_full_positives": sum(r["y_in"] for r in labeled),
        "panel_matched_rows": len(matched),
        "panel_matched_symbols": len(matched_syms),
        "matched_positives_by_symbol": pos_by_sym,
        "matched_shares_sources": shares_src_counts,
        "matched_float_sources": float_src_counts,
        "matched_nonnull_counts": {
            col: sum(1 for r in matched if r.get(col) not in (None, ""))
            for col in ("ann_cnt", "ann_sent", "ann_fog", "Mretwd", "CAR", "TR", "Tra/Cir_Market_Cap", "Vol", "MCCR")
        },
        "matching": match_diag,
        "research_decision": "NOT_EVALUATED",
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    manifest = {
        "kind": "indian-monthly-panel",
        "files": {p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(args.out.iterdir())},
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
