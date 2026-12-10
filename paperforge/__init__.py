"""PaperForge AI — Research Paper Development, Conversion, Verification & Publication Platform."""

from __future__ import annotations

from paperforge.citations.api_clients import ScholarlyRecord, ScholarlySearchClient
from paperforge.citations.citation_manager import CitationAuditReport, CitationManager
from paperforge.collaboration.editor import CollaborationManager, compute_granular_diff
from paperforge.config import EmbeddingConfig, LLMConfig, PaperForgeConfig, ProcessingConfig
from paperforge.conversion.latex_intelligence import LatexIntelligenceEngine
from paperforge.experiments.results_engine import ExperimentalResultsEngine
from paperforge.extraction.multi_format_parser import MultiFormatParser, merge_documents
from paperforge.integrity.plagiarism_analyzer import IntegrityReport, PlagiarismIntegrityAnalyzer
from paperforge.intelligence.language_editor import LanguageEditor
from paperforge.intelligence.local_ai import HardwareProfile, profile_hardware
from paperforge.intelligence.multilingual import MultilingualProcessor
from paperforge.intelligence.paper_generator import TopicBrief, TopicPaperGenerator
from paperforge.models import (
    AuthorInfo,
    BibliographyEntry,
    ComparisonReport,
    ContentBlock,
    EquationBlock,
    FigureBlock,
    FundingInfo,
    IEEESectionRole,
    OriginType,
    PaperSection,
    ProvenanceRecord,
    QualityReport,
    ResearchPaperIR,
    SemanticRole,
    TableBlock,
)
from paperforge.pipeline import GenerationResult, PaperForgePipeline
from paperforge.plugins import ModuleRegistry
from paperforge.reporting.report_exporter import TelemetryTracker, export_report_bundle
from paperforge.reviewer.quality_scorer import PaperQualityScorer, ReviewerFeedbackReport
from paperforge.submission.package_builder import SubmissionDeclarations, SubmissionPackageBuilder
from paperforge.workspace.project_manager import ResearchWorkspace

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "PaperForgeConfig",
    "LLMConfig",
    "EmbeddingConfig",
    "ProcessingConfig",
    "PaperForgePipeline",
    "GenerationResult",
    "ResearchPaperIR",
    "PaperSection",
    "ContentBlock",
    "AuthorInfo",
    "FundingInfo",
    "BibliographyEntry",
    "EquationBlock",
    "FigureBlock",
    "TableBlock",
    "SemanticRole",
    "IEEESectionRole",
    "OriginType",
    "ProvenanceRecord",
    "QualityReport",
    "ComparisonReport",
    "MultiFormatParser",
    "merge_documents",
    "ModuleRegistry",
    "TopicBrief",
    "TopicPaperGenerator",
    "LanguageEditor",
    "MultilingualProcessor",
    "HardwareProfile",
    "profile_hardware",
    "ScholarlySearchClient",
    "ScholarlyRecord",
    "CitationManager",
    "CitationAuditReport",
    "PlagiarismIntegrityAnalyzer",
    "IntegrityReport",
    "PaperQualityScorer",
    "ReviewerFeedbackReport",
    "ExperimentalResultsEngine",
    "LatexIntelligenceEngine",
    "CollaborationManager",
    "compute_granular_diff",
    "ResearchWorkspace",
    "SubmissionDeclarations",
    "SubmissionPackageBuilder",
    "TelemetryTracker",
    "export_report_bundle",
]
