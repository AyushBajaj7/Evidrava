"""Parsers for NSE daily cash-equity Bhavcopy, MCAP, and index close archives.

Supports both the legacy NSE Bhavcopy format (before 2024-07-08) and the
UDiFF format (from 2024-07-08 onward), plus PR bundle MCAP*.csv files and
ind_close_all_DDMMYYYY.csv (including pre-Nov-2015 CNX index aliases).
"""
from __future__ import annotations

import csv
from datetime import date, datetime
import io
from pathlib import Path
import zipfile

UDIFF_START = date(2024, 7, 8)
MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024

UNIFIED_DAILY_FIELDS = [
    "date", "isin", "symbol", "series", "open", "high", "low", "close",
    "prev_close", "volume", "value", "trades", "shares_outstanding", "market_cap",
]

LEGACY_REQUIRED = {
    "SYMBOL", "SERIES", "OPEN", "HIGH", "LOW", "CLOSE", "PREVCLOSE",
    "TOTTRDQTY", "TOTTRDVAL", "TIMESTAMP", "ISIN",
}
UDIFF_REQUIRED = {
    "TradDt", "ISIN", "TckrSymb", "SctySrs", "OpnPric", "HghPric", "LwPric",
    "ClsPric", "PrvsClsgPric", "TtlTradgVol", "TtlTrfVal",
}

INDEX_ALIASES = {
    "cnx nifty": "NIFTY 50",
    "nifty 50": "NIFTY 50",
    "cnx 500": "NIFTY 500",
    "nifty 500": "NIFTY 500",
    "cnx nifty junior": "NIFTY NEXT 50",
    "nifty next 50": "NIFTY NEXT 50",
}


def _clean(value: str | None) -> str:
    return (value or "").strip()


def _parse_float(value: str | None) -> float | None:
    text = _clean(value)
    if not text or text == "-":
        return None
    return float(text)


def _parse_legacy_date(value: str) -> str:
    text = _clean(value)
    for fmt in ("%d-%b-%Y", "%d-%b-%y", "%d-%B-%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized legacy Bhavcopy date: {text!r}")


def _parse_int(value: str | None) -> int | None:
    text = _clean(value)
    if not text or text == "-":
        return None
    return int(round(float(text)))


def _read_single_csv_from_zip(raw: bytes, predicate=None) -> tuple[str, str]:
    """Safely extract one CSV text member from ZIP bytes with size bounds."""
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        members = [i for i in zf.infolist() if not i.is_dir() and i.filename.lower().endswith(".csv")]
        if predicate is not None:
            members = [i for i in members if predicate(i.filename)]
        if len(members) != 1:
            raise ValueError(f"Expected 1 matching CSV in ZIP, found {len(members)}")
        info = members[0]
        if info.file_size > MAX_UNCOMPRESSED_BYTES:
            raise ValueError(f"ZIP member exceeds size limit: {info.filename} ({info.file_size} bytes)")
        return info.filename, zf.read(info).decode("utf-8-sig")


def _read_bhavcopy_text(path: Path) -> str:
    raw = path.read_bytes()
    if path.suffix.lower() == ".zip":
        _, text = _read_single_csv_from_zip(raw)
        return text
    return raw.decode("utf-8-sig")


def parse_bhavcopy_text(
    text: str,
    series_filter: set[str] | None = None,
    mcap_by_symbol: dict[tuple[str, str], dict] | None = None,
) -> list[dict]:
    """Parse legacy or UDiFF NSE Bhavcopy CSV text into unified daily bar dicts."""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("Bhavcopy CSV has no header row")
    headers = {_clean(h) for h in reader.fieldnames if _clean(h)}
    if UDIFF_REQUIRED.issubset(headers):
        fmt = "udiff"
    elif LEGACY_REQUIRED.issubset(headers):
        fmt = "legacy"
    else:
        raise ValueError(f"Unrecognized Bhavcopy header layout: {sorted(headers)[:10]}")

    allowed = {s.upper() for s in series_filter} if series_filter else None
    out: list[dict] = []
    for raw_row in reader:
        row = {_clean(k): _clean(v) for k, v in raw_row.items() if _clean(k)}
        if fmt == "legacy":
            series = row.get("SERIES", "").upper()
            if allowed is not None and series not in allowed:
                continue
            d_raw = row.get("TIMESTAMP", "")
            row_date = _parse_legacy_date(d_raw)
            symbol = row.get("SYMBOL", "")
            isin = row.get("ISIN", "")
            p_open = _parse_float(row.get("OPEN"))
            p_high = _parse_float(row.get("HIGH"))
            p_low = _parse_float(row.get("LOW"))
            p_close = _parse_float(row.get("CLOSE"))
            prev_close = _parse_float(row.get("PREVCLOSE"))
            volume = _parse_int(row.get("TOTTRDQTY"))
            value = _parse_float(row.get("TOTTRDVAL"))
            trades = _parse_int(row.get("TOTALTRADES"))
        else:
            series = row.get("SctySrs", "").upper()
            if allowed is not None and series not in allowed:
                continue
            row_date = date.fromisoformat(row.get("TradDt", "")).isoformat()
            symbol = row.get("TckrSymb", "")
            isin = row.get("ISIN", "")
            p_open = _parse_float(row.get("OpnPric"))
            p_high = _parse_float(row.get("HghPric"))
            p_low = _parse_float(row.get("LwPric"))
            p_close = _parse_float(row.get("ClsPric"))
            prev_close = _parse_float(row.get("PrvsClsgPric"))
            volume = _parse_int(row.get("TtlTradgVol"))
            value = _parse_float(row.get("TtlTrfVal"))
            trades = _parse_int(row.get("TtlNbOfTxsExctd"))

        if not isin or p_open is None or p_high is None or p_low is None or p_close is None or volume is None:
            continue

        shares = None
        mcap = None
        if mcap_by_symbol:
            extra = mcap_by_symbol.get((symbol.upper(), series))
            if extra:
                shares = extra.get("shares_outstanding")
                mcap = extra.get("market_cap")

        out.append({
            "date": row_date,
            "isin": isin,
            "symbol": symbol,
            "series": series,
            "open": p_open,
            "high": p_high,
            "low": p_low,
            "close": p_close,
            "prev_close": prev_close,
            "volume": volume,
            "value": value,
            "trades": trades,
            "shares_outstanding": shares,
            "market_cap": mcap,
        })
    return out


