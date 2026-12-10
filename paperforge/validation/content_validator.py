"""Content quality, ordering, figure/table, math, and terminology validator."""

from __future__ import annotations

import re

from paperforge.extraction.equation_extractor import validate_latex_math
from paperforge.formatting.ieee_conference import IEEE_CONFERENCE_SECTION_ORDER
from paperforge.intelligence.semantic_analyzer import SemanticAnalyzer
from paperforge.models import IEEESectionRole, PaperSection, ResearchPaperIR, ValidationIssue


STANDARD_ORDER_INDEX = {role: idx for idx, (role, _) in enumerate(IEEE_CONFERENCE_SECTION_ORDER)}


class ContentValidator:
    """Checks section structure, ordering, duplicates, figures/tables, math, and terminology."""

    def __init__(self, semantic_analyzer: SemanticAnalyzer | None = None) -> None:
        self.semantic_analyzer = semantic_analyzer or SemanticAnalyzer()

    def validate(self, ir: ResearchPaperIR) -> tuple[list[ValidationIssue], list[str], list[str]]:
        issues: list[ValidationIssue] = []
        passed: list[str] = []
        missing_sections: list[str] = []

        # 1. Missing / empty sections and ordering
        present_roles = {s.ieee_role for s in ir.sections}
        for role, label in IEEE_CONFERENCE_SECTION_ORDER:
            if role not in present_roles:
                missing_sections.append(label)
                issues.append(
                    ValidationIssue(
                        code="STRUCT_MISSING_SECTION",
                        category="structure",
                        severity="warning",
                        message=f"Standard IEEE section '{label}' is missing.",
                        recommendation=f"Include '{label}' if supporting research content is available.",
                    )
                )

        if not ir.sections:
            issues.append(
                ValidationIssue(
                    code="STRUCT_NO_SECTIONS",
                    category="structure",
                    severity="error",
                    message="Document contains no top-level sections.",
                )
            )
        else:
            # Check section ordering against canonical IEEE order
            last_rank = -1
            order_ok = True
            for sec in ir.sections:
                rank = STANDARD_ORDER_INDEX.get(sec.ieee_role, 99)
                if rank < last_rank and rank != 99:
                    order_ok = False
                    issues.append(
                        ValidationIssue(
                            code="STRUCT_SECTION_ORDER",
                            category="structure",
                            severity="warning",
                            message=f"Section '{sec.title}' ({sec.ieee_role.value}) appears out of standard IEEE order.",
                            location=sec.title,
                            recommendation="Reorder sections: Introduction -> Related Work -> Methodology -> Setup -> Results -> Conclusion.",
                        )
                    )
                last_rank = max(last_rank, rank) if rank != 99 else last_rank
            if order_ok:
                passed.append("Sections follow logical IEEE conference ordering.")

        # Empty sections check
        def _check_empty(sec: PaperSection) -> None:
            if not sec.blocks and not sec.subsections:
                issues.append(
                    ValidationIssue(
                        code="STRUCT_EMPTY_SECTION",
                        category="structure",
                        severity="warning",
                        message=f"Section '{sec.title}' is empty.",
                        location=sec.title,
                        recommendation="Populate this section or omit it.",
                    )
                )
            for sub in sec.subsections:
                _check_empty(sub)

        for s in ir.sections:
            _check_empty(s)

        # 2. Duplicate prose detection
        all_blocks = ir.all_blocks()
        dup_pairs = self.semantic_analyzer.detect_duplicates(all_blocks)
        if dup_pairs:
            for dp in dup_pairs:
                sev = "warning" if dp.kind in ("exact", "near_duplicate") else "info"
                issues.append(
                    ValidationIssue(
                        code="CONTENT_DUPLICATE" if sev == "warning" else "CONTENT_REDUNDANT",
                        category="content",
                        severity=sev,
                        message=f"{dp.kind.replace('_', ' ').title()} content between {dp.original_block_id} and {dp.duplicate_block_id} (similarity={dp.similarity:.2f}).",
                        recommendation="Consolidate or remove duplicate paragraphs.",
                    )
                )
        elif all_blocks:
            passed.append("No duplicate paragraphs detected in body.")

        # 3. Figures and Tables: captions + in-text references
        full_prose = " ".join(
            b.text for b in all_blocks if b.block_type in ("paragraph", "list_item", "quote")
        )
        for fig in ir.figures:
            num = fig.number or 1
            if not fig.caption.strip():
                issues.append(
                    ValidationIssue(
                        code="FIG_MISSING_CAPTION",
                        category="figure_table",
                        severity="warning",
                        message=f"Figure {num} ({fig.fig_id}) is missing a caption.",
                        recommendation="Add a descriptive IEEE caption below the figure.",
                    )
                )
            ref_pat = re.compile(rf"\b(?:fig\.?|figure)\s*{num}\b", re.I)
            has_label_ref = bool(fig.label and any(r.ref_label == fig.label for b in all_blocks for r in b.runs))
            if not ref_pat.search(full_prose) and not has_label_ref:
                issues.append(
                    ValidationIssue(
                        code="FIG_UNREFERENCED",
                        category="figure_table",
                        severity="warning",
                        message=f"Figure {num} is not referenced in the document text.",
                        recommendation=f"Cite 'Fig. {num}' in the relevant paragraph.",
                    )
                )

        for tbl in ir.tables:
            num = tbl.number or 1
            if not tbl.caption.strip():
                issues.append(
                    ValidationIssue(
                        code="TABLE_MISSING_CAPTION",
                        category="figure_table",
                        severity="warning",
                        message=f"Table {num} ({tbl.table_id}) is missing a caption.",
                        recommendation="Add an uppercase IEEE caption above the table.",
                    )
                )
            tbl_pat = re.compile(rf"\btable\s*(?:{num}|[ivxlc]+)\b", re.I)
            has_label_ref = bool(tbl.label and any(r.ref_label == tbl.label for b in all_blocks for r in b.runs))
            if not tbl_pat.search(full_prose) and not has_label_ref:
                issues.append(
                    ValidationIssue(
                        code="TABLE_UNREFERENCED",
                        category="figure_table",
                        severity="warning",
                        message=f"Table {num} is not referenced in the document text.",
                        recommendation=f"Cite 'Table {num}' in the relevant paragraph.",
                    )
                )

        # 4. Mathematical expression validation
        math_ok = True
        for eq in ir.equations:
            math_errs = validate_latex_math(eq.latex)
            for merr in math_errs:
                math_ok = False
                issues.append(
                    ValidationIssue(
                        code="MATH_INVALID_EXPR",
                        category="math",
                        severity="error",
                        message=f"Equation {eq.eq_id}: {merr}",
                        location=eq.latex[:60],
                        recommendation="Fix delimiter or brace syntax in mathematical expression.",
                    )
                )
        if ir.equations and math_ok:
            passed.append(f"All {len(ir.equations)} mathematical equation(s) passed syntax validation.")

        # 5. Terminology consistency check (variant pairs in prose)
        variant_pairs = [
            ("real-time", "real time"),
            ("deep-learning", "deep learning"),
            ("machine-learning", "machine learning"),
            ("fine-tuning", "fine tuning"),
            ("f1-score", "f1 score"),
            ("state-of-the-art", "state of the art"),
            ("end-to-end", "end to end"),
            ("pre-processing", "preprocessing"),
            ("data set", "dataset"),
        ]
        low_prose = full_prose.lower()
        for a, b in variant_pairs:
            if re.search(rf"\b{re.escape(a)}\b", low_prose) and re.search(rf"\b{re.escape(b)}\b", low_prose):
                issues.append(
                    ValidationIssue(
                        code="TERM_INCONSISTENT",
                        category="terminology",
                        severity="info",
                        message=f"Inconsistent terminology detected: both '{a}' and '{b}' appear in text.",
                        recommendation=f"Standardize on one form ('{a}' or '{b}') throughout the manuscript.",
                    )
                )

        # 6. Unsupported LaTeX constructs
        for uc in ir.unsupported_constructs:
            issues.append(
                ValidationIssue(
                    code="TEX_UNSUPPORTED_CMD",
                    category="content",
                    severity="warning",
                    message=f"Unsupported LaTeX construct '{uc.command}': {uc.fallback_applied}",
                    location=uc.context[:60],
                )
            )

        return issues, passed, missing_sections
