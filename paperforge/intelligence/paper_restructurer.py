"""Intelligent research paper restructurer organizing scattered content into IEEE sections."""

from __future__ import annotations

import re
from typing import Optional

from paperforge.formatting.ieee_conference import IEEE_CONFERENCE_SECTION_ORDER
from paperforge.intelligence.section_classifier import SectionClassifier
from paperforge.models import (
    ContentBlock,
    IEEESectionRole,
    PaperSection,
    ROLE_TO_IEEE_SECTION,
    ResearchPaperIR,
    SemanticRole,
)


# Fine-grained intra-section ordering so content flows logically
ROLE_ORDER_PRIORITY: dict[SemanticRole, int] = {
    SemanticRole.INTRODUCTION: 1,
    SemanticRole.PROBLEM_STATEMENT: 2,
    SemanticRole.RESEARCH_GAPS: 3,
    SemanticRole.RESEARCH_OBJECTIVES: 4,
    SemanticRole.LITERATURE_REVIEW: 5,
    SemanticRole.EXISTING_APPROACHES: 6,
    SemanticRole.PROPOSED_SOLUTION: 7,
    SemanticRole.SYSTEM_ARCHITECTURE: 8,
    SemanticRole.MODEL_ARCHITECTURE: 9,
    SemanticRole.ALGORITHMS_PSEUDOCODE: 10,
    SemanticRole.DATASET_DESCRIPTION: 11,
    SemanticRole.DATA_PREPROCESSING: 12,
    SemanticRole.EXPERIMENTAL_CONFIG: 13,
    SemanticRole.EVALUATION_METRICS: 14,
    SemanticRole.EXPERIMENTAL_RESULTS: 15,
    SemanticRole.PERFORMANCE_COMPARISON: 16,
    SemanticRole.LIMITATIONS: 17,
    SemanticRole.CONCLUSION: 18,
    SemanticRole.FUTURE_SCOPE: 19,
    SemanticRole.ACKNOWLEDGMENT: 20,
    SemanticRole.UNCLASSIFIED: 50,
}

SUBSECTION_TITLES: dict[SemanticRole, str] = {
    SemanticRole.PROBLEM_STATEMENT: "Problem Statement and Motivation",
    SemanticRole.RESEARCH_OBJECTIVES: "Research Objectives and Contributions",
    SemanticRole.RESEARCH_GAPS: "Research Gaps",
    SemanticRole.LITERATURE_REVIEW: "Literature Review",
    SemanticRole.EXISTING_APPROACHES: "Existing Approaches",
    SemanticRole.PROPOSED_SOLUTION: "Proposed Framework",
    SemanticRole.SYSTEM_ARCHITECTURE: "System Architecture",
    SemanticRole.MODEL_ARCHITECTURE: "Model Formulation",
    SemanticRole.ALGORITHMS_PSEUDOCODE: "Algorithmic Procedure",
    SemanticRole.DATASET_DESCRIPTION: "Dataset Description",
    SemanticRole.DATA_PREPROCESSING: "Data Preprocessing",
    SemanticRole.EXPERIMENTAL_CONFIG: "Experimental Configuration",
    SemanticRole.EVALUATION_METRICS: "Evaluation Metrics",
    SemanticRole.EXPERIMENTAL_RESULTS: "Experimental Results",
    SemanticRole.PERFORMANCE_COMPARISON: "Performance Comparison",
    SemanticRole.LIMITATIONS: "Limitations",
    SemanticRole.FUTURE_SCOPE: "Future Work",
}


