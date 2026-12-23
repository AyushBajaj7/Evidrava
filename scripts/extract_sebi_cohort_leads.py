"""Download official SEBI PDFs for NSE-matched candidate orders and extract provisional leads.

Strictly writes under data/raw/sebi_orders/nse_cohort/ (gitignored).
Reuses evidrava.sources URL/redirect safety checks.  Output CSV marks every row
PROVISIONAL_PDF_EXTRACTED — automated regex extraction NEVER substitutes for
human inspection of the linked PDF page before finalizing labels.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import Request, build_opener

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidrava.sources import PDF_LIMIT, PAGE_LIMIT, SafeRedirect, validate_source_url

UA = "Mozilla/5.0 (compatible; Evidrava-research/0.1)"
MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
DATE_TOK = (
    r"(?:\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s+\d{4}"
    r"|[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"
    r"|\d{1,2}[./-]\d{1,2}[./-]\d{4})"
)
INV_PERIOD_RE = re.compile(
    rf"(?:investigation\s+period|examination\s+period|period\s+(?:of|under)\s+(?:investigation|examination|review|reference)|during\s+the\s+period(?:\s+from)?)"
    rf"[^\n.;]{{0,120}}?({DATE_TOK})\s*(?:to|till|and|-|–|—)\s*({DATE_TOK})",
    re.IGNORECASE,
)
PFUTP_RE = re.compile(r"\bpfutp\b|fraudulent\s+and\s+unfair\s+trade\s+practices", re.IGNORECASE)
UPSI_RE = re.compile(r"\bupsi\b|unpublished\s+price\s+sensitive|pit\s+regulations?", re.IGNORECASE)
MANIP_RE = re.compile(r"manipulat|circular\s+trad|synchroniz|wash\s+trad|reversal\s+trad|artificial\s+volume|price\s+rig|front[- ]?run|pump\s+and\s+dump", re.IGNORECASE)
PDF_HREF_RE = re.compile(r"""(?:href|src)\s*=\s*["']([^"']*\.pdf[^"']*)["']""", re.IGNORECASE)
IFRAME_FILE_RE = re.compile(r"""web/\?file=([^"'&\s>]+)""", re.IGNORECASE)


def full_norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\b(m/s\.?|private|pvt\.?|limited|ltd\.?|company|co\.?|the|of)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def parse_date_tok(tok: str) -> str | None:
    t = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", tok.strip().replace(",", ""), flags=re.IGNORECASE)
    t = " ".join(t.split())
    m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", t)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return datetime(y, mo, d).date().isoformat()
        except ValueError:
            return None
    parts = t.split()
    if len(parts) == 3:
        if parts[0].isdigit() and parts[1].lower() in MONTH_MAP and parts[2].isdigit():
            try:
                return datetime(int(parts[2]), MONTH_MAP[parts[1].lower()], int(parts[0])).date().isoformat()
            except ValueError:
                return None
        if parts[1].isdigit() and parts[0].lower() in MONTH_MAP and parts[2].isdigit():
            try:
                return datetime(int(parts[2]), MONTH_MAP[parts[0].lower()], int(parts[1])).date().isoformat()
            except ValueError:
                return None
    return None


def load_nse_lookup(master_dir: Path) -> dict[str, tuple[str, str, str]]:
    nse: dict[str, tuple[str, str, str]] = {}
    sym_to_isin: dict[str, str] = {}
    with (master_dir / "EQUITY_L.csv").open(encoding="utf-8-sig", newline="") as f:
        for raw in csv.DictReader(f):
            row = {k.strip(): (v or "").strip() for k, v in raw.items()}
            sym, isin, nm = row["SYMBOL"], row["ISIN NUMBER"], row["NAME OF COMPANY"]
            sym_to_isin[sym] = isin
            k = full_norm(nm)
            if k and len(k) >= 6:
                nse[k] = (sym, isin, nm)
    nc = master_dir / "namechange.csv"
    if nc.is_file():
        with nc.open(encoding="utf-8-sig", newline="") as f:
            for raw in csv.DictReader(f):
                row = {k.strip(): (v or "").strip() for k, v in raw.items()}
                sym = row.get("SYMBOL", "")
                prev = ""
                for k2, v2 in row.items():
                    if "prev" in k2.lower() or "old" in k2.lower():
                        prev = v2
                if sym in sym_to_isin and prev:
                    kn = full_norm(prev)
                    if kn and len(kn) >= 6 and kn not in nse:
                        nse[kn] = (sym, sym_to_isin[sym], prev + " [former]")
    return nse


def fetch_bytes(url: str, limit: int, delay: float) -> tuple[bytes, int]:
    safe_url = validate_source_url(url)
    opener = build_opener(SafeRedirect())
    req = Request(safe_url, headers={"User-Agent": UA})
    with opener.open(req, timeout=30) as resp:
        blob = resp.read(limit + 1)
        if len(blob) > limit:
            raise ValueError(f"Response exceeds {limit} bytes")
        status = resp.status
    time.sleep(delay)
    return blob, status


def extract_pdf_url(page_html: str, page_url: str) -> str | None:
    if page_url.lower().endswith(".pdf"):
        return page_url
    m_web = IFRAME_FILE_RE.search(page_html)
    if m_web:
        cand = urljoin(page_url, m_web.group(1))
        try:
            return validate_source_url(cand)
        except ValueError:
            pass
    for raw_href in PDF_HREF_RE.findall(page_html):
        cand = urljoin(page_url, raw_href)
        if "file=" in cand:
            qs = parse_qs(urlsplit(cand).query)
            if "file" in qs:
                cand = urljoin(page_url, qs["file"][0])
        try:
            return validate_source_url(cand)
        except ValueError:
            continue
    return None


