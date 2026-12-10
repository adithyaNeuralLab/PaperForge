"""Rich Typer CLI for the PaperForge AI Research Paper Platform."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from paperforge import __version__
from paperforge.citations.api_clients import ScholarlySearchClient
from paperforge.citations.citation_manager import CitationManager
from paperforge.config import DEFAULT_CONFIG_PATH, PaperForgeConfig
from paperforge.conversion.latex_intelligence import LatexIntelligenceEngine
from paperforge.experiments.results_engine import ExperimentalResultsEngine
from paperforge.extraction.multi_format_parser import MultiFormatParser, merge_documents
from paperforge.formatting.style_manager import StyleManager
from paperforge.integrity.plagiarism_analyzer import PlagiarismIntegrityAnalyzer
from paperforge.intelligence.language_editor import LanguageEditor
from paperforge.intelligence.local_ai import profile_hardware
from paperforge.intelligence.multilingual import MultilingualProcessor
from paperforge.intelligence.paper_generator import TopicBrief, TopicPaperGenerator
from paperforge.pipeline import PaperForgePipeline
from paperforge.plugins import ModuleRegistry
from paperforge.reporting.report_exporter import export_report_bundle
from paperforge.reviewer.quality_scorer import PaperQualityScorer
from paperforge.submission.package_builder import SubmissionDeclarations, SubmissionPackageBuilder
from paperforge.utils.exceptions import PaperForgeError
from paperforge.utils.file_manager import ensure_dir
from paperforge.utils.logger import setup_logging
from paperforge.validation.quality_report import format_quality_report_markdown
from paperforge.workspace.project_manager import ResearchWorkspace

app = typer.Typer(
    name="paperforge",
    help="PaperForge AI: Research Paper Development, Conversion, Verification & Publication Platform.",
    add_completion=False,
)
console = Console()


def _load_pipeline(config_file: Optional[Path], verbose: bool) -> PaperForgePipeline:
    setup_logging(level="DEBUG" if verbose else "INFO")
    cfg = PaperForgeConfig.load(config_file)
    return PaperForgePipeline(cfg)


@app.command()
def version() -> None:
    """Show PaperForge AI version."""
    console.print(f"PaperForge AI v{__version__}")


@app.command()
def modules() -> None:
    """List installed PaperForge modular components and plugins."""
    tbl = Table(title="PaperForge AI Modular Architecture")
    tbl.add_column("Module")
    tbl.add_column("Capabilities")
    tbl.add_column("Description")
    for m in ModuleRegistry().list_modules():
        tbl.add_row(m.name, ", ".join(m.capabilities[:5]), m.description[:70])
    console.print(tbl)


@app.command()
def templates() -> None:
    """List all supported publisher and conference templates."""
    sm = StyleManager()
    tbl = Table(title="Available Publisher Templates")
    tbl.add_column("Template ID")
    tbl.add_column("Display Name")
    tbl.add_column("Document Class")
    for tid in sm.list_templates():
        spec = sm.get(tid)
        tbl.add_row(tid, spec.display_name, spec.latex_document_class)
    console.print(tbl)


@app.command()
def hardware() -> None:
    """Inspect host RAM/CPU/VRAM and recommend offline local AI model settings."""
    hp = profile_hardware()
    console.print(
        Panel.fit(
            f"CPU Cores: {hp.cpu_cores} | RAM: {hp.ram_available_gb}/{hp.ram_total_gb} GB\n"
            f"CUDA GPU: {hp.gpu_name or 'None'} ({hp.gpu_vram_gb} GB VRAM)\n"
            f"Recommended Local Model: {hp.recommended_local_model} ({hp.recommended_quantization}, ctx={hp.recommended_context_window})",
            title="Local AI Hardware Profile",
        )
    )


@app.command()
def convert(
    input: Path = typer.Option(..., "--input", "-i", help="Input file (.docx, .pdf, .odt, .rtf, .md, .html, .txt, .tex)."),
    output: Path = typer.Option(..., "--output", "-o", help="Output .tex or .docx file path."),
    direction: Optional[str] = typer.Option(None, "--direction", "-d", help="docx-to-latex or latex-to-docx."),
    template: str = typer.Option("ieee-conference", "--template", "-t", help="Publisher template ID or custom YAML."),
    no_bibtex: bool = typer.Option(False, "--no-bibtex", help="Inline \\bibitem entries instead of .bib."),
    config_file: Optional[Path] = typer.Option(None, "--config"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Convert directly between Word/multi-format documents and LaTeX."""
    try:
        pipeline = _load_pipeline(config_file, verbose)
        in_ext = input.suffix.lower()
        dir_mode = (direction or "").lower().strip()
        if not dir_mode:
            dir_mode = "latex-to-docx" if in_ext == ".tex" else "docx-to-latex"

        if in_ext not in (".docx", ".tex"):
            ir = MultiFormatParser(assets_dir=output.parent / "assets").parse(input)
            if output.suffix.lower() == ".tex":
                files = pipeline.latex_generator.generate(ir, output, template_name=template, use_bibtex=not no_bibtex)
                console.print(f"[green]Converted {input.name} -> {files['tex']}[/green]")
            else:
                out_d = pipeline.docx_generator.generate(ir, output, template_name=template)
                console.print(f"[green]Converted {input.name} -> {out_d}[/green]")
            return

        if dir_mode == "docx-to-latex":
            res = pipeline.convert_docx_to_latex(input, output, template_name=template, use_bibtex=not no_bibtex)
        elif dir_mode == "latex-to-docx":
            res = pipeline.convert_latex_to_docx(input, output, template_name=template)
        else:
            console.print(f"[red]Invalid direction '{direction}'.[/red]")
            raise typer.Exit(code=2)

        console.print(
            Panel.fit(
                f"[green]Conversion complete[/green] ({res.engine_used})\n"
                f"Output: {res.output_path}\n"
                f"Sections: {len(res.ir.sections)} | Figures: {len(res.ir.figures)} | Tables: {len(res.ir.tables)} | Equations: {len(res.ir.equations)}",
                title="PaperForge Convert",
            )
        )
    except PaperForgeError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)