def parse_bhavcopy_file(
    path: Path | str,
    series_filter: set[str] | None = None,
    mcap_by_symbol: dict[tuple[str, str], dict] | None = None,
) -> list[dict]:
    """Load and parse a legacy or UDiFF Bhavcopy .csv or .csv.zip file."""
    return parse_bhavcopy_text(_read_bhavcopy_text(Path(path)), series_filter=series_filter, mcap_by_symbol=mcap_by_symbol)


def parse_mcap_text(text: str) -> dict[tuple[str, str], dict]:
    """Parse NSE PR-bundle MCAP*.csv into {(SYMBOL, SERIES): {shares_outstanding, market_cap}}."""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return {}
    out: dict[tuple[str, str], dict] = {}
    for raw_row in reader:
        row = {_clean(k): _clean(v) for k, v in raw_row.items() if _clean(k)}
        symbol = row.get("Symbol", "").upper()
        series = row.get("Series", "").upper()
        if not symbol or not series:
            continue
        shares = _parse_int(row.get("Issue Size"))
        mcap = _parse_float(row.get("Market Cap(Rs.)"))
        out[(symbol, series)] = {"shares_outstanding": shares, "market_cap": mcap}
    return out


def parse_pr_zip_mcap(path: Path | str) -> dict[tuple[str, str], dict]:
    """Extract MCAP*.csv from an NSE PRDDMMYY.zip bundle if present (absent in older bundles)."""
    raw = Path(path).read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        matches = [
            i for i in zf.infolist()
            if not i.is_dir() and i.filename.upper().startswith("MCAP") and i.filename.lower().endswith(".csv")
        ]
        if not matches:
            return {}
        info = matches[0]
        if info.file_size > MAX_UNCOMPRESSED_BYTES:
            raise ValueError(f"MCAP member exceeds size limit: {info.filename}")
        return parse_mcap_text(zf.read(info).decode("utf-8-sig"))


def normalize_index_name(name: str) -> str:
    cleaned = " ".join(_clean(name).split())
    return INDEX_ALIASES.get(cleaned.lower(), cleaned.upper())


def parse_index_close_text(text: str, target_indices: set[str] | None = None) -> list[dict]:
    """Parse ind_close_all_DDMMYYYY.csv with pre-Nov-2015 CNX -> NIFTY normalization."""
    targets = {normalize_index_name(t) for t in target_indices} if target_indices else None
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("Index close CSV has no header row")
    out: list[dict] = []
    for raw_row in reader:
        row = {_clean(k): _clean(v) for k, v in raw_row.items() if _clean(k)}
        raw_name = row.get("Index Name", "")
        norm_name = normalize_index_name(raw_name)
        if targets is not None and norm_name not in targets:
            continue
        d_raw = row.get("Index Date", "")
        row_date = None
        for fmt in ("%d-%m-%Y", "%d-%b-%Y", "%Y-%m-%d"):
            try:
                row_date = datetime.strptime(d_raw, fmt).date().isoformat()
                break
            except ValueError:
                continue
        if row_date is None:
            continue
        close_val = _parse_float(row.get("Closing Index Value"))
        if close_val is None:
            continue
        out.append({
            "date": row_date,
            "index_name": norm_name,
            "raw_index_name": raw_name,
            "close": close_val,
        })
    return out


def bhavcopy_url(trading_date: date) -> tuple[str, str]:
    """Return (format, official_url) for a given NSE trading date."""
    if trading_date >= UDIFF_START:
        stamp = trading_date.strftime("%Y%m%d")
        return "udiff", f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{stamp}_F_0000.csv.zip"
    month = trading_date.strftime("%b").upper()
    year = trading_date.strftime("%Y")
    ddmmyy = trading_date.strftime("%d%b%Y").upper()
    return "legacy", f"https://nsearchives.nseindia.com/content/historical/EQUITIES/{year}/{month}/cm{ddmmyy}bhav.csv.zip"


def pr_zip_url(trading_date: date) -> str:
    return f"https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR{trading_date.strftime('%d%m%y')}.zip"


def index_close_url(trading_date: date) -> str:
    return f"https://nsearchives.nseindia.com/content/indices/ind_close_all_{trading_date.strftime('%d%m%Y')}.csv"
