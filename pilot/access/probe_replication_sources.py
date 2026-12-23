"""Bounded historical-depth probes for Luo et al. (2026) India replication.

Preserves all earlier probe outputs. Performs sequential GET requests with
explicit timeouts and no bypass/evasion logic. Retains metadata only in JSON.
"""
import csv
import datetime as dt
import hashlib
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_BYTES = 5 * 1024 * 1024
UA = "Mozilla/5.0 (compatible; Evidrava-research-probe/0.1)"

PROBES = [
    # 1. NSE index daily close archives (includes Nifty 50, Nifty 500, etc.)
    {
        "group": "nse_indices",
        "name": "ind_close_all_2015-01-02",
        "url": "https://nsearchives.nseindia.com/content/indices/ind_close_all_02012015.csv",
    },
    {
        "group": "nse_indices",
        "name": "ind_close_all_2020-01-02",
        "url": "https://nsearchives.nseindia.com/content/indices/ind_close_all_02012020.csv",
    },
    {
        "group": "nse_indices",
        "name": "ind_close_all_2025-01-02",
        "url": "https://nsearchives.nseindia.com/content/indices/ind_close_all_02012025.csv",
    },
    # 2. NSE equity master & sector/industry lists
    {
        "group": "nse_master",
        "name": "EQUITY_L",
        "url": "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    },
    {
        "group": "nse_master",
        "name": "ind_nifty500list",
        "url": "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
    },
    # 3. NSE PR / Market-cap snapshot archive check (gives historical shares/mcap?)
    {
        "group": "nse_mcap",
        "name": "mcap_2020-01-02",
        "url": "https://nsearchives.nseindia.com/archives/equities/mcap/mcap02012020.csv",
    },
    {
        "group": "nse_mcap",
        "name": "pr_2020-01-02_zip",
        "url": "https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR020120.zip",
    },
    {
        "group": "nse_mcap",
        "name": "pr_2025-01-02_zip",
        "url": "https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR020125.zip",
    },
    # 4. NSE corporate announcements API depth (no cookie bypass, single direct GET)
    {
        "group": "nse_announcements",
        "name": "ann_2015-01",
        "url": "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=01-01-2015&to_date=05-01-2015",
    },
    {
        "group": "nse_announcements",
        "name": "ann_2020-01",
        "url": "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=01-01-2020&to_date=05-01-2020",
    },
    {
        "group": "nse_announcements",
        "name": "ann_2024-01",
        "url": "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=01-01-2024&to_date=05-01-2024",
    },
    # 5. NSE shareholding pattern master API
    {
        "group": "nse_shareholding",
        "name": "shp_2020",
        "url": "https://www.nseindia.com/api/corporate-share-holdings-master?index=equities&from_date=01-01-2020&to_date=31-03-2020",
    },
    {
        "group": "nse_shareholding",
        "name": "shp_2024",
        "url": "https://www.nseindia.com/api/corporate-share-holdings-master?index=equities&from_date=01-01-2024&to_date=31-03-2024",
    },
    # 6. NSE corporate actions API (2015 vs 2020)
    {
        "group": "nse_corp_actions",
        "name": "ca_2015-01",
        "url": "https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date=01-01-2015&to_date=15-01-2015",
    },
    {
        "group": "nse_corp_actions",
        "name": "ca_2020-01",
        "url": "https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date=01-01-2020&to_date=15-01-2020",
    },
    # 7. BSE announcements API check
    {
        "group": "bse_announcements",
        "name": "bse_ann_2020-01",
        "url": "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=1&strCat=-1&strPrevDate=20200101&strScrip=&strSearch=P&strToDate=20200105&strType=C&subcategory=-1",
    },
    # 8. GDELT free news proxy check
    {
        "group": "gdelt_news",
        "name": "gdelt_sample",
        "url": "https://api.gdeltproject.org/api/v2/doc/doc?query=%22Reliance%20Industries%22%20sourcecountry:IN&mode=ArtList&maxrecords=3&format=json&startdatetime=20240101000000&enddatetime=20240105235959",
    },
]


def run_probe(item):
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    t0 = time.perf_counter()
    res = {**item, "started_at_utc": started, "http_status": None, "result": "NOT_COMPLETED"}
    headers = {"User-Agent": UA, "Accept": "*/*"}
    if "bseindia.com" in item["url"]:
        headers["Referer"] = "https://www.bseindia.com/"
    elif "www.nseindia.com/api/" in item["url"]:
        headers["Referer"] = "https://www.nseindia.com/"
    try:
        req = urllib.request.Request(item["url"], headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            res["http_status"] = resp.status
            res["content_type"] = resp.headers.get("Content-Type")
            raw = resp.read(MAX_BYTES + 1)
        res["truncated"] = len(raw) > MAX_BYTES
        raw = raw[:MAX_BYTES]
        res["bytes"] = len(raw)
        res["sha256"] = hashlib.sha256(raw).hexdigest()
        ct = (res.get("content_type") or "").lower()
        if "json" in ct or raw[:1] in (b"{", b"["):
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            if isinstance(parsed, list):
                res["record_count"] = len(parsed)
                res["sample_keys"] = list(parsed[0].keys()) if parsed and isinstance(parsed[0], dict) else []
                res["sample_dates"] = [
                    {k: r.get(k) for k in r if "dt" in k.lower() or "date" in k.lower()}
                    for r in parsed[:2] if isinstance(r, dict)
                ]
            elif isinstance(parsed, dict):
                res["top_keys"] = list(parsed.keys())
                for k in ("Table", "articles", "data"):
                    if isinstance(parsed.get(k), list):
                        res["record_count"] = len(parsed[k])
                        if parsed[k] and isinstance(parsed[k][0], dict):
                            res["sample_keys"] = list(parsed[k][0].keys())
                        break
        elif "csv" in ct or item["url"].endswith(".csv"):
            text = raw.decode("utf-8-sig", errors="replace")
            rows = list(csv.DictReader(io.StringIO(text)))
            res["record_count"] = len(rows)
            res["headers"] = [h.strip() for h in (rows[0].keys() if rows else [])]
            if rows and item["group"] == "nse_indices":
                idx_names = [r.get("Index Name", "").strip() for r in rows]
                res["has_nifty50"] = any(n.lower() == "nifty 50" for n in idx_names)
                res["has_nifty500"] = any(n.lower() == "nifty 500" for n in idx_names)
        elif "zip" in ct or item["url"].endswith(".zip"):
            import zipfile
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                res["zip_members"] = [(i.filename, i.file_size) for i in zf.infolist()[:30]]
        res["result"] = "OK"
    except urllib.error.HTTPError as exc:
        res["http_status"] = exc.code
        res["result"] = "HTTP_ERROR"
        res["error"] = str(exc)
    except Exception as exc:
        res["result"] = "ERROR"
        res["error"] = f"{type(exc).__name__}: {exc}"
    res["elapsed_seconds"] = round(time.perf_counter() - t0, 3)
    return res


def main():
    out_path = HERE / f"probe_replication_sources_{dt.date.today().isoformat()}.json"
    if out_path.exists():
        raise SystemExit(f"Output exists: {out_path}; refusing to overwrite.")
    results = []
    for i, item in enumerate(PROBES):
        r = run_probe(item)
        results.append(r)
        print(json.dumps({
            "name": r["name"], "status": r["http_status"], "result": r["result"],
            "bytes": r.get("bytes"), "records": r.get("record_count"),
            "error": r.get("error"),
        }), flush=True)
        if i + 1 < len(PROBES):
            time.sleep(0.5)
    report = {
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "purpose": "Phase 0 free-data depth probe for Luo et al. (2026) India replication",
        "request_policy": "Sequential GET, no retries, no cookie/anti-bot bypass, metadata retained only",
        "probes": results,
    }
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Saved: {out_path}", flush=True)


if __name__ == "__main__":
    main()
