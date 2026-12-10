"""Topic-to-paper generation, literature review synthesis, comparison matrices, and section editing."""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from paperforge.config import LLMConfig
from paperforge.intelligence.llm_provider import LLMProvider, OfflineDeterministicProvider
from paperforge.intelligence.semantic_analyzer import SemanticAnalyzer
from paperforge.models import (
    AuthorInfo,
    ContentBlock,
    IEEESectionRole,
    MissingInfoNotice,
    OriginType,
    PaperSection,
    ProvenanceRecord,
    ResearchPaperIR,
    SemanticRole,
    TableBlock,
    TableCell,
)


class TopicBrief(BaseModel):
    """Structured user-supplied brief for topic-to-paper generation."""

    topic: str
    objectives: list[str] = Field(default_factory=list)
    methodology: str = ""
    datasets: list[str] = Field(default_factory=list)
    experimental_results: str = ""
    limitations: str = ""
    authors: list[AuthorInfo] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    writing_style: Literal["ieee-concise", "formal-academic", "review-survey", "technical-report"] = "ieee-concise"
    quality_level: Literal["standard", "publication", "camera-ready"] = "publication"


class LiteraturePaperSummary(BaseModel):
    """Structured extraction of a single reference paper for related-work synthesis."""

    paper_title: str
    methodology: str = "Not specified in source"
    datasets: str = "Not specified in source"
    key_findings: str = "Not specified in source"
    limitations: str = "Not specified in source"
    research_gaps: str = "Not specified in source"


