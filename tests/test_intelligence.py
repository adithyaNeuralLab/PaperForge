"""Tests for semantic analysis, section classification, deduplication, restructuring, and anti-fabrication."""

from __future__ import annotations

from pathlib import Path

from paperforge.config import PaperForgeConfig
from paperforge.extraction.docx_parser import DocxParser
from paperforge.intelligence.academic_rewriter import AcademicRewriter
from paperforge.intelligence.content_analyzer import ContentAnalyzer
from paperforge.intelligence.paper_restructurer import PaperRestructurer
from paperforge.models import IEEESectionRole


def test_unstructured_docx_analysis_and_restructuring(unstructured_messy_docx: Path) -> None:
    ir = DocxParser().parse(unstructured_messy_docx)
    analyzer = ContentAnalyzer(PaperForgeConfig())
    analyzed_ir, summary = analyzer.analyze(ir)

    # Duplicate paragraph should be detected
    assert len(summary.duplicate_pairs) >= 1
    assert any(b.is_duplicate for b in analyzed_ir.raw_blocks)

    # Restructure into IEEE logical order
    restructurer = PaperRestructurer(analyzer.classifier)
    restructured = restructurer.restructure(analyzed_ir)

    roles = [s.ieee_role for s in restructured.sections]
    assert len(roles) >= 4
    # Introduction / Related Work / Methodology / Setup / Results / Conclusion order must be monotonic
    canonical = [
        IEEESectionRole.INTRODUCTION,
        IEEESectionRole.RELATED_WORK,
        IEEESectionRole.METHODOLOGY,
        IEEESectionRole.EXPERIMENTAL_SETUP,
        IEEESectionRole.RESULTS_DISCUSSION,
        IEEESectionRole.CONCLUSION,
    ]
    indices = [canonical.index(r) for r in roles if r in canonical]
    assert indices == sorted(indices)

    # No empty sections should be forced
    for sec in restructured.sections:
        assert sec.blocks or sec.subsections

    # Duplicate was removed from restructured blocks
    final_texts = [b.text for b in restructured.all_blocks()]
    assert final_texts.count(
        "Experimental results show that HybridNet achieved 94.8% classification accuracy and 0.93 F1-score on the MedScan-10k benchmark, outperforming ResNet-50 baseline (90.2% accuracy)."
    ) == 1


def test_anti_fabrication_missing_authors_reported(unstructured_messy_docx: Path) -> None:
    ir = DocxParser().parse(unstructured_messy_docx)
    analyzer = ContentAnalyzer(PaperForgeConfig())
    analyzed_ir, _ = analyzer.analyze(ir)
    assert not analyzed_ir.authors
    assert any(n.category == "authors" for n in analyzed_ir.missing_information)

    rewriter = AcademicRewriter()
    enhanced = rewriter.enhance(PaperRestructurer(analyzer.classifier).restructure(analyzed_ir))
    # Authors must NEVER be fabricated
    assert enhanced.authors == []
    # Abstract synthesized strictly from source content retains original metrics
    assert "94.8%" in enhanced.abstract or "HybridNet" in enhanced.abstract
    assert enhanced.keywords  # Extracted grounded keyphrases
