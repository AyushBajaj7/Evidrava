"""Corporate announcement filtering, bounded text extraction, and English text metrics.

Aligns with Luo et al. (PLOS One, Aug 2026) Sec. 3.2.1:
  - Excludes periodic disclosures (quarterly/annual financial results & annual reports)
  - Computes ann_sent via Eq. (1): (Pos - Neg) / (Pos + Neg + 1)
  - Computes ann_fog via standard English Gunning Fog: 0.4 * (ASL + 100 * CWR)
  - Handles both .pdf and .zip attachments (NSE 2015 announcements frequently use .zip)
"""
from __future__ import annotations

import csv
from io import BytesIO
from pathlib import Path
import re
import zipfile

from pypdf import PdfReader

MAX_EXTRACTED_BYTES = 20 * 1024 * 1024
TOKEN_RE = re.compile(r"[A-Za-z]+")
SENTENCE_SPLIT_RE = re.compile(r"[.!?]+(?:\s+|$)")
VOWEL_GROUP_RE = re.compile(r"[aeiouy]+")

# Periodic disclosure patterns mirroring Luo et al. Fig. 1 ("Remove periodic disclosures")
PERIODIC_PATTERNS = (
    re.compile(r"\bfinancial\s+results?\b", re.IGNORECASE),
    re.compile(r"\bannual\s+report\b", re.IGNORECASE),
    re.compile(r"\bun[- ]?audited\s+financial\b", re.IGNORECASE),
    re.compile(r"\baudited\s+financial\b", re.IGNORECASE),
    re.compile(r"\bquarterly\s+results?\b", re.IGNORECASE),
    re.compile(r"\bhalf[- ]?yearly\s+results?\b", re.IGNORECASE),
    re.compile(r"\bstandalone\s+and\s+consolidated\s+results?\b", re.IGNORECASE),
)

# Compact seed lexicon drawn from common Loughran-McDonald financial polarity terms.
# For full paper-grade runs, pass --lexicon-csv pointing to the official LM Master Dictionary.
SEED_POSITIVE = frozenset({
    "achieve", "achieved", "achievement", "benefit", "beneficial", "boost", "breakthrough",
    "collaborate", "collaboration", "confident", "constructive", "dividend", "efficiency",
    "efficient", "enhance", "enhanced", "enhancement", "exceed", "exceeded", "excellence",
    "expand", "expanded", "expansion", "favorable", "favourable", "gain", "gains", "growth",
    "improve", "improved", "improvement", "increase", "increased", "innovation", "innovative",
    "leadership", "opportunity", "opportunities", "optimistic", "outperform", "positive",
    "profit", "profitable", "profitability", "progress", "record", "robust", "strength",
    "strengthen", "strengthened", "strong", "succeed", "success", "successful", "upgrade",
    "upgraded", "upside", "value", "win",
})
SEED_NEGATIVE = frozenset({
    "adverse", "adversely", "allegation", "allegations", "alleged", "breach", "cancel",
    "cancelled", "cancellation", "censure", "claim", "claims", "complaint", "complaints",
    "concern", "concerns", "default", "defaults", "delay", "delayed", "delisting", "decline",
    "declined", "deficiency", "deficit", "deteriorate", "disclose", "disputed", "dispute",
    "downgrade", "downgraded", "failure", "fine", "fined", "fraud", "fraudulent", "impairment",
    "inadequate", "inquiry", "investigation", "lawsuit", "liability", "litigation", "loss",
    "losses", "manipulate", "manipulation", "misleading", "misstatement", "noncompliance",
    "notice", "offense", "offence", "overdue", "penalty", "penalties", "prosecution",
    "reprimand", "resign", "resignation", "restatement", "restriction", "revoke", "revoked",
    "risk", "risks", "sanction", "sanctions", "shortfall", "showcause", "suspend", "suspended",
    "suspension", "terminate", "terminated", "termination", "uncertainty", "unfavorable",
    "unfavourable", "violation", "violations", "warning", "weak", "weakness",
})


