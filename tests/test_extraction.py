"""Unit tests for OMML <-> LaTeX math, table extraction, and reference parsing."""

from __future__ import annotations

from lxml import etree

from paperforge.extraction.equation_extractor import (
    latex_to_omml,
    omml_to_latex,
    validate_latex_math,
)
from paperforge.extraction.reference_extractor import (
    detect_duplicate_references,
    entry_to_bibtex,
    format_ieee_reference,
    parse_bibtex_content,
    parse_raw_reference,
)
from paperforge.extraction.table_extractor import parse_latex_tabular, table_to_latex


def test_omml_latex_roundtrip_fraction_and_scripts() -> None:
    src_latex = r"E = \frac{m c^{2}}{\sqrt{1 - \beta^{2}}}"
    omml_el, warnings = latex_to_omml(src_latex, is_display=True)
    assert omml_el.tag.endswith("oMathPara")
    recovered, rec_warnings = omml_to_latex(omml_el)
    assert r"\frac" in recovered
    assert r"\sqrt" in recovered
    assert r"\beta" in recovered
    assert not warnings and not rec_warnings


def test_omml_latex_sum_and_matrix() -> None:
    src = r"\sum_{i=1}^{n} x_{i} + \begin{bmatrix} 1 & 2 \\ 3 & 4 \end{bmatrix}"
    omml_el, _ = latex_to_omml(src, is_display=False)
    recovered, _ = omml_to_latex(omml_el)
    assert r"\sum" in recovered
    assert r"\begin{bmatrix}" in recovered


def test_validate_latex_math_catches_errors() -> None:
    assert validate_latex_math(r"\frac{a}{b}") == []
    errs = validate_latex_math(r"\frac{a}{b")
    assert any("Unclosed opening brace" in e for e in errs)
    errs_lr = validate_latex_math(r"\left( x + y")
    assert any("Mismatched \\left" in e for e in errs_lr)


def test_parse_and_render_latex_table_with_multicolumn() -> None:
    body = r"""
    \toprule
    \textbf{Model} & \multicolumn{2}{c}{\textbf{Scores}} \\
    \midrule
    Ours & 95.2 & 0.94 \\
    \bottomrule
    """
    tbl = parse_latex_tabular(body, "lcc", table_id="tbl_1", caption="Results", number=1)
    assert tbl.has_merged_cells is True
    assert tbl.num_cols == 3
    latex_out = table_to_latex(tbl)
    assert r"\multicolumn{2}{c}" in latex_out
    assert r"\caption{Results}" in latex_out


def test_reference_parsing_bibtex_and_duplicates() -> None:
    raw1 = '[1] A. Kumar and B. Rao, "Deep Edge Telemetry," IEEE Trans. Netw., vol. 12, no. 3, pp. 44--56, 2024, doi: 10.1109/TNET.2024.12345.'
    raw2 = '[2] A. Kumar and B. Rao, "Deep Edge Telemetry," IEEE Trans. Netw., 2024, doi: 10.1109/TNET.2024.12345.'
    e1 = parse_raw_reference(raw1, index=1)
    e2 = parse_raw_reference(raw2, index=2)
    assert e1.year == "2024"
    assert e1.volume == "12"
    assert e1.issue == "3"
    assert e1.pages == "44--56"
    assert e1.doi == "10.1109/TNET.2024.12345"
    assert "Deep Edge Telemetry" in format_ieee_reference(e1)

    bib_str = entry_to_bibtex(e1)
    assert "@article{" in bib_str or "@inproceedings{" in bib_str
    parsed_bib = parse_bibtex_content(bib_str)
    assert len(parsed_bib) == 1
    assert parsed_bib[0].title == "Deep Edge Telemetry"

    dups = detect_duplicate_references([e1, e2])
    assert len(dups) == 1
