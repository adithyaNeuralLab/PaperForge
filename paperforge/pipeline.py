"""High-level orchestration pipeline for PaperForge AI workflows."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal, Optional

from paperforge.config import PaperForgeConfig
from paperforge.conversion.docx_generator import DocxGenerator
from paperforge.conversion.docx_to_latex import ConversionResult, DocxToLatexConverter
from paperforge.conversion.exporters import export_ir_to_json, export_latex_zip, export_pdf
from paperforge.conversion.latex_generator import LatexGenerator
from paperforge.conversion.latex_to_docx import LatexToDocxConverter
from paperforge.extraction.docx_parser import DocxParser
from paperforge.extraction.latex_parser import LatexParser
from paperforge.formatting.style_manager import StyleManager
from paperforge.intelligence.academic_rewriter import AcademicRewriter
from paperforge.intelligence.content_analyzer import AnalysisSummary, ContentAnalyzer
from paperforge.intelligence.llm_provider import create_llm_provider
from paperforge.intelligence.paper_restructurer import PaperRestructurer
from paperforge.models import ComparisonReport, QualityReport, ResearchPaperIR
from paperforge.utils.file_manager import ensure_dir
from paperforge.validation.document_validator import DocumentValidator
from paperforge.validation.quality_report import (
    build_comparison_report,
    format_quality_report_markdown,
    save_report_json,
)


@dataclass
class GenerationResult:
    """Artifacts and diagnostic reports produced by intelligent IEEE paper generation."""

    original_ir: ResearchPaperIR
    restructured_ir: ResearchPaperIR
    analysis_summary: AnalysisSummary
    comparison_report: ComparisonReport
    docx_path: Optional[Path] = None
    tex_path: Optional[Path] = None
    bib_path: Optional[Path] = None
    pdf_path: Optional[Path] = None
    pdf_engine: Optional[str] = None
    zip_path: Optional[Path] = None
    json_path: Optional[Path] = None
    assets_dir: Optional[Path] = None
    docx_quality_report: Optional[QualityReport] = None
    latex_quality_report: Optional[QualityReport] = None
    report_markdown_path: Optional[Path] = None


class PaperForgePipeline:
    """Unified entry point for conversion, analysis, intelligent generation, and validation."""

    def __init__(self, config: Optional[PaperForgeConfig] = None) -> None:
        self.config = config or PaperForgeConfig.load()
        self.style_manager = StyleManager()
        self.llm_provider = create_llm_provider(self.config.llm)
        self.analyzer = ContentAnalyzer(config=self.config, llm_provider=self.llm_provider)
        self.restructurer = PaperRestructurer(classifier=self.analyzer.classifier)
        self.rewriter = AcademicRewriter(
            llm_provider=self.llm_provider,
            semantic_analyzer=self.analyzer.semantic_analyzer,
        )
        self.docx_generator = DocxGenerator(self.style_manager)
        self.latex_generator = LatexGenerator(self.style_manager)
        self.validator = DocumentValidator(self.style_manager)

    def convert_docx_to_latex(
        self,
        input_docx: str | Path,
        output_tex: str | Path,
        template_name: Optional[str] = None,
        custom_template_path: Optional[str | Path] = None,
        use_bibtex: bool = True,
    ) -> ConversionResult:
        """Convert a structured .docx research paper directly to a LaTeX project."""
        converter = DocxToLatexConverter(
            prefer_pandoc=self.config.processing.prefer_pandoc_when_available
        )
        return converter.convert(
            input_docx=input_docx,
            output_tex=output_tex,
            template_name=template_name or self.config.default_template,
            custom_template_path=custom_template_path,
            use_bibtex=use_bibtex,
        )

    def convert_latex_to_docx(
        self,
        input_tex: str | Path,
        output_docx: str | Path,
        template_name: Optional[str] = None,
        custom_template_path: Optional[str | Path] = None,
    ) -> ConversionResult:
        """Convert a .tex research paper directly to an IEEE-formatted .docx document."""
        converter = LatexToDocxConverter(
            prefer_pandoc=self.config.processing.prefer_pandoc_when_available
        )
        return converter.convert(
            input_tex=input_tex,
            output_docx=output_docx,
            template_name=template_name or self.config.default_template,
            custom_template_path=custom_template_path,
        )

    def analyze(self, input_path: str | Path) -> tuple[ResearchPaperIR, AnalysisSummary]:
        """Extract and semantically analyze a .docx or .tex research document."""
        p = Path(input_path)
        if p.suffix.lower() == ".tex":
            ir = LatexParser().parse(p)
        else:
            ir = DocxParser().parse(p)
        return self.analyzer.analyze(ir)

    def generate_ieee_paper(
        self,
        input_path: str | Path,
        output_dir: str | Path,
        output_format: Literal["both", "latex", "word", "pdf", "zip", "json", "all"] = "both",
        template_name: Optional[str] = None,
        custom_template_path: Optional[str | Path] = None,
        rewrite_prose: Optional[bool] = None,
        use_bibtex: bool = True,
        review_hook: Optional[Callable[[ResearchPaperIR, ComparisonReport], bool]] = None,
    ) -> GenerationResult:
        """Analyze an unstructured or structured document and generate IEEE-formatted outputs."""
        in_path = Path(input_path)
        out_root = ensure_dir(Path(output_dir))
        assets_dir = ensure_dir(out_root / "latex" / "assets")
        tpl = template_name or self.config.default_template
        spec = self.style_manager.get(tpl, custom_path=custom_template_path)

        # 1. Extract
        if in_path.suffix.lower() == ".tex":
            original_ir = LatexParser(assets_dir=assets_dir).parse(in_path)
        else:
            original_ir = DocxParser(assets_dir=assets_dir).parse(in_path)

        # Snapshot original IR before restructuring
        pre_ir = original_ir.model_copy(deep=True)

        # 2. Analyze semantically & deduplicate
        analyzed_ir, analysis_summary = self.analyzer.analyze(original_ir)

        # 3. Restructure into IEEE hierarchy
        restructured_ir = self.restructurer.restructure(analyzed_ir)

        # 4. Academic tone enhancement & grounded abstract/keyword synthesis
        do_rewrite = (
            self.config.processing.enable_academic_rewriting
            if rewrite_prose is None
            else rewrite_prose
        )
        enhanced_ir = self.rewriter.enhance(
            restructured_ir,
            template_kind=spec.template_kind,
            rewrite_prose=do_rewrite,
        )

        # 5. Build comparison report
        comparison = build_comparison_report(
            pre_ir,
            enhanced_ir,
            original_label=in_path.name,
            generated_label=f"{in_path.stem}_{spec.name}",
        )

        # Optional review hook so caller can inspect/abort AI modifications before export
        if review_hook is not None and not review_hook(enhanced_ir, comparison):
            return GenerationResult(
                original_ir=pre_ir,
                restructured_ir=enhanced_ir,
                analysis_summary=analysis_summary,
                comparison_report=comparison,
            )

        res = GenerationResult(
            original_ir=pre_ir,
            restructured_ir=enhanced_ir,
            analysis_summary=analysis_summary,
            comparison_report=comparison,
            assets_dir=assets_dir,
        )

        stem = f"{in_path.stem}_ieee"
        want_latex = output_format in ("both", "latex", "pdf", "zip", "all")
        want_word = output_format in ("both", "word", "all")
        want_pdf = output_format in ("pdf", "all")
        want_zip = output_format in ("zip", "all")
        want_json = output_format in ("json", "all")

        if want_latex:
            latex_dir = ensure_dir(out_root / "latex")
            gen_files = self.latex_generator.generate(
                ir=enhanced_ir,
                output_tex_path=latex_dir / f"{stem}.tex",
                template_name=tpl,
                custom_template_path=custom_template_path,
                use_bibtex=use_bibtex,
                source_input_path=in_path,
            )
            res.tex_path = gen_files["tex"]
            res.bib_path = gen_files.get("bib")
            res.assets_dir = gen_files.get("assets_dir")
            res.latex_quality_report = self.validator.validate_ir(
                enhanced_ir,
                template_name=tpl,
                custom_template_path=custom_template_path,
                tex_path=res.tex_path,
            )

        if want_word:
            docx_out = out_root / f"{stem}.docx"
            res.docx_path = self.docx_generator.generate(
                ir=enhanced_ir,
                output_docx_path=docx_out,
                template_name=tpl,
                custom_template_path=custom_template_path,
                source_input_path=in_path,
            )
            res.docx_quality_report = self.validator.validate_ir(
                enhanced_ir,
                template_name=tpl,
                custom_template_path=custom_template_path,
                docx_path=res.docx_path,
            )

        if want_pdf:
            pdf_out, engine = export_pdf(
                ir=enhanced_ir,
                output_pdf_path=out_root / f"{stem}.pdf",
                tex_path=res.tex_path,
                template_name=tpl,
                allow_fallback_renderer=self.config.processing.fallback_pdf_renderer,
            )
            res.pdf_path = pdf_out
            res.pdf_engine = engine

        if want_zip and res.tex_path:
            res.zip_path = export_latex_zip(res.tex_path.parent, out_root / f"{stem}_latex.zip")

        if want_json:
            res.json_path = export_ir_to_json(enhanced_ir, out_root / f"{stem}_ir.json")

        # Save quality & comparison reports
        primary_report = res.docx_quality_report or res.latex_quality_report or self.validator.validate_ir(
            enhanced_ir, template_name=tpl, custom_template_path=custom_template_path
        )
        report_md_path = out_root / f"{stem}_quality_report.md"
        report_md_path.write_text(format_quality_report_markdown(primary_report), encoding="utf-8")
        res.report_markdown_path = report_md_path
        save_report_json(comparison, out_root / f"{stem}_comparison.json")

        return res

    def validate(
        self,
        input_path: str | Path,
        template_name: Optional[str] = None,
        custom_template_path: Optional[str | Path] = None,
    ) -> QualityReport:
        """Validate an existing .docx or .tex file against IEEE compliance rules."""
        return self.validator.validate_file(
            input_path,
            template_name=template_name or self.config.default_template,
            custom_template_path=custom_template_path,
        )

    def compare(
        self,
        original_path: str | Path,
        generated_path: str | Path,
    ) -> ComparisonReport:
        """Compare an original document (.docx/.tex) with a generated document (.docx/.tex)."""
        orig_p = Path(original_path)
        gen_p = Path(generated_path)
        orig_ir = LatexParser().parse(orig_p) if orig_p.suffix.lower() == ".tex" else DocxParser().parse(orig_p)
        gen_ir = LatexParser().parse(gen_p) if gen_p.suffix.lower() == ".tex" else DocxParser().parse(gen_p)
        return build_comparison_report(orig_ir, gen_ir, original_label=orig_p.name, generated_label=gen_p.name)