@app.command()
def generate(
    input: Path = typer.Option(..., "--input", "-i", help="Input research document (.docx, .pdf, .md, .odt, .rtf, .txt, .tex)."),
    output_dir: Optional[Path] = typer.Option(None, "--output-dir", "-o"),
    format: str = typer.Option("both", "--format", "-f", help="both, latex, word, pdf, zip, json, or all."),
    template: str = typer.Option("ieee-conference", "--template", "-t", help="Template ID (ieee-conference, springer-lncs, elsevier, acm, etc.)."),
    no_rewrite: bool = typer.Option(False, "--no-rewrite"),
    no_bibtex: bool = typer.Option(False, "--no-bibtex"),
    config_file: Optional[Path] = typer.Option(None, "--config"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Analyze unstructured or structured content and generate publication LaTeX and/or Word outputs."""
    try:
        pipeline = _load_pipeline(config_file, verbose)
        out_dir = ensure_dir(output_dir or (input.parent / f"{input.stem}_paperforge"))
        target_in = input
        if input.suffix.lower() not in (".docx", ".tex"):
            ir = MultiFormatParser(assets_dir=out_dir / "latex" / "assets").parse(input)
            staged = out_dir / f"{input.stem}_staged.docx"
            pipeline.docx_generator.generate(ir, staged, template_name=template)
            target_in = staged

        res = pipeline.generate_ieee_paper(
            input_path=target_in,
            output_dir=out_dir,
            output_format=format.lower(),  # type: ignore[arg-type]
            template_name=template,
            rewrite_prose=not no_rewrite,
            use_bibtex=not no_bibtex,
        )
        console.print(
            Panel.fit(
                f"[bold green]Generation Complete[/bold green] ({template})\n"
                f"Title: {res.restructured_ir.title}\n"
                f"Sections: {len(res.restructured_ir.sections)} | Duplicates removed: {res.comparison_report.duplicates_removed}\n"
                f"DOCX: {res.docx_path}\nLaTeX: {res.tex_path}",
                title="PaperForge Generate",
            )
        )
    except PaperForgeError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)


@app.command("topic-generate")
def topic_generate(
    topic: str = typer.Option(..., "--topic", help="Research paper topic."),
    methodology: str = typer.Option("", "--methodology", "-m", help="Proposed methodology description."),
    results: str = typer.Option("", "--results", "-r", help="Verified experimental results summary."),
    output_dir: Path = typer.Option(Path("./topic_paper_out"), "--output-dir", "-o"),
    template: str = typer.Option("ieee-conference", "--template", "-t"),
) -> None:
    """Generate a structured research paper from a user-supplied topic brief (without inventing numbers)."""
    brief = TopicBrief(topic=topic, methodology=methodology, experimental_results=results)
    ir = TopicPaperGenerator().generate_from_topic(brief)
    pipeline = PaperForgePipeline()
    ensure_dir(output_dir)
    tex_files = pipeline.latex_generator.generate(ir, output_dir / "paper.tex", template_name=template)
    docx_file = pipeline.docx_generator.generate(ir, output_dir / "paper.docx", template_name=template)
    console.print(Panel.fit(f"Generated:\nDOCX: {docx_file}\nTEX: {tex_files['tex']}", title="Topic-to-Paper"))


@app.command("batch-merge")
def batch_merge(
    inputs: list[Path] = typer.Option(..., "--input", "-i", help="Multiple documents to merge."),
    output_dir: Path = typer.Option(Path("./merged_out"), "--output-dir", "-o"),
    title: Optional[str] = typer.Option(None, "--title"),
    template: str = typer.Option("ieee-conference", "--template", "-t"),
) -> None:
    """Batch parse and merge multiple research documents into one structured paper."""
    parser = MultiFormatParser(assets_dir=ensure_dir(output_dir / "assets"))
    irs = parser.batch_parse(inputs)
    merged = merge_documents(irs, merged_title=title)
    pipeline = PaperForgePipeline()
    analyzed, _ = pipeline.analyzer.analyze(merged)
    restructured = pipeline.restructurer.restructure(analyzed)
    tex = pipeline.latex_generator.generate(restructured, output_dir / "merged.tex", template_name=template)
    docx = pipeline.docx_generator.generate(restructured, output_dir / "merged.docx", template_name=template)
    console.print(f"[green]Merged {len(inputs)} documents -> {docx} and {tex['tex']}[/green]")


@app.command("repair-latex")
def repair_latex(
    input: Path = typer.Option(..., "--input", "-i", help="LaTeX .tex file to diagnose and repair."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Repaired output .tex path."),
    overleaf_zip: Optional[Path] = typer.Option(None, "--overleaf-zip", help="Optional Overleaf ZIP export."),
) -> None:
    """Diagnose LaTeX dependencies/errors, apply syntax repairs, and optionally package for Overleaf."""
    engine = LatexIntelligenceEngine()
    src = input.read_text(encoding="utf-8", errors="replace")
    res = engine.repair_latex(src, project_dir=input.parent)
    out_path = output or input.with_name(f"{input.stem}_repaired.tex")
    out_path.write_text(res.repaired_tex, encoding="utf-8")
    console.print(Panel.fit(f"Repaired LaTeX written to {out_path}\nFixes applied: {len(res.applied_fixes)}", title="LaTeX Repair"))
    if overleaf_zip:
        z = engine.export_overleaf_project(out_path, overleaf_zip)
        console.print(f"[green]Overleaf project ZIP exported: {z}[/green]")


@app.command("cite-search")
def cite_search(
    query: str = typer.Option(..., "--query", "-q", help="Scholarly search query."),
    limit: int = typer.Option(3, "--limit", "-l", help="Results per API provider."),
) -> None:
    """Search Crossref, Semantic Scholar, OpenAlex, arXiv, and PubMed for verified references."""
    recs = ScholarlySearchClient().search_all(query, limit_per_provider=limit)
    tbl = Table(title=f"Scholarly Search Results ({len(recs)})")
    tbl.add_column("Source")
    tbl.add_column("Year")
    tbl.add_column("Title")
    tbl.add_column("DOI")
    for r in recs:
        tbl.add_row(r.source_api, r.year, r.title[:65], r.doi or "-")
    console.print(tbl)


@app.command()
def integrity(
    input: Path = typer.Option(..., "--input", "-i", help="Target research document."),
    compare_to: list[Path] = typer.Option([], "--compare-to", help="Previous version(s) or reference documents."),
) -> None:
    """Run local TF-IDF + MinHash similarity, self-plagiarism, and numerical/claim integrity analysis."""
    parser = MultiFormatParser()
    target = parser.parse(input)
    prevs = [parser.parse(p) for p in compare_to]
    rep = PlagiarismIntegrityAnalyzer().analyze(target, previous_versions=prevs)
    console.print(
        Panel.fit(
            f"Self-Overlap: {rep.self_plagiarism_overlap_percent}%\n"
            f"Matched Passages: {len(rep.matches)}\n"
            f"Inconsistent Values: {len(rep.inconsistent_values)}\n"
            f"Unsupported Claims: {len(rep.unsupported_claims)}\n"
            f"Note: {rep.disclaimer}",
            title="Research Integrity Report",
        )
    )


@app.command()
def review(
    input: Path = typer.Option(..., "--input", "-i", help="Manuscript to score."),
    rubric: str = typer.Option("ieee-conference", "--rubric", "-r"),
    export_dir: Optional[Path] = typer.Option(None, "--export-dir", help="Export HTML/PDF/DOCX/JSON reports."),
) -> None:
    """Run rubric-based AI quality assessment and reviewer-style constructive feedback."""
    ir = MultiFormatParser().parse(input)
    fb = PaperQualityScorer().evaluate(ir, rubric=rubric)
    console.print(
        Panel.fit(
            f"Overall Quality Score: {fb.overall_score_100}/100\n"
            f"Readiness Status: {fb.readiness_status}\n"
            f"Major Concerns: {len(fb.major_concerns)} | Minor Concerns: {len(fb.minor_concerns)}\n"
            f"{fb.disclaimer}",
            title=f"AI Quality Assessment ({rubric})",
        )
    )
    if export_dir:
        exported = export_report_bundle(
            f"Quality Assessment: {ir.title}",
            {"summary": fb.readiness_status, "strengths": fb.strengths, "major_concerns": fb.major_concerns, "minor_concerns": fb.minor_concerns},
            export_dir,
            stem=f"{input.stem}_review",
        )
        console.print(f"[green]Reports exported: {list(exported.values())}[/green]")


@app.command()
def experiments(
    data: Path = typer.Option(..., "--data", "-d", help="Experimental CSV, XLSX, JSON, or SQLite DB."),
    output_dir: Path = typer.Option(Path("./exp_out"), "--output-dir", "-o"),
) -> None:
    """Extract experimental metrics, generate publication plots, and export LaTeX table."""
    eng = ExperimentalResultsEngine()
    res = eng.run_pipeline(data, assets_dir=output_dir)
    console.print(f"[green]Processed {res.dataframe_rows} rows -> {res.generated_figures[0].asset.extracted_path}[/green]")


@app.command()
def submit(
    input: Path = typer.Option(..., "--input", "-i", help="Manuscript file."),
    output_dir: Path = typer.Option(Path("./submission_out"), "--output-dir", "-o"),
    venue: str = typer.Option("ieee-conference", "--venue", "-v"),
) -> None:
    """Validate submission guidelines and build a complete submission ZIP package."""
    ir = MultiFormatParser().parse(input)
    zip_p, rep = SubmissionPackageBuilder().build_submission_package(
        ir, output_dir, profile_name=venue, declarations=SubmissionDeclarations(target_journal_or_conference=venue)
    )
    console.print(Panel.fit(f"Venue: {rep.venue} | Ready: {rep.ready}\nPackage: {zip_p}", title="Submission Packager"))


@app.command()
def translate(
    input: Path = typer.Option(..., "--input", "-i"),
    target_lang: str = typer.Option("en", "--target-lang", "-l", help="Target ISO language (en, hi, kn, etc.)."),
    output: Path = typer.Option(..., "--output", "-o"),
) -> None:
    """Translate research manuscript while preserving equations, citations, and numbers."""
    ir = MultiFormatParser().parse(input)
    tr_ir, report = MultilingualProcessor().translate_ir(ir, target_language=target_lang)
    PaperForgePipeline().docx_generator.generate(tr_ir, output)
    console.print(f"[green]Translated ({report.source_language}->{report.target_language}) -> {output}[/green]")


@app.command("workspace-init")
def workspace_init(
    path: Path = typer.Option(..., "--path", "-p"),
    name: str = typer.Option("Research Paper Project", "--name", "-n"),
    template: str = typer.Option("ieee-conference", "--template", "-t"),
) -> None:
    """Initialize a structured, recoverable PaperForge project workspace."""
    meta = ResearchWorkspace(path).init_project(name=name, template=template)
    console.print(f"[green]Initialized workspace '{meta.name}' at {path}[/green]")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
) -> None:
    """Launch the PaperForge AI FastAPI REST API and Web Dashboard."""
    import uvicorn

    uvicorn.run("paperforge.server.app:app", host=host, port=port, reload=False)


@app.command()
def validate(
    input: Path = typer.Option(..., "--input", "-i"),
    template: str = typer.Option("ieee-conference", "--template", "-t"),
    report_out: Optional[Path] = typer.Option(None, "--report", "-r"),
    config_file: Optional[Path] = typer.Option(None, "--config"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Validate a Word or LaTeX paper against IEEE rules and quality checks."""
    try:
        pipeline = _load_pipeline(config_file, verbose)
        report = pipeline.validate(input, template_name=template)
        console.print(Panel.fit(report.summary, title="PaperForge Validate"))
        if report_out:
            report_out.write_text(format_quality_report_markdown(report), encoding="utf-8")
        if not report.is_valid:
            raise typer.Exit(code=1)
    except PaperForgeError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)


@app.command()
def analyze(
    input: Path = typer.Option(..., "--input", "-i"),
    config_file: Optional[Path] = typer.Option(None, "--config"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Analyze a research document semantically and report detected roles, duplicates, and gaps."""
    try:
        pipeline = _load_pipeline(config_file, verbose)
        ir = MultiFormatParser().parse(input)
        _, summary = pipeline.analyzer.analyze(ir)
        tbl = Table(title=f"Semantic Analysis: {input.name}")
        tbl.add_column("Metric")
        tbl.add_column("Value")
        tbl.add_row("Total Extracted Blocks", str(summary.total_blocks))
        tbl.add_row("Prose Blocks", str(summary.prose_blocks))
        tbl.add_row("Embedding Backend", summary.embedding_backend)
        tbl.add_row("LLM Provider", summary.llm_provider)
        tbl.add_row("Duplicates / Redundancies", str(len(summary.duplicate_pairs)))
        tbl.add_row("Detected IEEE Sections", ", ".join(summary.detected_ieee_sections) or "None")
        tbl.add_row("Missing IEEE Sections", ", ".join(summary.missing_ieee_sections) or "None")
        console.print(tbl)
    except PaperForgeError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)


@app.command()
def compare(
    original: Path = typer.Option(..., "--original"),
    generated: Path = typer.Option(..., "--generated"),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    config_file: Optional[Path] = typer.Option(None, "--config"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Compare original and generated research documents section by section."""
    try:
        pipeline = _load_pipeline(config_file, verbose)
        comp = pipeline.compare(original, generated)
        console.print(Panel.fit(comp.summary, title="PaperForge Compare"))
        if output:
            output.write_text(comp.model_dump_json(indent=2), encoding="utf-8")
    except PaperForgeError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)


@app.command()
def config(
    provider: Optional[str] = typer.Option(None, "--provider"),
    model: Optional[str] = typer.Option(None, "--model"),
    base_url: Optional[str] = typer.Option(None, "--base-url"),
    template: Optional[str] = typer.Option(None, "--template"),
    local_only: Optional[bool] = typer.Option(None, "--local-only"),
    config_file: Optional[Path] = typer.Option(None, "--config"),
) -> None:
    """View or update PaperForge AI configuration (never writes raw API keys to disk)."""
    target = config_file or DEFAULT_CONFIG_PATH
    cfg = PaperForgeConfig.load(target)
    if provider:
        cfg.llm.provider = provider  # type: ignore[assignment]
    if model is not None:
        cfg.llm.model = model
    if base_url is not None:
        cfg.llm.base_url = base_url
    if template is not None:
        cfg.default_template = template
    if local_only is not None:
        cfg.llm.local_only = local_only
    saved_path = cfg.save(target, strip_secrets=True)
    console.print(Panel.fit(f"Config saved to: {saved_path}\nProvider: {cfg.llm.provider} (local_only={cfg.llm.local_only})", title="PaperForge Config"))


if __name__ == "__main__":
    app()
