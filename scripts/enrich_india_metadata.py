"""Resumable metadata enricher for the Indian market replication panel.

Caches three free official sources under data/raw/:
  1. Macro-sector taxonomy (AMFI/BSE 12-sector level) for non-Nifty-Total-Market
     NSE equities via BSE public ComHeadernew API (data/raw/bse_master/industry_cache.json).
     Matches Nifty Total Market 22-industry list onto the exact same 12 macro sectors.
  2. Exact total & public equity shares from NSE Shareholding XBRL filings
     (2018_Q2 onward) into data/raw/nse_bhavcopy/derived_meta/xbrl_shares_cache.json.
     - xbrl-tier1: 1 earliest XBRL per target symbol (fast size-matching pool)
     - xbrl-full:  all 2018_Q2..2021_Q2 XBRLs for selected symbols (pilot + matched controls)
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime
import json
from pathlib import Path
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

UA_NSE = {"User-Agent": "Mozilla/5.0 (compatible; Evidrava-research/0.1)", "Referer": "https://www.nseindia.com/"}
UA_BSE = {"User-Agent": "Mozilla/5.0 (compatible; Evidrava-research/0.1)", "Referer": "https://www.bseindia.com/", "Accept": "application/json"}

# Maps NSE Nifty Total Market 22-industry labels to the 12 AMFI/BSE Macro Sectors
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

# Verified fallback for NSE-only pilot stock(s) absent from Nifty 750 and BSE active list
MANUAL_SECTOR_FALLBACK = {
    "INE00Y801016": {"symbol": "AKG", "sector": "Services", "industry": "Commodity Trading", "source": "manual_nse_only_fallback"},
    "INE514Y01020": {"symbol": "MOKSH", "sector": "Consumer Discretionary", "industry": "Gems, Jewellery And Watches", "source": "manual_nse_only_fallback"},
    "INE737W01013": {"symbol": "AKASH", "sector": "Industrials", "industry": "Civil Construction", "source": "manual_nse_only_fallback"},
}


def _iso_from_dmy_mon(text: str) -> str:
    text = (text or "").strip()
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def _load_json(path: Path, default):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _fetch_bse_sector(scrip_cd: str, isin: str, delay: float) -> tuple[str, dict | None]:
    url = f"https://api.bseindia.com/BseIndiaAPI/api/ComHeadernew/w?quotetype=EQ&scripcode={scrip_cd}"
    try:
        req = urllib.request.Request(url, headers=UA_BSE)
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8"))
        time.sleep(delay)
        sec = (d.get("Sector") or "").strip()
        ind = (d.get("Industry") or "").strip()
        if sec or ind:
            return isin, {
                "scrip_cd": scrip_cd,
                "sector": sec or "UNKNOWN",
                "industry": ind or "",
                "source": "bse_comheadernew",
            }
        return isin, {"scrip_cd": scrip_cd, "sector": "UNKNOWN", "industry": "", "source": "bse_empty"}
    except Exception:
        time.sleep(delay)
        return isin, None


def run_sectors(nse_dir: Path, bse_dir: Path, workers: int, delay: float, max_fetch: int) -> None:
    cache_path = bse_dir / "industry_cache.json"
    cache: dict[str, dict] = _load_json(cache_path, {})

    # Seed Nifty Total Market (0 HTTP calls)
    n_tm = nse_dir / "master" / "ind_niftytotalmarket_list.csv"
    nifty_isins: set[str] = set()
    if n_tm.is_file():
        with n_tm.open(encoding="utf-8-sig", newline="") as f:
            for raw in csv.DictReader(f):
                row = {k.strip(): (v or "").strip() for k, v in raw.items()}
                isin = row.get("ISIN Code", "")
                ind = row.get("Industry", "")
                if isin and ind:
                    nifty_isins.add(isin)
                    cache[isin] = {
                        "symbol": row.get("Symbol", ""),
                        "sector": NIFTY_TO_MACRO_SECTOR.get(ind, ind),
                        "industry": ind,
                        "source": "nifty_total_market",
                    }
    for isin, rec in MANUAL_SECTOR_FALLBACK.items():
        cache.setdefault(isin, rec)

    # Identify NSE active equities in BSE active list not yet cached
    bse_list = _load_json(bse_dir / "active_equities.json", [])
    bse_by_isin = {
        (r.get("ISIN_NUMBER") or "").strip(): (r.get("SCRIP_CD") or "").strip()
        for r in bse_list
        if (r.get("ISIN_NUMBER") or "").strip() and (r.get("SCRIP_CD") or "").strip()
    }
    eq_path = nse_dir / "master" / "EQUITY_L.csv"
    todo: list[tuple[str, str]] = []
    if eq_path.is_file():
        with eq_path.open(encoding="utf-8-sig", newline="") as f:
            for raw in csv.DictReader(f):
                row = {k.strip(): (v or "").strip() for k, v in raw.items()}
                isin = row.get("ISIN NUMBER", "")
                if isin and isin not in cache and isin in bse_by_isin:
                    todo.append((isin, bse_by_isin[isin]))
    # Also add any remaining BSE stocks present in MCAP18122026? EQUITY_L covers active NSE listings.
    todo = todo[:max_fetch]
    print(f"Sectors cached before fetch: {len(cache)} (Nifty750={len(nifty_isins)}), todo from BSE={len(todo)}")

    fetched = 0
    failed = 0
    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_fetch_bse_sector, sc, isin, delay) for isin, sc in todo]
            for i, fut in enumerate(as_completed(futs), 1):
                isin, rec = fut.result()
                if rec is not None:
                    cache[isin] = rec
                    fetched += 1
                else:
                    failed += 1
                if i % 200 == 0:
                    _save_json(cache_path, cache)
                    print(f"  progress {i}/{len(todo)} (fetched={fetched}, failed={failed})")
    _save_json(cache_path, cache)
    counts: dict[str, int] = {}
    for rec in cache.values():
        sec = rec.get("sector", "UNKNOWN")
        counts[sec] = counts.get(sec, 0) + 1
    print(json.dumps({"cache": str(cache_path), "total_cached": len(cache), "fetched": fetched, "failed": failed, "sectors": counts}, indent=2))


def _fetch_xbrl_counts(url: str, delay: float) -> dict | None:
    norm_url = url.replace("nsearchives.nseindia.in", "nsearchives.nseindia.com")
    try:
        req = urllib.request.Request(norm_url, headers=UA_NSE)
        with urllib.request.urlopen(req, timeout=20) as r:
            xml_bytes = r.read(10 * 1024 * 1024)
        time.sleep(delay)
        root = ET.fromstring(xml_bytes)
        total = public = pub_pct = None
        for el in root.iter():
            tag = el.tag.split("}")[-1]
            ctx = el.attrib.get("contextRef", "")
            txt = (el.text or "").strip()
            if not txt:
                continue
            if tag == "NumberOfShares" and ctx == "ShareholdingPatternI":
                total = int(round(float(txt)))
            elif tag == "NumberOfShares" and ctx == "PublicShareholdingI":
                public = int(round(float(txt)))
            elif tag == "ShareholdingAsAPercentageOfTotalNumberOfShares" and ctx == "PublicShareholdingI":
                pub_pct = float(txt)
        if total and total > 0:
            return {"total_shares": total, "public_shares": public, "public_pct": pub_pct, "xbrl_url": norm_url}
        return {"total_shares": None, "public_shares": public, "public_pct": pub_pct, "xbrl_url": norm_url}
    except Exception:
        time.sleep(delay)
        return None


def run_xbrl(nse_dir: Path, mode: str, symbols_filter: set[str] | None, workers: int, delay: float) -> None:
    cache_path = nse_dir / "derived_meta" / "xbrl_shares_cache.json"
    cache: dict[str, dict] = _load_json(cache_path, {})
    sdir = nse_dir / "shareholding"
    tasks: list[tuple[str, str, str, str]] = []  # (key, symbol, as_of_date, url)
    seen_symbol_tier1: set[str] = set()

    for jp in sorted(sdir.glob("*.json")):
        rows = json.loads(jp.read_text(encoding="utf-8"))
        for r in rows if isinstance(rows, list) else []:
            sym = (r.get("symbol") or "").strip().upper()
            url = (r.get("xbrl") or "").strip()
            if not sym or not url.endswith(".xml"):
                continue
            if symbols_filter is not None and sym not in symbols_filter:
                continue
            d_iso = _iso_from_dmy_mon(r.get("date") or "")
            if not d_iso:
                continue
            if mode == "xbrl-tier1":
                if sym in seen_symbol_tier1:
                    continue
                seen_symbol_tier1.add(sym)
            key = f"{sym}|{d_iso}"
            if key in cache:
                continue
            tasks.append((key, sym, d_iso, url))

    # Dedupe task keys
    uniq_tasks = {t[0]: t for t in tasks}
    todo = list(uniq_tasks.values())
    print(f"XBRL cache before fetch: {len(cache)}, mode={mode}, todo={len(todo)}")
    fetched = failed = 0
    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            fut_map = {ex.submit(_fetch_xbrl_counts, url, delay): (key, sym, d_iso) for key, sym, d_iso, url in todo}
            for i, fut in enumerate(as_completed(fut_map), 1):
                key, sym, d_iso = fut_map[fut]
                rec = fut.result()
                if rec is not None:
                    cache[key] = {"symbol": sym, "as_of_date": d_iso, **rec}
                    fetched += 1
                else:
                    failed += 1
                if i % 100 == 0:
                    _save_json(cache_path, cache)
                    print(f"  xbrl progress {i}/{len(todo)} (fetched={fetched}, failed={failed})")
    _save_json(cache_path, cache)
    print(json.dumps({"cache": str(cache_path), "total_cached": len(cache), "fetched": fetched, "failed": failed}, indent=2))


def main():
    p = argparse.ArgumentParser(description="Enrich cached NSE/BSE metadata (sectors & XBRL shares)")
    p.add_argument("--mode", choices=["sectors", "xbrl-tier1", "xbrl-full"], required=True)
    p.add_argument("--nse-dir", type=Path, default=Path("data/raw/nse_bhavcopy"))
    p.add_argument("--bse-dir", type=Path, default=Path("data/raw/bse_master"))
    p.add_argument("--symbols", nargs="*", help="Optional explicit symbol list")
    p.add_argument("--symbols-file", type=Path, help="Optional newline-separated symbols file")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--delay", type=float, default=0.05)
    p.add_argument("--max-fetch", type=int, default=3000)
    args = p.parse_args()

    if args.mode == "sectors":
        run_sectors(args.nse_dir, args.bse_dir, args.workers, args.delay, args.max_fetch)
        return

    syms: set[str] | None = None
    if args.symbols or args.symbols_file:
        syms = set()
        if args.symbols:
            syms.update(s.strip().upper() for s in args.symbols if s.strip())
        if args.symbols_file and args.symbols_file.is_file():
            syms.update(ln.strip().upper() for ln in args.symbols_file.read_text(encoding="utf-8").splitlines() if ln.strip())
    run_xbrl(args.nse_dir, args.mode, syms, args.workers, args.delay)


if __name__ == "__main__":
    main()
