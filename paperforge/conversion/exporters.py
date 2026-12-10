"""Multi-format exporters: DOCX, TEX, PDF, ZIP (LaTeX project), and JSON (IR)."""

from __future__ import annotations

import html
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from paperforge.conversion.docx_generator import DocxGenerator
from paperforge.conversion.latex_generator import LatexGenerator
from paperforge.extraction.reference_extractor import format_ieee_reference
from paperforge.formatting.ieee_conference import to_roman
from paperforge.formatting.style_manager import StyleManager
from paperforge.models import PaperSection, ResearchPaperIR
from paperforge.utils.file_manager import create_zip_archive, ensure_dir, safe_output_path
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


def export_ir_to_json(ir: ResearchPaperIR, output_json_path: str | Path) -> Path:
    """Serialize ResearchPaperIR to formatted JSON."""
    out = safe_output_path(output_json_path)
    out.write_text(ir.model_dump_json(indent=2), encoding="utf-8")
    return out


def export_latex_zip(latex_project_dir: str | Path, output_zip_path: str | Path) -> Path:
    """Package a generated LaTeX project directory (.tex, .bib, assets/) into a .zip archive."""
    out = safe_output_path(output_zip_path)
    return create_zip_archive(latex_project_dir, out)


def export_pdf(
    ir: ResearchPaperIR,
    output_pdf_path: str | Path,
    tex_path: Optional[str | Path] = None,
    template_name: str = "ieee-conference",
    allow_fallback_renderer: bool = True,
) -> tuple[Path, str]:
    """Export paper to PDF.

    Attempts native LaTeX compilation via ``pdflatex`` (+ ``bibtex``) when available.
    If no LaTeX compiler is installed and ``allow_fallback_renderer`` is True, renders a
    two-column IEEE-styled PDF using PyMuPDF (fitz.Story).
    Returns ``(pdf_path, engine_used)``.
    """
    out_pdf = safe_output_path(output_pdf_path)
    pdflatex = shutil.which("pdflatex")
    if pdflatex and tex_path and Path(tex_path).exists():
        tex_file = Path(tex_path).resolve()
        work_dir = tex_file.parent
        try:
            subprocess.run(
                [pdflatex, "-interaction=nonstopmode", "-halt-on-error", tex_file.name],
                cwd=str(work_dir),
                check=True,
                capture_output=True,
                text=True,
                timeout=90,
            )
            bibtex = shutil.which("bibtex")
            aux_file = tex_file.with_suffix(".aux")
            if bibtex and aux_file.exists() and "\\bibliography{" in tex_file.read_text(encoding="utf-8", errors="ignore"):
                subprocess.run(
                    [bibtex, aux_file.stem],
                    cwd=str(work_dir),
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                subprocess.run(
                    [pdflatex, "-interaction=nonstopmode", tex_file.name],
                    cwd=str(work_dir),
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
            subprocess.run(
                [pdflatex, "-interaction=nonstopmode", tex_file.name],
                cwd=str(work_dir),
                check=True,
                capture_output=True,
                text=True,
                timeout=90,
            )
            compiled_pdf = tex_file.with_suffix(".pdf")
            if compiled_pdf.exists():
                if compiled_pdf.resolve() != out_pdf.resolve():
                    shutil.copy2(compiled_pdf, out_pdf)
                return out_pdf, "pdflatex"
        except Exception as exc:
            logger.warning("pdflatex compilation failed (%s); falling back to PyMuPDF renderer.", exc)

    if not allow_fallback_renderer:
        raise RuntimeError("No LaTeX compiler (pdflatex) found and fallback PDF renderer is disabled.")

    return _render_ieee_pdf_via_pymupdf(ir, out_pdf, template_name), "pymupdf-fallback"


def _render_ieee_pdf_via_pymupdf(ir: ResearchPaperIR, out_pdf: Path, template_name: str) -> Path:
    """Render a clean two-column IEEE-styled PDF offline using PyMuPDF Story."""
    import pymupdf

    spec = StyleManager().get(template_name)

    def _esc(txt: str) -> str:
        return html.escape(txt, quote=True)

    authors_html = ""
    if ir.authors:
        cards = []
        for a in ir.authors:
            aff = _esc(a.affiliation or ", ".join(p for p in (a.department, a.organization, a.city, a.country) if p))
            cards.append(
                f"<div class='author'><b>{_esc(a.name)}</b><br/><i>{aff}</i>"
                + (f"<br/><span>{_esc(a.email)}</span>" if a.email else "")
                + "</div>"
            )
        authors_html = "<div class='authors'>" + "".join(cards) + "</div>"

    sec_html_parts: list[str] = []

    def _walk_sec(sec: PaperSection, h1_idx: int, sub_idx: int = 0) -> None:
        if sec.level == 1:
            sec_html_parts.append(f"<h2>{to_roman(h1_idx)}. {_esc(sec.title.upper())}</h2>")
        elif sec.level == 2:
            sec_html_parts.append(f"<h3>{chr(64 + ((sub_idx - 1) % 26 + 1))}. {_esc(sec.title)}</h3>")
        else:
            sec_html_parts.append(f"<h4>{_esc(sec.title)}</h4>")

        for blk in sec.blocks:
            if blk.block_type in ("paragraph", "quote", "list_item"):
                sec_html_parts.append(f"<p>{_esc(blk.text)}</p>")
            elif blk.block_type == "equation" and blk.equation:
                num = f" ({blk.equation.number})" if blk.equation.number else ""
                sec_html_parts.append(f"<p class='eq'><code>{_esc(blk.equation.latex)}</code>{num}</p>")
            elif blk.block_type == "figure" and blk.figure:
                cap = _esc(blk.figure.caption)
                num = blk.figure.number or 1
                sec_html_parts.append(f"<p class='caption'><b>Fig. {num}.</b> {cap}</p>")
            elif blk.block_type == "table" and blk.table:
                tnum = blk.table.number or 1
                sec_html_parts.append(f"<p class='caption'><b>TABLE {to_roman(tnum)}</b><br/>{_esc(blk.table.caption.upper())}</p>")
                rows_html = "".join(
                    "<tr>" + "".join(f"<td>{_esc(c.text)}</td>" for c in r if c.row_span != 0) + "</tr>"
                    for r in blk.table.rows
                )
                sec_html_parts.append(f"<table>{rows_html}</table>")

        for s_idx, sub in enumerate(sec.subsections, start=1):
            _walk_sec(sub, h1_idx, s_idx)

    for idx, s in enumerate(ir.sections, start=1):
        _walk_sec(s, idx)

    refs_html = ""
    if ir.bibliography:
        items = "".join(
            f"<p class='ref'>[{e.number or i}] {_esc(format_ieee_reference(e))}</p>"
            for i, e in enumerate(ir.bibliography, start=1)
        )
        refs_html = f"<h2>REFERENCES</h2>{items}"

    abstract_html = (
        f"<p class='abstract'><b><i>Abstract—</i>{_esc(ir.abstract)}</b></p>"
        if ir.abstract.strip()
        else ""
    )
    kw_html = (
        f"<p class='keywords'><b><i>Index Terms—</i>{_esc(', '.join(ir.keywords))}.</b></p>"
        if ir.keywords
        else ""
    )

    css = """
    body { font-family: Times, 'Times New Roman', serif; font-size: 9.5pt; line-height: 1.2; text-align: justify; }
    h1.title { font-size: 20pt; text-align: center; margin-bottom: 6pt; }
    .authors { text-align: center; margin-bottom: 10pt; font-size: 9.5pt; }
    .author { display: inline-block; margin: 0 10pt 6pt 10pt; }
    h2 { font-size: 10pt; text-align: center; margin-top: 9pt; margin-bottom: 4pt; font-weight: bold; }
    h3 { font-size: 9.5pt; font-style: italic; margin-top: 6pt; margin-bottom: 3pt; }
    p { margin: 0 0 4pt 0; text-indent: 10pt; }
    p.abstract, p.keywords { font-size: 8.5pt; text-indent: 0; margin-bottom: 6pt; }
    p.eq { text-align: center; text-indent: 0; margin: 5pt 0; }
    p.caption { font-size: 8pt; text-align: center; text-indent: 0; margin: 4pt 0; }
    p.ref { font-size: 8pt; text-indent: -12pt; margin-left: 12pt; margin-bottom: 2pt; }
    table { width: 100%; border-collapse: collapse; font-size: 7.5pt; margin-bottom: 6pt; }
    td { border-top: 0.5pt solid #333; border-bottom: 0.5pt solid #333; padding: 2pt 4pt; }
    """

    header_html = f"<h1 class='title'>{_esc(ir.title)}</h1>{authors_html}"
    body_html = f"{abstract_html}{kw_html}{''.join(sec_html_parts)}{refs_html}"

    page_w = spec.page_width_in * 72
    page_h = spec.page_height_in * 72
    ml = spec.margin_left_in * 72
    mr = spec.margin_right_in * 72
    mt = spec.margin_top_in * 72
    mb = spec.margin_bottom_in * 72
    col_gap = spec.column_spacing_in * 72
    col_w = (page_w - ml - mr - col_gap) / 2.0

    ensure_dir(out_pdf.parent)
    writer = pymupdf.DocumentWriter(str(out_pdf))

    # Render single-column header on page 1
    header_story = pymupdf.Story(html=f"<html><head><style>{css}</style></head><body>{header_html}</body></html>")
    header_rect = pymupdf.Rect(ml, mt, page_w - mr, page_h * 0.36)
    body_story = pymupdf.Story(html=f"<html><head><style>{css}</style></head><body>{body_html}</body></html>")

    page_num = 0
    more = True
    while more:
        page_num += 1
        dev = writer.begin_page(pymupdf.Rect(0, 0, page_w, page_h))
        top_y = mt
        if page_num == 1:
            _, filled_rect = header_story.place(header_rect)
            header_story.draw(dev, None)
            y_bottom = filled_rect[3] if isinstance(filled_rect, (tuple, list)) else filled_rect.y1
            top_y = max(mt + 60, y_bottom + 10)

        left_col = pymupdf.Rect(ml, top_y, ml + col_w, page_h - mb)
        right_col = pymupdf.Rect(ml + col_w + col_gap, top_y, page_w - mr, page_h - mb)
        for col_rect in (left_col, right_col):
            more, _ = body_story.place(col_rect)
            body_story.draw(dev, None)
            if not more:
                break
        writer.end_page()
        if page_num >= 40:
            break

    writer.close()
    return out_pdf