def is_periodic_disclosure(desc: str | None, text: str | None = "") -> bool:
    """Return True if an announcement description indicates a periodic report/results filing."""
    combined = f"{desc or ''} {(text or '')[:200]}"
    return any(p.search(combined) for p in PERIODIC_PATTERNS)


def load_loughran_mcdonald_csv(path: Path | str) -> tuple[frozenset[str], frozenset[str], str]:
    """Load positive and negative words from an official Loughran-McDonald Master Dictionary CSV."""
    positive: set[str] = set()
    negative: set[str] = set()
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or "Word" not in reader.fieldnames:
            raise ValueError("Loughran-McDonald CSV requires a 'Word' column")
        for row in reader:
            word = (row.get("Word") or "").strip().lower()
            if not word:
                continue
            try:
                if float(row.get("Positive") or 0) > 0:
                    positive.add(word)
                if float(row.get("Negative") or 0) > 0:
                    negative.add(word)
            except ValueError:
                continue
    return frozenset(positive), frozenset(negative), Path(path).name


def extract_text_from_pdf_bytes(raw: bytes, max_pages: int = 40) -> str:
    reader = PdfReader(BytesIO(raw))
    if reader.is_encrypted:
        return ""
    chunks: list[str] = []
    for page in reader.pages[:max_pages]:
        chunks.append(page.extract_text() or "")
    return "\n".join(chunks).strip()


def extract_text_from_attachment(path: Path | str, max_pages: int = 40) -> str:
    """Extract native text from a .pdf, .txt, or .zip (containing PDF/TXT) attachment."""
    path = Path(path)
    suffix = path.suffix.lower()
    raw = path.read_bytes()
    if len(raw) > MAX_EXTRACTED_BYTES:
        raise ValueError(f"Attachment exceeds size limit: {path.name}")
    if suffix == ".pdf":
        return extract_text_from_pdf_bytes(raw, max_pages=max_pages)
    if suffix == ".txt":
        return raw.decode("utf-8", errors="replace").strip()
    if suffix == ".zip":
        texts: list[str] = []
        total_read = 0
        with zipfile.ZipFile(BytesIO(raw)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                lower = info.filename.lower()
                if not lower.endswith((".pdf", ".txt")):
                    continue
                total_read += info.file_size
                if total_read > MAX_EXTRACTED_BYTES:
                    raise ValueError(f"ZIP contents exceed extraction limit: {path.name}")
                member = zf.read(info)
                if lower.endswith(".pdf"):
                    texts.append(extract_text_from_pdf_bytes(member, max_pages=max_pages))
                else:
                    texts.append(member.decode("utf-8", errors="replace").strip())
        return "\n".join(t for t in texts if t).strip()
    return ""


def count_syllables(word: str) -> int:
    """Standard heuristic English syllable count for Gunning Fog readability."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    # Strip common silent endings before counting vowel groups
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    groups = VOWEL_GROUP_RE.findall(w)
    return max(1, len(groups))


def compute_sentiment(
    text: str,
    positive_words: frozenset[str] = SEED_POSITIVE,
    negative_words: frozenset[str] = SEED_NEGATIVE,
) -> float | None:
    """Compute Luo et al. Eq. (1): (Pos - Neg) / (Pos + Neg + 1)."""
    tokens = [t.lower() for t in TOKEN_RE.findall(text or "")]
    if not tokens:
        return None
    pos = sum(1 for t in tokens if t in positive_words)
    neg = sum(1 for t in tokens if t in negative_words)
    return float((pos - neg) / (pos + neg + 1))


def compute_gunning_fog(text: str) -> float | None:
    """Compute standard English Gunning Fog Index: 0.4 * (ASL + 100 * CWR)."""
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return None
    tokens = TOKEN_RE.findall(cleaned)
    if not tokens:
        return None
    sentences = [s for s in SENTENCE_SPLIT_RE.split(cleaned) if TOKEN_RE.search(s)]
    n_sent = max(1, len(sentences))
    n_words = len(tokens)
    asl = n_words / n_sent
    complex_words = sum(1 for t in tokens if count_syllables(t) >= 3)
    cwr = complex_words / n_words
    return float(0.4 * (asl + 100.0 * cwr))
