"""Academic tone enhancement, grammar polishing, transitions, and grounded synthesis."""

from __future__ import annotations

import re
from typing import Optional

from paperforge.intelligence.llm_provider import LLMProvider, OfflineDeterministicProvider
from paperforge.config import LLMConfig
from paperforge.intelligence.prompts import REWRITE_PARAGRAPH_PROMPT, SYNTHESIZE_ABSTRACT_PROMPT
from paperforge.intelligence.semantic_analyzer import SemanticAnalyzer
from paperforge.models import (
    ContentBlock,
    IEEESectionRole,
    PaperSection,
    ResearchPaperIR,
    SemanticRole,
)
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


INFORMAL_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bdon't\b", re.I), "do not"),
    (re.compile(r"\bdoesn't\b", re.I), "does not"),
    (re.compile(r"\bdidn't\b", re.I), "did not"),
    (re.compile(r"\bcan't\b", re.I), "cannot"),
    (re.compile(r"\bwon't\b", re.I), "will not"),
    (re.compile(r"\bisn't\b", re.I), "is not"),
    (re.compile(r"\baren't\b", re.I), "are not"),
    (re.compile(r"\bit's\b", re.I), "it is"),
    (re.compile(r"\bwe've\b", re.I), "we have"),
    (re.compile(r"\ba lot of\b", re.I), "numerous"),
    (re.compile(r"\blots of\b", re.I), "many"),
    (re.compile(r"\bvery big\b", re.I), "substantial"),
    (re.compile(r"\bvery small\b", re.I), "minimal"),
    (re.compile(r"\bpretty good\b", re.I), "competitive"),
    (re.compile(r"\bkind of\b", re.I), "somewhat"),
    (re.compile(r"\bsort of\b", re.I), "partially"),
    (re.compile(r"\bshows that\b", re.I), "demonstrates that"),
    (re.compile(r"\bgets better\b", re.I), "improves"),
]

SECTION_TRANSITIONS: dict[IEEESectionRole, str] = {
    IEEESectionRole.RELATED_WORK: "Building upon the motivation outlined above, this section reviews prior studies relevant to our approach.",
    IEEESectionRole.METHODOLOGY: "To address the identified gaps in prior literature, we detail the proposed methodology below.",
    IEEESectionRole.EXPERIMENTAL_SETUP: "We next describe the datasets, preprocessing pipeline, and experimental configuration used for evaluation.",
    IEEESectionRole.RESULTS_DISCUSSION: "Following the experimental protocol, this section presents quantitative results and comparative analysis.",
    IEEESectionRole.CONCLUSION: "Finally, we summarize our key findings and outline directions for future investigation.",
}


def _extract_numbers_and_math(text: str) -> list[str]:
    nums = re.findall(r"\b\d+(?:\.\d+)?%?", text)
    maths = re.findall(r"\$[^$]+\$", text)
    cites = re.findall(r"\[\d+(?:\s*,\s*\d+)*\]", text)
    return sorted(nums + maths + cites)


