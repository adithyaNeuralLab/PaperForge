"""Unified document validator coordinating content, citation, math, and IEEE checks."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from paperforge.extraction.docx_parser import DocxParser
from paperforge.extraction.latex_parser import LatexParser
from paperforge.formatting.ieee_validator import IEEEComplianceValidator
from paperforge.formatting.style_manager import StyleManager
from paperforge.models import QualityReport, ResearchPaperIR, ValidationIssue
from paperforge.validation.citation_validator import CitationValidator
from paperforge.validation.content_validator import ContentValidator


class DocumentValidator:
    """Comprehensive validator for ResearchPaperIR, .docx, and .tex documents."""

    def __init__(self, style_manager: Optional[StyleManager] = None) -> None:
        self.style_manager = style_manager or StyleManager()
        self.citation_validator = CitationValidator()
        self.content_validator = ContentValidator()

    def validate_ir(
        self,
        ir: ResearchPaperIR,
        template_name: str = "ieee-conference",
        custom_template_path: Optional[str | Path] = None,
        docx_path: Optional[str | Path] = None,
        tex_path: Optional[str | Path] = None,
    ) -> QualityReport:
        """Run full validation against ResearchPaperIR and optional generated artifacts."""
        spec = self.style_manager.get(template_name, custom_path=custom_template_path)
        ieee_validator = IEEEComplianceValidator(spec)

        all_issues: list[ValidationIssue] = []
        passed: list[str] = []

        # IEEE metadata & structure checks
        ieee_issues, ieee_passed, manual_checklist = ieee_validator.validate_ir(ir)
        all_issues.extend(ieee_issues)
        passed.extend(ieee_passed)

        # Content & math & terminology checks
        content_issues, content_passed, missing_secs = self.content_validator.validate(ir)
        all_issues.extend(content_issues)
        passed.extend(content_passed)

        # Citation & reference checks
        cite_issues, cite_passed = self.citation_validator.validate(ir)
        all_issues.extend(cite_issues)
        passed.extend(cite_passed)

        # File-level physical layout checks (if DOCX or TEX path is provided)
        if docx_path and Path(docx_path).exists():
            d_issues, d_passed = ieee_validator.validate_docx_file(docx_path)
            all_issues.extend(d_issues)
            passed.extend(d_passed)

        if tex_path and Path(tex_path).exists():
            t_issues, t_passed = ieee_validator.validate_latex_file(tex_path)
            all_issues.extend(t_issues)
            passed.extend(t_passed)

        errors = sum(1 for i in all_issues if i.severity == "error")
        warnings = sum(1 for i in all_issues if i.severity == "warning")
        infos = sum(1 for i in all_issues if i.severity == "info")

        penalty = errors * 15.0 + warnings * 4.0 + infos * 1.0
        score = max(0.0, round(100.0 - penalty, 1))
        is_valid = errors == 0

        target_doc = str(docx_path or tex_path or ir.source_path or "ResearchPaperIR")
        summary = (
            f"Validation {'PASSED' if is_valid else 'FAILED'} for {target_doc} "
            f"({spec.name}): score={score}/100, {errors} error(s), {warnings} warning(s), {infos} info notice(s)."
        )

        return QualityReport(
            document_path=target_doc,
            template_name=spec.name,
            is_valid=is_valid,
            score=score,
            errors_count=errors,
            warnings_count=warnings,
            info_count=infos,
            issues=all_issues,
            automated_checks_passed=passed,
            manual_verification_checklist=manual_checklist,
            missing_sections=missing_secs,
            summary=summary,
        )

    def validate_file(
        self,
        file_path: str | Path,
        template_name: str = "ieee-conference",
        custom_template_path: Optional[str | Path] = None,
    ) -> QualityReport:
        """Parse and validate a .docx or .tex file directly."""
        p = Path(file_path)
        ext = p.suffix.lower()
        if ext == ".docx":
            ir = DocxParser().parse(p)
            return self.validate_ir(
                ir,
                template_name=template_name,
                custom_template_path=custom_template_path,
                docx_path=p,
            )
        if ext == ".tex":
            ir = LatexParser().parse(p)
            return self.validate_ir(
                ir,
                template_name=template_name,
                custom_template_path=custom_template_path,
                tex_path=p,
            )
        raise ValueError(f"Unsupported file type for validation: {p.suffix}")
