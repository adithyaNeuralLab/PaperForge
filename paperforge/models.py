"""Structured Intermediate Representation (IR) and report models for PaperForge AI."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class OriginType(str, Enum):
    """Strict provenance origin classification distinguishing user vs. AI/computed artifacts."""

    USER_PROVIDED = "user_provided"
    EXTRACTED = "extracted"
    AI_GENERATED = "ai_generated"
    AI_REWRITTEN = "ai_rewritten"
    VERIFIED_API = "verified_api"
    COMPUTED_EXPERIMENT = "computed_experiment"
    TRANSLATED = "translated"


class ProvenanceRecord(BaseModel):
    """Immutable audit record tracing the origin of any paragraph, citation, equation, table, or metric."""

    item_id: str
    item_kind: Literal["paragraph", "heading", "equation", "figure", "table", "citation", "metric", "abstract", "title", "section"]
    origin: OriginType
    source_file: Optional[str] = None
    source_block_id: Optional[str] = None
    tool_or_model: str = "paperforge-deterministic"
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    confidence: float = 1.0
    notes: str = ""


class SemanticRole(str, Enum):
    """Granular semantic roles recognized in research documents."""

    TITLE = "title"
    AUTHORS = "authors"
    ABSTRACT = "abstract"
    KEYWORDS = "keywords"
    PROBLEM_STATEMENT = "problem_statement"
    RESEARCH_OBJECTIVES = "research_objectives"
    RESEARCH_GAPS = "research_gaps"
    INTRODUCTION = "introduction"
    LITERATURE_REVIEW = "literature_review"
    EXISTING_APPROACHES = "existing_approaches"
    PROPOSED_SOLUTION = "proposed_solution"
    SYSTEM_ARCHITECTURE = "system_architecture"
    ALGORITHMS_PSEUDOCODE = "algorithms_pseudocode"
    DATASET_DESCRIPTION = "dataset_description"
    DATA_PREPROCESSING = "data_preprocessing"
    MODEL_ARCHITECTURE = "model_architecture"
    EXPERIMENTAL_CONFIG = "experimental_config"
    EVALUATION_METRICS = "evaluation_metrics"
    EXPERIMENTAL_RESULTS = "experimental_results"
    PERFORMANCE_COMPARISON = "performance_comparison"
    LIMITATIONS = "limitations"
    FUTURE_SCOPE = "future_scope"
    CONCLUSION = "conclusion"
    ACKNOWLEDGMENT = "acknowledgment"
    REFERENCES = "references"
    UNCLASSIFIED = "unclassified"


class IEEESectionRole(str, Enum):
    """Canonical IEEE paper section buckets."""

    FRONT_MATTER = "front_matter"
    ABSTRACT = "abstract"
    KEYWORDS = "keywords"
    INTRODUCTION = "introduction"
    RELATED_WORK = "related_work"
    METHODOLOGY = "methodology"
    EXPERIMENTAL_SETUP = "experimental_setup"
    RESULTS_DISCUSSION = "results_discussion"
    CONCLUSION = "conclusion"
    ACKNOWLEDGMENT = "acknowledgment"
    REFERENCES = "references"
    APPENDIX = "appendix"


ROLE_TO_IEEE_SECTION: dict[SemanticRole, IEEESectionRole] = {
    SemanticRole.TITLE: IEEESectionRole.FRONT_MATTER,
    SemanticRole.AUTHORS: IEEESectionRole.FRONT_MATTER,
    SemanticRole.ABSTRACT: IEEESectionRole.ABSTRACT,
    SemanticRole.KEYWORDS: IEEESectionRole.KEYWORDS,
    SemanticRole.INTRODUCTION: IEEESectionRole.INTRODUCTION,
    SemanticRole.PROBLEM_STATEMENT: IEEESectionRole.INTRODUCTION,
    SemanticRole.RESEARCH_OBJECTIVES: IEEESectionRole.INTRODUCTION,
    SemanticRole.RESEARCH_GAPS: IEEESectionRole.INTRODUCTION,
    SemanticRole.LITERATURE_REVIEW: IEEESectionRole.RELATED_WORK,
    SemanticRole.EXISTING_APPROACHES: IEEESectionRole.RELATED_WORK,
    SemanticRole.PROPOSED_SOLUTION: IEEESectionRole.METHODOLOGY,
    SemanticRole.SYSTEM_ARCHITECTURE: IEEESectionRole.METHODOLOGY,
    SemanticRole.ALGORITHMS_PSEUDOCODE: IEEESectionRole.METHODOLOGY,
    SemanticRole.MODEL_ARCHITECTURE: IEEESectionRole.METHODOLOGY,
    SemanticRole.DATASET_DESCRIPTION: IEEESectionRole.EXPERIMENTAL_SETUP,
    SemanticRole.DATA_PREPROCESSING: IEEESectionRole.EXPERIMENTAL_SETUP,
    SemanticRole.EXPERIMENTAL_CONFIG: IEEESectionRole.EXPERIMENTAL_SETUP,
    SemanticRole.EVALUATION_METRICS: IEEESectionRole.EXPERIMENTAL_SETUP,
    SemanticRole.EXPERIMENTAL_RESULTS: IEEESectionRole.RESULTS_DISCUSSION,
    SemanticRole.PERFORMANCE_COMPARISON: IEEESectionRole.RESULTS_DISCUSSION,
    SemanticRole.LIMITATIONS: IEEESectionRole.RESULTS_DISCUSSION,
    SemanticRole.FUTURE_SCOPE: IEEESectionRole.CONCLUSION,
    SemanticRole.CONCLUSION: IEEESectionRole.CONCLUSION,
    SemanticRole.ACKNOWLEDGMENT: IEEESectionRole.ACKNOWLEDGMENT,
    SemanticRole.REFERENCES: IEEESectionRole.REFERENCES,
    SemanticRole.UNCLASSIFIED: IEEESectionRole.INTRODUCTION,
}


class AuthorInfo(BaseModel):
    """Metadata for a single paper author."""

    name: str
    affiliation: str = ""
    department: str = ""
    organization: str = ""
    city: str = ""
    country: str = ""
    email: str = ""
    orcid: str = ""
    is_corresponding: bool = False
    contributions: list[str] = Field(default_factory=list)


class FundingInfo(BaseModel):
    """Structured funding and grant acknowledgment metadata."""

    funder_name: str
    grant_number: str = ""
    recipient: str = ""
    statement: str = ""


class InlineRun(BaseModel):
    """Rich inline text run preserving formatting, links, citations, and inline math."""

    text: str = ""
    bold: bool = False
    italic: bool = False
    underline: bool = False
    code: bool = False
    superscript: bool = False
    subscript: bool = False
    hyperlink_url: Optional[str] = None
    citation_keys: list[str] = Field(default_factory=list)
    ref_label: Optional[str] = None
    inline_math_latex: Optional[str] = None
    footnote_id: Optional[str] = None


class EquationBlock(BaseModel):
    """Mathematical equation representation in LaTeX, MathML, OMML, and Unicode."""

    eq_id: str
    label: Optional[str] = None
    latex: str
    omml_xml: Optional[str] = None
    mathml: Optional[str] = None
    unicode_math: Optional[str] = None
    is_display: bool = True
    number: Optional[int] = None
    conversion_warnings: list[str] = Field(default_factory=list)
    provenance: Optional[ProvenanceRecord] = None


class ImageAsset(BaseModel):
    """Extracted or linked image asset."""

    asset_id: str
    filename: str
    original_path: Optional[str] = None
    extracted_path: Optional[str] = None
    mime_type: str = "image/png"
    width_px: Optional[int] = None
    height_px: Optional[int] = None
    dpi: Optional[tuple[int, int]] = None
    sha256: Optional[str] = None


class SubfigureItem(BaseModel):
    """Individual panel inside a multi-panel subfigure."""

    subfig_id: str
    label: Optional[str] = None
    caption: str = ""
    asset: Optional[ImageAsset] = None


class FigureBlock(BaseModel):
    """Figure block with caption, label, subfigures, and linked image asset."""

    fig_id: str
    label: Optional[str] = None
    caption: str = ""
    asset: Optional[ImageAsset] = None
    subfigures: list[SubfigureItem] = Field(default_factory=list)
    number: Optional[int] = None
    width_fraction: float = 0.9
    placement: str = "htbp"
    is_flowchart_or_diagram: bool = False
    provenance: Optional[ProvenanceRecord] = None


class TableCell(BaseModel):
    """Single table cell supporting merged spans."""

    text: str = ""
    runs: list[InlineRun] = Field(default_factory=list)
    row_span: int = 1
    col_span: int = 1
    is_header: bool = False
    align: Literal["left", "center", "right"] = "left"


class TableBlock(BaseModel):
    """Structured table supporting merged cells, multi-page, landscape, and IEEE captions."""

    table_id: str
    label: Optional[str] = None
    caption: str = ""
    rows: list[list[TableCell]] = Field(default_factory=list)
    num_cols: int = 0
    number: Optional[int] = None
    has_merged_cells: bool = False
    is_multipage: bool = False
    is_landscape: bool = False
    continuation_caption: str = ""
    provenance: Optional[ProvenanceRecord] = None


class FootnoteItem(BaseModel):
    """Footnote extracted from DOCX or LaTeX."""

    footnote_id: str
    number: int
    text: str


class BibliographyEntry(BaseModel):
    """Structured bibliography / reference entry."""

    key: str
    raw_text: str
    entry_type: str = "misc"
    authors: list[str] = Field(default_factory=list)
    title: str = ""
    venue: str = ""
    year: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    publisher: str = ""
    doi: str = ""
    url: str = ""
    number: Optional[int] = None
    incomplete_fields: list[str] = Field(default_factory=list)
    is_retracted: bool = False
    verification_status: Literal["unverified", "verified", "retracted", "mismatch"] = "unverified"
    provenance: Optional[ProvenanceRecord] = None


class ContentBlock(BaseModel):
    """Atomic document block (paragraph, heading, list item, equation, figure, table)."""

    block_id: str
    block_type: Literal[
        "paragraph",
        "heading",
        "list_item",
        "equation",
        "figure",
        "table",
        "code",
        "quote",
    ] = "paragraph"
    text: str = ""
    runs: list[InlineRun] = Field(default_factory=list)
    heading_level: int = 0
    list_ordered: bool = False
    equation: Optional[EquationBlock] = None
    figure: Optional[FigureBlock] = None
    table: Optional[TableBlock] = None
    source_index: int = 0
    source_heading: Optional[str] = None
    classified_role: SemanticRole = SemanticRole.UNCLASSIFIED
    role_confidence: float = 0.0
    secondary_roles: list[SemanticRole] = Field(default_factory=list)
    original_text: Optional[str] = None
    was_rewritten: bool = False
    is_duplicate: bool = False
    duplicate_of_id: Optional[str] = None
    provenance_note: str = ""
    provenance: Optional[ProvenanceRecord] = None


class PaperSection(BaseModel):
    """Hierarchical research paper section."""

    section_id: str
    title: str
    ieee_role: IEEESectionRole = IEEESectionRole.INTRODUCTION
    level: int = 1
    label: Optional[str] = None
    blocks: list[ContentBlock] = Field(default_factory=list)
    subsections: list["PaperSection"] = Field(default_factory=list)
    source_headings: list[str] = Field(default_factory=list)
    transition_note: Optional[str] = None


class MissingInfoNotice(BaseModel):
    """Explicit notice of missing data that PaperForge refuses to fabricate."""

    category: str
    description: str
    severity: Literal["info", "warning", "error"] = "warning"


class UnsupportedConstruct(BaseModel):
    """Unsupported LaTeX command/environment or DOCX feature encountered during parsing."""

    command: str
    context: str = ""
    location: str = ""
    fallback_applied: str = ""


class ResearchPaperIR(BaseModel):
    """Complete structured Intermediate Representation of a research document."""

    title: str = "Untitled Research Document"
    title_suggestions: list[str] = Field(default_factory=list)
    subtitle: str = ""
    authors: list[AuthorInfo] = Field(default_factory=list)
    abstract: str = ""
    abstract_generated: bool = False
    keywords: list[str] = Field(default_factory=list)
    keywords_suggested: list[str] = Field(default_factory=list)
    sections: list[PaperSection] = Field(default_factory=list)
    acknowledgment: str = ""
    funding: list[FundingInfo] = Field(default_factory=list)
    equations: list[EquationBlock] = Field(default_factory=list)
    figures: list[FigureBlock] = Field(default_factory=list)
    tables: list[TableBlock] = Field(default_factory=list)
    footnotes: list[FootnoteItem] = Field(default_factory=list)
    bibliography: list[BibliographyEntry] = Field(default_factory=list)
    raw_blocks: list[ContentBlock] = Field(default_factory=list)
    provenance_log: list[ProvenanceRecord] = Field(default_factory=list)
    unsupported_constructs: list[UnsupportedConstruct] = Field(default_factory=list)
    missing_information: list[MissingInfoNotice] = Field(default_factory=list)
    conversion_warnings: list[str] = Field(default_factory=list)
    source_format: Literal["docx", "doc", "pdf", "odt", "rtf", "markdown", "html", "text", "latex", "ir"] = "docx"
    source_path: Optional[str] = None
    detected_domain: str = "general"
    language: str = "en"
    metadata: dict[str, Any] = Field(default_factory=dict)

    def record_provenance(self, rec: ProvenanceRecord) -> ProvenanceRecord:
        """Append a provenance record to the audit log."""
        self.provenance_log.append(rec)
        return rec

    def all_blocks(self) -> list[ContentBlock]:
        """Return all content blocks across all sections and subsections in order."""
        collected: list[ContentBlock] = []

        def _walk(sec: PaperSection) -> None:
            collected.extend(sec.blocks)
            for sub in sec.subsections:
                _walk(sub)

        for section in self.sections:
            _walk(section)
        return collected


class ValidationIssue(BaseModel):
    """Single validation finding in a quality report."""

    code: str
    category: Literal[
        "structure",
        "citation",
        "figure_table",
        "math",
        "content",
        "terminology",
        "ieee_formatting",
        "metadata",
    ]
    severity: Literal["error", "warning", "info"]
    message: str
    location: str = ""
    recommendation: str = ""
    verification_type: Literal["automated", "manual_required"] = "automated"


class QualityReport(BaseModel):
    """Comprehensive document validation and IEEE compliance report."""

    document_path: Optional[str] = None
    template_name: str = "ieee-conference"
    is_valid: bool = True
    score: float = Field(default=100.0, ge=0.0, le=100.0)
    errors_count: int = 0
    warnings_count: int = 0
    info_count: int = 0
    issues: list[ValidationIssue] = Field(default_factory=list)
    automated_checks_passed: list[str] = Field(default_factory=list)
    manual_verification_checklist: list[str] = Field(default_factory=list)
    missing_sections: list[str] = Field(default_factory=list)
    summary: str = ""


class SectionDiffItem(BaseModel):
    """Comparison entry between original content and restructured/generated output."""

    section_title: str
    status: Literal["preserved", "reorganized", "enhanced", "added_heading", "removed_duplicate"]
    original_excerpt: str = ""
    generated_excerpt: str = ""
    similarity: float = 1.0
    notes: str = ""


class ComparisonReport(BaseModel):
    """Detailed diff and traceability report comparing original and generated documents."""

    original_source: str
    generated_source: str
    original_word_count: int = 0
    generated_word_count: int = 0
    blocks_preserved: int = 0
    blocks_reorganized: int = 0
    blocks_enhanced: int = 0
    duplicates_removed: int = 0
    section_diffs: list[SectionDiffItem] = Field(default_factory=list)
    terminology_changes: list[str] = Field(default_factory=list)
    missing_info_notices: list[MissingInfoNotice] = Field(default_factory=list)
    summary: str = ""
