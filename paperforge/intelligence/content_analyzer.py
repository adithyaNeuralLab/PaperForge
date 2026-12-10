"""Orchestrates full-document semantic analysis, deduplication, and missing-content detection."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from paperforge.config import PaperForgeConfig
from paperforge.extraction.reference_extractor import parse_raw_reference
from paperforge.intelligence.llm_provider import LLMProvider, create_llm_provider
from paperforge.intelligence.section_classifier import SectionClassifier
from paperforge.intelligence.semantic_analyzer import DuplicatePair, SemanticAnalyzer
from paperforge.models import (
    AuthorInfo,
    ContentBlock,
    IEEESectionRole,
    MissingInfoNotice,
    ROLE_TO_IEEE_SECTION,
    ResearchPaperIR,
    SemanticRole,
)


@dataclass
class AnalysisSummary:
    """Structured diagnostic summary produced by ContentAnalyzer."""

    total_blocks: int = 0
    prose_blocks: int = 0
    duplicate_pairs: list[DuplicatePair] = field(default_factory=list)
    role_counts: dict[str, int] = field(default_factory=dict)
    detected_ieee_sections: list[str] = field(default_factory=list)
    missing_ieee_sections: list[str] = field(default_factory=list)
    missing_info_notices: list[MissingInfoNotice] = field(default_factory=list)
    embedding_backend: str = "tfidf-cosine"
    llm_provider: str = "none"


STANDARD_IEEE_CORE_SECTIONS: list[tuple[IEEESectionRole, str]] = [
    (IEEESectionRole.INTRODUCTION, "Introduction"),
    (IEEESectionRole.RELATED_WORK, "Related Work"),
    (IEEESectionRole.METHODOLOGY, "Proposed Methodology"),
    (IEEESectionRole.EXPERIMENTAL_SETUP, "Experimental Setup"),
    (IEEESectionRole.RESULTS_DISCUSSION, "Results and Discussion"),
    (IEEESectionRole.CONCLUSION, "Conclusion"),
]


class ContentAnalyzer:
    """Performs semantic extraction, deduplication, classification, and gap detection."""

    def __init__(
        self,
        config: Optional[PaperForgeConfig] = None,
        llm_provider: Optional[LLMProvider] = None,
    ) -> None:
        self.config = config or PaperForgeConfig()
        self.llm_provider = llm_provider or create_llm_provider(self.config.llm)
        self.semantic_analyzer = SemanticAnalyzer(self.config.embeddings)
        self.classifier = SectionClassifier(
            semantic_analyzer=self.semantic_analyzer,
            llm_provider=self.llm_provider,
        )

    def analyze(self, ir: ResearchPaperIR) -> tuple[ResearchPaperIR, AnalysisSummary]:
        """Analyze an IR document (structured or unstructured) and enrich it with semantic roles."""
        blocks = list(ir.raw_blocks) if ir.raw_blocks else ir.all_blocks()

        # 1. Detect implicit front matter or buried references inside unstructured blocks
        cleaned_blocks: list[ContentBlock] = []
        ref_idx = len(ir.bibliography)
        for blk in blocks:
            if blk.block_type == "heading":
                continue

            txt = blk.text.strip()
            low = txt.lower()

            if blk.block_type == "paragraph" and re.match(r"^abstract\s*[:\-–—]", low):
                extracted_abs = re.sub(r"^abstract\s*[:\-–—]\s*", "", txt, flags=re.IGNORECASE).strip()
                if not ir.abstract:
                    ir.abstract = extracted_abs
                continue

            if blk.block_type == "paragraph" and re.match(r"^(?:keywords|index terms)\s*[:\-–—]", low):
                kw_str = re.sub(r"^(?:keywords|index terms)\s*[:\-–—]\s*", "", txt, flags=re.IGNORECASE).strip()
                for kw in re.split(r"[,;]", kw_str):
                    k = kw.strip(" .;")
                    if k and k not in ir.keywords:
                        ir.keywords.append(k)
                continue

            if blk.block_type in ("paragraph", "list_item") and re.match(
                r"^(?:\[\d+\]|\d+\.)\s+[A-Z].*(?:19|20)\d{2}", txt
            ):
                ref_idx += 1
                ir.bibliography.append(parse_raw_reference(txt, index=ref_idx))
                continue

            if (
                blk.block_type == "paragraph"
                and (ir.title == "Untitled Research Document" or not ir.title)
                and len(txt.split()) <= 20
                and not txt.endswith(".")
            ):
                ir.title = txt
                continue

            if (
                blk.block_type == "paragraph"
                and not ir.authors
                and ("@" in txt or re.search(r"\b(?:department of|university of|institute of)\b", low))
                and len(txt.split()) <= 35
            ):
                lines = [l.strip() for l in txt.splitlines() if l.strip()]
                if lines:
                    email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", txt)
                    ir.authors.append(
                        AuthorInfo(
                            name=lines[0].split(",")[0].strip(),
                            affiliation=", ".join(lines[1:]) if len(lines) > 1 else txt,
                            email=email_m.group(0) if email_m else "",
                        )
                    )
                continue

            cleaned_blocks.append(blk)

        # 2. Deduplication & redundancy analysis
        dup_pairs: list[DuplicatePair] = []
        if self.config.processing.enable_deduplication:
            dup_pairs = self.semantic_analyzer.detect_duplicates(cleaned_blocks)

        # 3. Hybrid semantic classification
        self.classifier.classify_blocks(
            cleaned_blocks,
            chunk_char_limit=self.config.processing.chunk_char_limit,
        )

        # 4. Aggregate role & IEEE section coverage
        role_counts: dict[str, int] = {}
        present_ieee: set[IEEESectionRole] = set()
        for blk in cleaned_blocks:
            if blk.is_duplicate:
                continue
            r_name = blk.classified_role.value
            role_counts[r_name] = role_counts.get(r_name, 0) + 1
            if blk.classified_role == SemanticRole.ACKNOWLEDGMENT:
                present_ieee.add(IEEESectionRole.ACKNOWLEDGMENT)
            else:
                present_ieee.add(ROLE_TO_IEEE_SECTION.get(blk.classified_role, IEEESectionRole.INTRODUCTION))

        missing_sections: list[str] = []
        notices: list[MissingInfoNotice] = []

        if not ir.title or ir.title == "Untitled Research Document":
            notices.append(
                MissingInfoNotice(
                    category="title",
                    description="No explicit document title found; title suggestions generated from content.",
                    severity="warning",
                )
            )
        if not ir.authors:
            notices.append(
                MissingInfoNotice(
                    category="authors",
                    description="Author names and affiliations are missing in the source document.",
                    severity="warning",
                )
            )
        if not ir.abstract.strip():
            notices.append(
                MissingInfoNotice(
                    category="abstract",
                    description="No explicit Abstract found; an extractive summary can be generated strictly from source content.",
                    severity="info",
                )
            )
        if not ir.keywords:
            notices.append(
                MissingInfoNotice(
                    category="keywords",
                    description="No Index Terms / Keywords found; keyword suggestions extracted from source terminology.",
                    severity="info",
                )
            )

        for sec_role, sec_label in STANDARD_IEEE_CORE_SECTIONS:
            if sec_role not in present_ieee:
                missing_sections.append(sec_label)
                notices.append(
                    MissingInfoNotice(
                        category="missing_section",
                        description=f"No content mapped to '{sec_label}' in source document; omitted rather than fabricated.",
                        severity="warning",
                    )
                )

        if not ir.bibliography:
            missing_sections.append("References")
            notices.append(
                MissingInfoNotice(
                    category="references",
                    description="No bibliography or reference entries found in source document.",
                    severity="warning",
                )
            )

        ir.raw_blocks = cleaned_blocks
        ir.missing_information = notices

        summary = AnalysisSummary(
            total_blocks=len(cleaned_blocks),
            prose_blocks=sum(1 for b in cleaned_blocks if b.block_type in ("paragraph", "list_item", "quote")),
            duplicate_pairs=dup_pairs,
            role_counts=role_counts,
            detected_ieee_sections=[s.value for s in present_ieee],
            missing_ieee_sections=missing_sections,
            missing_info_notices=notices,
            embedding_backend=self.semantic_analyzer.active_backend,
            llm_provider=self.llm_provider.name if self.llm_provider.is_available() else "offline",
        )
        return ir, summary
