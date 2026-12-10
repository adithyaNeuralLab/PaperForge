"""Tests for bidirectional conversion, IEEE formatting, validation, error handling, and CLI."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest
from docx import Document
from typer.testing import CliRunner

from paperforge.cli import app
from paperforge.conversion.docx_to_latex import DocxToLatexConverter
from paperforge.conversion.latex_to_docx import LatexToDocxConverter
from paperforge.extraction.docx_parser import DocxParser
from paperforge.extraction.latex_parser import LatexParser
from paperforge.pipeline import PaperForgePipeline
from paperforge.utils.exceptions import (
    CorruptedDocumentError,
    DocumentAccessError,
    PasswordProtectedDocumentError,
    UnsupportedFormatError,
)
from paperforge.validation.document_validator import DocumentValidator


def test_docx_to_latex_and_latex_to_docx_roundtrip(
    structured_docx: Path,
    sample_latex_paper: Path,
    tmp_path: Path,
) -> None:
    # 1. Word -> LaTeX
    out_tex = tmp_path / "conv_tex" / "paper.tex"
    d2l = DocxToLatexConverter()
    res_tex = d2l.convert(structured_docx, out_tex, template_name="ieee-conference")
    assert res_tex.output_path.exists()
    tex_src = res_tex.output_path.read_text(encoding="utf-8")
    assert r"\documentclass[conference]{IEEEtran}" in tex_src
    assert r"\begin{abstract}" in tex_src
    assert r"\begin{IEEEkeywords}" in tex_src
    assert r"\includegraphics" in tex_src
    assert r"\begin{equation}" in tex_src
    assert (res_tex.output_path.parent / "references.bib").exists()
    assert list((res_tex.output_path.parent / "assets").glob("*.png"))

    # 2. LaTeX -> Word
    out_docx = tmp_path / "conv_docx" / "fedspec.docx"
    l2d = LatexToDocxConverter()
    res_docx = l2d.convert(sample_latex_paper, out_docx, template_name="ieee-journal")
    assert res_docx.output_path.exists()
    # Unsupported macro must be explicitly reported
    assert any("customunsupportedmacro" in w for w in res_docx.warnings)

    parsed_back = DocxParser().parse(res_docx.output_path)
    assert parsed_back.title == "Federated Spectral Compression for Sensor Grids"
    assert len(parsed_back.figures) == 1
    assert len(parsed_back.tables) == 1
    assert len(parsed_back.equations) >= 1


def test_end_to_end_generate_both_ieee_outputs_and_equivalent_content(
    unstructured_messy_docx: Path,
    tmp_path: Path,
) -> None:
    pipeline = PaperForgePipeline()
    out_dir = tmp_path / "ieee_out"
    res = pipeline.generate_ieee_paper(
        input_path=unstructured_messy_docx,
        output_dir=out_dir,
        output_format="all",
        template_name="ieee-conference",
    )

    assert res.docx_path and res.docx_path.exists()
    assert res.tex_path and res.tex_path.exists()
    assert res.bib_path and res.bib_path.exists()
    assert res.pdf_path and res.pdf_path.exists()
    assert res.zip_path and res.zip_path.exists()
    assert res.json_path and res.json_path.exists()
    assert res.report_markdown_path and res.report_markdown_path.exists()

    # Verify ZIP contains .tex, .bib, and assets
    with zipfile.ZipFile(res.zip_path, "r") as zf:
        names = zf.namelist()
        assert any(n.endswith(".tex") for n in names)
        assert any(n.endswith(".bib") for n in names)
        assert any(n.startswith("assets/") for n in names)

    # Verify both generated DOCX and LaTeX contain equivalent core research content
    docx_ir = DocxParser().parse(res.docx_path)
    tex_ir = LatexParser(assets_dir=tmp_path / "verify_assets").parse(res.tex_path)
    docx_full = " ".join(b.text for b in docx_ir.all_blocks())
    tex_full = " ".join(b.text for b in tex_ir.all_blocks())

    for key_fact in ("HybridNet", "94.8%", "MedScan-10k", "8.4 ms"):
        assert key_fact in docx_full
        assert key_fact in tex_full

    assert res.docx_quality_report is not None
    assert res.latex_quality_report is not None
    assert res.docx_quality_report.manual_verification_checklist


def test_validation_catches_broken_citations_and_missing_sections(tmp_path: Path) -> None:
    doc = Document()
    doc.add_heading("Results", level=1)
    doc.add_paragraph("Accuracy improved using method [99].")
    bad_docx = tmp_path / "bad.docx"
    doc.save(str(bad_docx))

    report = DocumentValidator().validate_file(bad_docx, template_name="ieee-conference")
    codes = {i.code for i in report.issues}
    assert "CITE_BROKEN_NUMBER" in codes
    assert "IEEE_MISSING_AUTHORS" in codes
    assert "IEEE_MISSING_ABSTRACT" in codes
    assert "DOCX_SINGLE_COLUMN" in codes
    assert report.is_valid is False


def test_error_handling_corrupted_encrypted_unsupported(tmp_path: Path) -> None:
    # Missing file
    with pytest.raises(DocumentAccessError):
        DocxParser().parse(tmp_path / "missing.docx")

    # Unsupported extension
    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("hello", encoding="utf-8")
    with pytest.raises(UnsupportedFormatError):
        DocxParser().parse(txt_file)

    # Corrupted docx
    corrupt = tmp_path / "corrupt.docx"
    corrupt.write_bytes(b"not a zip file at all")
    with pytest.raises(CorruptedDocumentError):
        DocxParser().parse(corrupt)

    # Password-protected OLE2 signature
    encrypted = tmp_path / "locked.docx"
    encrypted.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    with pytest.raises(PasswordProtectedDocumentError):
        DocxParser().parse(encrypted)


def test_large_document_chunking_and_input_preservation(tmp_path: Path) -> None:
    doc = Document()
    t = doc.add_paragraph("Scalable Distributed Inference Benchmark")
    t.style = doc.styles["Title"]
    doc.add_heading("Introduction", level=1)
    for idx in range(35):
        doc.add_paragraph(
            f"Experiment batch {idx} evaluates distributed throughput across {idx + 2} worker nodes with deterministic latency {10 + idx * 0.5:.1f} ms."
        )
    large_docx = tmp_path / "large.docx"
    doc.save(str(large_docx))
    orig_bytes = large_docx.read_bytes()

    pipeline = PaperForgePipeline()
    res = pipeline.generate_ieee_paper(large_docx, tmp_path / "large_out", output_format="both")
    assert res.docx_path and res.docx_path.exists()
    assert res.tex_path and res.tex_path.exists()
    # Original input file is never overwritten
    assert large_docx.read_bytes() == orig_bytes


def test_cli_commands_end_to_end(unstructured_messy_docx: Path, tmp_path: Path) -> None:
    runner = CliRunner()
    res_ver = runner.invoke(app, ["version"])
    assert res_ver.exit_code == 0
    assert "PaperForge AI" in res_ver.stdout

    res_analyze = runner.invoke(app, ["analyze", "--input", str(unstructured_messy_docx)])
    assert res_analyze.exit_code == 0
    assert "Semantic Analysis" in res_analyze.stdout

    out_dir = tmp_path / "cli_gen"
    res_gen = runner.invoke(
        app,
        [
            "generate",
            "--input",
            str(unstructured_messy_docx),
            "--output-dir",
            str(out_dir),
            "--format",
            "both",
            "--template",
            "ieee-conference",
        ],
    )
    assert res_gen.exit_code == 0
    assert (out_dir / "unstructured_research_ieee.docx").exists()
    assert (out_dir / "latex" / "unstructured_research_ieee.tex").exists()
