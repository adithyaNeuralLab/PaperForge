"""Deterministic IEEE-formatted Microsoft Word (.docx) generator."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor
from lxml import etree

from paperforge.extraction.equation_extractor import latex_to_omml
from paperforge.extraction.reference_extractor import format_ieee_reference
from paperforge.formatting.ieee_conference import to_alpha_label, to_roman
from paperforge.formatting.style_manager import StyleManager, TemplateSpec
from paperforge.models import (
    AuthorInfo,
    ContentBlock,
    InlineRun,
    PaperSection,
    ResearchPaperIR,
)
from paperforge.utils.file_manager import safe_output_path
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _set_section_columns(section, num_cols: int, space_in: float = 0.25) -> None:
    sect_pr = section._sectPr
    cols = sect_pr.find(qn("w:cols"))
    if cols is None:
        cols = OxmlElement("w:cols")
        sect_pr.append(cols)
    cols.set(qn("w:num"), str(num_cols))
    cols.set(qn("w:space"), str(int(space_in * 1440)))  # twips


def _apply_section_geometry(section, spec: TemplateSpec) -> None:
    section.page_width = Inches(spec.page_width_in)
    section.page_height = Inches(spec.page_height_in)
    section.top_margin = Inches(spec.margin_top_in)
    section.bottom_margin = Inches(spec.margin_bottom_in)
    section.left_margin = Inches(spec.margin_left_in)
    section.right_margin = Inches(spec.margin_right_in)


def _add_hyperlink(paragraph, url: str, text: str, font_name: str, font_size_pt: float) -> None:
    """Append a clickable w:hyperlink element to a python-docx Paragraph."""
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    new_run = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    r_fonts = OxmlElement("w:rFonts")
    r_fonts.set(qn("w:ascii"), font_name)
    r_fonts.set(qn("w:hAnsi"), font_name)
    r_pr.append(r_fonts)

    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(font_size_pt * 2)))
    r_pr.append(sz)

    color = OxmlElement("w:color")
    color.set(qn("w:val"), "0563C1")
    r_pr.append(color)

    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    r_pr.append(u)

    new_run.append(r_pr)
    t = OxmlElement("w:t")
    t.text = text
    new_run.append(t)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)


def _set_ieee_table_borders(table) -> None:
    """Apply clean horizontal IEEE booktabs-style borders (top, header-bottom, table-bottom)."""
    tbl_pr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
        '<w:bottom w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
        '<w:left w:val="none"/>'
        '<w:right w:val="none"/>'
        '<w:insideH w:val="none"/>'
        '<w:insideV w:val="none"/>'
        "</w:tblBorders>"
    )
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    tbl_pr.append(borders)

    # Add thin bottom rule under header row
    if table.rows:
        for cell in table.rows[0].cells:
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_borders = parse_xml(
                f'<w:tcBorders {nsdecls("w")}>'
                '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                "</w:tcBorders>"
            )
            tc_pr.append(tc_borders)


def _remove_table_borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/><w:bottom w:val="none"/>'
        '<w:left w:val="none"/><w:right w:val="none"/>'
        '<w:insideH w:val="none"/><w:insideV w:val="none"/>'
        "</w:tblBorders>"
    )
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    tbl_pr.append(borders)


class DocxGenerator:
    """Generates an IEEE-formatted two-column Word (.docx) document from ResearchPaperIR."""

    def __init__(self, style_manager: Optional[StyleManager] = None) -> None:
        self.style_manager = style_manager or StyleManager()

    def generate(
        self,
        ir: ResearchPaperIR,
        output_docx_path: str | Path,
        template_name: str = "ieee-conference",
        custom_template_path: Optional[str | Path] = None,
        source_input_path: Optional[str | Path] = None,
    ) -> Path:
        """Build and save an IEEE-formatted .docx document."""
        spec: TemplateSpec = self.style_manager.get(template_name, custom_path=custom_template_path)
        out_path = safe_output_path(output_docx_path, input_path=source_input_path)

        doc = Document()
        normal_style = doc.styles["Normal"]
        normal_style.font.name = spec.font_family
        normal_style.font.size = Pt(spec.body_size_pt)

        # Core properties
        doc.core_properties.title = ir.title
        if ir.authors:
            doc.core_properties.author = "; ".join(a.name for a in ir.authors)
        if ir.keywords:
            doc.core_properties.keywords = ", ".join(ir.keywords)

        # Section 0: Single-column header (Title + Authors)
        sec0 = doc.sections[0]
        _apply_section_geometry(sec0, spec)
        _set_section_columns(sec0, 1)

        self._add_title(doc, ir.title, spec)
        self._add_authors(doc, ir.authors, spec)

        # Switch to continuous multi-column body section
        body_sec = doc.add_section(WD_SECTION.CONTINUOUS)
        _apply_section_geometry(body_sec, spec)
        _set_section_columns(body_sec, spec.columns, spec.column_spacing_in)

        # Map bibliography keys -> IEEE numbers
        bib_num_by_key: dict[str, int] = {}
        for idx, entry in enumerate(ir.bibliography, start=1):
            num = entry.number or idx
            bib_num_by_key[entry.key] = num
            bib_num_by_key[f"ref_{num}"] = num

        # Abstract
        if ir.abstract.strip():
            self._add_abstract(doc, ir.abstract, spec)

        # Index Terms / Keywords
        if ir.keywords:
            self._add_keywords(doc, ir.keywords, spec)

        # Sections
        h1_counter = 0
        for section in ir.sections:
            h1_counter += 1
            self._render_section(doc, section, h1_counter, spec, bib_num_by_key)

        # Acknowledgment
        if ir.acknowledgment.strip():
            p_ack_h = doc.add_paragraph()
            p_ack_h.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_ack_h.paragraph_format.space_before = Pt(8)
            p_ack_h.paragraph_format.space_after = Pt(4)
            r_h = p_ack_h.add_run("ACKNOWLEDGMENT")
            r_h.font.name = spec.font_family
            r_h.font.size = Pt(spec.heading1_size_pt)

            p_ack = doc.add_paragraph()
            p_ack.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p_ack.paragraph_format.first_line_indent = Inches(spec.first_line_indent_in)
            r_b = p_ack.add_run(ir.acknowledgment.strip())
            r_b.font.name = spec.font_family
            r_b.font.size = Pt(spec.body_size_pt)

        # References
        if ir.bibliography:
            self._add_references(doc, ir, spec)

        # Footnotes appendix section if footnotes exist (python-docx has no native footnotes API; preserve visibly)
        if ir.footnotes:
            p_fn_h = doc.add_paragraph()
            p_fn_h.paragraph_format.space_before = Pt(8)
            p_fn_h.paragraph_format.space_after = Pt(2)
            r_fn_h = p_fn_h.add_run("Footnotes")
            r_fn_h.bold = True
            r_fn_h.font.name = spec.font_family
            r_fn_h.font.size = Pt(spec.caption_size_pt)
            for fn in ir.footnotes:
                p_fn = doc.add_paragraph()
                p_fn.paragraph_format.space_after = Pt(2)
                r_fn = p_fn.add_run(f"[^{fn.number}] {fn.text}")
                r_fn.font.name = spec.font_family
                r_fn.font.size = Pt(spec.caption_size_pt)

        doc.save(str(out_path))
        return out_path

    def _add_title(self, doc: Document, title: str, spec: TemplateSpec) -> None:
        p = doc.add_paragraph()
        try:
            p.style = doc.styles["Title"]
        except KeyError:
            pass
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(10)
        run = p.add_run(title)
        run.bold = True
        run.font.name = spec.font_family
        run.font.size = Pt(spec.title_size_pt)

    def _add_authors(self, doc: Document, authors: list[AuthorInfo], spec: TemplateSpec) -> None:
        if not authors:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(12)
            r = p.add_run("[Author Names and Affiliations Not Provided]")
            r.italic = True
            r.font.name = spec.font_family
            r.font.size = Pt(spec.author_size_pt)
            return

        if len(authors) <= 3:
            tbl = doc.add_table(rows=1, cols=len(authors))
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            _remove_table_borders(tbl)
            desc = OxmlElement("w:tblDescription")
            desc.set(qn("w:val"), "paperforge-author-grid")
            tbl._tbl.tblPr.append(desc)
            for idx, auth in enumerate(authors):
                cell = tbl.rows[0].cells[idx]
                p = cell.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_after = Pt(8)
                rn = p.add_run(auth.name)
                rn.font.name = spec.font_family
                rn.font.size = Pt(spec.author_size_pt)
                aff_parts = [x for x in (auth.department, auth.organization, auth.city, auth.country) if x]
                if not aff_parts and auth.affiliation:
                    aff_parts = [auth.affiliation]
                if auth.email:
                    aff_parts.append(auth.email)
                for line in aff_parts:
                    p.add_run("\n")
                    ra = p.add_run(line)
                    ra.italic = True
                    ra.font.name = spec.font_family
                    ra.font.size = Pt(spec.affiliation_size_pt)
        else:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(10)
            for i, auth in enumerate(authors):
                if i > 0:
                    p.add_run(", ")
                rn = p.add_run(auth.name)
                rn.font.name = spec.font_family
                rn.font.size = Pt(spec.author_size_pt)

    def _add_abstract(self, doc: Document, abstract: str, spec: TemplateSpec) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(6)
        p.paragraph_format.line_spacing = spec.line_spacing

        lead = p.add_run("Abstract—")
        lead.bold = True
        lead.italic = True
        lead.font.name = spec.font_family
        lead.font.size = Pt(spec.abstract_size_pt)

        body = p.add_run(abstract.strip())
        body.bold = True
        body.font.name = spec.font_family
        body.font.size = Pt(spec.abstract_size_pt)

    def _add_keywords(self, doc: Document, keywords: list[str], spec: TemplateSpec) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.line_spacing = spec.line_spacing

        lead = p.add_run("Index Terms—")
        lead.bold = True
        lead.italic = True
        lead.font.name = spec.font_family
        lead.font.size = Pt(spec.abstract_size_pt)

        body = p.add_run(", ".join(keywords) + ".")
        body.bold = True
        body.font.name = spec.font_family
        body.font.size = Pt(spec.abstract_size_pt)

    def _render_section(
        self,
        doc: Document,
        section: PaperSection,
        h1_num: int,
        spec: TemplateSpec,
        bib_num_by_key: dict[str, int],
        sub_idx: int = 0,
    ) -> None:
        clean_title = re.sub(
            r"^(?:[IVXLCDM]+\.|[A-Z]\.|[0-9]+(?:\.[0-9]+)*[.)]?)\s+",
            "",
            section.title,
        ).strip() or section.title

        p = doc.add_paragraph()
        style_key = {1: "Heading 1", 2: "Heading 2", 3: "Heading 3"}.get(section.level, "Heading 3")
        try:
            p.style = doc.styles[style_key]
        except KeyError:
            pass
        if section.level == 1:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(10)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            prefix = f"{to_roman(h1_num)}. " if spec.use_roman_numerals_h1 else f"{h1_num}. "
            r = p.add_run((prefix + clean_title).upper())
            r.bold = False
            r.font.name = spec.font_family
            r.font.size = Pt(spec.heading1_size_pt)
            r.font.color.rgb = RGBColor(0, 0, 0)
        elif section.level == 2:
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.keep_with_next = True
            prefix = f"{to_alpha_label(sub_idx)}. " if spec.use_alpha_h2 else ""
            r = p.add_run(prefix + clean_title)
            r.bold = False
            r.italic = True
            r.font.name = spec.font_family
            r.font.size = Pt(spec.heading2_size_pt)
            r.font.color.rgb = RGBColor(0, 0, 0)
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.left_indent = Inches(0.15)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            r = p.add_run(f"{sub_idx}) {clean_title}: ")
            r.bold = False
            r.italic = True
            r.font.name = spec.font_family
            r.font.size = Pt(spec.heading3_size_pt)
            r.font.color.rgb = RGBColor(0, 0, 0)

        for blk in section.blocks:
            self._render_block(doc, blk, spec, bib_num_by_key)

        for idx, sub in enumerate(section.subsections, start=1):
            self._render_section(doc, sub, h1_num, spec, bib_num_by_key, sub_idx=idx)

    def _render_block(
        self,
        doc: Document,
        blk: ContentBlock,
        spec: TemplateSpec,
        bib_num_by_key: dict[str, int],
    ) -> None:
        if blk.block_type in ("paragraph", "quote", "code", "list_item"):
            p = doc.add_paragraph()
            p.paragraph_format.line_spacing = spec.line_spacing
            p.paragraph_format.space_after = Pt(4)
            if blk.block_type == "list_item":
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p.paragraph_format.left_indent = Inches(0.25)
                p.paragraph_format.first_line_indent = Inches(-0.15)
                bullet = "• " if not blk.list_ordered else "- "
                rb = p.add_run(bullet)
                rb.font.name = spec.font_family
                rb.font.size = Pt(spec.body_size_pt)
            elif blk.block_type == "quote":
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p.paragraph_format.left_indent = Inches(0.25)
                p.paragraph_format.right_indent = Inches(0.25)
            elif blk.block_type == "code":
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                r = p.add_run(blk.text)
                r.font.name = "Consolas"
                r.font.size = Pt(8.5)
                return
            else:
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p.paragraph_format.first_line_indent = Inches(spec.first_line_indent_in)

            if blk.runs:
                self._append_runs(p, blk.runs, spec, bib_num_by_key)
            else:
                self._append_text_with_inline_math(p, blk.text, spec, bib_num_by_key)
            return

        if blk.block_type == "equation" and blk.equation:
            eq = blk.equation
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(4)
            try:
                omml_el, _ = latex_to_omml(eq.latex, is_display=True)
                p._p.append(omml_el)
            except Exception as exc:
                logger.warning("OMML generation failed for equation %s, using text fallback: %s", eq.eq_id, exc)
                r = p.add_run(eq.latex)
                r.italic = True
                r.font.name = "Cambria Math"
                r.font.size = Pt(spec.body_size_pt)
            if eq.number is not None:
                r_num = p.add_run(f"    ({eq.number})")
                r_num.font.name = spec.font_family
                r_num.font.size = Pt(spec.body_size_pt)
            return

        if blk.block_type == "figure" and blk.figure:
            fig = blk.figure
            p_img = doc.add_paragraph()
            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_img.paragraph_format.space_before = Pt(6)
            p_img.paragraph_format.space_after = Pt(2)
            img_path: Optional[Path] = None
            if fig.asset and fig.asset.extracted_path and Path(fig.asset.extracted_path).exists():
                img_path = Path(fig.asset.extracted_path)
            elif fig.asset and fig.asset.original_path and Path(fig.asset.original_path).exists():
                img_path = Path(fig.asset.original_path)

            if img_path and img_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tiff"):
                try:
                    col_w = (spec.page_width_in - spec.margin_left_in - spec.margin_right_in - spec.column_spacing_in) / max(spec.columns, 1)
                    target_w = min(col_w * 0.95, 3.2)
                    p_img.add_run().add_picture(str(img_path), width=Inches(target_w))
                except Exception as exc:
                    logger.warning("Could not embed image %s into DOCX: %s", img_path, exc)
                    p_img.add_run(f"[Image: {img_path.name}]")
            else:
                fname = fig.asset.filename if fig.asset else "image"
                r = p_img.add_run(f"[Figure asset: {fname}]")
                r.italic = True
                r.font.name = spec.font_family
                r.font.size = Pt(spec.caption_size_pt)

            # IEEE rule: figure caption below figure
            fig_num = fig.number or 1
            cap_txt = f"Fig. {fig_num}. {fig.caption}" if fig.caption else f"Fig. {fig_num}."
            p_cap = doc.add_paragraph()
            p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_cap.paragraph_format.space_after = Pt(6)
            rc = p_cap.add_run(cap_txt)
            rc.font.name = spec.font_family
            rc.font.size = Pt(spec.caption_size_pt)
            return

        if blk.block_type == "table" and blk.table:
            tbl_data = blk.table
            tbl_num = tbl_data.number or 1
            # IEEE rule: table caption ABOVE table
            p_lbl = doc.add_paragraph()
            p_lbl.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_lbl.paragraph_format.space_before = Pt(6)
            p_lbl.paragraph_format.space_after = Pt(2)
            p_lbl.paragraph_format.keep_with_next = True
            rl = p_lbl.add_run(f"TABLE {to_roman(tbl_num)}")
            rl.font.name = spec.font_family
            rl.font.size = Pt(spec.caption_size_pt)
            if tbl_data.caption:
                p_lbl.add_run("\n")
                rc = p_lbl.add_run(tbl_data.caption.upper())
                rc.font.name = spec.font_family
                rc.font.size = Pt(spec.caption_size_pt)

            n_rows = len(tbl_data.rows)
            n_cols = max(tbl_data.num_cols, max((len(r) for r in tbl_data.rows), default=1), 1)
            if n_rows > 0:
                word_tbl = doc.add_table(rows=n_rows, cols=n_cols)
                word_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                _set_ieee_table_borders(word_tbl)
                for r_idx, row in enumerate(tbl_data.rows):
                    col_cursor = 0
                    for cell_data in row:
                        if col_cursor >= n_cols:
                            break
                        if cell_data.row_span == 0:
                            col_cursor += max(1, cell_data.col_span)
                            continue
                        w_cell = word_tbl.cell(r_idx, col_cursor)
                        p_cell = w_cell.paragraphs[0]
                        p_cell.paragraph_format.space_before = Pt(1)
                        p_cell.paragraph_format.space_after = Pt(1)
                        rc_txt = p_cell.add_run(cell_data.text)
                        rc_txt.font.name = spec.font_family
                        rc_txt.font.size = Pt(spec.caption_size_pt)
                        rc_txt.bold = cell_data.is_header

                        end_r = min(n_rows - 1, r_idx + max(1, cell_data.row_span) - 1)
                        end_c = min(n_cols - 1, col_cursor + max(1, cell_data.col_span) - 1)
                        if end_r > r_idx or end_c > col_cursor:
                            w_cell.merge(word_tbl.cell(end_r, end_c))
                        col_cursor += max(1, cell_data.col_span)

                p_spacer = doc.add_paragraph()
                p_spacer.paragraph_format.space_after = Pt(4)

    def _append_runs(
        self,
        p,
        runs: list[InlineRun],
        spec: TemplateSpec,
        bib_num_by_key: dict[str, int],
    ) -> None:
        for run in runs:
            if run.inline_math_latex is not None:
                try:
                    omml_el, _ = latex_to_omml(run.inline_math_latex, is_display=False)
                    p._p.append(omml_el)
                except Exception:
                    r = p.add_run(run.inline_math_latex)
                    r.italic = True
                    r.font.name = "Cambria Math"
                    r.font.size = Pt(spec.body_size_pt)
                continue

            if run.citation_keys:
                nums: list[str] = []
                for k in run.citation_keys:
                    if k in bib_num_by_key:
                        nums.append(str(bib_num_by_key[k]))
                    elif k.startswith("ref_") and k[4:].isdigit():
                        nums.append(k[4:])
                    else:
                        nums.append(k)
                r = p.add_run("[" + ", ".join(nums) + "]")
                r.font.name = spec.font_family
                r.font.size = Pt(spec.body_size_pt)
                continue

            if run.hyperlink_url:
                _add_hyperlink(p, run.hyperlink_url, run.text, spec.font_family, spec.body_size_pt)
                continue

            r = p.add_run(run.text)
            r.bold = run.bold
            r.italic = run.italic
            r.underline = run.underline
            r.font.superscript = run.superscript
            r.font.subscript = run.subscript
            r.font.name = "Consolas" if run.code else spec.font_family
            r.font.size = Pt(spec.body_size_pt - 0.5 if run.code else spec.body_size_pt)

    def _append_text_with_inline_math(
        self,
        p,
        text: str,
        spec: TemplateSpec,
        bib_num_by_key: dict[str, int],
    ) -> None:
        tokens = re.split(r"(\$[^$]+\$)", text)
        for tok in tokens:
            if tok.startswith("$") and tok.endswith("$") and len(tok) >= 2:
                math_str = tok[1:-1].strip()
                try:
                    omml_el, _ = latex_to_omml(math_str, is_display=False)
                    p._p.append(omml_el)
                except Exception:
                    r = p.add_run(math_str)
                    r.italic = True
                    r.font.name = "Cambria Math"
                    r.font.size = Pt(spec.body_size_pt)
            elif tok:
                r = p.add_run(tok)
                r.font.name = spec.font_family
                r.font.size = Pt(spec.body_size_pt)

    def _add_references(self, doc: Document, ir: ResearchPaperIR, spec: TemplateSpec) -> None:
        p_h = doc.add_paragraph()
        p_h.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_h.paragraph_format.space_before = Pt(10)
        p_h.paragraph_format.space_after = Pt(4)
        p_h.paragraph_format.keep_with_next = True
        rh = p_h.add_run("REFERENCES")
        rh.font.name = spec.font_family
        rh.font.size = Pt(spec.heading1_size_pt)

        for idx, entry in enumerate(ir.bibliography, start=1):
            num = entry.number or idx
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.first_line_indent = Inches(-0.25)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = spec.line_spacing
            r = p.add_run(f"[{num}] {format_ieee_reference(entry)}")
            r.font.name = spec.font_family
            r.font.size = Pt(spec.reference_size_pt)