class AcademicRewriter:
    """Enhances academic readability, generates transitions, and synthesizes grounded metadata."""

    def __init__(
        self,
        llm_provider: Optional[LLMProvider] = None,
        semantic_analyzer: Optional[SemanticAnalyzer] = None,
    ) -> None:
        self.llm_provider = llm_provider or OfflineDeterministicProvider(LLMConfig())
        self.semantic_analyzer = semantic_analyzer or SemanticAnalyzer()

    def enhance(
        self,
        ir: ResearchPaperIR,
        template_kind: str = "conference",
        rewrite_prose: bool = True,
        add_transitions: bool = True,
    ) -> ResearchPaperIR:
        """Enhance academic prose and generate grounded abstract/title/keyword suggestions."""
        if rewrite_prose:
            self._enhance_sections(ir.sections, template_kind, add_transitions)

        # Grounded title suggestions if title is missing or placeholder
        if not ir.title or ir.title == "Untitled Research Document":
            suggestions = self._suggest_titles(ir)
            ir.title_suggestions = suggestions
            if suggestions:
                ir.title = suggestions[0]

        # Grounded keyword suggestions
        all_prose = [
            b.text
            for b in ir.all_blocks()
            if b.block_type in ("paragraph", "list_item") and b.text.strip()
        ]
        if not ir.keywords and all_prose:
            suggested_kw = self.semantic_analyzer.extract_keyphrases(all_prose, top_k=5)
            ir.keywords_suggested = suggested_kw
            ir.keywords = suggested_kw

        # Grounded abstract synthesis strictly from existing blocks if missing
        if not ir.abstract.strip() and all_prose:
            ir.abstract = self._synthesize_grounded_abstract(ir)
            ir.abstract_generated = bool(ir.abstract)

        return ir

    def _enhance_sections(
        self,
        sections: list[PaperSection],
        template_kind: str,
        add_transitions: bool,
    ) -> None:
        def _walk(sec: PaperSection, is_top_after_intro: bool) -> None:
            for blk in sec.blocks:
                if blk.block_type == "paragraph" and blk.text.strip():
                    self._polish_block(blk, sec.title, template_kind)

            if (
                add_transitions
                and is_top_after_intro
                and sec.ieee_role in SECTION_TRANSITIONS
                and (sec.blocks or sec.subsections)
            ):
                sec.transition_note = SECTION_TRANSITIONS[sec.ieee_role]

            for sub in sec.subsections:
                _walk(sub, False)

        for idx, sec in enumerate(sections):
            _walk(sec, idx > 0)

    def _polish_block(self, blk: ContentBlock, section_title: str, template_kind: str) -> None:
        if blk.original_text is None:
            blk.original_text = blk.text

        if self.llm_provider.is_available():
            prompt = REWRITE_PARAGRAPH_PROMPT.format(
                template_kind=template_kind,
                section_title=section_title,
                text=blk.text,
            )
            try:
                candidate = self.llm_provider.complete_text(prompt)
                # Guardrail: verify LLM preserved all numerical values, citations, and inline math
                if candidate and _extract_numbers_and_math(candidate) == _extract_numbers_and_math(blk.text):
                    if candidate != blk.text:
                        blk.text = candidate
                        blk.runs = []  # Re-render updated prose cleanly
                        blk.was_rewritten = True
                        blk.provenance_note = (blk.provenance_note + " | LLM academic polish").strip(" |")
                    return
                logger.warning("LLM rewrite altered numeric/math tokens on %s; using deterministic polish.", blk.block_id)
            except Exception as exc:
                logger.warning("LLM rewrite failed on %s (%s); using deterministic polish.", blk.block_id, exc)

        # Deterministic offline academic polish
        updated = blk.text
        for pat, repl in INFORMAL_REPLACEMENTS:
            updated = pat.sub(repl, updated)
        # Normalize spacing before punctuation and double spaces
        updated = re.sub(r"\s+([,.;:!?])", r"\1", updated)
        updated = re.sub(r"[ \t]{2,}", " ", updated).strip()
        if updated and updated[-1] not in ".!?:\"')]" and len(updated.split()) >= 5:
            updated += "."
        if updated != blk.text:
            blk.text = updated
            blk.runs = []
            blk.was_rewritten = True
            blk.provenance_note = (blk.provenance_note + " | Deterministic academic polish").strip(" |")

    def _suggest_titles(self, ir: ResearchPaperIR) -> list[str]:
        all_prose = [b.text for b in ir.all_blocks() if b.block_type == "paragraph"]
        kps = self.semantic_analyzer.extract_keyphrases(all_prose, top_k=4)
        if not kps:
            return ["Research Study Analysis"]
        if len(kps) >= 2:
            return [
                f"{kps[0].title()}: An Empirical Investigation of {kps[1].title()}",
                f"Analysis of {kps[0].title()} and {kps[1].title()}",
            ]
        return [f"An Investigation of {kps[0].title()}"]

    def _synthesize_grounded_abstract(self, ir: ResearchPaperIR) -> str:
        """Synthesize a grounded abstract strictly from representative sentences of key sections."""
        pick_roles = [
            SemanticRole.PROBLEM_STATEMENT,
            SemanticRole.RESEARCH_OBJECTIVES,
            SemanticRole.PROPOSED_SOLUTION,
            SemanticRole.SYSTEM_ARCHITECTURE,
            SemanticRole.DATASET_DESCRIPTION,
            SemanticRole.EXPERIMENTAL_RESULTS,
            SemanticRole.PERFORMANCE_COMPARISON,
            SemanticRole.CONCLUSION,
        ]
        blocks = ir.all_blocks()
        excerpts: list[str] = []
        for role in pick_roles:
            for b in blocks:
                if b.block_type == "paragraph" and b.classified_role == role and b.text.strip():
                    first_sent = re.split(r"(?<=[.!?])\s+", b.text.strip())[0]
                    if first_sent not in excerpts:
                        excerpts.append(first_sent)
                    break

        if not excerpts:
            for b in blocks:
                if b.block_type == "paragraph" and b.text.strip():
                    excerpts.append(re.split(r"(?<=[.!?])\s+", b.text.strip())[0])
                if len(excerpts) >= 3:
                    break

        joined = " ".join(excerpts).strip()
        if not joined:
            return ""

        if self.llm_provider.is_available():
            try:
                abs_text = self.llm_provider.complete_text(
                    SYNTHESIZE_ABSTRACT_PROMPT.format(excerpts="\n".join(excerpts))
                )
                if abs_text:
                    return abs_text.strip()
            except Exception as exc:
                logger.warning("LLM abstract synthesis failed (%s); using extractive abstract.", exc)

        # Enforce IEEE abstract word cap (~220 words)
        words = joined.split()
        if len(words) > 220:
            joined = " ".join(words[:220]).rstrip(",;:") + "."
        return joined
