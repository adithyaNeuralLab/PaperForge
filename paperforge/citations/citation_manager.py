"""Citation intelligence: multi-style formatting, RIS/EndNote/CSL-JSON export, verification, and recommendations."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Literal, Optional

from paperforge.citations.api_clients import ScholarlyRecord, ScholarlySearchClient
from paperforge.extraction.reference_extractor import entry_to_bibtex, format_ieee_reference
from paperforge.intelligence.semantic_analyzer import SemanticAnalyzer
from paperforge.models import BibliographyEntry, ResearchPaperIR


CitationStyle = Literal["ieee", "apa", "mla", "vancouver", "chicago", "harvard"]


@dataclass
class CitationAuditReport:
    """Findings from claim-citation alignment, placement, DOI, and retraction checks."""

    verified_entries: int = 0
    invalid_dois: list[str] = field(default_factory=list)
    retracted_entries: list[str] = field(default_factory=list)
    uncited_claim_sentences: list[str] = field(default_factory=list)
    placement_warnings: list[str] = field(default_factory=list)
    claim_support_warnings: list[str] = field(default_factory=list)
    recommended_references: list[ScholarlyRecord] = field(default_factory=list)


class CitationManager:
    """Handles citation formatting, export formats, verification, and non-auto-inserting recommendations."""

    def __init__(
        self,
        client: Optional[ScholarlySearchClient] = None,
        semantic_analyzer: Optional[SemanticAnalyzer] = None,
    ) -> None:
        self.client = client or ScholarlySearchClient()
        self.semantic_analyzer = semantic_analyzer or SemanticAnalyzer()

    def format_entry(self, entry: BibliographyEntry, style: CitationStyle = "ieee") -> str:
        """Format a BibliographyEntry into IEEE, APA, MLA, Vancouver, Chicago, or Harvard style."""
        if style == "ieee":
            return format_ieee_reference(entry)

        authors = ", ".join(entry.authors) if entry.authors else "Unknown Author"
        yr = entry.year or "n.d."
        title = entry.title or entry.raw_text
        venue = entry.venue

        if style == "apa":
            return f"{authors} ({yr}). {title}. {venue}" + (f", {entry.volume}({entry.issue})" if entry.volume else "") + (f", {entry.pages}." if entry.pages else ".")
        if style == "mla":
            return f'{authors}. "{title}." {venue}' + (f", vol. {entry.volume}" if entry.volume else "") + (f", {yr}" if yr != "n.d." else "") + (f", pp. {entry.pages}." if entry.pages else ".")
        if style == "vancouver":
            return f"{authors}. {title}. {venue}. {yr}" + (f";{entry.volume}" if entry.volume else "") + (f":{entry.pages}." if entry.pages else ".")
        if style == "chicago":
            return f'{authors}. "{title}." {venue} ' + (f"{entry.volume} " if entry.volume else "") + f"({yr})" + (f": {entry.pages}." if entry.pages else ".")
        if style == "harvard":
            return f"{authors} ({yr}) '{title}', {venue}" + (f", vol. {entry.volume}" if entry.volume else "") + (f", pp. {entry.pages}." if entry.pages else ".")
        return format_ieee_reference(entry)

    def export_bibtex(self, entries: list[BibliographyEntry]) -> str:
        return "\n\n".join(entry_to_bibtex(e) for e in entries)

    def export_ris(self, entries: list[BibliographyEntry]) -> str:
        """Export bibliography entries in RIS format."""
        blocks: list[str] = []
        for e in entries:
            ty = "CONF" if e.entry_type == "inproceedings" else ("BOOK" if e.entry_type == "book" else "JOUR")
            lines = [f"TY  - {ty}"]
            for a in e.authors:
                lines.append(f"AU  - {a}")
            if e.title:
                lines.append(f"TI  - {e.title}")
            if e.venue:
                lines.append(f"JO  - {e.venue}")
            if e.year:
                lines.append(f"PY  - {e.year}")
            if e.volume:
                lines.append(f"VL  - {e.volume}")
            if e.issue:
                lines.append(f"IS  - {e.issue}")
            if e.pages:
                parts = re.split(r"--|-", e.pages)
                lines.append(f"SP  - {parts[0]}")
                if len(parts) > 1:
                    lines.append(f"EP  - {parts[1]}")
            if e.doi:
                lines.append(f"DO  - {e.doi}")
            if e.url:
                lines.append(f"UR  - {e.url}")
            lines.append("ER  - ")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    def export_endnote(self, entries: list[BibliographyEntry]) -> str:
        """Export bibliography entries in EndNote (.enw) tagged format."""
        blocks: list[str] = []
        for e in entries:
            kind = "Conference Proceedings" if e.entry_type == "inproceedings" else "Journal Article"
            lines = [f"%0 {kind}"]
            for a in e.authors:
                lines.append(f"%A {a}")
            if e.title:
                lines.append(f"%T {e.title}")
            if e.venue:
                lines.append(f"%J {e.venue}")
            if e.year:
                lines.append(f"%D {e.year}")
            if e.volume:
                lines.append(f"%V {e.volume}")
            if e.issue:
                lines.append(f"%N {e.issue}")
            if e.pages:
                lines.append(f"%P {e.pages}")
            if e.doi:
                lines.append(f"%R {e.doi}")
            if e.url:
                lines.append(f"%U {e.url}")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    def export_csl_json(self, entries: list[BibliographyEntry]) -> str:
        """Export bibliography entries as CSL-JSON array."""
        csl_items = []
        for e in entries:
            csl_type = "paper-conference" if e.entry_type == "inproceedings" else "article-journal"
            item: dict = {
                "id": e.key,
                "type": csl_type,
                "title": e.title or e.raw_text,
                "container-title": e.venue,
                "DOI": e.doi or None,
                "URL": e.url or None,
                "volume": e.volume or None,
                "issue": e.issue or None,
                "page": e.pages or None,
                "author": [{"literal": a} for a in e.authors],
            }
            if e.year.isdigit():
                item["issued"] = {"date-parts": [[int(e.year)]]}
            csl_items.append({k: v for k, v in item.items() if v is not None})
        return json.dumps(csl_items, indent=2)

    def audit_and_recommend(
        self,
        ir: ResearchPaperIR,
        query_external_apis: bool = False,
        max_recommendations: int = 5,
    ) -> CitationAuditReport:
        """Audit existing citations/DOIs, detect uncited claims, and optionally recommend verified refs."""
        report = CitationAuditReport()
        doi_syntax_re = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")

        # 1. Verify bibliography entries & DOIs
        for entry in ir.bibliography:
            if entry.doi:
                if not doi_syntax_re.match(entry.doi.strip()):
                    report.invalid_dois.append(f"{entry.key}: malformed DOI '{entry.doi}'")
                    entry.verification_status = "mismatch"
                elif query_external_apis:
                    remote = self.client.lookup_doi_crossref(entry.doi)
                    if remote is None:
                        report.invalid_dois.append(f"{entry.key}: DOI '{entry.doi}' not resolved on Crossref")
                    else:
                        if remote.is_retracted:
                            entry.is_retracted = True
                            entry.verification_status = "retracted"
                            report.retracted_entries.append(f"{entry.key} ({entry.doi})")
                        else:
                            entry.verification_status = "verified"
                            report.verified_entries += 1

        # 2. Check uncited prior-work / quantitative claims & citation placement
        bib_by_num = {e.number or i: e for i, e in enumerate(ir.bibliography, start=1)}
        bib_by_key = {e.key: e for e in ir.bibliography}

        for blk in ir.all_blocks():
            if blk.block_type != "paragraph" or not blk.text.strip():
                continue
            for sent in re.split(r"(?<=[.!?])\s+", blk.text):
                low = sent.lower()
                has_cite = bool(re.search(r"\[\d+(?:\s*,\s*\d+)*\]|\\cite[pt]?\{[^}]+\}", sent))
                if not has_cite and re.search(r"\b(?:prior studies|previous work|literature|state-of-the-art|benchmark)\b", low):
                    report.uncited_claim_sentences.append(sent.strip()[:180])

                # Placement check: citation appearing mid-word or after final punctuation
                if re.search(r"[.!?]\s*\[\d+\]\s*$", sent):
                    report.placement_warnings.append(
                        f"Citation placed after sentence-ending punctuation in {blk.block_id}: '{sent[-45:]}'"
                    )

                # Claim-support semantic alignment check against referenced title
                for m in re.finditer(r"\[(\d+)\]", sent):
                    num = int(m.group(1))
                    ref_entry = bib_by_num.get(num)
                    if ref_entry and ref_entry.title:
                        sims = self.semantic_analyzer.similarity_matrix([sent, ref_entry.title])
                        if sims.shape == (2, 2) and float(sims[0, 1]) < 0.02 and len(sent.split()) > 10:
                            report.claim_support_warnings.append(
                                f"{blk.block_id}: Low topical overlap between sentence and [{num}] ('{ref_entry.title[:50]}')."
                            )

        # 3. Recommend relevant references strictly as suggestions (NEVER auto-insert)
        if query_external_apis:
            query_terms = " ".join(ir.keywords[:4]) or ir.title
            if query_terms and query_terms != "Untitled Research Document":
                report.recommended_references = self.client.search_all(query_terms, limit_per_provider=2)[:max_recommendations]

        return report
