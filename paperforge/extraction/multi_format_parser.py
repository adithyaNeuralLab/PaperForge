"""Multi-format research document parser (PDF, DOCX, DOC, ODT, RTF, Markdown, HTML, TXT, LaTeX) and batch merger."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Iterable, Optional

from lxml import etree, html as lxml_html

from paperforge.extraction.docx_parser import DocxParser, _map_heading_to_ieee_role
from paperforge.extraction.latex_parser import LatexParser
from paperforge.extraction.reference_extractor import parse_raw_reference
from paperforge.models import (
    AuthorInfo,
    ContentBlock,
    EquationBlock,
    FigureBlock,
    IEEESectionRole,
    ImageAsset,
    InlineRun,
    OriginType,
    PaperSection,
    ProvenanceRecord,
    ResearchPaperIR,
    TableBlock,
    TableCell,
)
from paperforge.utils.exceptions import CorruptedDocumentError, UnsupportedFormatError
from paperforge.utils.file_manager import ensure_dir, validate_input_file
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


SUPPORTED_INPUT_EXTENSIONS = {
    ".docx", ".doc", ".pdf", ".odt", ".rtf", ".md", ".markdown", ".html", ".htm", ".txt", ".tex"
}


class MultiFormatParser:
    """Unified parser converting PDF, Word, ODT, RTF, Markdown, HTML, TXT, and LaTeX into ResearchPaperIR."""

    def __init__(self, assets_dir: Optional[str | Path] = None) -> None:
        self.assets_dir = Path(assets_dir) if assets_dir else None

    def parse(self, path: str | Path) -> ResearchPaperIR:
        """Parse any supported research document format into ResearchPaperIR."""
        file_path = validate_input_file(path, SUPPORTED_INPUT_EXTENSIONS)
        ext = file_path.suffix.lower()

        if ext == ".docx":
            ir = DocxParser(assets_dir=self.assets_dir).parse(file_path)
        elif ext == ".tex":
            ir = LatexParser(assets_dir=self.assets_dir).parse(file_path)
        elif ext == ".pdf":
            ir = self._parse_pdf(file_path)
        elif ext == ".odt":
            ir = self._parse_odt(file_path)
        elif ext == ".rtf":
            ir = self._parse_rtf(file_path)
        elif ext in (".md", ".markdown"):
            ir = self._parse_markdown(file_path)
        elif ext in (".html", ".htm"):
            ir = self._parse_html(file_path)
        elif ext == ".txt":
            ir = self._parse_txt(file_path)
        elif ext == ".doc":
            ir = self._parse_doc(file_path)
        else:
            raise UnsupportedFormatError(f"Unsupported format: {ext}")

        self._tag_extracted_provenance(ir, str(file_path))
        return ir

    def _tag_extracted_provenance(self, ir: ResearchPaperIR, source_file: str) -> None:
        for blk in ir.raw_blocks:
            if blk.provenance is None:
                blk.provenance = ProvenanceRecord(
                    item_id=blk.block_id,
                    item_kind="heading" if blk.block_type == "heading" else (
                        blk.block_type if blk.block_type in ("equation", "figure", "table") else "paragraph"
                    ),
                    origin=OriginType.EXTRACTED,
                    source_file=source_file,
                    source_block_id=blk.block_id,
                    tool_or_model=f"parser:{ir.source_format}",
                )

    def _parse_pdf(self, path: Path) -> ResearchPaperIR:
        """Layout-aware PDF extraction using PyMuPDF (multi-column sorting, header/footer removal, OCR hook)."""
        import pymupdf

        try:
            doc = pymupdf.open(str(path))
        except Exception as exc:
            raise CorruptedDocumentError(f"Failed to open PDF '{path.name}': {exc}") from exc

        ir = ResearchPaperIR(source_format="pdf", source_path=str(path))
        page_texts_top_bottom: list[tuple[str, str]] = []
        raw_page_blocks: list[list[tuple[float, float, str]]] = []
        scanned_pages: list[int] = []

        # Pass 1: collect text blocks and detect repeated page headers/footers & scanned pages
        for pno in range(len(doc)):
            page = doc[pno]
            page_w = page.rect.width
            page_h = page.rect.height
            blocks = page.get_text("blocks")  # (x0, y0, x1, y1, text, block_no, block_type)
            text_blocks = [b for b in blocks if len(b) >= 7 and b[6] == 0 and str(b[4]).strip()]

            if not text_blocks:
                # Scanned PDF page — attempt OCR if pytesseract is available
                ocr_txt = self._ocr_pdf_page(page)
                if ocr_txt:
                    raw_page_blocks.append([(0.0, 0.0, ocr_txt)])
                else:
                    scanned_pages.append(pno + 1)
                    raw_page_blocks.append([])
                continue

            # Detect multi-column layout: left half vs right half
            mid_x = page_w / 2.0
            left_col: list[tuple[float, float, str]] = []
            right_col: list[tuple[float, float, str]] = []
            full_span: list[tuple[float, float, str]] = []

            for x0, y0, x1, y1, txt, *_ in text_blocks:
                cleaned = re.sub(r"\s+", " ", str(txt)).strip()
                if not cleaned:
                    continue
                # Filter standalone page numbers at top or bottom 8% of page
                if (y0 < page_h * 0.08 or y1 > page_h * 0.92) and re.fullmatch(r"(?:page\s*)?\d{1,4}", cleaned, re.I):
                    continue
                if x0 < mid_x - 15 and x1 > mid_x + 15:
                    full_span.append((y0, x0, cleaned))
                elif x1 <= mid_x + 25:
                    left_col.append((y0, x0, cleaned))
                else:
                    right_col.append((y0, x0, cleaned))

            ordered = sorted(full_span) + sorted(left_col) + sorted(right_col)
            if ordered:
                page_texts_top_bottom.append((ordered[0][2], ordered[-1][2]))
            raw_page_blocks.append(ordered)

            # Extract embedded PDF images if assets_dir configured
            if self.assets_dir is not None:
                ensure_dir(self.assets_dir)
                for img_idx, img_info in enumerate(page.get_images(full=True), start=1):
                    xref = img_info[0]
                    try:
                        pix = doc.extract_image(xref)
                        ext = pix.get("ext", "png")
                        fname = f"pdf_p{pno+1}_img{img_idx}.{ext}"
                        out_img = self.assets_dir / fname
                        out_img.write_bytes(pix["image"])
                        fig_n = len(ir.figures) + 1
                        ir.figures.append(
                            FigureBlock(
                                fig_id=f"fig_{fig_n:03d}",
                                label=f"fig:{fig_n}",
                                number=fig_n,
                                asset=ImageAsset(
                                    asset_id=f"img_{fig_n:03d}",
                                    filename=fname,
                                    extracted_path=str(out_img),
                                    width_px=pix.get("width"),
                                    height_px=pix.get("height"),
                                ),
                            )
                        )
                    except Exception:
                        pass

        doc.close()

        if scanned_pages:
            ir.conversion_warnings.append(
                f"Scanned/image-only PDF pages detected ({scanned_pages}); install pytesseract + Tesseract for OCR extraction."
            )

        # Filter repeated headers/footers appearing on >= 2 pages
        top_counts = Counter(t for t, _ in page_texts_top_bottom)
        bot_counts = Counter(b for _, b in page_texts_top_bottom)
        repeated = {txt for txt, cnt in (top_counts + bot_counts).items() if cnt >= 2 and len(txt) < 120}

        lines_blocks: list[ContentBlock] = []
        blk_idx = 0
        for page_items in raw_page_blocks:
            for _, _, txt in page_items:
                if txt in repeated:
                    continue
                blk_idx += 1
                is_h = bool(
                    len(txt.split()) <= 10
                    and (
                        re.match(r"^(?:[IVXLCDM]+\.|[0-9]+(?:\.[0-9]+)*\.?)\s+[A-Z]", txt)
                        or txt.lower() in ("abstract", "introduction", "related work", "methodology", "results", "conclusion", "references")
                    )
                )
                lines_blocks.append(
                    ContentBlock(
                        block_id=f"blk_{blk_idx:04d}",
                        block_type="heading" if is_h else "paragraph",
                        text=txt,
                        heading_level=1 if is_h else 0,
                        source_index=blk_idx,
                    )
                )

        if lines_blocks and lines_blocks[0].block_type == "paragraph" and len(lines_blocks[0].text.split()) <= 20:
            ir.title = lines_blocks[0].text

        ir.raw_blocks = lines_blocks
        self._build_sections_from_raw_blocks(ir)
        return ir

    def _ocr_pdf_page(self, page) -> str:
        try:
            import pytesseract  # type: ignore
            from PIL import Image
            from io import BytesIO

            pix = page.get_pixmap(dpi=220)
            img = Image.open(BytesIO(pix.tobytes("png")))
            return pytesseract.image_to_string(img).strip()
        except Exception:
            return ""

    def _parse_odt(self, path: Path) -> ResearchPaperIR:
        """Parse OpenDocument Text (.odt) XML directly."""
        if not zipfile.is_zipfile(path):
            raise CorruptedDocumentError(f"Invalid ODT archive: {path.name}")
        with zipfile.ZipFile(path, "r") as zf:
            if "content.xml" not in zf.namelist():
                raise CorruptedDocumentError(f"ODT archive '{path.name}' missing content.xml")
            root = etree.fromstring(zf.read("content.xml"))

        TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
        ir = ResearchPaperIR(source_format="odt", source_path=str(path))
        raw_blocks: list[ContentBlock] = []
        idx = 0
        for el in root.iter():
            tag = el.tag.split("}", 1)[-1]
            if tag in ("h", "p"):
                txt = "".join(el.itertext()).strip()
                if not txt:
                    continue
                idx += 1
                lvl = int(el.get(f"{{{TEXT_NS}}}outline-level", "1")) if tag == "h" else 0
                raw_blocks.append(
                    ContentBlock(
                        block_id=f"blk_{idx:04d}",
                        block_type="heading" if tag == "h" else "paragraph",
                        text=txt,
                        heading_level=lvl,
                        source_index=idx,
                    )
                )
        ir.raw_blocks = raw_blocks
        self._build_sections_from_raw_blocks(ir)
        return ir

    def _parse_rtf(self, path: Path) -> ResearchPaperIR:
        """Pure-Python RTF parser extracting clean paragraphs."""
        raw = path.read_text(encoding="latin-1", errors="replace")
        if not raw.lstrip().startswith("{\\rtf"):
            raise CorruptedDocumentError(f"Invalid RTF header in {path.name}")

        # Strip destination groups like {\fonttbl...}, {\colortbl...}, {\stylesheet...}
        cleaned = re.sub(r"\{\\(?:fonttbl|colortbl|stylesheet|info|pict|object)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "", raw)
        cleaned = cleaned.replace("\\par", "\n").replace("\\line", "\n")
        cleaned = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m.group(1)).decode("latin-1", errors="replace"), cleaned)
        cleaned = re.sub(r"\\[a-zA-Z]+-?\d*\s?", "", cleaned)
        cleaned = cleaned.replace("{", "").replace("}", "")

        ir = ResearchPaperIR(source_format="rtf", source_path=str(path))
        raw_blocks: list[ContentBlock] = []
        for idx, line in enumerate((l.strip() for l in cleaned.splitlines() if l.strip()), start=1):
            raw_blocks.append(
                ContentBlock(block_id=f"blk_{idx:04d}", block_type="paragraph", text=line, source_index=idx)
            )
        ir.raw_blocks = raw_blocks
        self._build_sections_from_raw_blocks(ir)
        return ir

    def _parse_markdown(self, path: Path) -> ResearchPaperIR:
        """Parse Markdown (.md) including headings, math blocks, pipe tables, lists, and images."""
        text = path.read_text(encoding="utf-8", errors="replace")
        ir = ResearchPaperIR(source_format="markdown", source_path=str(path))
        lines = text.splitlines()
        raw_blocks: list[ContentBlock] = []
        i = 0
        blk_idx = 0
        eq_idx = 0
        tbl_idx = 0

        while i < len(lines):
            line = lines[i].rstrip()
            if not line.strip():
                i += 1
                continue

            # Display math $$ ... $$
            if line.strip().startswith("$$"):
                math_lines = [line.strip()[2:]]
                if not (line.strip().endswith("$$") and len(line.strip()) > 4):
                    i += 1
                    while i < len(lines) and "$$" not in lines[i]:
                        math_lines.append(lines[i])
                        i += 1
                    if i < len(lines):
                        math_lines.append(lines[i].replace("$$", ""))
                else:
                    math_lines[0] = math_lines[0][:-2]
                latex_expr = "\n".join(math_lines).strip()
                eq_idx += 1
                blk_idx += 1
                eq = EquationBlock(eq_id=f"eq_{eq_idx:03d}", latex=latex_expr, is_display=True, number=eq_idx)
                ir.equations.append(eq)
                raw_blocks.append(
                    ContentBlock(block_id=f"blk_{blk_idx:04d}", block_type="equation", text=latex_expr, equation=eq, source_index=blk_idx)
                )
                i += 1
                continue

            # Markdown heading
            hm = re.match(r"^(#{1,4})\s+(.+)$", line)
            if hm:
                lvl = len(hm.group(1))
                title = hm.group(2).strip()
                if lvl == 1 and ir.title == "Untitled Research Document":
                    ir.title = title
                else:
                    blk_idx += 1
                    raw_blocks.append(
                        ContentBlock(block_id=f"blk_{blk_idx:04d}", block_type="heading", text=title, heading_level=lvl, source_index=blk_idx)
                    )
                i += 1
                continue

            # Pipe table
            if "|" in line and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", lines[i + 1]):
                tbl_lines = [line]
                i += 2  # skip separator row
                while i < len(lines) and "|" in lines[i]:
                    tbl_lines.append(lines[i])
                    i += 1
                tbl_idx += 1
                blk_idx += 1
                rows: list[list[TableCell]] = []
                for r_i, tl in enumerate(tbl_lines):
                    cells = [c.strip() for c in tl.strip().strip("|").split("|")]
                    rows.append([TableCell(text=c, is_header=(r_i == 0)) for c in cells])
                tbl = TableBlock(
                    table_id=f"tbl_{tbl_idx:03d}",
                    label=f"tab:{tbl_idx}",
                    rows=rows,
                    num_cols=max((len(r) for r in rows), default=0),
                    number=tbl_idx,
                )
                ir.tables.append(tbl)
                raw_blocks.append(
                    ContentBlock(block_id=f"blk_{blk_idx:04d}", block_type="table", text=f"Table {tbl_idx}", table=tbl, source_index=blk_idx)
                )
                continue

            # List item
            lm = re.match(r"^\s*(?:[-*+]|\d+\.)\s+(.+)$", line)
            if lm:
                blk_idx += 1
                is_ord = bool(re.match(r"^\s*\d+\.", line))
                raw_blocks.append(
                    ContentBlock(block_id=f"blk_{blk_idx:04d}", block_type="list_item", text=lm.group(1).strip(), list_ordered=is_ord, source_index=blk_idx)
                )
                i += 1
                continue

            # Paragraph accumulation
            para_lines = [line.strip()]
            i += 1
            while i < len(lines) and lines[i].strip() and not lines[i].lstrip().startswith(("#", "$$", "- ", "* ", "> ")):
                para_lines.append(lines[i].strip())
                i += 1
            blk_idx += 1
            raw_blocks.append(
                ContentBlock(block_id=f"blk_{blk_idx:04d}", block_type="paragraph", text=" ".join(para_lines), source_index=blk_idx)
            )

        ir.raw_blocks = raw_blocks
        self._build_sections_from_raw_blocks(ir)
        return ir

    def _parse_html(self, path: Path) -> ResearchPaperIR:
        """Parse HTML document into ResearchPaperIR."""
        doc = lxml_html.fromstring(path.read_text(encoding="utf-8", errors="replace"))
        ir = ResearchPaperIR(source_format="html", source_path=str(path))
        title_el = doc.find(".//title")
        if title_el is not None and title_el.text:
            ir.title = title_el.text.strip()

        raw_blocks: list[ContentBlock] = []
        idx = 0
        for el in doc.xpath("//h1|//h2|//h3|//h4|//p|//li|//pre"):
            txt = re.sub(r"\s+", " ", "".join(el.itertext())).strip()
            if not txt:
                continue
            idx += 1
            tag = el.tag.lower()
            if tag.startswith("h"):
                lvl = int(tag[1])
                raw_blocks.append(ContentBlock(block_id=f"blk_{idx:04d}", block_type="heading", text=txt, heading_level=lvl, source_index=idx))
            elif tag == "li":
                raw_blocks.append(ContentBlock(block_id=f"blk_{idx:04d}", block_type="list_item", text=txt, source_index=idx))
            elif tag == "pre":
                raw_blocks.append(ContentBlock(block_id=f"blk_{idx:04d}", block_type="code", text=txt, source_index=idx))
            else:
                raw_blocks.append(ContentBlock(block_id=f"blk_{idx:04d}", block_type="paragraph", text=txt, source_index=idx))
        ir.raw_blocks = raw_blocks
        self._build_sections_from_raw_blocks(ir)
        return ir

    def _parse_txt(self, path: Path) -> ResearchPaperIR:
        """Parse plain-text document split by blank lines."""
        content = path.read_text(encoding="utf-8", errors="replace")
        ir = ResearchPaperIR(source_format="text", source_path=str(path))
        raw_blocks: list[ContentBlock] = []
        for idx, chunk in enumerate((c.strip() for c in re.split(r"\n\s*\n", content) if c.strip()), start=1):
            clean = re.sub(r"\s+", " ", chunk)
            raw_blocks.append(
                ContentBlock(block_id=f"blk_{idx:04d}", block_type="paragraph", text=clean, source_index=idx)
            )
        ir.raw_blocks = raw_blocks
        self._build_sections_from_raw_blocks(ir)
        return ir

    def _parse_doc(self, path: Path) -> ResearchPaperIR:
        """Parse legacy binary .doc via LibreOffice soffice if available, else printable text fallback."""
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice:
            with tempfile.TemporaryDirectory() as td:
                subprocess.run(
                    [soffice, "--headless", "--convert-to", "docx", str(path), "--outdir", td],
                    check=True,
                    capture_output=True,
                    timeout=60,
                )
                converted = Path(td) / (path.stem + ".docx")
                if converted.exists():
                    ir = DocxParser(assets_dir=self.assets_dir).parse(converted)
                    ir.source_format = "doc"
                    ir.source_path = str(path)
                    return ir

        # Fallback: extract ASCII/UTF-16LE readable paragraphs from binary .doc
        raw_bytes = path.read_bytes()
        strings = re.findall(rb"[A-Za-z0-9 ,.;:()\[\]\-/'\"%]{25,}", raw_bytes)
        ir = ResearchPaperIR(source_format="doc", source_path=str(path))
        ir.conversion_warnings.append(
            "Legacy .doc parsed with binary text fallback; install LibreOffice (soffice) for full .doc fidelity."
        )
        ir.raw_blocks = [
            ContentBlock(
                block_id=f"blk_{i:04d}",
                block_type="paragraph",
                text=s.decode("latin-1", errors="ignore").strip(),
                source_index=i,
            )
            for i, s in enumerate(strings, start=1)
        ]
        self._build_sections_from_raw_blocks(ir)
        return ir

    def _build_sections_from_raw_blocks(self, ir: ResearchPaperIR) -> None:
        sections: list[PaperSection] = []
        current_sec: Optional[PaperSection] = None
        sec_idx = 0
        ref_idx = 0
        in_refs = False
        for blk in ir.raw_blocks:
            if blk.block_type == "heading":
                role = _map_heading_to_ieee_role(blk.text)
                if role == IEEESectionRole.REFERENCES:
                    in_refs = True
                    continue
                in_refs = False
                sec_idx += 1
                current_sec = PaperSection(
                    section_id=f"sec_{sec_idx:02d}",
                    title=blk.text,
                    ieee_role=role,
                    level=max(1, blk.heading_level),
                    source_headings=[blk.text],
                )
                sections.append(current_sec)
            elif in_refs:
                ref_idx += 1
                ir.bibliography.append(parse_raw_reference(blk.text, index=ref_idx))
            else:
                if current_sec is None:
                    sec_idx += 1
                    current_sec = PaperSection(
                        section_id=f"sec_{sec_idx:02d}",
                        title="Introduction",
                        ieee_role=IEEESectionRole.INTRODUCTION,
                        level=1,
                    )
                    sections.append(current_sec)
                blk.source_heading = current_sec.title
                current_sec.blocks.append(blk)
        ir.sections = sections

    def batch_parse(self, paths: Iterable[str | Path]) -> list[ResearchPaperIR]:
        """Parse multiple research documents into a list of ResearchPaperIRs."""
        return [self.parse(p) for p in paths]


def merge_documents(
    irs: list[ResearchPaperIR],
    merged_title: Optional[str] = None,
) -> ResearchPaperIR:
    """Merge multiple ResearchPaperIR documents while preserving block/citation provenance."""
    if not irs:
        return ResearchPaperIR(title=merged_title or "Merged Research Document")

    merged = ResearchPaperIR(
        title=merged_title or irs[0].title,
        source_format="ir",
        metadata={"merged_sources": [ir.source_path or ir.title for ir in irs]},
    )

    seen_authors: set[str] = set()
    seen_kw: set[str] = set()
    seen_bib_keys: set[str] = set()
    blk_offset = 0

    for doc_idx, src in enumerate(irs, start=1):
        for a in src.authors:
            if a.name.lower() not in seen_authors:
                seen_authors.add(a.name.lower())
                merged.authors.append(a)
        for kw in src.keywords:
            if kw.lower() not in seen_kw:
                seen_kw.add(kw.lower())
                merged.keywords.append(kw)
        if not merged.abstract and src.abstract:
            merged.abstract = src.abstract
        for eq in src.equations:
            merged.equations.append(eq)
        for fig in src.figures:
            merged.figures.append(fig)
        for tbl in src.tables:
            merged.tables.append(tbl)
        for bib in src.bibliography:
            key = bib.key if bib.key not in seen_bib_keys else f"{bib.key}_d{doc_idx}"
            seen_bib_keys.add(key)
            copy_bib = bib.model_copy(update={"key": key, "number": len(merged.bibliography) + 1})
            merged.bibliography.append(copy_bib)
        for blk in src.raw_blocks:
            blk_offset += 1
            copied = blk.model_copy(
                update={
                    "block_id": f"blk_{blk_offset:04d}",
                    "source_index": blk_offset,
                    "provenance_note": f"Merged from doc {doc_idx} ({Path(src.source_path).name if src.source_path else src.title})",
                }
            )
            merged.raw_blocks.append(copied)
        merged.provenance_log.extend(src.provenance_log)

    MultiFormatParser()._build_sections_from_raw_blocks(merged)
    return merged
