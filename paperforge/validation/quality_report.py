"""Quality report formatting and original-vs-generated document comparison."""

from __future__ import annotations

from difflib import SequenceMatcher
from pathlib import Path

from paperforge.models import (
    ComparisonReport,
    QualityReport,
    ResearchPaperIR,
    SectionDiffItem,
)
from paperforge.utils.file_manager import safe_output_path


def format_quality_report_markdown(report: QualityReport) -> str:
    """Render a QualityReport into a human-readable Markdown report."""
    lines: list[str] = [
        "# PaperForge AI Document Quality Report",
        "",
        f"- **Template:** `{report.template_name}`",
        f"- **Document:** `{report.document_path or 'In-memory IR'}`",
        f"- **Status:** {'PASS' if report.is_valid else 'ISSUES FOUND'}",
        f"- **Quality Score:** `{report.score:.1f}/100`",
        f"- **Errors:** {report.errors_count} | **Warnings:** {report.warnings_count} | **Info:** {report.info_count}",
        "",
    ]

    if report.missing_sections:
        lines.append("## Missing Standard Sections")
        for ms in report.missing_sections:
            lines.append(f"- {ms}")
        lines.append("")

    if report.automated_checks_passed:
        lines.append("## Automated Checks Passed")
        for chk in report.automated_checks_passed:
            lines.append(f"- [x] {chk}")
        lines.append("")

    if report.issues:
        lines.append("## Issues & Recommendations")
        for issue in report.issues:
            lines.append(
                f"- **[{issue.severity.upper()}] `{issue.code}` ({issue.category})**: {issue.message}"
            )
            if issue.recommendation:
                lines.append(f"  - *Recommendation:* {issue.recommendation}")
        lines.append("")

    if report.manual_verification_checklist:
        lines.append("## Manual Verification Required (Cannot Be Verified Automatically)")
        for item in report.manual_verification_checklist:
            lines.append(f"- [ ] {item}")
        lines.append("")

    return "\n".join(lines)


def build_comparison_report(
    original_ir: ResearchPaperIR,
    generated_ir: ResearchPaperIR,
    original_label: str = "original",
    generated_label: str = "generated",
) -> ComparisonReport:
    """Compare original and generated/restructured ResearchPaperIR with section-wise traceability."""
    orig_blocks = original_ir.raw_blocks or original_ir.all_blocks()
    gen_blocks = generated_ir.all_blocks()

    orig_words = sum(len(b.text.split()) for b in orig_blocks if b.text)
    gen_words = sum(len(b.text.split()) for b in gen_blocks if b.text)

    preserved = 0
    reorganized = 0
    enhanced = 0
    dup_removed = sum(1 for b in orig_blocks if b.is_duplicate)

    section_diffs: list[SectionDiffItem] = []

    for sec in generated_ir.sections:
        sec_blocks = list(sec.blocks) + [b for sub in sec.subsections for b in sub.blocks]
        if not sec_blocks:
            continue
        gen_text = " ".join(b.text for b in sec_blocks if b.text).strip()
        orig_text = " ".join(
            (b.original_text or b.text) for b in sec_blocks if (b.original_text or b.text)
        ).strip()

        any_rewritten = any(b.was_rewritten for b in sec_blocks)
        any_reorg = any(
            b.source_heading and b.source_heading.lower() != sec.title.lower()
            for b in sec_blocks
        )
        if any_rewritten:
            enhanced += len([b for b in sec_blocks if b.was_rewritten])
        if any_reorg:
            reorganized += len(sec_blocks)
        else:
            preserved += len(sec_blocks)

        status = "enhanced" if any_rewritten else ("reorganized" if any_reorg else "preserved")
        sim = SequenceMatcher(None, orig_text[:2000], gen_text[:2000]).ratio() if orig_text or gen_text else 1.0

        section_diffs.append(
            SectionDiffItem(
                section_title=sec.title,
                status=status,
                original_excerpt=orig_text[:300],
                generated_excerpt=gen_text[:300],
                similarity=round(sim, 4),
                notes=f"Source headings: {', '.join(sec.source_headings) or 'unstructured'}",
            )
        )

    for b in orig_blocks:
        if b.is_duplicate:
            section_diffs.append(
                SectionDiffItem(
                    section_title=b.source_heading or "Duplicate Content",
                    status="removed_duplicate",
                    original_excerpt=b.text[:300],
                    generated_excerpt="",
                    similarity=0.0,
                    notes=f"Removed duplicate of {b.duplicate_of_id}",
                )
            )

    summary = (
        f"Compared '{original_label}' ({orig_words} words) against '{generated_label}' ({gen_words} words): "
        f"{preserved} blocks preserved, {reorganized} reorganized, {enhanced} enhanced, {dup_removed} duplicates removed."
    )

    return ComparisonReport(
        original_source=original_label,
        generated_source=generated_label,
        original_word_count=orig_words,
        generated_word_count=gen_words,
        blocks_preserved=preserved,
        blocks_reorganized=reorganized,
        blocks_enhanced=enhanced,
        duplicates_removed=dup_removed,
        section_diffs=section_diffs,
        missing_info_notices=list(generated_ir.missing_information),
        summary=summary,
    )


def save_report_json(report: QualityReport | ComparisonReport, path: str | Path) -> Path:
    out = safe_output_path(path)
    out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return out
