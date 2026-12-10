"""Deep XML-aware Microsoft Word (.docx) parser producing ResearchPaperIR."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Optional

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph
from lxml import etree

from paperforge.extraction.equation_extractor import extract_equation_from_omml, omml_to_latex
from paperforge.extraction.image_extractor import ImageExtractor
from paperforge.extraction.reference_extractor import parse_raw_reference
from paperforge.extraction.table_extractor import extract_docx_table
from paperforge.models import (
    AuthorInfo,
    BibliographyEntry,
    ContentBlock,
    EquationBlock,
    FigureBlock,
    FootnoteItem,
    IEEESectionRole,
    ImageAsset,
    InlineRun,
    PaperSection,
    ResearchPaperIR,
    TableBlock,
)
from paperforge.utils.exceptions import (
    CorruptedDocumentError,
    PasswordProtectedDocumentError,
)
from paperforge.utils.file_manager import validate_input_file
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
V_NS = "urn:schemas-microsoft-com:vml"

FIG_CAPTION_RE = re.compile(r"^\s*(?:Fig\.?|Figure)\s*(\d+)\b\s*[:.\-–]?\s*(.*)$", re.IGNORECASE | re.DOTALL)
TABLE_CAPTION_RE = re.compile(r"^\s*Table\s+([IVXLC]+|\d+)\b\s*[:.\-–]?\s*(.*)$", re.IGNORECASE | re.DOTALL)
CITE_BRACKET_RE = re.compile(r"\[(\d+(?:\s*[-–,]\s*\d+)*)\]")
IGNORED_TOOL_AUTHORS = {"python-docx", "user", "author", "microsoft office user", "admin"}


def _wtag(local: str) -> str:
    return f"{{{W_NS}}}{local}"


def _rtag(local: str) -> str:
    return f"{{{R_NS}}}{local}"


def _atag(local: str) -> str:
    return f"{{{A_NS}}}{local}"


def _mtag(local: str) -> str:
    return f"{{{M_NS}}}{local}"


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _check_docx_integrity(path: Path) -> None:
    """Detect password-protected OLE containers or corrupted ZIP archives before python-docx."""
    try:
        header = path.read_bytes()[:8]
    except OSError as exc:
        raise CorruptedDocumentError(f"Unable to read {path}: {exc}") from exc

    # OLE2 Compound File signature indicates encrypted DOCX (EncryptedPackage) or legacy .doc
    if header.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        raise PasswordProtectedDocumentError(
            f"Document '{path.name}' appears to be encrypted/password-protected (OLE2 container)."
        )

    if not zipfile.is_zipfile(path):
        raise CorruptedDocumentError(f"Document '{path.name}' is not a valid .docx ZIP archive.")

    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            if "EncryptedPackage" in names or "EncryptionInfo" in names:
                raise PasswordProtectedDocumentError(
                    f"Document '{path.name}' is password-protected."
                )
            if "word/document.xml" not in names:
                raise CorruptedDocumentError(
                    f"Document '{path.name}' is missing 'word/document.xml'."
                )
            bad = zf.testzip()
            if bad is not None:
                raise CorruptedDocumentError(
                    f"Corrupted ZIP entry '{bad}' in '{path.name}'."
                )
    except zipfile.BadZipFile as exc:
        raise CorruptedDocumentError(f"Corrupted .docx archive '{path.name}': {exc}") from exc


def _extract_footnotes(path: Path) -> dict[str, FootnoteItem]:
    """Read word/footnotes.xml from the DOCX archive if present."""
    footnotes: dict[str, FootnoteItem] = {}
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/footnotes.xml" not in zf.namelist():
                return footnotes
            xml_bytes = zf.read("word/footnotes.xml")
            root = etree.fromstring(xml_bytes)
            num_counter = 0
            for fn in root.findall(_wtag("footnote")):
                fn_type = fn.get(_wtag("type"))
                if fn_type in ("separator", "continuationSeparator"):
                    continue
                fn_id = fn.get(_wtag("id"), "")
                text = "".join(t.text or "" for t in fn.iter(_wtag("t"))).strip()
                if fn_id and text:
                    num_counter += 1
                    footnotes[fn_id] = FootnoteItem(
                        footnote_id=fn_id,
                        number=num_counter,
                        text=text,
                    )
    except Exception as exc:
        logger.warning("Failed to parse footnotes.xml from %s: %s", path.name, exc)
    return footnotes


def _detect_heading_level(paragraph: Paragraph) -> int:
    """Return heading level (1..4) or 0 if body text."""
    style_name = (paragraph.style.name if paragraph.style else "") or ""
    low = style_name.lower()
    if low == "title":
        return 0  # Handled separately as title
    m = re.match(r"heading\s*(\d+)", low)
    if m:
        return min(4, max(1, int(m.group(1))))

    p_pr = paragraph._p.find(_wtag("pPr"))
    if p_pr is not None:
        out_lvl = p_pr.find(_wtag("outlineLvl"))
        if out_lvl is not None and _wtag("val") in out_lvl.attrib:
            try:
                return min(4, int(out_lvl.attrib[_wtag("val")]) + 1)
            except ValueError:
                pass

    txt = paragraph.text.strip()
    if txt and len(txt.split()) <= 10:
        if re.match(r"^(?:[IVXLCDM]+\.\s+[A-Z][A-Za-z0-9\s,&\-]+|REFERENCES|ACKNOWLEDGMENT)$", txt):
            return 1
    return 0


def _is_list_paragraph(paragraph: Paragraph) -> tuple[bool, bool]:
    """Return (is_list, is_ordered)."""
    style_name = ((paragraph.style.name if paragraph.style else "") or "").lower()
    p_pr = paragraph._p.find(_wtag("pPr"))
    if p_pr is not None and p_pr.find(_wtag("numPr")) is not None:
        is_ord = "number" in style_name or bool(re.match(r"^\s*\d+[.)]\s+", paragraph.text))
        return True, is_ord
    if "list" in style_name:
        return True, "number" in style_name
    return False, False


def _map_heading_to_ieee_role(title: str) -> IEEESectionRole:
    low = title.strip().lower()
    low = re.sub(r"^(?:[ivx]+\.|[0-9]+(?:\.[0-9]+)*\.?)\s*", "", low)
    if "abstract" in low:
        return IEEESectionRole.ABSTRACT
    if "keyword" in low or "index term" in low:
        return IEEESectionRole.KEYWORDS
    if "introduction" in low or "background" in low:
        return IEEESectionRole.INTRODUCTION
    if "related work" in low or "literature" in low or "prior work" in low:
        return IEEESectionRole.RELATED_WORK
    if "method" in low or "approach" in low or "architecture" in low or "proposed" in low:
        return IEEESectionRole.METHODOLOGY
    if "experiment" in low or "material" in low or "setup" in low or "dataset" in low or "implementation" in low:
        return IEEESectionRole.EXPERIMENTAL_SETUP
    if "result" in low or "discussion" in low or "evaluation" in low or "performance" in low:
        return IEEESectionRole.RESULTS_DISCUSSION
    if "conclusion" in low or "future" in low:
        return IEEESectionRole.CONCLUSION
    if "acknowledg" in low:
        return IEEESectionRole.ACKNOWLEDGMENT
    if "reference" in low or "bibliograph" in low:
        return IEEESectionRole.REFERENCES
    if "appendix" in low:
        return IEEESectionRole.APPENDIX
    return IEEESectionRole.INTRODUCTION


def _parse_run_props(r_el: etree._Element) -> dict:
    props = {
        "bold": False,
        "italic": False,
        "underline": False,
        "code": False,
        "superscript": False,
        "subscript": False,
    }
    rpr = r_el.find(_wtag("rPr"))
    if rpr is None:
        return props
    b = rpr.find(_wtag("b"))
    if b is not None and b.get(_wtag("val"), "1") not in ("0", "false"):
        props["bold"] = True
    i = rpr.find(_wtag("i"))
    if i is not None and i.get(_wtag("val"), "1") not in ("0", "false"):
        props["italic"] = True
    u = rpr.find(_wtag("u"))
    if u is not None and u.get(_wtag("val"), "single") != "none":
        props["underline"] = True
    va = rpr.find(_wtag("vertAlign"))
    if va is not None:
        val = va.get(_wtag("val"), "")
        if val == "superscript":
            props["superscript"] = True
        elif val == "subscript":
            props["subscript"] = True
    fonts = rpr.find(_wtag("rFonts"))
    if fonts is not None:
        fname = (fonts.get(_wtag("ascii")) or fonts.get(_wtag("hAnsi")) or "").lower()
        if any(mono in fname for mono in ("consolas", "courier", "monospace", "fira code")):
            props["code"] = True
    return props


def _extract_citation_keys_from_text(text: str) -> list[str]:
    keys: list[str] = []
    for m in CITE_BRACKET_RE.finditer(text):
        inner = m.group(1)
        for part in inner.split(","):
            part = part.strip()
            if "-" in part or "–" in part:
                bounds = re.split(r"[-–]", part)
                if len(bounds) == 2 and bounds[0].strip().isdigit() and bounds[1].strip().isdigit():
                    start, end = int(bounds[0].strip()), int(bounds[1].strip())
                    for num in range(start, min(end + 1, start + 50)):
                        keys.append(f"ref_{num}")
            elif part.isdigit():
                keys.append(f"ref_{int(part)}")
    return keys


class DocxParser:
    """Extracts complete structure, formatting, math, tables, images, and references from .docx."""

    def __init__(self, assets_dir: Optional[str | Path] = None) -> None:
        self.assets_dir = Path(assets_dir) if assets_dir else None

    def parse(self, docx_path: str | Path) -> ResearchPaperIR:
        """Parse a .docx file into a ResearchPaperIR."""
        path = validate_input_file(docx_path, [".docx"])
        _check_docx_integrity(path)

        try:
            doc = Document(str(path))
        except PackageNotFoundError as exc:
            raise CorruptedDocumentError(f"Invalid DOCX package '{path.name}': {exc}") from exc
        except Exception as exc:
            raise CorruptedDocumentError(f"Failed to load DOCX '{path.name}': {exc}") from exc

        footnotes_map = _extract_footnotes(path)
        image_extractor = ImageExtractor(assets_dir=self.assets_dir)

        ir = ResearchPaperIR(
            source_format="docx",
            source_path=str(path),
            footnotes=list(footnotes_map.values()),
            metadata={
                "core_title": doc.core_properties.title or "",
                "core_author": doc.core_properties.author or "",
                "core_keywords": doc.core_properties.keywords or "",
                "core_subject": doc.core_properties.subject or "",
            },
        )
        if doc.core_properties.title:
            ir.title = doc.core_properties.title.strip()
        if doc.core_properties.author:
            for auth_name in re.split(r"[;,]", doc.core_properties.author):
                cleaned_auth = auth_name.strip()
                if cleaned_auth and cleaned_auth.lower() not in IGNORED_TOOL_AUTHORS:
                    ir.authors.append(AuthorInfo(name=cleaned_auth))

        raw_blocks: list[ContentBlock] = []
        block_counter = 0
        eq_counter = 0
        fig_counter = 0
        tbl_counter = 0

        body = doc.element.body
        for child in body:
            tag = _local(child.tag)

            if tag == "p":
                para = Paragraph(child, doc)
                style_name = ((para.style.name if para.style else "") or "").lower()
                heading_lvl = _detect_heading_level(para)
                is_list, is_ordered = _is_list_paragraph(para)

                # Inspect paragraph XML children for runs, hyperlinks, math, drawings, footnotes
                runs: list[InlineRun] = []
                para_text_parts: list[str] = []
                extracted_images: list[ImageAsset] = []
                display_equations: list[EquationBlock] = []

                for p_child in child:
                    ctag = _local(p_child.tag)

                    if ctag == "r":
                        # Check for drawings / images inside run
                        for blip in p_child.iter(_atag("blip")):
                            rel_id = blip.get(_rtag("embed"))
                            if rel_id:
                                asset = image_extractor.extract_from_docx_rel(doc, rel_id)
                                if asset:
                                    extracted_images.append(asset)
                        for imdata in p_child.iter(f"{{{V_NS}}}imagedata"):
                            rel_id = imdata.get(_rtag("id"))
                            if rel_id:
                                asset = image_extractor.extract_from_docx_rel(doc, rel_id)
                                if asset:
                                    extracted_images.append(asset)

                        # Check footnote references
                        fn_ref = p_child.find(_wtag("footnoteReference"))
                        if fn_ref is not None:
                            fn_id = fn_ref.get(_wtag("id"), "")
                            if fn_id in footnotes_map:
                                fn = footnotes_map[fn_id]
                                runs.append(InlineRun(text=f"[^{fn.number}]", footnote_id=fn_id, superscript=True))
                                para_text_parts.append(f"[^{fn.number}]")
                            continue

                        run_pieces: list[str] = []
                        for r_node in p_child:
                            rtag = _local(r_node.tag)
                            if rtag == "t":
                                run_pieces.append(r_node.text or "")
                            elif rtag in ("br", "cr"):
                                run_pieces.append("\n")
                            elif rtag == "tab":
                                run_pieces.append("\t")
                        t_text = "".join(run_pieces)
                        if t_text:
                            props = _parse_run_props(p_child)
                            cites = _extract_citation_keys_from_text(t_text)
                            runs.append(InlineRun(text=t_text, citation_keys=cites, **props))
                            para_text_parts.append(t_text)

                    elif ctag == "hyperlink":
                        rel_id = p_child.get(_rtag("id"))
                        url = None
                        if rel_id and rel_id in doc.part.rels:
                            url = doc.part.rels[rel_id].target_ref
                        link_text = "".join(t.text or "" for t in p_child.iter(_wtag("t")))
                        if link_text:
                            runs.append(InlineRun(text=link_text, hyperlink_url=url))
                            para_text_parts.append(link_text)

                    elif ctag == "oMath":
                        eq_counter += 1
                        eq = extract_equation_from_omml(
                            p_child, eq_id=f"eq_{eq_counter:03d}", is_display=False, number=None
                        )
                        ir.equations.append(eq)
                        runs.append(InlineRun(text=f"${eq.latex}$", inline_math_latex=eq.latex))
                        para_text_parts.append(f"${eq.latex}$")

                    elif ctag == "oMathPara":
                        eq_counter += 1
                        eq = extract_equation_from_omml(
                            p_child, eq_id=f"eq_{eq_counter:03d}", is_display=True, number=eq_counter
                        )
                        ir.equations.append(eq)
                        display_equations.append(eq)

                full_text = "".join(para_text_parts).strip()

                # Emit extracted images as figure blocks
                for asset in extracted_images:
                    block_counter += 1
                    fig_counter += 1
                    fig = FigureBlock(
                        fig_id=f"fig_{fig_counter:03d}",
                        label=f"fig:{fig_counter}",
                        caption="",
                        asset=asset,
                        number=fig_counter,
                    )
                    ir.figures.append(fig)
                    raw_blocks.append(
                        ContentBlock(
                            block_id=f"blk_{block_counter:04d}",
                            block_type="figure",
                            text=f"[Figure {fig_counter}]",
                            figure=fig,
                            source_index=block_counter,
                        )
                    )

                # Emit display equations as standalone equation blocks
                for eq in display_equations:
                    block_counter += 1
                    eq.label = eq.label or f"eq:{eq.number}"
                    raw_blocks.append(
                        ContentBlock(
                            block_id=f"blk_{block_counter:04d}",
                            block_type="equation",
                            text=eq.latex,
                            equation=eq,
                            source_index=block_counter,
                        )
                    )

                if not full_text or full_text == "[Author Names and Affiliations Not Provided]":
                    continue

                # Check if paragraph is a Figure or Table caption for adjacent block
                fig_cap_m = FIG_CAPTION_RE.match(full_text)
                if fig_cap_m and raw_blocks and raw_blocks[-1].block_type == "figure" and raw_blocks[-1].figure:
                    cap_body = fig_cap_m.group(2).strip() or full_text
                    raw_blocks[-1].figure.caption = cap_body
                    raw_blocks[-1].text = f"Fig. {raw_blocks[-1].figure.number}: {cap_body}"
                    continue

                tbl_cap_m = TABLE_CAPTION_RE.match(full_text)
                if tbl_cap_m:
                    # Could precede a table or follow a table; handle trailing caption
                    if raw_blocks and raw_blocks[-1].block_type == "table" and raw_blocks[-1].table and not raw_blocks[-1].table.caption:
                        cap_body = tbl_cap_m.group(2).strip() or full_text
                        raw_blocks[-1].table.caption = cap_body
                        raw_blocks[-1].text = f"Table {raw_blocks[-1].table.number}: {cap_body}"
                        continue

                block_counter += 1
                if style_name == "title":
                    ir.title = full_text
                    raw_blocks.append(
                        ContentBlock(
                            block_id=f"blk_{block_counter:04d}",
                            block_type="heading",
                            text=full_text,
                            runs=runs,
                            heading_level=0,
                            source_index=block_counter,
                        )
                    )
                elif heading_lvl > 0:
                    raw_blocks.append(
                        ContentBlock(
                            block_id=f"blk_{block_counter:04d}",
                            block_type="heading",
                            text=full_text,
                            runs=runs,
                            heading_level=heading_lvl,
                            source_index=block_counter,
                        )
                    )
                elif is_list:
                    raw_blocks.append(
                        ContentBlock(
                            block_id=f"blk_{block_counter:04d}",
                            block_type="list_item",
                            text=full_text,
                            runs=runs,
                            list_ordered=is_ordered,
                            source_index=block_counter,
                        )
                    )
                else:
                    # Check if a preceding paragraph was a Table caption waiting for a table
                    raw_blocks.append(
                        ContentBlock(
                            block_id=f"blk_{block_counter:04d}",
                            block_type="paragraph",
                            text=full_text,
                            runs=runs,
                            source_index=block_counter,
                        )
                    )

            elif tag == "tbl":
                tbl_pr = child.find(_wtag("tblPr"))
                tbl_desc = tbl_pr.find(_wtag("tblDescription")) if tbl_pr is not None else None
                if tbl_desc is not None and tbl_desc.get(_wtag("val")) == "paperforge-author-grid":
                    # Layout grid used for IEEE author columns, not a data table
                    continue

                tbl_counter += 1
                docx_tbl = DocxTable(child, doc)
                pending_caption = ""
                if raw_blocks and raw_blocks[-1].block_type == "paragraph":
                    m = TABLE_CAPTION_RE.match(raw_blocks[-1].text)
                    if m:
                        pending_caption = m.group(2).strip() or raw_blocks[-1].text
                        raw_blocks.pop()

                tbl_block = extract_docx_table(
                    docx_tbl,
                    table_id=f"tbl_{tbl_counter:03d}",
                    caption=pending_caption,
                    label=f"tab:{tbl_counter}",
                    number=tbl_counter,
                )
                ir.tables.append(tbl_block)
                block_counter += 1
                raw_blocks.append(
                    ContentBlock(
                        block_id=f"blk_{block_counter:04d}",
                        block_type="table",
                        text=f"Table {tbl_counter}: {pending_caption}".strip(": "),
                        table=tbl_block,
                        source_index=block_counter,
                    )
                )

        ir.raw_blocks = raw_blocks
        self._populate_sections_and_front_matter(ir)
        return ir

    def _populate_sections_and_front_matter(self, ir: ResearchPaperIR) -> None:
        """Organize raw_blocks into hierarchical PaperSections and extract abstract/keywords/references."""
        sections: list[PaperSection] = []
        current_sec: Optional[PaperSection] = None
        current_sub: Optional[PaperSection] = None
        sec_idx = 0
        in_references = False
        in_abstract = False
        ref_counter = 0

        # If first block is not a heading and title wasn't set by Title style, infer title from top short block if appropriate
        for i, blk in enumerate(ir.raw_blocks):
            if blk.block_type == "heading" and blk.heading_level == 0:
                ir.title = blk.text
                continue

            # Explicit Abstract / Index Terms inline detection
            low = blk.text.lower().strip()
            if blk.block_type == "paragraph" and re.match(r"^abstract\s*[:\-–—]", low):
                ir.abstract = re.sub(r"^abstract\s*[:\-–—]\s*", "", blk.text, flags=re.IGNORECASE).strip()
                continue
            if blk.block_type == "paragraph" and re.match(r"^(?:index terms|keywords)\s*[:\-–—]", low):
                kw_str = re.sub(r"^(?:index terms|keywords)\s*[:\-–—]\s*", "", blk.text, flags=re.IGNORECASE).strip()
                ir.keywords = [k.strip(" .;") for k in re.split(r"[,;]", kw_str) if k.strip(" .;")]
                continue

            if blk.block_type == "heading" and blk.heading_level >= 1:
                role = _map_heading_to_ieee_role(blk.text)
                if role == IEEESectionRole.ABSTRACT:
                    in_abstract = True
                    in_references = False
                    continue
                if role == IEEESectionRole.KEYWORDS:
                    in_abstract = False
                    in_references = False
                    # Next paragraph handles keywords; create temporary marker
                    sec_idx += 1
                    current_sec = PaperSection(
                        section_id=f"sec_{sec_idx:02d}",
                        title=blk.text,
                        ieee_role=role,
                        level=1,
                        source_headings=[blk.text],
                    )
                    sections.append(current_sec)
                    current_sub = None
                    continue
                if role == IEEESectionRole.REFERENCES:
                    in_references = True
                    in_abstract = False
                    continue

                in_abstract = False
                in_references = False

                if blk.heading_level == 1 or current_sec is None:
                    sec_idx += 1
                    current_sec = PaperSection(
                        section_id=f"sec_{sec_idx:02d}",
                        title=blk.text,
                        ieee_role=role,
                        level=1,
                        label=f"sec:{sec_idx}",
                        source_headings=[blk.text],
                    )
                    sections.append(current_sec)
                    current_sub = None
                else:
                    sub_idx = len(current_sec.subsections) + 1
                    current_sub = PaperSection(
                        section_id=f"{current_sec.section_id}_{sub_idx:02d}",
                        title=blk.text,
                        ieee_role=current_sec.ieee_role,
                        level=blk.heading_level,
                        label=f"sec:{sec_idx}_{sub_idx}",
                        source_headings=[blk.text],
                    )
                    current_sec.subsections.append(current_sub)
                continue

            if in_abstract and blk.block_type == "paragraph":
                ir.abstract = (ir.abstract + "\n\n" + blk.text).strip() if ir.abstract else blk.text
                continue

            if in_references and blk.block_type in ("paragraph", "list_item"):
                ref_counter += 1
                ir.bibliography.append(parse_raw_reference(blk.text, index=ref_counter))
                continue

            if current_sec is not None and current_sec.ieee_role == IEEESectionRole.KEYWORDS:
                ir.keywords.extend(
                    [k.strip(" .;") for k in re.split(r"[,;]", blk.text) if k.strip(" .;")]
                )
                sections.pop()
                current_sec = None
                continue

            if current_sub is not None:
                blk.source_heading = current_sub.title
                current_sub.blocks.append(blk)
            elif current_sec is not None:
                blk.source_heading = current_sec.title
                current_sec.blocks.append(blk)
            else:
                # Front-matter paragraphs before first heading: infer title only if short non-sentence line
                if (
                    i == 0
                    and (ir.title == "Untitled Research Document" or not ir.title)
                    and len(blk.text.split()) <= 18
                    and not blk.text.rstrip().endswith((".", "!", "?"))
                ):
                    ir.title = blk.text
                elif "@" in blk.text or re.search(r"\b(?:university|institute|department|college|lab)\b", low):
                    if not ir.authors:
                        ir.authors.append(AuthorInfo(name=blk.text.splitlines()[0], affiliation=blk.text))
                    else:
                        ir.authors[0].affiliation = (ir.authors[0].affiliation + " " + blk.text).strip()
                else:
                    # Put into an implicit Introduction/Unstructured section
                    sec_idx += 1
                    current_sec = PaperSection(
                        section_id=f"sec_{sec_idx:02d}",
                        title="Introduction",
                        ieee_role=IEEESectionRole.INTRODUCTION,
                        level=1,
                        blocks=[blk],
                    )
                    sections.append(current_sec)

        ir.sections = sections
