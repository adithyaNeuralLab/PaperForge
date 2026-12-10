"""Reference extraction, BibTeX parsing/generation, and IEEE citation formatting."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from paperforge.models import BibliographyEntry
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


DOI_RE = re.compile(r"(?:doi:\s*|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s,;\]]+")
YEAR_RE = re.compile(r"\b((?:19|20)\d{2}[a-z]?)\b")
PAGES_RE = re.compile(r"\bpp?\.?\s*(\d+\s*[-–—]{1,2}\s*\d+|\d+)", re.IGNORECASE)
VOL_RE = re.compile(r"\bvol\.?\s*(\d+)", re.IGNORECASE)
ISSUE_RE = re.compile(r"\b(?:no\.|issue)\s*(\d+)", re.IGNORECASE)
QUOTED_TITLE_RE = re.compile(r'[“"]([^"”]+)[”"]')


def _make_bib_key(authors: list[str], year: str, index: int) -> str:
    surname = "ref"
    if authors:
        first = authors[0].strip()
        if "," in first:
            surname = first.split(",", 1)[0].strip()
        else:
            parts = first.split()
            surname = parts[-1] if parts else "ref"
    surname = re.sub(r"[^A-Za-z0-9]", "", surname).lower() or "ref"
    yr = re.sub(r"[^0-9]", "", year) or str(index)
    return f"{surname}{yr}_{index}"


def parse_raw_reference(raw_text: str, index: int = 1, explicit_key: Optional[str] = None) -> BibliographyEntry:
    """Parse a raw reference string into a structured BibliographyEntry without fabricating fields."""
    cleaned = re.sub(r"^\s*(?:\[\d+\]|\d+\.)\s*", "", raw_text.strip())
    doi_match = DOI_RE.search(cleaned)
    doi = doi_match.group(1).rstrip(".,;") if doi_match else ""

    url_match = URL_RE.search(cleaned)
    url = url_match.group(0).rstrip(".,;") if url_match else ""

    year_match = YEAR_RE.findall(cleaned)
    year = year_match[-1] if year_match else ""

    pages_match = PAGES_RE.search(cleaned)
    pages = re.sub(r"\s*[-–—]+\s*", "--", pages_match.group(1)) if pages_match else ""

    vol_match = VOL_RE.search(cleaned)
    volume = vol_match.group(1) if vol_match else ""

    issue_match = ISSUE_RE.search(cleaned)
    issue = issue_match.group(1) if issue_match else ""

    title = ""
    authors_str = ""
    venue = ""

    q_match = QUOTED_TITLE_RE.search(cleaned)
    if q_match:
        title = q_match.group(1).strip().rstrip(",.")
        authors_str = cleaned[: q_match.start()].strip().rstrip(",.")
        remainder = cleaned[q_match.end() :].strip().lstrip(",. ")
        # Venue is typically before vol/pp/year
        venue = re.split(r",\s*(?:vol\.|no\.|pp\.|\b(?:19|20)\d{2}\b|doi:|http)", remainder, maxsplit=1, flags=re.IGNORECASE)[0].strip(" ,.")
    else:
        # Fallback split by period or comma segments
        segments = [s.strip() for s in cleaned.split(".") if s.strip()]
        if len(segments) >= 2:
            authors_str = segments[0]
            title = segments[1]
            if len(segments) >= 3:
                venue = segments[2]
        elif segments:
            title = segments[0]

    authors: list[str] = []
    if authors_str:
        raw_auth = re.split(r",\s+and\s+|\s+and\s+|;\s*|,\s*(?=[A-Z]\.)", authors_str)
        authors = [a.strip(" ,.") for a in raw_auth if a.strip(" ,.")]

    entry_type = "misc"
    lower_v = (venue + " " + cleaned).lower()
    if any(k in lower_v for k in ("proc.", "proceedings", "conference", "symposium", "workshop", "icml", "neurips", "cvpr", "ieee")):
        entry_type = "inproceedings" if "proc" in lower_v or "conference" in lower_v or "symposium" in lower_v else "article"
    elif volume or "journal" in lower_v or "transactions" in lower_v or "trans." in lower_v:
        entry_type = "article"
    elif "book" in lower_v or "press" in lower_v:
        entry_type = "book"

    incomplete: list[str] = []
    if not authors:
        incomplete.append("authors")
    if not title:
        incomplete.append("title")
    if not year:
        incomplete.append("year")
    if not venue and entry_type in ("article", "inproceedings"):
        incomplete.append("venue")

    key = explicit_key or _make_bib_key(authors, year, index)

    return BibliographyEntry(
        key=key,
        raw_text=raw_text.strip(),
        entry_type=entry_type,
        authors=authors,
        title=title,
        venue=venue,
        year=year,
        volume=volume,
        issue=issue,
        pages=pages,
        doi=doi,
        url=url,
        number=index,
        incomplete_fields=incomplete,
    )


def parse_bibtex_content(bib_text: str) -> list[BibliographyEntry]:
    """Parse BibTeX content into BibliographyEntry objects (supports bibtexparser v2/v1 + fallback)."""
    entries: list[BibliographyEntry] = []
    try:
        import bibtexparser

        if hasattr(bibtexparser, "parse_string"):
            library = bibtexparser.parse_string(bib_text)
            for idx, entry in enumerate(library.entries, start=1):
                fields = {k.lower(): str(v.value) for k, v in entry.fields_dict.items()}
                entries.append(_bib_dict_to_entry(entry.key, entry.entry_type, fields, idx))
            return entries
        elif hasattr(bibtexparser, "loads"):
            db = bibtexparser.loads(bib_text)
            for idx, raw in enumerate(db.entries, start=1):
                key = raw.get("ID", f"ref{idx}")
                etype = raw.get("ENTRYTYPE", "misc")
                fields = {k.lower(): str(v) for k, v in raw.items() if k not in ("ID", "ENTRYTYPE")}
                entries.append(_bib_dict_to_entry(key, etype, fields, idx))
            return entries
    except Exception as exc:
        logger.warning("bibtexparser failed, using regex fallback: %s", exc)

    # Regex fallback
    pattern = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.+?)\n\s*\}", re.DOTALL)
    for idx, m in enumerate(pattern.finditer(bib_text), start=1):
        etype, key, body = m.group(1).lower(), m.group(2).strip(), m.group(3)
        fields: dict[str, str] = {}
        for fm in re.finditer(r"(\w+)\s*=\s*[\{\"]([^\}\"]*)[\}\"]", body):
            fields[fm.group(1).lower()] = fm.group(2).strip()
        entries.append(_bib_dict_to_entry(key, etype, fields, idx))
    return entries


def parse_bibtex_file(bib_path: str | Path) -> list[BibliographyEntry]:
    """Read and parse a .bib file."""
    content = Path(bib_path).read_text(encoding="utf-8", errors="replace")
    return parse_bibtex_content(content)


def _bib_dict_to_entry(key: str, entry_type: str, fields: dict[str, str], idx: int) -> BibliographyEntry:
    raw_authors = fields.get("author", "")
    authors = [a.strip() for a in re.split(r"\s+and\s+", raw_authors) if a.strip()] if raw_authors else []
    title = fields.get("title", "").strip("{} ")
    venue = fields.get("booktitle") or fields.get("journal") or fields.get("publisher") or ""
    year = fields.get("year", "")
    volume = fields.get("volume", "")
    issue = fields.get("number", "")
    pages = fields.get("pages", "")
    doi = fields.get("doi", "")
    url = fields.get("url", "")
    publisher = fields.get("publisher", "")

    incomplete: list[str] = []
    if not authors:
        incomplete.append("authors")
    if not title:
        incomplete.append("title")
    if not year:
        incomplete.append("year")

    raw_fmt = format_ieee_reference_fields(
        authors=authors,
        title=title,
        venue=venue,
        year=year,
        volume=volume,
        issue=issue,
        pages=pages,
        doi=doi,
        url=url,
    )
    return BibliographyEntry(
        key=key,
        raw_text=raw_fmt or title or key,
        entry_type=entry_type.lower(),
        authors=authors,
        title=title,
        venue=venue,
        year=year,
        volume=volume,
        issue=issue,
        pages=pages,
        publisher=publisher,
        doi=doi,
        url=url,
        number=idx,
        incomplete_fields=incomplete,
    )


def format_ieee_reference_fields(
    authors: list[str],
    title: str,
    venue: str = "",
    year: str = "",
    volume: str = "",
    issue: str = "",
    pages: str = "",
    doi: str = "",
    url: str = "",
) -> str:
    """Format bibliographic fields strictly using IEEE style without inventing missing parts."""
    parts: list[str] = []
    if authors:
        if len(authors) == 1:
            parts.append(authors[0])
        elif len(authors) == 2:
            parts.append(f"{authors[0]} and {authors[1]}")
        else:
            parts.append(", ".join(authors[:-1]) + f", and {authors[-1]}")
    if title:
        parts.append(f'"{title},"')
    if venue:
        parts.append(venue)
    if volume:
        parts.append(f"vol. {volume}")
    if issue:
        parts.append(f"no. {issue}")
    if pages:
        parts.append(f"pp. {pages}")
    if year:
        parts.append(year)
    if doi:
        parts.append(f"doi: {doi}")
    elif url:
        parts.append(f"Available: {url}")

    joined = ", ".join(p.rstrip(",") for p in parts if p)
    # Restore IEEE comma-inside-quote convention: "Title,"
    joined = joined.replace('", ', '," ')
    if joined and not joined.endswith("."):
        joined += "."
    return joined


def format_ieee_reference(entry: BibliographyEntry) -> str:
    """Render a BibliographyEntry as an IEEE numbered reference string."""
    if not entry.authors and not entry.title:
        return entry.raw_text
    formatted = format_ieee_reference_fields(
        authors=entry.authors,
        title=entry.title,
        venue=entry.venue,
        year=entry.year,
        volume=entry.volume,
        issue=entry.issue,
        pages=entry.pages,
        doi=entry.doi,
        url=entry.url,
    )
    return formatted or entry.raw_text


def entry_to_bibtex(entry: BibliographyEntry) -> str:
    """Convert a BibliographyEntry into a clean BibTeX entry."""
    etype = entry.entry_type or "misc"
    lines = [f"@{etype}{{{entry.key},"]
    if entry.authors:
        lines.append(f"  author    = {{{' and '.join(entry.authors)}}},")
    if entry.title:
        lines.append(f"  title     = {{{{{entry.title}}}}},")
    if entry.venue:
        field_name = "booktitle" if etype == "inproceedings" else "journal"
        lines.append(f"  {field_name:<9} = {{{entry.venue}}},")
    if entry.year:
        lines.append(f"  year      = {{{entry.year}}},")
    if entry.volume:
        lines.append(f"  volume    = {{{entry.volume}}},")
    if entry.issue:
        lines.append(f"  number    = {{{entry.issue}}},")
    if entry.pages:
        lines.append(f"  pages     = {{{entry.pages}}},")
    if entry.publisher and entry.publisher != entry.venue:
        lines.append(f"  publisher = {{{entry.publisher}}},")
    if entry.doi:
        lines.append(f"  doi       = {{{entry.doi}}},")
    if entry.url:
        lines.append(f"  url       = {{{entry.url}}},")
    if not entry.authors and not entry.title and entry.raw_text:
        lines.append(f"  note      = {{{entry.raw_text}}},")
    lines.append("}")
    return "\n".join(lines)


def detect_duplicate_references(entries: list[BibliographyEntry]) -> list[tuple[BibliographyEntry, BibliographyEntry]]:
    """Detect duplicate bibliography entries via DOI or normalized title/author overlap."""
    duplicates: list[tuple[BibliographyEntry, BibliographyEntry]] = []
    seen_dois: dict[str, BibliographyEntry] = {}
    seen_titles: dict[str, BibliographyEntry] = {}

    for entry in entries:
        norm_doi = entry.doi.strip().lower()
        if norm_doi:
            if norm_doi in seen_dois:
                duplicates.append((seen_dois[norm_doi], entry))
                continue
            seen_dois[norm_doi] = entry

        norm_title = re.sub(r"[^a-z0-9]", "", entry.title.lower())
        if len(norm_title) >= 12:
            if norm_title in seen_titles:
                duplicates.append((seen_titles[norm_title], entry))
                continue
            seen_titles[norm_title] = entry
    return duplicates
