"""Download and verify the public S1 Data bundle from Luo et al. (PLOS One, Aug 2026).

Source paper:
  Yuting Luo, Jian Zhang, Changlu Zhang, and Zhichao Ma (2026).
  "Risk assessment of stock market manipulation through the fusion of multi-source
  textual and trading data: Evidence from China's A-share market."
  PLOS One 21(8): e0343442. DOI: https://doi.org/10.1371/journal.pone.0343442

Downloads the official PMC supplementary ZIP (pone.0343442.s001.zip), safely
extracts `relevant data.xlsx` (ignoring __MACOSX metadata and preventing zip-slip),
and verifies the SHA-256 digest.

Usage:
  python scripts/download_base_paper_data.py
  python scripts/download_base_paper_data.py --verify-only
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "external" / "luo2026_s1"
S1_URL = "https://pmc.ncbi.nlm.nih.gov/articles/instance/13450784/bin/pone.0343442.s001.zip"
DOI_URL = "https://doi.org/10.1371/journal.pone.0343442"
EXPECTED_XLSX_SHA256 = "4ed0074ee6fed9b76f152679bf1d01e8e5efac1c97f9a87368ffdea655129547"
EXPECTED_XLSX_REL = Path("pone.0343442.s001") / "relevant data.xlsx"


def file_sha256(path: Path) -> str:
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> list[Path]:
    dest_resolved = dest_dir.resolve()
    extracted: list[Path] = []
    with ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            name = info.filename
            if "__MACOSX/" in name or name.endswith("/"):
                continue
            target = (dest_dir / name).resolve()
            if dest_resolved not in target.parents:
                raise RuntimeError(f"Refusing unsafe zip member path: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                dst.write(src.read())
            extracted.append(target)
    return extracted


def verify_xlsx(xlsx_path: Path) -> int:
    if not xlsx_path.exists():
        print(f"MISSING: {xlsx_path}")
        return 1
    actual = file_sha256(xlsx_path)
    ok = actual == EXPECTED_XLSX_SHA256
    print(f"File:     {xlsx_path}")
    print(f"Size:     {xlsx_path.stat().st_size:,} bytes")
    print(f"SHA-256:  {actual}")
    print(f"Expected: {EXPECTED_XLSX_SHA256}")
    print(f"Status:   {'VERIFIED' if ok else 'HASH_MISMATCH'}")
    return 0 if ok else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download and verify Luo et al. (2026) S1 Data.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--url", default=S1_URL)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    xlsx_path = args.out / EXPECTED_XLSX_REL
    if args.verify_only:
        return verify_xlsx(xlsx_path)

    if xlsx_path.exists() and not args.force:
        print("Existing S1 workbook found; verifying checksum (use --force to re-download).")
        rc = verify_xlsx(xlsx_path)
        if rc == 0:
            return 0
        print("Existing file failed verification; re-downloading...")

    args.out.mkdir(parents=True, exist_ok=True)
    zip_path = args.out / "pone.0343442.s001.zip"
    print(f"Downloading S1 bundle from:\n  {args.url}")
    req = Request(args.url, headers={"User-Agent": "EvidravaResearch/0.7 (+https://github.com/AyushBajaj7/Evidrava)"})
    try:
        with urlopen(req, timeout=60) as resp:
            data = resp.read()
    except (HTTPError, URLError, OSError) as exc:
        print(f"\nAutomatic download failed: {exc}", file=sys.stderr)
        print(
            "Fallback: open the paper's Supporting Information page manually, download "
            "pone.0343442.s001.zip (S1 Data), place `relevant data.xlsx` at:\n"
            f"  {xlsx_path}\n"
            f"and run: python scripts/download_base_paper_data.py --verify-only\n"
            f"Paper DOI: {DOI_URL}",
            file=sys.stderr,
        )
        return 1

    zip_path.write_bytes(data)
    print(f"Saved {zip_path} ({len(data):,} bytes, sha256={file_sha256(zip_path)[:16]}...)")
    extracted = safe_extract_zip(zip_path, args.out)
    # Handle zip archives that omit the top-level pone.0343442.s001/ directory
    if not xlsx_path.exists():
        found = [p for p in extracted if p.name.lower() == "relevant data.xlsx"]
        if found:
            xlsx_path.parent.mkdir(parents=True, exist_ok=True)
            found[0].replace(xlsx_path)
    return verify_xlsx(xlsx_path)


if __name__ == "__main__":
    raise SystemExit(main())
