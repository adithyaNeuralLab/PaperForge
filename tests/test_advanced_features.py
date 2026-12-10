"""Additional tests for merged DOCX tables, out-of-order headings, custom templates, and CLI commands."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from typer.testing import CliRunner

from paperforge.cli import app
from paperforge.config import PaperForgeConfig
from paperforge.conversion.docx_to_latex import DocxToLatexConverter
from paperforge.extraction.docx_parser import DocxParser
from paperforge.formatting.style_manager import StyleManager
from paperforge.pipeline import PaperForgePipeline
from paperforge.validation.document_validator import DocumentValidator


def test_merged_cells_docx_to_latex(tmp_path: Path) -> None:
    doc = Document()
    doc.add_heading("Results", level=1)
    doc.add_paragraph("Table I summarizes results across baselines.")
    doc.add_paragraph("Table I: Merged Cell Benchmark.")
    tbl = doc.add_table(rows=3, cols=3)
    tbl.cell(0, 0).text = "Method"
    tbl.cell(0, 1).merge(tbl.cell(0, 2))
    tbl.cell(0, 1).text = "Metrics"
    tbl.cell(1, 0).text = "Group A"
    tbl.cell(1, 0).merge(tbl.cell(2, 0))
    tbl.cell(1, 1).text = "91.0"
    tbl.cell(1, 2).text = "0.90"
    tbl.cell(2, 1).text = "94.5"
    tbl.cell(2, 2).text = "0.94"

    in_docx = tmp_path / "merged.docx"
    doc.save(str(in_docx))

    out_tex = tmp_path / "merged_out" / "merged.tex"
    res = DocxToLatexConverter().convert(in_docx, out_tex)
    assert res.ir.tables[0].has_merged_cells is True
    tex_txt = out_tex.read_text(encoding="utf-8")
    assert r"\multicolumn{2}{c}" in tex_txt
    assert r"\multirow{2}{*}" in tex_txt


def test_incorrectly_ordered_headings_detected_and_fixed(tmp_path: Path) -> None:
    doc = Document()
    t = doc.add_paragraph("Out-of-Order Paper")
    t.style = doc.styles["Title"]
    doc.add_heading("Conclusion", level=1)
    doc.add_paragraph("In conclusion, our study achieved 92.1% accuracy on the benchmark.")
    doc.add_heading("Proposed Methodology", level=1)
    doc.add_paragraph("We propose a multi-stage transformer architecture for signal classification.")
    doc.add_heading("Introduction", level=1)
    doc.add_paragraph("Signal classification in noisy channels remains an open research problem.")

    bad_order = tmp_path / "wrong_order.docx"
    doc.save(str(bad_order))

    pre_report = DocumentValidator().validate_file(bad_order)
    assert any(i.code == "STRUCT_SECTION_ORDER" for i in pre_report.issues)

    res = PaperForgePipeline().generate_ieee_paper(bad_order, tmp_path / "fixed", output_format="both")
    roles = [s.ieee_role.value for s in res.restructured_ir.sections]
    assert roles == ["introduction", "methodology", "conclusion"]


def test_custom_ieee_template_yaml_and_review_hook(tmp_path: Path, structured_docx: Path) -> None:
    tpl_yaml = tmp_path / "custom_ieee.yaml"
    tpl_yaml.write_text(
        "name: custom-ieee\n"
        "display_name: Custom IEEE Workshop\n"
        "template_kind: conference\n"
        "latex_document_class: IEEEtran\n"
        "latex_class_options: [conference]\n"
        "abstract_max_words: 150\n",
        encoding="utf-8",
    )
    sm = StyleManager()
    spec = sm.load_custom_template(tpl_yaml)
    assert spec.abstract_max_words == 150

    # Test review_hook cancellation prevents exporting files
    res_cancelled = PaperForgePipeline().generate_ieee_paper(
        structured_docx,
        tmp_path / "aborted",
        output_format="both",
        review_hook=lambda ir, comp: False,
    )
    assert res_cancelled.docx_path is None
    assert res_cancelled.tex_path is None


def test_cli_convert_validate_compare_config(
    structured_docx: Path,
    sample_latex_paper: Path,
    tmp_path: Path,
) -> None:
    runner = CliRunner()
    tex_out = tmp_path / "cli_conv" / "paper.tex"
    r1 = runner.invoke(
        app,
        ["convert", "-i", str(structured_docx), "-o", str(tex_out), "-d", "docx-to-latex"],
    )
    assert r1.exit_code == 0
    assert tex_out.exists()

    docx_out = tmp_path / "cli_conv" / "from_tex.docx"
    r2 = runner.invoke(
        app,
        ["convert", "-i", str(sample_latex_paper), "-o", str(docx_out), "-d", "latex-to-docx"],
    )
    assert r2.exit_code == 0
    assert docx_out.exists()

    r3 = runner.invoke(app, ["validate", "-i", str(docx_out), "-t", "ieee-conference"])
    assert r3.exit_code in (0, 1)  # Runs cleanly and renders table
    assert "PaperForge Validate" in r3.stdout

    comp_json = tmp_path / "comp.json"
    r4 = runner.invoke(
        app,
        ["compare", "--original", str(structured_docx), "--generated", str(tex_out), "-o", str(comp_json)],
    )
    assert r4.exit_code == 0
    assert comp_json.exists()

    cfg_path = tmp_path / "pf_config.yaml"
    r5 = runner.invoke(
        app,
        ["config", "--provider", "ollama", "--model", "llama3.1", "--config", str(cfg_path)],
    )
    assert r5.exit_code == 0
    loaded = PaperForgeConfig.load(cfg_path)
    assert loaded.llm.provider == "ollama"
    assert loaded.llm.model == "llama3.1"