class TopicPaperGenerator:
    """Generates structured papers from briefs, synthesizes lit reviews, and performs section-level edits."""

    def __init__(
        self,
        llm_provider: Optional[LLMProvider] = None,
        semantic_analyzer: Optional[SemanticAnalyzer] = None,
    ) -> None:
        self.llm_provider = llm_provider or OfflineDeterministicProvider(LLMConfig())
        self.semantic_analyzer = semantic_analyzer or SemanticAnalyzer()

    def generate_from_topic(self, brief: TopicBrief) -> ResearchPaperIR:
        """Build a strictly grounded ResearchPaperIR from a TopicBrief without fabricating metrics."""
        title_options = self.suggest_titles(brief.topic, brief.methodology)
        keywords = brief.keywords or self.semantic_analyzer.extract_keyphrases(
            [brief.topic, brief.methodology, " ".join(brief.datasets)], top_k=5
        )

        ir = ResearchPaperIR(
            title=title_options[0],
            title_suggestions=title_options,
            authors=brief.authors,
            keywords=keywords,
            source_format="ir",
            metadata={"writing_style": brief.writing_style, "quality_level": brief.quality_level},
        )

        missing: list[MissingInfoNotice] = []
        if not brief.authors:
            missing.append(MissingInfoNotice(category="authors", description="Provide author names and affiliations.", severity="warning"))
        if not brief.datasets:
            missing.append(MissingInfoNotice(category="datasets", description="No datasets provided; experimental dataset details should be added.", severity="warning"))
        if not brief.experimental_results:
            missing.append(MissingInfoNotice(category="results", description="No experimental results supplied; PaperForge refused to fabricate metrics.", severity="warning"))
        ir.missing_information = missing

        sections: list[PaperSection] = []
        blk_n = 0

        def _make_block(text: str, role: SemanticRole, origin: OriginType, note: str) -> ContentBlock:
            nonlocal blk_n
            blk_n += 1
            bid = f"blk_{blk_n:04d}"
            prov = ProvenanceRecord(
                item_id=bid,
                item_kind="paragraph",
                origin=origin,
                tool_or_model=self.llm_provider.name if origin == OriginType.AI_GENERATED else "user-brief",
                notes=note,
            )
            ir.record_provenance(prov)
            return ContentBlock(
                block_id=bid,
                block_type="paragraph",
                text=text,
                classified_role=role,
                role_confidence=0.95,
                original_text=text,
                provenance_note=note,
                provenance=prov,
            )

        # I. Introduction (Problem Statement + Research Questions + Objectives + Contributions)
        intro_blocks: list[ContentBlock] = [
            _make_block(
                f"This study investigates {brief.topic}. Addressing challenges in {brief.topic.lower()} requires rigorous evaluation and reproducible system design.",
                SemanticRole.PROBLEM_STATEMENT,
                OriginType.AI_GENERATED,
                "Topic framing derived from user topic",
            )
        ]
        if brief.objectives:
            obj_text = "The primary research objectives and questions addressed in this work are: " + "; ".join(brief.objectives) + "."
            intro_blocks.append(
                _make_block(obj_text, SemanticRole.RESEARCH_OBJECTIVES, OriginType.USER_PROVIDED, "From TopicBrief.objectives")
            )
        sections.append(
            PaperSection(
                section_id="sec_01",
                title="Introduction",
                ieee_role=IEEESectionRole.INTRODUCTION,
                level=1,
                label="sec:introduction",
                blocks=intro_blocks,
            )
        )

        # II. Proposed Methodology
        if brief.methodology.strip():
            sections.append(
                PaperSection(
                    section_id="sec_02",
                    title="Proposed Methodology",
                    ieee_role=IEEESectionRole.METHODOLOGY,
                    level=1,
                    label="sec:methodology",
                    blocks=[
                        _make_block(
                            brief.methodology.strip(),
                            SemanticRole.PROPOSED_SOLUTION,
                            OriginType.USER_PROVIDED,
                            "From TopicBrief.methodology",
                        )
                    ],
                )
            )

        # III. Experimental Setup
        if brief.datasets:
            ds_text = f"Experimental evaluation utilizes the following dataset(s): {', '.join(brief.datasets)}."
            sections.append(
                PaperSection(
                    section_id="sec_03",
                    title="Experimental Setup",
                    ieee_role=IEEESectionRole.EXPERIMENTAL_SETUP,
                    level=1,
                    label="sec:experimental_setup",
                    blocks=[
                        _make_block(
                            ds_text,
                            SemanticRole.DATASET_DESCRIPTION,
                            OriginType.USER_PROVIDED,
                            "From TopicBrief.datasets",
                        )
                    ],
                )
            )

        # IV. Results and Discussion
        if brief.experimental_results.strip() or brief.limitations.strip():
            res_blocks: list[ContentBlock] = []
            if brief.experimental_results.strip():
                res_blocks.append(
                    _make_block(
                        brief.experimental_results.strip(),
                        SemanticRole.EXPERIMENTAL_RESULTS,
                        OriginType.USER_PROVIDED,
                        "From TopicBrief.experimental_results",
                    )
                )
            if brief.limitations.strip():
                res_blocks.append(
                    _make_block(
                        brief.limitations.strip(),
                        SemanticRole.LIMITATIONS,
                        OriginType.USER_PROVIDED,
                        "From TopicBrief.limitations",
                    )
                )
            sections.append(
                PaperSection(
                    section_id="sec_04",
                    title="Results and Discussion",
                    ieee_role=IEEESectionRole.RESULTS_DISCUSSION,
                    level=1,
                    label="sec:results_discussion",
                    blocks=res_blocks,
                )
            )

        # V. Conclusion
        conc_parts = [f"This paper presented an investigation of {brief.topic}."]
        if brief.experimental_results.strip():
            conc_parts.append(f"Observed findings confirm: {brief.experimental_results.strip()}")
        sections.append(
            PaperSection(
                section_id="sec_05",
                title="Conclusion",
                ieee_role=IEEESectionRole.CONCLUSION,
                level=1,
                label="sec:conclusion",
                blocks=[
                    _make_block(
                        " ".join(conc_parts),
                        SemanticRole.CONCLUSION,
                        OriginType.AI_GENERATED,
                        "Grounded summary from user inputs",
                    )
                ],
            )
        )

        ir.sections = sections
        # Synthesize grounded abstract from available parts
        abs_parts = [f"We investigate {brief.topic}."]
        if brief.objectives:
            abs_parts.append(f"Specifically, we target {brief.objectives[0].rstrip('.')}.")
        if brief.methodology.strip():
            first_m = re.split(r"(?<=[.!?])\s+", brief.methodology.strip())[0]
            abs_parts.append(first_m if first_m.endswith(".") else first_m + ".")
        if brief.experimental_results.strip():
            first_r = re.split(r"(?<=[.!?])\s+", brief.experimental_results.strip())[0]
            abs_parts.append(first_r if first_r.endswith(".") else first_r + ".")
        ir.abstract = " ".join(abs_parts)
        ir.abstract_generated = True
        return ir

    def suggest_titles(self, topic: str, methodology: str = "") -> list[str]:
        """Generate multiple academic title candidates strictly from topic and method keywords."""
        clean_topic = topic.strip().rstrip(".")
        candidates = [clean_topic.title() if clean_topic.islower() else clean_topic]
        if methodology:
            kps = self.semantic_analyzer.extract_keyphrases([methodology], top_k=2)
            if kps:
                candidates.append(f"{clean_topic}: A {kps[0].title()}-Based Approach")
        candidates.append(f"Design and Evaluation of {clean_topic}")
        return list(dict.fromkeys(candidates))

    def build_literature_review(
        self,
        papers: list[ResearchPaperIR],
    ) -> tuple[PaperSection, TableBlock, list[LiteraturePaperSummary]]:
        """Extract methodology/datasets/findings/limitations from multiple papers and build a comparison matrix."""
        summaries: list[LiteraturePaperSummary] = []
        rows: list[list[TableCell]] = [
            [
                TableCell(text="Study", is_header=True),
                TableCell(text="Methodology", is_header=True),
                TableCell(text="Dataset", is_header=True),
                TableCell(text="Key Findings", is_header=True),
                TableCell(text="Limitations / Gaps", is_header=True),
            ]
        ]

        blocks: list[ContentBlock] = []
        for idx, p in enumerate(papers, start=1):
            all_txt = [b.text for b in p.all_blocks() if b.block_type == "paragraph"]
            method_s = self._pick_sentence(all_txt, ("propose", "method", "architecture", "framework", "algorithm"))
            ds_s = self._pick_sentence(all_txt, ("dataset", "corpus", "benchmark", "samples", "evaluated on"))
            res_s = self._pick_sentence(all_txt, ("achiev", "accuracy", "f1", "outperform", "result", "latency"))
            lim_s = self._pick_sentence(all_txt, ("limitation", "fail", "drawback", "however", "gap", "overhead"))

            summary = LiteraturePaperSummary(
                paper_title=p.title,
                methodology=method_s or "Not explicitly stated",
                datasets=ds_s or "Not explicitly stated",
                key_findings=res_s or "Not explicitly stated",
                limitations=lim_s or "Not explicitly stated",
            )
            summaries.append(summary)

            rows.append(
                [
                    TableCell(text=p.title[:45]),
                    TableCell(text=summary.methodology[:75]),
                    TableCell(text=summary.datasets[:55]),
                    TableCell(text=summary.key_findings[:75]),
                    TableCell(text=summary.limitations[:75]),
                ]
            )

            para = (
                f"[{idx}] {p.title} investigates the problem using: {summary.methodology}. "
                f"Evaluations reported: {summary.key_findings}. "
                f"Noted gaps/limitations: {summary.limitations}."
            )
            blocks.append(
                ContentBlock(
                    block_id=f"lit_{idx:03d}",
                    block_type="paragraph",
                    text=para,
                    classified_role=SemanticRole.LITERATURE_REVIEW,
                    provenance=ProvenanceRecord(
                        item_id=f"lit_{idx:03d}",
                        item_kind="paragraph",
                        origin=OriginType.EXTRACTED,
                        source_file=p.source_path,
                        tool_or_model="lit-review-synthesizer",
                    ),
                )
            )

        matrix = TableBlock(
            table_id="tbl_lit_matrix",
            label="tab:lit_comparison",
            caption="Related Work Comparison Matrix Across Reviewed Studies",
            rows=rows,
            num_cols=5,
            number=1,
        )
        blocks.append(
            ContentBlock(
                block_id="lit_matrix_blk",
                block_type="table",
                text="Table I: Related Work Comparison Matrix",
                table=matrix,
                classified_role=SemanticRole.LITERATURE_REVIEW,
            )
        )
        section = PaperSection(
            section_id="sec_lit_review",
            title="Related Work",
            ieee_role=IEEESectionRole.RELATED_WORK,
            level=1,
            label="sec:related_work",
            blocks=blocks,
        )
        return section, matrix, summaries

    def _pick_sentence(self, texts: list[str], cues: tuple[str, ...]) -> str:
        for t in texts:
            for sent in re.split(r"(?<=[.!?])\s+", t):
                low = sent.lower()
                if any(c in low for c in cues):
                    return sent.strip()
        return ""

    def edit_section(
        self,
        section: PaperSection,
        mode: Literal["regenerate", "expand", "summarize", "paraphrase"],
        writing_style: str = "ieee-concise",
    ) -> PaperSection:
        """Apply section-wise regeneration, expansion, summarization, or paraphrasing while preserving metrics."""
        for blk in section.blocks:
            if blk.block_type != "paragraph" or not blk.text.strip():
                continue
            if blk.original_text is None:
                blk.original_text = blk.text

            if self.llm_provider.is_available():
                prompt = (
                    f"Perform '{mode}' editing in '{writing_style}' academic style on the paragraph below. "
                    f"Preserve all exact numbers, equations, and citations.\n\n{blk.text}"
                )
                try:
                    blk.text = self.llm_provider.complete_text(prompt)
                    blk.was_rewritten = True
                    blk.provenance = ProvenanceRecord(
                        item_id=blk.block_id,
                        item_kind="paragraph",
                        origin=OriginType.AI_REWRITTEN,
                        tool_or_model=self.llm_provider.name,
                        notes=f"section:{mode}",
                    )
                    continue
                except Exception:
                    pass

            # Deterministic offline transformations
            sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", blk.text) if s.strip()]
            if mode == "summarize" and len(sents) > 2:
                blk.text = " ".join([sents[0], sents[-1]])
            elif mode == "paraphrase":
                blk.text = re.sub(r"\bWe propose\b", "This work introduces", blk.text)
                blk.text = re.sub(r"\bshows that\b", "demonstrates that", blk.text)
            elif mode == "expand":
                if not blk.text.endswith("."):
                    blk.text += "."
                blk.text += f" This observation reinforces the design choices in {section.title}."
            blk.was_rewritten = True
            blk.provenance = ProvenanceRecord(
                item_id=blk.block_id,
                item_kind="paragraph",
                origin=OriginType.AI_REWRITTEN,
                tool_or_model="deterministic-editor",
                notes=f"section:{mode}",
            )
        return section
