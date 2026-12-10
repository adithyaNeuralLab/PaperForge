"""Modular plugin and subsystem registry for PaperForge AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import metadata
from typing import Any, Callable, Optional


@dataclass
class PaperForgeModuleInfo:
    """Descriptor for an internal or externally installed PaperForge extension module."""

    name: str
    description: str
    version: str = "0.1.0"
    entrypoint: str = ""
    capabilities: list[str] = field(default_factory=list)
    enabled: bool = True


CORE_MODULES: dict[str, PaperForgeModuleInfo] = {
    "paperforge-converter": PaperForgeModuleInfo(
        name="paperforge-converter",
        description="Multi-format document extraction (DOCX, DOC, PDF, ODT, RTF, MD, HTML, TXT) and DOCX/LaTeX/PDF generation",
        entrypoint="paperforge.conversion",
        capabilities=["docx", "pdf", "odt", "rtf", "markdown", "html", "latex", "batch", "merge"],
    ),
    "paperforge-structure": PaperForgeModuleInfo(
        name="paperforge-structure",
        description="Semantic section classification, topic-to-paper, lit review synthesis, restructuring, editing, and translation",
        entrypoint="paperforge.intelligence",
        capabilities=["classify", "restructure", "topic_to_paper", "lit_review", "rewrite", "translate"],
    ),
    "paperforge-citations": PaperForgeModuleInfo(
        name="paperforge-citations",
        description="Scholarly API lookup (Crossref, Semantic Scholar, OpenAlex, PubMed, arXiv), DOI/retraction verification, citation formatting",
        entrypoint="paperforge.citations",
        capabilities=["crossref", "semantic_scholar", "openalex", "pubmed", "arxiv", "bibtex", "ris", "csl_json"],
    ),
    "paperforge-integrity": PaperForgeModuleInfo(
        name="paperforge-integrity",
        description="TF-IDF, MinHash, and embedding similarity, self-plagiarism, repetition, and numerical/citation fabrication checks",
        entrypoint="paperforge.integrity",
        capabilities=["tfidf_similarity", "minhash", "self_plagiarism", "consistency_audit"],
    ),
    "paperforge-reviewer": PaperForgeModuleInfo(
        name="paperforge-reviewer",
        description="Rubric-based research paper scoring, reviewer-style feedback, and submission readiness reports",
        entrypoint="paperforge.reviewer",
        capabilities=["section_scoring", "ieee_rubric", "reviewer_feedback", "readiness_report"],
    ),
    "paperforge-templates": PaperForgeModuleInfo(
        name="paperforge-templates",
        description="IEEE, Springer LNCS, Elsevier, ACM, MDPI, Wiley, arXiv templates and LaTeX syntax repair engine",
        entrypoint="paperforge.formatting",
        capabilities=["ieee", "springer_lncs", "elsevier", "acm", "mdpi", "wiley", "arxiv", "overleaf", "latex_repair"],
    ),
    "paperforge-figures": PaperForgeModuleInfo(
        name="paperforge-figures",
        description="Image extraction, subfigures, SVG/PNG/PDF handling, diagram synthesis, and multi-page/landscape tables",
        entrypoint="paperforge.extraction.image_extractor",
        capabilities=["image_extract", "subfigures", "multipage_tables", "landscape_tables", "diagrams"],
    ),
    "paperforge-equations": PaperForgeModuleInfo(
        name="paperforge-equations",
        description="Bidirectional OMML, LaTeX, MathML, Unicode math conversion, syntax validation, and equation OCR hook",
        entrypoint="paperforge.extraction.equation_extractor",
        capabilities=["omml", "latex_math", "mathml", "unicode_math", "math_ocr"],
    ),
    "paperforge-experiments": PaperForgeModuleInfo(
        name="paperforge-experiments",
        description="CSV/XLSX/JSON/SQLite experiment ingestion, metric extraction, publication plots, and numerical consistency",
        entrypoint="paperforge.experiments",
        capabilities=["csv", "xlsx", "json", "sqlite", "roc_pr_cm_plots", "reproducibility"],
    ),
    "paperforge-submission": PaperForgeModuleInfo(
        name="paperforge-submission",
        description="Publisher guideline checks, cover letters, highlights, declarations, and submission package export",
        entrypoint="paperforge.submission",
        capabilities=["guidelines", "cover_letter", "declarations", "checklist", "submission_zip"],
    ),
}


class ModuleRegistry:
    """Discovers built-in PaperForge modules and third-party setuptools entry points."""

    def __init__(self) -> None:
        self._modules: dict[str, PaperForgeModuleInfo] = dict(CORE_MODULES)
        self._hooks: dict[str, Callable[..., Any]] = {}
        self._discover_entry_points()

    def _discover_entry_points(self) -> None:
        try:
            eps = metadata.entry_points(group="paperforge.plugins")
            for ep in eps:
                self._modules[ep.name] = PaperForgeModuleInfo(
                    name=ep.name,
                    description=f"External plugin loaded from {ep.value}",
                    entrypoint=ep.value,
                    capabilities=["external"],
                )
        except Exception:
            pass

    def list_modules(self) -> list[PaperForgeModuleInfo]:
        return list(self._modules.values())

    def register_plugin(self, info: PaperForgeModuleInfo, hook: Optional[Callable[..., Any]] = None) -> None:
        self._modules[info.name] = info
        if hook is not None:
            self._hooks[info.name] = hook

    def get(self, name: str) -> Optional[PaperForgeModuleInfo]:
        return self._modules.get(name)

    def get_hook(self, name: str) -> Optional[Callable[..., Any]]:
        return self._hooks.get(name)