class PaperRestructurer:
    """Reorganizes classified blocks into an adaptive IEEE section hierarchy without fabricating content."""

    def __init__(self, classifier: Optional[SectionClassifier] = None) -> None:
        self.classifier = classifier or SectionClassifier()

    def restructure(
        self,
        ir: ResearchPaperIR,
        split_mixed_paragraphs: bool = True,
        generate_subsections: bool = True,
    ) -> ResearchPaperIR:
        """Build clean, logically ordered IEEE sections from classified raw_blocks."""
        working_blocks = [b for b in ir.raw_blocks if not b.is_duplicate]

        # Split paragraphs whose sentences clearly belong to distinct IEEE sections
        if split_mixed_paragraphs:
            expanded: list[ContentBlock] = []
            for blk in working_blocks:
                expanded.extend(self._split_if_multi_section(blk))
            working_blocks = expanded

        # Route blocks into IEEE section buckets
        buckets: dict[IEEESectionRole, list[ContentBlock]] = {
            role: [] for role, _ in IEEE_CONFERENCE_SECTION_ORDER
        }
        acknowledgments: list[str] = []

        for blk in working_blocks:
            if blk.classified_role == SemanticRole.ACKNOWLEDGMENT:
                acknowledgments.append(blk.text)
                continue
            if blk.classified_role in (SemanticRole.ABSTRACT, SemanticRole.KEYWORDS, SemanticRole.REFERENCES):
                continue
            target_sec = ROLE_TO_IEEE_SECTION.get(blk.classified_role, IEEESectionRole.INTRODUCTION)
            if target_sec in buckets:
                buckets[target_sec].append(blk)
            else:
                buckets[IEEESectionRole.INTRODUCTION].append(blk)

        if acknowledgments and not ir.acknowledgment:
            ir.acknowledgment = " ".join(acknowledgments).strip()

        # Construct sections ONLY for buckets that actually contain content (never force empty sections)
        new_sections: list[PaperSection] = []
        sec_num = 0
        for sec_role, default_title in IEEE_CONFERENCE_SECTION_ORDER:
            sec_blocks = buckets.get(sec_role, [])
            if not sec_blocks:
                continue

            sec_num += 1
            # Sort prose logically by fine-grained SemanticRole while keeping non-prose attached near source order
            ordered = self._order_blocks_logically(sec_blocks)

            source_headings = list(
                dict.fromkeys(b.source_heading for b in ordered if b.source_heading)
            )
            section = PaperSection(
                section_id=f"sec_{sec_num:02d}",
                title=default_title,
                ieee_role=sec_role,
                level=1,
                label=f"sec:{sec_role.value}",
                source_headings=source_headings,
            )

            if generate_subsections and len(ordered) >= 3:
                self._populate_with_subsections(section, ordered)
            else:
                section.blocks = ordered

            new_sections.append(section)

        ir.sections = new_sections
        self._renumber_assets(ir)
        return ir

    def _split_if_multi_section(self, blk: ContentBlock) -> list[ContentBlock]:
        """Split a paragraph at sentence boundaries only if sentences map strongly to different IEEE buckets."""
        if (
            blk.block_type != "paragraph"
            or not blk.secondary_roles
            or len(blk.text.split()) < 35
        ):
            return [blk]

        # Sentence split respecting abbreviations like Fig., Table, et al.
        sentences = re.split(r"(?<!Fig\.)(?<!et al\.)(?<!e\.g\.)(?<!i\.e\.)(?<=[.!?])\s+(?=[A-Z])", blk.text)
        if len(sentences) < 2:
            return [blk]

        temp_blocks = [
            ContentBlock(
                block_id=f"{blk.block_id}_s{i}",
                block_type="paragraph",
                text=s.strip(),
                source_index=blk.source_index,
                source_heading=blk.source_heading,
                original_text=s.strip(),
            )
            for i, s in enumerate(sentences, start=1)
            if s.strip()
        ]
        if len(temp_blocks) < 2:
            return [blk]

        self.classifier.classify_blocks(temp_blocks)
        # Merge adjacent sentences that map to the same IEEE section bucket
        grouped: list[ContentBlock] = []
        for sb in temp_blocks:
            sb_bucket = ROLE_TO_IEEE_SECTION.get(sb.classified_role, IEEESectionRole.INTRODUCTION)
            if grouped:
                prev_bucket = ROLE_TO_IEEE_SECTION.get(grouped[-1].classified_role, IEEESectionRole.INTRODUCTION)
                if sb_bucket == prev_bucket:
                    grouped[-1].text = f"{grouped[-1].text} {sb.text}".strip()
                    grouped[-1].original_text = grouped[-1].text
                    continue
            sb.provenance_note = f"Split from {blk.block_id}"
            grouped.append(sb)

        # Only keep split if it genuinely separated >= 2 distinct IEEE buckets
        distinct_buckets = {ROLE_TO_IEEE_SECTION.get(g.classified_role) for g in grouped}
        if len(distinct_buckets) <= 1:
            return [blk]
        return grouped

    def _order_blocks_logically(self, blocks: list[ContentBlock]) -> list[ContentBlock]:
        """Sort blocks by intra-section SemanticRole priority, preserving relative order on ties."""
        return sorted(
            blocks,
            key=lambda b: (
                ROLE_ORDER_PRIORITY.get(b.classified_role, 50),
                b.source_index,
            ),
        )

    def _populate_with_subsections(self, section: PaperSection, ordered: list[ContentBlock]) -> None:
        """Group blocks into meaningful IEEE subsections when multiple distinct subtopics exist."""
        groups: list[tuple[SemanticRole, list[ContentBlock]]] = []
        for blk in ordered:
            # Keep figures/tables/equations in current group
            if blk.block_type in ("figure", "table", "equation") and groups:
                groups[-1][1].append(blk)
                continue
            if not groups or groups[-1][0] != blk.classified_role:
                groups.append((blk.classified_role, [blk]))
            else:
                groups[-1][1].append(blk)

        # Only create subsections when there are at least 2 meaningful named subtopics
        named_groups = [g for g in groups if g[0] in SUBSECTION_TITLES]
        if len(named_groups) < 2:
            section.blocks = ordered
            return

        sub_idx = 0
        for role, grp_blocks in groups:
            sub_title = SUBSECTION_TITLES.get(role)
            if not sub_title and not section.subsections:
                section.blocks.extend(grp_blocks)
                continue
            if not sub_title:
                sub_title = "Overview"
            sub_idx += 1
            section.subsections.append(
                PaperSection(
                    section_id=f"{section.section_id}_{sub_idx:02d}",
                    title=sub_title,
                    ieee_role=section.ieee_role,
                    level=2,
                    label=f"sec:{section.ieee_role.value}_{sub_idx}",
                    blocks=grp_blocks,
                )
            )

    def _renumber_assets(self, ir: ResearchPaperIR) -> None:
        """Renumber figures, tables, and equations sequentially in final reading order."""
        fig_n = 0
        tbl_n = 0
        eq_n = 0
        for blk in ir.all_blocks():
            if blk.block_type == "figure" and blk.figure:
                fig_n += 1
                blk.figure.number = fig_n
                blk.figure.label = f"fig:{fig_n}"
            elif blk.block_type == "table" and blk.table:
                tbl_n += 1
                blk.table.number = tbl_n
                blk.table.label = f"tab:{tbl_n}"
            elif blk.block_type == "equation" and blk.equation and blk.equation.number is not None:
                eq_n += 1
                blk.equation.number = eq_n
                blk.equation.label = f"eq:{eq_n}"