def main():
    parser = argparse.ArgumentParser(description="Fetch SEBI PDFs for NSE-matched manipulation candidates")
    parser.add_argument(
        "--candidates", nargs="+", type=Path,
        default=[
            Path("data/raw/sebi_orders/scrip-2022-2025/candidates.csv"),
            Path("data/raw/sebi_orders/scrip-2019-2021/candidates.csv"),
        ],
    )
    parser.add_argument("--master-dir", type=Path, default=Path("data/raw/nse_bhavcopy/master"))
    parser.add_argument("--out", type=Path, default=Path("data/raw/sebi_orders/nse_cohort"))
    parser.add_argument("--delay", type=float, default=0.5)
    args = parser.parse_args()

    nse = load_nse_lookup(args.master_dir)
    seen_urls: set[str] = set()
    matched: list[tuple[dict, list[tuple[str, str, str]]]] = []
    for cpath in args.candidates:
        with cpath.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if r["url"] in seen_urls:
                    continue
                seen_urls.add(r["url"])
                tn = " " + full_norm(r["title"]) + " "
                hits = [info for k, info in nse.items() if (" " + k + " ") in tn]
                best: dict[str, tuple[str, str, str]] = {}
                for sym, isin, nm in sorted(hits, key=lambda x: -len(x[2])):
                    best.setdefault(isin, (sym, isin, nm))
                if best:
                    matched.append((r, list(best.values())))

    pdf_dir = args.out / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []

    for idx, (rec, hits) in enumerate(matched, start=1):
        cid = f"NSE-ORD-{idx:03d}"
        cdir = pdf_dir / cid
        cdir.mkdir(parents=True, exist_ok=True)
        pdf_path = cdir / "source.pdf"
        page_path = cdir / "page.html"
        status = "OK"
        pdf_sha = ""
        page_count = 0
        has_pfutp = False
        has_upsi = False
        has_manip = False
        inv_start, inv_end, inv_page, inv_quote = "", "", "", ""
        err_msg = ""

        try:
            if not pdf_path.is_file():
                if rec["url"].lower().endswith(".pdf"):
                    raw_pdf, _ = fetch_bytes(rec["url"], PDF_LIMIT, args.delay)
                else:
                    if not page_path.is_file():
                        raw_page, _ = fetch_bytes(rec["url"], PAGE_LIMIT, args.delay)
                        page_path.write_bytes(raw_page)
                    page_html = page_path.read_text(encoding="utf-8", errors="replace")
                    purl = extract_pdf_url(page_html, rec["url"])
                    if not purl:
                        raise ValueError("No official SEBI PDF link found on listing page")
                    raw_pdf, _ = fetch_bytes(purl, PDF_LIMIT, args.delay)
                pdf_path.write_bytes(raw_pdf)

            raw_pdf = pdf_path.read_bytes()
            pdf_sha = sha256(raw_pdf).hexdigest()
            reader = PdfReader(BytesIO(raw_pdf))
            if reader.is_encrypted:
                status = "ENCRYPTED"
            else:
                page_count = len(reader.pages)
                texts = [((p.extract_text() or "")) for p in reader.pages[:60]]
                full_text = "\n".join(texts)
                has_pfutp = bool(PFUTP_RE.search(full_text))
                has_upsi = bool(UPSI_RE.search(full_text))
                has_manip = bool(MANIP_RE.search(full_text))
                for pno, ptxt in enumerate(texts, start=1):
                    norm_txt = " ".join(ptxt.split())
                    m = INV_PERIOD_RE.search(norm_txt)
                    if m:
                        s_iso = parse_date_tok(m.group(1))
                        e_iso = parse_date_tok(m.group(2))
                        if s_iso and e_iso and s_iso <= e_iso:
                            inv_start, inv_end, inv_page = s_iso, e_iso, str(pno)
                            inv_quote = m.group(0)[:240]
                            break
        except Exception as exc:
            status = "ERROR"
            err_msg = f"{type(exc).__name__}: {exc}"

        for sym, isin, nm in hits:
            results.append({
                "order_id": cid,
                "listing_date": rec["listing_date"],
                "smid": rec["smid"],
                "symbol": sym,
                "isin": isin,
                "nse_company_name": nm,
                "title": rec["title"],
                "url": rec["url"],
                "pdf_status": status,
                "pdf_pages": page_count,
                "pdf_sha256": pdf_sha,
                "mentions_pfutp": has_pfutp,
                "mentions_upsi_pit": has_upsi,
                "mentions_manipulation": has_manip,
                "provisional_start": inv_start,
                "provisional_end": inv_end,
                "period_pdf_page": inv_page,
                "period_quote": inv_quote,
                "verification_status": "PROVISIONAL_PDF_EXTRACTED",
                "error": err_msg,
            })
        print(f"{cid} [{status}] {[(h[0]) for h in hits]} pfutp={has_pfutp} upsi={has_upsi} period={inv_start}..{inv_end}", flush=True)

    out_csv = args.out / "nse_cohort_provisional.csv"
    fields = list(results[0].keys()) if results else []
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(results)

    summary = {
        "kind": "sebi-nse-cohort-provisional",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "orders_processed": len(matched),
        "order_isin_rows": len(results),
        "pfutp_rows": sum(1 for r in results if r["mentions_pfutp"]),
        "pfutp_with_extracted_period": sum(1 for r in results if r["mentions_pfutp"] and r["provisional_start"]),
        "csv_sha256": sha256(out_csv.read_bytes()).hexdigest(),
    }
    (args.out / "manifest.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
