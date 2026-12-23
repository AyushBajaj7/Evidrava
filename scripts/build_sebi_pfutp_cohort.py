"""Discover candidate SEBI PFUTP / market-manipulation orders for Luo et al. (2026) replication.

Writes strictly under data/raw/sebi_orders/<out>/ (never modifies pilot/screening/
or working/screening_30.csv).  Every discovered record is marked
PENDING_HUMAN_VERIFICATION — regex/title matching is candidate discovery only,
not legal classification or ground-truth labeling.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlencode, urlparse
from urllib.request import Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidrava.sources import SafeRedirect, validate_source_url

LISTING_URL = "https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp"
REFERER = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=2&ssid=9&smid=0"
UA = "Mozilla/5.0 (compatible; Evidrava-research/0.1)"

# Title/search terms for PFUTP / trade-based & information-based manipulation discovery
DISCOVERY_PATTERNS = (
    re.compile(r"\bmanipulat", re.IGNORECASE),
    re.compile(r"\bcircular\s+trad", re.IGNORECASE),
    re.compile(r"\bsynchroniz", re.IGNORECASE),
    re.compile(r"\bwash\s+trad", re.IGNORECASE),
    re.compile(r"\bprice\s+rig", re.IGNORECASE),
    re.compile(r"\bfront[- ]?run", re.IGNORECASE),
    re.compile(r"\bpump\s+and\s+dump\b", re.IGNORECASE),
    re.compile(r"\bpfutp\b", re.IGNORECASE),
    re.compile(r"\breversal\s+trad", re.IGNORECASE),
    re.compile(r"\bself[- ]?trad", re.IGNORECASE),
    re.compile(r"\bspoof", re.IGNORECASE),
    re.compile(r"\blayering\b", re.IGNORECASE),
    re.compile(r"\bscrip\b", re.IGNORECASE),
    re.compile(r"\bin\s+the\s+matter\s+of\b", re.IGNORECASE),
)
EXCLUDE_TITLE_PATTERNS = (
    re.compile(r"\bscores\b", re.IGNORECASE),
    re.compile(r"\binvestor\s+grievance", re.IGNORECASE),
    re.compile(r"\badjudication\s+order.*\bdisclosure\b", re.IGNORECASE),
    re.compile(r"\btakeover\b|\bsast\b", re.IGNORECASE),
    re.compile(r"\bpit\s+regulations?\b|\binsider\s+trading\b", re.IGNORECASE),
    re.compile(r"\billiquid\s+stock\s+options?\b|\bstock\s+options?\b", re.IGNORECASE),
)

SMID_LABELS = {
    "0": "-- All Sub Section List --",
    "2": "Orders of Chairperson/Members",
    "6": "Orders of Adjudicating Officer",
}


class ListingRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[dict] = []
        self.cells: list[str] | None = None
        self.cell: list[str] | None = None
        self.href: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.cells, self.href = [], None
        elif tag == "td" and self.cells is not None:
            self.cell = []
        elif tag == "a" and self.cell is not None:
            href = dict(attrs).get("href", "")
            if urlparse(href).netloc in ("www.sebi.gov.in", "sebi.gov.in") and self.href is None:
                self.href = href

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.cells.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.cells is not None:
            if len(self.cells) == 2 and self.href:
                try:
                    d_iso = datetime.strptime(self.cells[0], "%b %d, %Y").date().isoformat()
                except ValueError:
                    d_iso = self.cells[0]
                self.rows.append({"listing_date": d_iso, "title": self.cells[1], "url": self.href})
            self.cells, self.cell = None, None


def is_candidate_title(title: str) -> tuple[bool, list[str]]:
    if any(p.search(title) for p in EXCLUDE_TITLE_PATTERNS):
        return False, []
    matched = [p.pattern for p in DISCOVERY_PATTERNS if p.search(title)]
    # Require a strong manipulation keyword OR "in the matter of" (flagged separately for review)
    strong = [m for m in matched if "in\\s+the" not in m]
    if strong:
        return True, strong
    if matched:
        return True, ["broad_matter_lead"]
    return False, []


def fetch_listing_page(from_date: str, to_date: str, smid: str, page: int, search: str, cache_dir: Path, delay: float) -> tuple[list[dict], int]:
    slug = f"smid_{smid}_s_{re.sub(r'[^a-zA-Z0-9]+', '_', search).strip('_') or 'all'}_{from_date}_{to_date}_p{page}"
    html_path = cache_dir / f"{slug}.html"
    meta_path = cache_dir / f"{slug}.meta.json"
    if html_path.is_file():
        body = html_path.read_bytes()
    else:
        cache_dir.mkdir(parents=True, exist_ok=True)
        params = dict(
            nextValue="1",
            next="s" if page == 0 else "n",
            search=search,
            fromDate=from_date,
            toDate=to_date,
            fromYear="",
            toYear="",
            deptId="-1",
            sid="2",
            ssid="9",
            smid=smid,
            ssidhidden="9",
            intmid="-1",
            sText="Enforcement",
            ssText="Orders",
            smText=SMID_LABELS.get(smid, "-- All Sub Section List --"),
            doDirect="-1" if page == 0 else str(page),
        )
        validate_source_url(LISTING_URL)
        opener = build_opener(SafeRedirect())
        req = Request(
            LISTING_URL,
            data=urlencode(params).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": REFERER, "User-Agent": UA},
        )
        with opener.open(req, timeout=30) as resp:
            body = resp.read(2_000_000)
            status = resp.status
        html_path.write_bytes(body)
        meta_path.write_text(json.dumps({
            "parameters": params,
            "http_status": status,
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "sha256": sha256(body).hexdigest(),
        }, indent=2) + "\n", encoding="utf-8")
        time.sleep(delay)

    text = body.decode("utf-8", errors="replace")
    m = re.search(r"([\d,]+)\s+to\s+([\d,]+)\s+of\s+([\d,]+)\s+records", text)
    total = int(m.group(3).replace(",", "")) if m else 0
    parser = ListingRows()
    parser.feed(text)
    return parser.rows, total


def main():
    parser = argparse.ArgumentParser(description="Discover candidate SEBI PFUTP / manipulation orders")
    parser.add_argument("--from-date", default="01-01-2022", help="DD-MM-YYYY lower bound")
    parser.add_argument("--to-date", default="31-12-2025", help="DD-MM-YYYY upper bound")
    parser.add_argument("--smid", nargs="+", default=["2", "6"], help="SEBI order category IDs (2=WTM, 6=AO)")
    parser.add_argument("--search", default="scrip", help="SEBI listing search keyword (empty for all; 'scrip' yields the cleanest equity-manipulation recall)")
    parser.add_argument("--max-pages", type=int, default=5, help="Max listing pages per smid")
    parser.add_argument("--delay", type=float, default=0.6)
    parser.add_argument("--out", type=Path, default=Path("data/raw/sebi_orders/pfutp-2022-2025"))
    args = parser.parse_args()

    cache_dir = args.out / "pages"
    seen_urls: set[str] = set()
    candidates: list[dict] = []
    totals: dict[str, int] = {}

    for smid in args.smid:
        for page in range(args.max_pages):
            rows, total = fetch_listing_page(args.from_date, args.to_date, smid, page, args.search, cache_dir, args.delay)
            if page == 0:
                totals[f"smid_{smid}"] = total
            if not rows:
                break
            for row in rows:
                if row["url"] in seen_urls:
                    continue
                seen_urls.add(row["url"])
                keep, reasons = is_candidate_title(row["title"])
                if not keep:
                    continue
                candidates.append({
                    "candidate_id": f"SEBI-CAND-{len(candidates)+1:04d}",
                    "smid": smid,
                    "listing_date": row["listing_date"],
                    "title": row["title"],
                    "url": row["url"],
                    "match_reasons": ";".join(reasons),
                    "verification_status": "PENDING_HUMAN_VERIFICATION",
                    "isin": "",
                    "symbol": "",
                    "violation_start": "",
                    "violation_end": "",
                    "evidence_locator": "",
                    "notes": "",
                })
            if (page + 1) * 25 >= total:
                break

    args.out.mkdir(parents=True, exist_ok=True)
    csv_path = args.out / "candidates.csv"
    fields = [
        "candidate_id", "smid", "listing_date", "title", "url", "match_reasons",
        "verification_status", "isin", "symbol", "violation_start", "violation_end",
        "evidence_locator", "notes",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(candidates)

    manifest = {
        "kind": "sebi-pfutp-candidate-discovery",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "from_date": args.from_date,
        "to_date": args.to_date,
        "search": args.search,
        "smid_totals_reported": totals,
        "unique_rows_scanned": len(seen_urls),
        "candidates_retained": len(candidates),
        "candidates_csv_sha256": sha256(csv_path.read_bytes()).hexdigest(),
        "limitations": [
            "Title keyword discovery does not establish PFUTP violation, cash-equity scope, or first disclosure date.",
            "Every candidate must be opened and verified against the official PDF before setting ISIN or violation dates.",
            "Does not modify pilot/screening/ or working/screening_30.csv.",
        ],
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
