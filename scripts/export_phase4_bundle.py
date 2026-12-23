"""Export a self-contained Google Colab / Kaggle bundle for Phase 4 BERT+MIL & Fusion.

Bundles ONLY the matched firm-months from an existing Indian panel directory
(e.g. data/derived/panel_monthly/expanded-v1/) together with their non-periodic
announcement texts (attchmntText summaries, or extracted PDF/ZIP full texts if
attachments have been downloaded locally under data/raw/nse_announcements/attachments/).

Outputs (under --out, gitignored):
  - panel_matched.csv
  - ann_texts_matched.jsonl   (one JSON record per non-periodic announcement)
  - manifest.json             (counts, coverage, text lengths, SHA-256 checksums)
  - optionally <out>.zip      (--zip) for single-file upload to Colab / Kaggle
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evidrava.announcements import is_periodic_disclosure
from scripts.build_indian_panel import load_announcements, load_symbol_change_map


def build_bundle(panel_dir: Path, nse_dir: Path, bse_dir: Path, ann_dir: Path, out_dir: Path, make_zip: bool) -> dict:
    panel_csv = panel_dir / "panel_matched.csv"
    if not panel_csv.is_file():
        raise SystemExit(f"Missing panel_matched.csv under {panel_dir}")
    if out_dir.exists():
        raise SystemExit(f"Output exists: {out_dir}; choose a new directory.")

    with panel_csv.open(encoding="utf-8", newline="") as f:
        panel_rows = list(csv.DictReader(f))
    target_keys = {(r["isin"], r["month"]) for r in panel_rows}

    sym_change = load_symbol_change_map(nse_dir / "master")
    sym_to_canon: dict[str, str] = {}
    eq_path = nse_dir / "master" / "EQUITY_L.csv"
    if eq_path.is_file():
        with eq_path.open(encoding="utf-8-sig", newline="") as f:
            for raw in csv.DictReader(f):
                row = {k.strip(): (v or "").strip() for k, v in raw.items()}
                sym = row.get("SYMBOL", "").upper()
                isin = row.get("ISIN NUMBER", "")
                if sym and isin:
                    sym_to_canon[sym_change.get(sym, sym)] = isin
    for r in panel_rows:
        ns = sym_change.get(r["symbol"].upper(), r["symbol"].upper())
        sym_to_canon.setdefault(ns, r["isin"])

    anns = load_announcements(ann_dir, bse_dir / "active_equities.json")
    kept: list[dict] = []
    seen_rec: set[tuple[str, str, str, str]] = set()
    for a in anns:
        if is_periodic_disclosure(a.get("desc"), a.get("text")):
            continue
        raw_isin = (a.get("isin") or "").strip()
        ns = sym_change.get((a.get("symbol") or "").upper(), (a.get("symbol") or "").upper())
        c_isin = sym_to_canon.get(ns, raw_isin)
        mk = (a.get("date") or "")[:7]
        if (c_isin, mk) not in target_keys:
            continue
        text = " ".join((a.get("text") or "").split())
        if not text:
            continue
        desc = " ".join((a.get("desc") or "").split())
        dedup_key = (c_isin, a["date"], desc, text[:160])
        if dedup_key in seen_rec:
            continue
        seen_rec.add(dedup_key)
        kept.append({
            "isin": c_isin,
            "symbol": a.get("symbol", ""),
            "month": mk,
            "date": a["date"],
            "desc": desc,
            "text": text,
        })

    kept.sort(key=lambda r: (r["isin"], r["month"], r["date"], r["desc"]))
    out_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(panel_csv, out_dir / "panel_matched.csv")
    jsonl_path = out_dir / "ann_texts_matched.jsonl"
    with jsonl_path.open("w", encoding="utf-8", newline="\n") as f:
        for rec in kept:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    cov_keys = {(r["isin"], r["month"]) for r in kept}
    lengths = sorted(len(r["text"]) for r in kept)
    summary = {
        "kind": "phase4-bert-mil-bundle",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_panel_dir": str(panel_dir),
        "matched_firm_months": len(target_keys),
        "matched_firm_months_with_text": len(cov_keys),
        "text_coverage_ratio": round(len(cov_keys) / max(1, len(target_keys)), 4),
        "total_announcements": len(kept),
        "text_char_length_stats": {
            "min": lengths[0] if lengths else 0,
            "median": lengths[len(lengths) // 2] if lengths else 0,
            "max": lengths[-1] if lengths else 0,
        },
        "text_source_note": "Uses cached NSE/BSE announcement summary text (attchmntText / HEADLINE) unless PDF attachments are cached under data/raw/nse_announcements/attachments/.",
        "files": {
            "panel_matched.csv": sha256((out_dir / "panel_matched.csv").read_bytes()).hexdigest(),
            "ann_texts_matched.jsonl": sha256(jsonl_path.read_bytes()).hexdigest(),
        },
        "research_decision": "NOT_EVALUATED",
    }
    (out_dir / "manifest.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    if make_zip:
        zip_path = out_dir.with_suffix(".zip")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(out_dir.iterdir()):
                zf.write(p, arcname=p.name)
        summary["zip_path"] = str(zip_path)
        summary["zip_bytes"] = zip_path.stat().st_size
    return summary


def main():
    p = argparse.ArgumentParser(description="Export Phase 4 BERT+MIL upload bundle for Colab/Kaggle")
    p.add_argument("--panel-dir", type=Path, default=Path("data/derived/panel_monthly/expanded-v1"))
    p.add_argument("--nse-dir", type=Path, default=Path("data/raw/nse_bhavcopy"))
    p.add_argument("--bse-dir", type=Path, default=Path("data/raw/bse_master"))
    p.add_argument("--ann-dir", type=Path, default=Path("data/raw/nse_announcements"))
    p.add_argument("--out", type=Path, default=Path("data/derived/phase4_bundle/expanded-v1"))
    p.add_argument("--zip", action="store_true", help="Also create a single upload ZIP alongside --out")
    args = p.parse_args()
    print(json.dumps(build_bundle(args.panel_dir, args.nse_dir, args.bse_dir, args.ann_dir, args.out, args.zip), indent=2))


if __name__ == "__main__":
    main()
