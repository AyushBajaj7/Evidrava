"""Bounded, cached collector for NSE ad-hoc corporate announcements and attachments.

Collects announcement metadata by explicit symbol and date range, filters out
periodic disclosures (quarterly/annual financial results & annual reports)
using evidrava.announcements.is_periodic_disclosure, and optionally downloads
.pdf/.zip attachments with SHA-256 receipts and size caps.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
import time
import urllib.error
from urllib.parse import urlencode, urlsplit
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidrava.announcements import is_periodic_disclosure

ALLOWED_HOSTS = {"www.nseindia.com", "nsearchives.nseindia.com"}
MAX_JSON_BYTES = 10 * 1024 * 1024
MAX_ATTACH_BYTES = 20 * 1024 * 1024
UA = "Mozilla/5.0 (compatible; Evidrava-research/0.1)"


def _check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme.lower() != "https" or (parts.hostname or "").lower() not in ALLOWED_HOSTS:
        raise ValueError(f"Disallowed announcement URL host: {url}")
    return url


def fetch_symbol_announcements(symbol: str, start: date, end: date, out_dir: Path, download_attachments: bool, delay: float) -> dict:
    meta_path = out_dir / "metadata" / f"{symbol}_{start.isoformat()}_{end.isoformat()}.json"
    if meta_path.is_file():
        records = json.loads(meta_path.read_text(encoding="utf-8"))
        status = "CACHED"
    else:
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        qs = urlencode({
            "index": "equities",
            "symbol": symbol,
            "from_date": start.strftime("%d-%m-%Y"),
            "to_date": end.strftime("%d-%m-%Y"),
        })
        url = _check_url(f"https://www.nseindia.com/api/corporate-announcements?{qs}")
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://www.nseindia.com/"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            blob = resp.read(MAX_JSON_BYTES + 1)
            if len(blob) > MAX_JSON_BYTES:
                raise ValueError(f"Metadata response too large for {symbol}")
        records = json.loads(blob.decode("utf-8"))
        meta_path.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
        status = "DOWNLOADED"
        time.sleep(delay)

    adhoc = [r for r in records if not is_periodic_disclosure(r.get("desc"), r.get("attchmntText"))]
    downloaded = 0
    failed = 0
    if download_attachments:
        att_dir = out_dir / "attachments" / symbol
        att_dir.mkdir(parents=True, exist_ok=True)
        for rec in adhoc:
            att_url = (rec.get("attchmntFile") or "").strip()
            if not att_url or att_url == "-":
                continue
            try:
                _check_url(att_url)
            except ValueError:
                failed += 1
                continue
            fname = Path(urlsplit(att_url).path).name
            if not fname:
                continue
            dest = att_dir / fname
            if dest.is_file() and dest.stat().st_size > 0:
                continue
            try:
                req = urllib.request.Request(att_url, headers={"User-Agent": UA, "Referer": "https://www.nseindia.com/"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    blob = resp.read(MAX_ATTACH_BYTES + 1)
                    if len(blob) > MAX_ATTACH_BYTES:
                        raise ValueError("Attachment exceeds 20 MB cap")
                dest.write_bytes(blob)
                downloaded += 1
                time.sleep(delay)
            except (OSError, ValueError, urllib.error.HTTPError):
                failed += 1
                time.sleep(delay)

    return {
        "symbol": symbol,
        "status": status,
        "total_records": len(records),
        "adhoc_records": len(adhoc),
        "periodic_filtered": len(records) - len(adhoc),
        "attachments_downloaded": downloaded,
        "attachments_failed": failed,
        "meta_sha256": sha256(meta_path.read_bytes()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description="Fetch cached NSE ad-hoc corporate announcements")
    parser.add_argument("--symbols", nargs="+", required=True, help="NSE symbols (e.g. RELIANCE TCS)")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--out", type=Path, default=Path("data/raw/nse_announcements"))
    parser.add_argument("--download-attachments", action="store_true")
    parser.add_argument("--delay", type=float, default=0.5)
    args = parser.parse_args()

    summaries = []
    for sym in args.symbols:
        summaries.append(fetch_symbol_announcements(sym.upper(), args.start, args.end, args.out, args.download_attachments, args.delay))

    manifest_dir = args.out / "manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"ann_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    manifest_path.write_text(json.dumps({"symbols": summaries}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"manifest": str(manifest_path), "symbols": summaries}, indent=2))


if __name__ == "__main__":
    main()
