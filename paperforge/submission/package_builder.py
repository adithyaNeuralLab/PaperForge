"""Submission profiles, guideline validation, cover letters/declarations, and submission ZIP packaging."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from paperforge.models import ResearchPaperIR
from paperforge.utils.file_manager import create_zip_archive, ensure_dir


class SubmissionProfile(BaseModel):
    """Configurable publisher/venue submission guidelines."""

    venue_name: str
    template_name: str
    max_pages: int = 8
    max_abstract_words: int = 250
    min_keywords: int = 3
    max_keywords: int = 8
    min_figure_dpi: int = 300
    require_corresponding_author: bool = True
    require_conflict_of_interest: bool = True
    require_data_availability: bool = True
    require_ethics_statement: bool = False


DEFAULT_SUBMISSION_PROFILES: dict[str, SubmissionProfile] = {
    "ieee-conference": SubmissionProfile(
        venue_name="IEEE Conference", template_name="ieee-conference", max_pages=8, max_abstract_words=250
    ),
    "ieee-journal": SubmissionProfile(
        venue_name="IEEE Journal / Transactions", template_name="ieee-journal", max_pages=14, max_abstract_words=300
    ),
    "springer-lncs": SubmissionProfile(
        venue_name="Springer LNCS", template_name="springer-lncs", max_pages=15, max_abstract_words=250
    ),
    "elsevier": SubmissionProfile(
        venue_name="Elsevier Journal", template_name="elsevier", max_pages=25, max_abstract_words=300, require_ethics_statement=True
    ),
    "acm": SubmissionProfile(
        venue_name="ACM Conference", template_name="acm", max_pages=10, max_abstract_words=250
    ),
    "mdpi": SubmissionProfile(
        venue_name="MDPI Journal", template_name="mdpi", max_pages=20, max_abstract_words=200, require_ethics_statement=True
    ),
}


class SubmissionDeclarations(BaseModel):
    """Verified user-provided declarations (never fabricated by PaperForge)."""

    target_journal_or_conference: str
    editor_name: str = "Editor-in-Chief"
    corresponding_author_name: str = ""
    corresponding_author_email: str = ""
    conflict_of_interest: str = ""
    funding_statement: str = ""
    data_availability: str = ""
    ethics_statement: str = ""
    author_contributions: str = ""
    highlights: list[str] = Field(default_factory=list)


class SubmissionReadinessReport(BaseModel):
    """Submission checklist and guideline validation findings."""

    venue: str
    ready: bool
    passed_checks: list[str] = Field(default_factory=list)
    blocking_issues: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    checklist_markdown: str = ""


class SubmissionPackageBuilder:
    """Validates submission guidelines and generates a complete submission package."""

    def validate_guidelines(
        self,
        ir: ResearchPaperIR,
        profile_name: str = "ieee-conference",
        declarations: Optional[SubmissionDeclarations] = None,
        pdf_page_count: Optional[int] = None,
    ) -> SubmissionReadinessReport:
        prof = DEFAULT_SUBMISSION_PROFILES.get(profile_name, DEFAULT_SUBMISSION_PROFILES["ieee-conference"])
        passed: list[str] = []
        blocking: list[str] = []
        warnings: list[str] = []

        abs_wc = len(ir.abstract.split())
        if abs_wc == 0:
            blocking.append("Abstract is missing.")
        elif abs_wc > prof.max_abstract_words:
            warnings.append(f"Abstract ({abs_wc} words) exceeds {prof.venue_name} limit ({prof.max_abstract_words}).")
        else:
            passed.append(f"Abstract length ({abs_wc} words) satisfies guideline.")

        if len(ir.keywords) < prof.min_keywords:
            warnings.append(f"Only {len(ir.keywords)} keyword(s); recommended minimum is {prof.min_keywords}.")
        else:
            passed.append(f"Keyword count ({len(ir.keywords)}) satisfies guideline.")

        if not ir.authors:
            blocking.append("Author names and affiliations are missing.")
        else:
            passed.append(f"{len(ir.authors)} author(s) listed.")

        if pdf_page_count is not None:
            if pdf_page_count > prof.max_pages:
                blocking.append(f"PDF page count ({pdf_page_count}) exceeds limit ({prof.max_pages} pages).")
            else:
                passed.append(f"Page count ({pdf_page_count}/{prof.max_pages}) within limit.")

        for fig in ir.figures:
            if fig.asset and fig.asset.dpi and min(fig.asset.dpi) < prof.min_figure_dpi:
                warnings.append(f"Figure {fig.number} DPI {fig.asset.dpi} is below {prof.min_figure_dpi} DPI.")

        decl = declarations or SubmissionDeclarations(target_journal_or_conference=prof.venue_name)
        if prof.require_conflict_of_interest and not decl.conflict_of_interest:
            warnings.append("Conflict of interest statement not supplied by user.")
        if prof.require_data_availability and not decl.data_availability:
            warnings.append("Data availability statement not supplied by user.")
        if prof.require_ethics_statement and not decl.ethics_statement:
            warnings.append("Ethics statement not supplied by user.")

        checklist_lines = [
            f"# Submission Checklist ({prof.venue_name})",
            "",
            "## Passed Checks",
            *[f"- [x] {p}" for p in passed],
            "",
            "## Blocking Issues",
            *([f"- [ ] **[BLOCKER]** {b}" for b in blocking] or ["- None"]),
            "",
            "## Warnings / Declarations to Confirm",
            *([f"- [ ] {w}" for w in warnings] or ["- None"]),
        ]

        return SubmissionReadinessReport(
            venue=prof.venue_name,
            ready=(len(blocking) == 0),
            passed_checks=passed,
            blocking_issues=blocking,
            warnings=warnings,
            checklist_markdown="\n".join(checklist_lines),
        )

    def build_submission_package(
        self,
        ir: ResearchPaperIR,
        output_dir: str | Path,
        profile_name: str = "ieee-conference",
        declarations: Optional[SubmissionDeclarations] = None,
        manuscript_files: Optional[list[Path]] = None,
    ) -> tuple[Path, SubmissionReadinessReport]:
        """Generate cover letter, highlights, declarations, checklist, and export submission ZIP."""
        out_root = ensure_dir(Path(output_dir))
        pkg_dir = ensure_dir(out_root / "submission_bundle")
        prof = DEFAULT_SUBMISSION_PROFILES.get(profile_name, DEFAULT_SUBMISSION_PROFILES["ieee-conference"])
        decl = declarations or SubmissionDeclarations(target_journal_or_conference=prof.venue_name)

        corr_name = decl.corresponding_author_name or (ir.authors[0].name if ir.authors else "[REQUIRED: Corresponding Author Name]")
        corr_email = decl.corresponding_author_email or (ir.authors[0].email if ir.authors and ir.authors[0].email else "[REQUIRED: Email]")

        # Cover Letter (strictly grounded in provided metadata)
        cover_letter = (
            f"Dear {decl.editor_name},\n\n"
            f'Please find enclosed our manuscript titled "{ir.title}" for consideration in {decl.target_journal_or_conference}.\n\n'
            f"Summary of Manuscript:\n{ir.abstract or '[REQUIRED: Provide manuscript abstract]'}\n\n"
            f"We confirm that this work is original and has not been published elsewhere.\n\n"
            f"Sincerely,\n{corr_name}\n{corr_email}\n"
        )
        (pkg_dir / "cover_letter.txt").write_text(cover_letter, encoding="utf-8")

        # Highlights & Graphical Abstract Description
        highlights = decl.highlights or [
            f"Investigates: {ir.title}",
            *(f"Keyword focus: {k}" for k in ir.keywords[:3]),
        ]
        (pkg_dir / "highlights.txt").write_text("\n".join(f"- {h}" for h in highlights), encoding="utf-8")

        ga_desc = f"Graphical Abstract Summary for '{ir.title}': " + (ir.abstract[:300] if ir.abstract else "[Provide visual summary]")
        (pkg_dir / "graphical_abstract_description.txt").write_text(ga_desc, encoding="utf-8")

        # Mandatory Declarations (never fabricated — explicit [REQUIRED] marker if omitted)
        declarations_md = "\n".join(
            [
                "# Submission Declarations",
                f"## Author Contributions\n{decl.author_contributions or '[REQUIRED: Provide CRediT author contribution roles]'}",
                f"## Conflict of Interest\n{decl.conflict_of_interest or '[REQUIRED: State conflicts of interest or none]'}",
                f"## Funding Statement\n{decl.funding_statement or ('; '.join(f.statement or f.funder_name for f in ir.funding) or '[REQUIRED: State funding sources or none]')}",
                f"## Data Availability\n{decl.data_availability or '[REQUIRED: Specify dataset/code repository availability]'}",
                f"## Ethics Statement\n{decl.ethics_statement or '[REQUIRED if human/animal/clinical data involved]'}",
            ]
        )
        (pkg_dir / "declarations.md").write_text(declarations_md, encoding="utf-8")

        # Supplementary Index
        supp_lines = ["# Supplementary Material Index"]
        if manuscript_files:
            for mf in manuscript_files:
                if mf.exists():
                    dst = pkg_dir / mf.name
                    if mf.resolve() != dst.resolve():
                        dst.write_bytes(mf.read_bytes())
                    supp_lines.append(f"- `{mf.name}`")
        (pkg_dir / "supplementary_index.md").write_text("\n".join(supp_lines), encoding="utf-8")

        readiness = self.validate_guidelines(ir, profile_name=profile_name, declarations=decl)
        (pkg_dir / "submission_checklist.md").write_text(readiness.checklist_markdown, encoding="utf-8")

        zip_out = out_root / f"{profile_name}_submission_package.zip"
        create_zip_archive(pkg_dir, zip_out)
        return zip_out, readiness
