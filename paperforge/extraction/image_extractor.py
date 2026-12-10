"""Image extraction and asset management for DOCX and LaTeX documents."""

from __future__ import annotations

import mimetypes
from io import BytesIO
from pathlib import Path
from typing import Optional

from docx.document import Document as DocxDocument
from PIL import Image

from paperforge.models import ImageAsset
from paperforge.utils.file_manager import compute_sha256, ensure_dir
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


def _inspect_image_bytes(data: bytes) -> tuple[Optional[int], Optional[int], Optional[tuple[int, int]]]:
    try:
        with Image.open(BytesIO(data)) as img:
            w, h = img.size
            dpi_raw = img.info.get("dpi")
            dpi: Optional[tuple[int, int]] = None
            if isinstance(dpi_raw, (tuple, list)) and len(dpi_raw) >= 2:
                dpi = (int(round(dpi_raw[0])), int(round(dpi_raw[1])))
            return w, h, dpi
    except Exception:
        return None, None, None


class ImageExtractor:
    """Extracts embedded images from DOCX archives and resolves LaTeX figure paths."""

    def __init__(self, assets_dir: Optional[str | Path] = None) -> None:
        self.assets_dir = Path(assets_dir) if assets_dir else None
        self._hash_to_asset: dict[str, ImageAsset] = {}
        self._counter = 0

    def extract_from_docx_rel(
        self,
        doc: DocxDocument,
        rel_id: str,
        preferred_name: Optional[str] = None,
    ) -> Optional[ImageAsset]:
        """Extract an image referenced by relationship ID ``rel_id`` in a DOCX part."""
        part = doc.part
        if rel_id not in part.rels:
            return None
        rel = part.rels[rel_id]
        target_part = rel.target_part
        blob: bytes = target_part.blob
        digest = compute_sha256(blob)

        if digest in self._hash_to_asset:
            return self._hash_to_asset[digest]

        self._counter += 1
        orig_name = Path(getattr(target_part, "partname", f"image_{self._counter}.png")).name
        ext = Path(orig_name).suffix or ".png"
        filename = preferred_name or f"fig_{self._counter:03d}{ext}"
        mime_type = getattr(target_part, "content_type", None) or mimetypes.guess_type(filename)[0] or "image/png"

        w, h, dpi = _inspect_image_bytes(blob)
        extracted_path: Optional[str] = None
        if self.assets_dir is not None:
            ensure_dir(self.assets_dir)
            out_file = self.assets_dir / filename
            out_file.write_bytes(blob)
            extracted_path = str(out_file)

        asset = ImageAsset(
            asset_id=f"img_{self._counter:03d}",
            filename=filename,
            original_path=str(getattr(target_part, "partname", orig_name)),
            extracted_path=extracted_path,
            mime_type=mime_type,
            width_px=w,
            height_px=h,
            dpi=dpi,
            sha256=digest,
        )
        self._hash_to_asset[digest] = asset
        return asset

    def resolve_latex_image(
        self,
        raw_path: str,
        base_dir: Optional[Path] = None,
        convert_pdf_for_docx: bool = True,
    ) -> Optional[ImageAsset]:
        """Resolve an \\includegraphics path relative to LaTeX source directory."""
        candidates_exts = ["", ".png", ".jpg", ".jpeg", ".pdf", ".eps", ".bmp", ".tiff"]
        search_roots = [base_dir] if base_dir else [Path.cwd()]
        if base_dir:
            search_roots.extend([base_dir / "assets", base_dir / "figures", base_dir / "images"])

        found: Optional[Path] = None
        for root in search_roots:
            if root is None:
                continue
            for ext in candidates_exts:
                p = (root / f"{raw_path}{ext}").resolve()
                if p.exists() and p.is_file():
                    found = p
                    break
            if found:
                break

        self._counter += 1
        if found is None:
            # Return a metadata stub so figure structure & warning are preserved
            return ImageAsset(
                asset_id=f"img_{self._counter:03d}",
                filename=Path(raw_path).name or f"fig_{self._counter:03d}.png",
                original_path=raw_path,
                extracted_path=None,
            )

        data = found.read_bytes()
        digest = compute_sha256(data)
        target_file = found

        # If figure is PDF and we want DOCX embedding, render first page to PNG via PyMuPDF
        if found.suffix.lower() == ".pdf" and convert_pdf_for_docx and self.assets_dir is not None:
            try:
                import fitz  # PyMuPDF

                ensure_dir(self.assets_dir)
                pdf_doc = fitz.open(found)
                page = pdf_doc[0]
                pix = page.get_pixmap(dpi=200)
                png_name = found.stem + ".png"
                png_path = self.assets_dir / png_name
                pix.save(str(png_path))
                pdf_doc.close()
                target_file = png_path
                data = png_path.read_bytes()
            except Exception as exc:
                logger.warning("Failed to rasterize PDF figure %s: %s", found, exc)

        elif self.assets_dir is not None:
            ensure_dir(self.assets_dir)
            copied = self.assets_dir / found.name
            if copied.resolve() != found.resolve():
                copied.write_bytes(data)
            target_file = copied

        w, h, dpi = _inspect_image_bytes(data)
        mime_type = mimetypes.guess_type(target_file.name)[0] or "image/png"
        return ImageAsset(
            asset_id=f"img_{self._counter:03d}",
            filename=target_file.name,
            original_path=str(found),
            extracted_path=str(target_file),
            mime_type=mime_type,
            width_px=w,
            height_px=h,
            dpi=dpi,
            sha256=digest,
        )
