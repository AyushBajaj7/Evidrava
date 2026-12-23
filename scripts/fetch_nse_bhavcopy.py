"""Resumable, cached fetcher for official NSE archives used in Luo et al. (2026) India replication.

Fetches (skipping any file already cached on disk):
  - Master files: EQUITY_L.csv, namechange.csv, symbolchange.csv, ind_nifty500list.csv
  - Daily Bhavcopy ZIP (legacy pre-2024-07-08, UDiFF from 2024-07-08)
  - Daily PR bundle ZIP (contains MCAP*.csv in recent years)
  - Daily index close CSV (ind_close_all_DDMMYYYY.csv; handles CNX/Nifty aliases)
  - Quarterly shareholding pattern JSON (Q1 2016 onward)
  - Corporate actions JSON (bounded windows)

All files are written under --out (default: data/raw/nse_bhavcopy) with SHA-256 manifests.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidrava.bhavcopy import bhavcopy_url, index_close_url, pr_zip_url

MAX_BYTES = 25 * 1024 * 1024
UA = "Mozilla/5.0 (compatible; Evidrava-research/0.1)"
MASTER_FILES = {
    "EQUITY_L.csv": "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "namechange.csv": "https://nsearchives.nseindia.com/content/equities/namechange.csv",
    "symbolchange.csv": "https://nsearchives.nseindia.com/content/equities/symbolchange.csv",
    "ind_nifty500list.csv": "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
}


def download_cached(url: str, dest: Path, delay: float = 0.4, referer: str | None = None) -> dict:
    if dest.is_file() and dest.stat().st_size > 0:
        return {
            "url": url,
            "path": str(dest),
            "status": "CACHED",
            "bytes": dest.stat().st_size,
            "sha256": sha256(dest.read_bytes()).hexdigest(),
        }
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": UA, "Accept": "*/*"}
    if referer:
        headers["Referer"] = referer
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            blob = resp.read(MAX_BYTES + 1)
            if len(blob) > MAX_BYTES:
                raise ValueError("Response exceeds 25 MB safety limit")
            code = resp.status
        dest.write_bytes(blob)
        time.sleep(delay)
        return {
            "url": url,
            "path": str(dest),
            "status": "DOWNLOADED",
            "http_status": code,
            "bytes": len(blob),
            "sha256": sha256(blob).hexdigest(),
        }
    except urllib.error.HTTPError as exc:
        time.sleep(delay)
        return {"url": url, "path": str(dest), "status": "HTTP_ERROR", "http_status": exc.code, "error": str(exc)}
    except Exception as exc:
        time.sleep(delay)
        return {"url": url, "path": str(dest), "status": "ERROR", "error": f"{type(exc).__name__}: {exc}"}


def weekdays(start: date, end: date):
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            yield cur
        cur += timedelta(days=1)


def quarter_ranges(start_year: int, end_year: int):
    for yr in range(start_year, end_year + 1):
        yield yr, 1, f"01-01-{yr}", f"31-03-{yr}"
        yield yr, 2, f"01-04-{yr}", f"30-06-{yr}"
        yield yr, 3, f"01-07-{yr}", f"30-09-{yr}"
        yield yr, 4, f"01-10-{yr}", f"31-12-{yr}"


def main():
    parser = argparse.ArgumentParser(description="Fetch cached official NSE market archives")
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="Start date YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="End date YYYY-MM-DD")
    parser.add_argument("--out", type=Path, default=Path("data/raw/nse_bhavcopy"))
    parser.add_argument("--include-pr", action="store_true", help="Also fetch PRDDMMYY.zip (for MCAP*.csv)")
    parser.add_argument("--include-shareholding", action="store_true", help="Also fetch quarterly shareholding JSON")
    parser.add_argument("--include-corp-actions", action="store_true", help="Also fetch yearly corporate actions JSON")
    parser.add_argument("--delay", type=float, default=0.4, help="Seconds between HTTP requests")
    parser.add_argument("--max-days", type=int, default=400, help="Safety cap on weekdays per invocation")
    args = parser.parse_args()

    if args.end < args.start:
        raise SystemExit("--end must be on or after --start")
    days = list(weekdays(args.start, args.end))
    if len(days) > args.max_days:
        raise SystemExit(f"Range has {len(days)} weekdays, exceeding --max-days={args.max_days}; chunk your request.")

    receipts: list[dict] = []
    # 1. Master files
    for name, url in MASTER_FILES.items():
        receipts.append(download_cached(url, args.out / "master" / name, delay=args.delay))

    # 2. Daily Bhavcopy + index close (+ optional PR bundle)
    for d in days:
        fmt, url = bhavcopy_url(d)
        receipts.append(download_cached(url, args.out / "bhavcopy" / fmt / f"{d.isoformat()}.csv.zip", delay=args.delay))
        idx_url = index_close_url(d)
        receipts.append(download_cached(idx_url, args.out / "indices" / f"{d.isoformat()}.csv", delay=args.delay))
        if args.include_pr:
            receipts.append(download_cached(pr_zip_url(d), args.out / "pr" / f"{d.isoformat()}.zip", delay=args.delay))

    # 3. Optional quarterly shareholding patterns (available Q1 2016+)
    if args.include_shareholding:
        for yr, q, fd, td in quarter_ranges(max(2016, args.start.year), args.end.year):
            url = f"https://www.nseindia.com/api/corporate-share-holdings-master?index=equities&from_date={fd}&to_date={td}"
            receipts.append(download_cached(
                url, args.out / "shareholding" / f"{yr}_Q{q}.json",
                delay=max(0.6, args.delay), referer="https://www.nseindia.com/",
            ))

    # 4. Optional corporate actions (by year)
    if args.include_corp_actions:
        for yr in range(args.start.year, args.end.year + 1):
            url = f"https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date=01-01-{yr}&to_date=31-12-{yr}"
            receipts.append(download_cached(
                url, args.out / "corp_actions" / f"{yr}.json",
                delay=max(0.6, args.delay), referer="https://www.nseindia.com/",
            ))

    counts: dict[str, int] = {}
    for r in receipts:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    manifest_dir = args.out / "manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"fetch_{args.start.isoformat()}_{args.end.isoformat()}.json"
    manifest_path.write_text(json.dumps({
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "start": args.start.isoformat(),
        "end": args.end.isoformat(),
        "counts": counts,
        "receipts": receipts,
    }, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"manifest": str(manifest_path), "counts": counts}, indent=2))


if __name__ == "__main__":
    main()
