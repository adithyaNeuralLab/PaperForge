"""Automated IEEE compliance checker that distinguishes automated vs. manual checks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from docx import Document
from lxml import etree

from paperforge.formatting.style_manager import TemplateSpec
from paperforge.models import ResearchPaperIR, ValidationIssue


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class IEEEComplianceValidator:
    """Validates IR, DOCX layout XML, and LaTeX source against configurable IEEE rules."""

    def __init__(self, spec: TemplateSpec) -> None:
        self.spec = spec

    def validate_ir(self, ir: ResearchPaperIR) -> tuple[list[ValidationIssue], list[str], list[str]]:
        """Validate structural & metadata IEEE requirements on ResearchPaperIR."""
        issues: list[ValidationIssue] = []
        passed: list[str] = []

        # Title check
        if not ir.title or ir.title == "Untitled Research Document":
            issues.append(
                ValidationIssue(
                    code="IEEE_MISSING_TITLE",
                    category="metadata",
                    severity="error",
                    message="Paper title is missing or placeholder.",
                    recommendation="Provide a clear, descriptive research paper title.",
                )
            )
        else:
            passed.append("Paper title is present.")

        # Author check
        if not ir.authors:
            issues.append(
                ValidationIssue(
                    code="IEEE_MISSING_AUTHORS",
                    category="metadata",
                    severity="error",
                    message="Author names and affiliations are missing.",
                    recommendation="Add author names, affiliations, and email addresses.",
                )
            )
        else:
            incomplete_auth = [a.name for a in ir.authors if not a.affiliation]
            if incomplete_auth:
                issues.append(
                    ValidationIssue(
                        code="IEEE_INCOMPLETE_AFFILIATION",
                        category="metadata",
                        severity="warning",
                        message=f"Missing affiliation for author(s): {', '.join(incomplete_auth)}.",
                        recommendation="Include department, organization, city, and country per IEEE format.",
                    )
                )
            else:
                passed.append("Author names and affiliations are populated.")

        # Abstract check
        if not ir.abstract.strip():
            issues.append(
                ValidationIssue(
                    code="IEEE_MISSING_ABSTRACT",
                    category="ieee_formatting",
                    severity="error",
                    message="Abstract is missing.",
                    recommendation="Include a concise single-paragraph IEEE abstract (150-250 words).",
                )
            )
        else:
            wc = len(ir.abstract.split())
            if wc > self.spec.abstract_max_words:
                issues.append(
                    ValidationIssue(
                        code="IEEE_ABSTRACT_TOO_LONG",
                        category="ieee_formatting",
                        severity="warning",
                        message=f"Abstract has {wc} words, exceeding IEEE guideline of {self.spec.abstract_max_words} words.",
                        recommendation="Trim the abstract to stay within the IEEE word limit.",
                    )
                )
            elif wc < 40:
                issues.append(
                    ValidationIssue(
                        code="IEEE_ABSTRACT_TOO_SHORT",
                        category="ieee_formatting",
                        severity="warning",
                        message=f"Abstract is very short ({wc} words).",
                        recommendation="Ensure abstract covers problem, method, and key findings.",
                    )
                )
            else:
                passed.append(f"Abstract length ({wc} words) satisfies IEEE range.")

        # Keywords / Index Terms check
        if not ir.keywords:
            issues.append(
                ValidationIssue(
                    code="IEEE_MISSING_KEYWORDS",
                    category="ieee_formatting",
                    severity="warning",
                    message="Index Terms / Keywords are missing.",
                    recommendation=f"Provide {self.spec.min_keywords}-{self.spec.max_keywords} alphabetically ordered Index Terms.",
                )
            )
        elif len(ir.keywords) < self.spec.min_keywords:
            issues.append(
                ValidationIssue(
                    code="IEEE_FEW_KEYWORDS",
                    category="ieee_formatting",
                    severity="info",
                    message=f"Only {len(ir.keywords)} Index Term(s) provided; IEEE recommends at least {self.spec.min_keywords}.",
                    recommendation="Add additional relevant technical keywords.",
                )
            )
        else:
            passed.append(f"Index Terms provided ({len(ir.keywords)} terms).")

        manual_checklist = [
            "Verify final compiled PDF page count matches target IEEE conference/journal page limit.",
            "Visually inspect two-column balance on the final page (use \\IEEEtriggeratref if needed in LaTeX).",
            "Confirm all fonts are embedded in the final PDF (IEEE PDF eXpress requirement).",
            "Verify figure legibility and minimum 300 DPI for photographic/line-art graphics.",
            "Confirm double-blind anonymization if submitting to a double-blind venue.",
        ]
        return issues, passed, manual_checklist

    def validate_docx_file(self, docx_path: str | Path) -> tuple[list[ValidationIssue], list[str]]:
        """Inspect actual DOCX XML geometry, column layout, and typography against IEEE rules."""
        issues: list[ValidationIssue] = []
        passed: list[str] = []
        doc = Document(str(docx_path))

        if not doc.sections:
            issues.append(
                ValidationIssue(
                    code="DOCX_NO_SECTIONS",
                    category="ieee_formatting",
                    severity="error",
                    message="DOCX contains no page section definitions.",
                )
            )
            return issues, passed

        # Check page size (US Letter 8.5 x 11 in)
        sec0 = doc.sections[0]
        width_in = round(sec0.page_width.inches, 2) if sec0.page_width else 0.0
        height_in = round(sec0.page_height.inches, 2) if sec0.page_height else 0.0
        if abs(width_in - self.spec.page_width_in) > 0.1 or abs(height_in - self.spec.page_height_in) > 0.1:
            issues.append(
                ValidationIssue(
                    code="DOCX_PAGE_SIZE",
                    category="ieee_formatting",
                    severity="warning",
                    message=f"DOCX page size is {width_in}x{height_in} in; expected {self.spec.page_width_in}x{self.spec.page_height_in} in.",
                    recommendation="Set page size to US Letter (8.5 x 11 inches) for IEEE.",
                )
            )
        else:
            passed.append(f"DOCX page size matches US Letter ({width_in}x{height_in} in).")

        # Check margins on body section
        body_sec = doc.sections[-1]
        top_in = round(body_sec.top_margin.inches, 3) if body_sec.top_margin else 0.0
        left_in = round(body_sec.left_margin.inches, 3) if body_sec.left_margin else 0.0
        if abs(top_in - self.spec.margin_top_in) > 0.15 or abs(left_in - self.spec.margin_left_in) > 0.15:
            issues.append(
                ValidationIssue(
                    code="DOCX_MARGINS",
                    category="ieee_formatting",
                    severity="warning",
                    message=f"DOCX margins (top={top_in}in, left={left_in}in) deviate from IEEE spec (top={self.spec.margin_top_in}in, left={self.spec.margin_left_in}in).",
                    recommendation="Adjust section margins to match IEEE template specification.",
                )
            )
        else:
            passed.append("DOCX margins conform to IEEE specification.")

        # Check multi-column layout in sectPr XML
        has_two_col = False
        for sec in doc.sections:
            cols_el = sec._sectPr.find(f"{{{W_NS}}}cols")
            if cols_el is not None:
                num_str = cols_el.get(f"{{{W_NS}}}num", "1")
                if num_str.isdigit() and int(num_str) >= self.spec.columns:
                    has_two_col = True
        if not has_two_col and self.spec.columns >= 2:
            issues.append(
                ValidationIssue(
                    code="DOCX_SINGLE_COLUMN",
                    category="ieee_formatting",
                    severity="error",
                    message=f"DOCX does not have a {self.spec.columns}-column body section.",
                    recommendation="Apply two-column continuous section layout for IEEE body text.",
                )
            )
        else:
            passed.append(f"DOCX body uses {self.spec.columns}-column IEEE layout.")

        # Check font family usage
        non_ieee_fonts: set[str] = set()
        for para in doc.paragraphs:
            for run in para.runs:
                if run.font.name and run.font.name not in (self.spec.font_family, "Cambria Math", "Courier New", "Consolas"):
                    non_ieee_fonts.add(run.font.name)
        if non_ieee_fonts:
            issues.append(
                ValidationIssue(
                    code="DOCX_FONT_MISMATCH",
                    category="ieee_formatting",
                    severity="info",
                    message=f"Non-standard fonts detected in DOCX: {', '.join(sorted(non_ieee_fonts))}.",
                    recommendation=f"Use {self.spec.font_family} consistently across body text.",
                )
            )
        else:
            passed.append(f"DOCX typography uses {self.spec.font_family}.")

        return issues, passed

    def validate_latex_file(self, tex_path: str | Path) -> tuple[list[ValidationIssue], list[str]]:
        """Inspect LaTeX source code for IEEEtran compliance."""
        issues: list[ValidationIssue] = []
        passed: list[str] = []
        tex = Path(tex_path).read_text(encoding="utf-8", errors="replace")

        dc_m = re.search(r"\\documentclass(?:\[([^\]]*)\])?\{([^}]*)\}", tex)
        if not dc_m:
            issues.append(
                ValidationIssue(
                    code="TEX_NO_DOCUMENTCLASS",
                    category="ieee_formatting",
                    severity="error",
                    message="LaTeX file is missing \\documentclass declaration.",
                )
            )
        else:
            cls_name = dc_m.group(2).strip()
            opts = dc_m.group(1) or ""
            if cls_name != self.spec.latex_document_class:
                issues.append(
                    ValidationIssue(
                        code="TEX_WRONG_CLASS",
                        category="ieee_formatting",
                        severity="warning",
                        message=f"LaTeX uses documentclass '{cls_name}', expected '{self.spec.latex_document_class}'.",
                    )
                )
            else:
                passed.append(f"LaTeX uses {cls_name}[{opts}].")

        if r"\begin{abstract}" not in tex:
            issues.append(
                ValidationIssue(
                    code="TEX_NO_ABSTRACT_ENV",
                    category="ieee_formatting",
                    severity="warning",
                    message="LaTeX is missing \\begin{abstract}...\\end{abstract}.",
                )
            )
        else:
            passed.append("LaTeX contains abstract environment.")

        if r"\begin{IEEEkeywords}" not in tex and r"\keywords{" not in tex:
            issues.append(
                ValidationIssue(
                    code="TEX_NO_KEYWORDS_ENV",
                    category="ieee_formatting",
                    severity="warning",
                    message="LaTeX is missing \\begin{IEEEkeywords}...\\end{IEEEkeywords}.",
                )
            )
        else:
            passed.append("LaTeX contains IEEEkeywords environment.")

        # Check brace balance across full .tex file
        bal = 0
        i = 0
        while i < len(tex):
            if tex[i] == "\\" and i + 1 < len(tex):
                i += 2
                continue
            if tex[i] == "{":
                bal += 1
            elif tex[i] == "}":
                bal -= 1
                if bal < 0:
                    break
            i += 1
        if bal != 0:
            issues.append(
                ValidationIssue(
                    code="TEX_UNBALANCED_BRACES",
                    category="ieee_formatting",
                    severity="error",
                    message=f"Unbalanced curly braces in LaTeX source (net depth {bal}).",
                    recommendation="Fix unmatched '{' or '}' before compiling.",
                )
            )
        else:
            passed.append("LaTeX curly braces are balanced.")

        return issues, passed
