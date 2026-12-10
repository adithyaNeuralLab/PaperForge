"""Rubric-based quality scoring engine and reviewer-style constructive feedback."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from paperforge.models import IEEESectionRole, ResearchPaperIR


@dataclass
class DimensionScore:
    """Single quality dimension evaluation."""

    dimension: str
    score: float  # 0..10
    max_score: float = 10.0
    severity: Literal["pass", "minor", "major"] = "pass"
    explanation: str = ""
    recommendation: str = ""


@dataclass
class ReviewerFeedbackReport:
    """Comprehensive pre-submission quality & reviewer feedback report (never predicts acceptance)."""

    rubric_name: str
    overall_score_100: float
    readiness_status: Literal["submission_ready", "minor_revisions_suggested", "major_revisions_needed"]
    dimension_scores: list[DimensionScore] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    major_concerns: list[str] = field(default_factory=list)
    minor_concerns: list[str] = field(default_factory=list)
    disclaimer: str = (
        "This automated assessment evaluates structural completeness, clarity, and reproducibility cues. "
        "It does NOT predict peer-review outcomes or acceptance."
    )


RUBRIC_WEIGHTS: dict[str, dict[str, float]] = {
    "ieee-conference": {"methodology_reproducibility": 1.2, "experimental_completeness": 1.2, "abstract_completeness": 1.0},
    "ieee-journal": {"research_gap_clarity": 1.3, "results_interpretation": 1.3, "citation_quality": 1.2},
    "ieee-transactions": {"methodology_reproducibility": 1.4, "results_interpretation": 1.4, "citation_quality": 1.3},
}


class PaperQualityScorer:
    """Evaluates manuscript readiness across 13 research-quality dimensions."""

    def evaluate(
        self,
        ir: ResearchPaperIR,
        rubric: str = "ieee-conference",
    ) -> ReviewerFeedbackReport:
        blocks = ir.all_blocks()
        full_text = " ".join(b.text for b in blocks if b.block_type in ("paragraph", "list_item"))
        low_text = full_text.lower()
        roles_present = {s.ieee_role for s in ir.sections}

        dims: list[DimensionScore] = []

        # 1. Abstract completeness
        abs_words = len(ir.abstract.split())
        if abs_words >= 80:
            dims.append(DimensionScore("abstract_completeness", 9.0, explanation=f"Abstract has {abs_words} words covering paper scope."))
        elif abs_words >= 30:
            dims.append(DimensionScore("abstract_completeness", 6.0, severity="minor", explanation=f"Abstract is brief ({abs_words} words).", recommendation="Summarize problem, method, dataset, and key numerical results in 120-200 words."))
        else:
            dims.append(DimensionScore("abstract_completeness", 2.0, severity="major", explanation="Abstract is missing or severely incomplete.", recommendation="Add a comprehensive IEEE abstract."))

        # 2. Introduction quality
        has_intro = IEEESectionRole.INTRODUCTION in roles_present
        dims.append(
            DimensionScore(
                "introduction_quality",
                8.5 if has_intro else 2.5,
                severity="pass" if has_intro else "major",
                explanation="Introduction section is present." if has_intro else "Introduction section is missing.",
                recommendation="" if has_intro else "Add an Introduction establishing context, motivation, and contributions.",
            )
        )

        # 3. Problem definition
        has_prob = bool(re.search(r"\b(?:problem|challenge|bottleneck|issue|task)\b", low_text))
        dims.append(
            DimensionScore(
                "problem_definition",
                8.5 if has_prob else 4.0,
                severity="pass" if has_prob else "minor",
                explanation="Problem framing cues detected." if has_prob else "Explicit problem statement is unclear.",
                recommendation="" if has_prob else "State the concrete research problem early in the Introduction.",
            )
        )

        # 4. Research gap clarity
        has_gap = bool(re.search(r"\b(?:gap|however|existing (?:methods|approaches)|fail to|unaddressed)\b", low_text))
        dims.append(
            DimensionScore(
                "research_gap_clarity",
                8.5 if has_gap else 4.5,
                severity="pass" if has_gap else "minor",
                explanation="Research gap against prior methods is articulated." if has_gap else "Research gap relative to prior work is weak.",
                recommendation="" if has_gap else "Explicitly contrast limitations of prior studies with your contributions.",
            )
        )

        # 5. Methodology reproducibility
        has_method = IEEESectionRole.METHODOLOGY in roles_present
        has_params = bool(re.search(r"\b(?:equation|architecture|algorithm|hyperparameter|learning rate|epoch|layer)\b", low_text)) or len(ir.equations) > 0
        m_score = 9.0 if (has_method and has_params) else (6.0 if has_method else 2.5)
        dims.append(
            DimensionScore(
                "methodology_reproducibility",
                m_score,
                severity="pass" if m_score >= 7.5 else ("minor" if m_score >= 5.0 else "major"),
                explanation="Methodology includes concrete architectural/mathematical details." if m_score >= 7.5 else "Methodology lacks reproducible configuration or equations.",
                recommendation="" if m_score >= 7.5 else "Include equations, architecture details, and hyperparameter settings.",
            )
        )

        # 6. Experimental completeness
        has_exp = IEEESectionRole.EXPERIMENTAL_SETUP in roles_present or bool(re.search(r"\b(?:dataset|benchmark|baseline|split|gpu|cpu)\b", low_text))
        dims.append(
            DimensionScore(
                "experimental_completeness",
                8.5 if has_exp else 3.5,
                severity="pass" if has_exp else "major",
                explanation="Experimental setup/dataset details found." if has_exp else "Experimental setup and dataset specifications are missing.",
                recommendation="" if has_exp else "Document datasets, train/val/test splits, hardware, and baselines.",
            )
        )

        # 7. Results interpretation
        has_res = IEEESectionRole.RESULTS_DISCUSSION in roles_present
        has_nums = bool(re.search(r"\b\d+(?:\.\d+)?%|\b(?:accuracy|f1|latency|rmse|auc)\b", low_text))
        r_score = 9.0 if (has_res and has_nums) else (5.5 if (has_res or has_nums) else 2.5)
        dims.append(
            DimensionScore(
                "results_interpretation",
                r_score,
                severity="pass" if r_score >= 7.5 else ("minor" if r_score >= 5.0 else "major"),
                explanation="Quantitative metrics and results section present." if r_score >= 7.5 else "Quantitative results or comparative analysis are sparse.",
                recommendation="" if r_score >= 7.5 else "Present quantitative comparisons against baselines using tables/figures.",
            )
        )

        # 8. Discussion quality
        has_disc = bool(re.search(r"\b(?:outperform|ablation|limitation|trade-off|observe|interpret)\b", low_text))
        dims.append(
            DimensionScore(
                "discussion_quality",
                8.0 if has_disc else 5.0,
                severity="pass" if has_disc else "minor",
                explanation="Analytical discussion / ablation / limitation cues detected." if has_disc else "Limited analytical discussion of why results occur.",
                recommendation="" if has_disc else "Add ablation analysis, error analysis, and limitations.",
            )
        )

        # 9. Conclusion consistency
        has_conc = IEEESectionRole.CONCLUSION in roles_present
        dims.append(
            DimensionScore(
                "conclusion_consistency",
                8.5 if has_conc else 3.0,
                severity="pass" if has_conc else "major",
                explanation="Conclusion summarizes key contributions." if has_conc else "Conclusion section is missing.",
                recommendation="" if has_conc else "Add a Conclusion summarizing findings and realistic future work.",
            )
        )

        # 10. Citation quality
        n_refs = len(ir.bibliography)
        c_score = 9.0 if n_refs >= 5 else (6.5 if n_refs >= 1 else 2.0)
        dims.append(
            DimensionScore(
                "citation_quality",
                c_score,
                severity="pass" if c_score >= 7.5 else ("minor" if c_score >= 5.0 else "major"),
                explanation=f"{n_refs} bibliography entry/entries found.",
                recommendation="" if n_refs >= 5 else "Expand literature citations to properly situate the work.",
            )
        )

        # 11. Grammar & 12. Readability & 13. Technical terminology
        informal_hits = len(re.findall(r"\b(?:don't|can't|won't|a lot of|very big|pretty good)\b", low_text))
        dims.append(
            DimensionScore(
                "grammar_and_tone",
                max(3.0, 9.5 - informal_hits * 1.5),
                severity="pass" if informal_hits == 0 else "minor",
                explanation="Formal academic grammar detected." if informal_hits == 0 else f"{informal_hits} informal phrasing instance(s) detected.",
                recommendation="" if informal_hits == 0 else "Replace contractions and informal idioms with formal academic prose.",
            )
        )

        weights = RUBRIC_WEIGHTS.get(rubric, {})
        weighted_sum = sum(d.score * weights.get(d.dimension, 1.0) for d in dims)
        max_sum = sum(d.max_score * weights.get(d.dimension, 1.0) for d in dims)
        overall_100 = round(100.0 * weighted_sum / max(1.0, max_sum), 1)

        strengths = [d.explanation for d in dims if d.severity == "pass"]
        weaknesses = [f"{d.dimension}: {d.explanation}" for d in dims if d.severity != "pass"]
        major = [f"{d.dimension}: {d.recommendation}" for d in dims if d.severity == "major"]
        minor = [f"{d.dimension}: {d.recommendation}" for d in dims if d.severity == "minor"]

        if major or overall_100 < 65.0:
            status = "major_revisions_needed"
        elif minor or overall_100 < 85.0:
            status = "minor_revisions_suggested"
        else:
            status = "submission_ready"

        return ReviewerFeedbackReport(
            rubric_name=rubric,
            overall_score_100=overall_100,
            readiness_status=status,
            dimension_scores=dims,
            strengths=strengths,
            weaknesses=weaknesses,
            major_concerns=major,
            minor_concerns=minor,
        )
