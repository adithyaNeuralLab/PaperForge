"""Direct LaTeX (.tex) to Microsoft Word (.docx) converter."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Optional

from paperforge.conversion.docx_generator import DocxGenerator
from paperforge.conversion.docx_to_latex import ConversionResult
from paperforge.extraction.latex_parser import LatexParser
from paperforge.utils.file_manager import ensure_dir, safe_output_path
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


class LatexToDocxConverter:
    """Converts a .tex research paper into an IEEE-formatted .docx document."""

    def __init__(self, prefer_pandoc: bool = False) -> None:
        self.prefer_pandoc = prefer_pandoc
        self.docx_generator = DocxGenerator()

    def convert(
        self,
        input_tex: str | Path,
        output_docx: str | Path,
        template_name: str = "ieee-conference",
        custom_template_path: Optional[str | Path] = None,
    ) -> ConversionResult:
        """Convert ``input_tex`` into a formatted Word document at ``output_docx``."""
        in_path = Path(input_tex)
        out_path = safe_output_path(output_docx, input_path=in_path)
        staging_assets = ensure_dir(out_path.parent / ".paperforge_assets")

        parser = LatexParser(assets_dir=staging_assets)
        ir = parser.parse(in_path)

        warnings = list(ir.conversion_warnings)
        for uc in ir.unsupported_constructs:
            warnings.append(f"Unsupported LaTeX command {uc.command}: {uc.fallback_applied}")

        if self.prefer_pandoc and shutil.which("pandoc"):
            try:
                subprocess.run(
                    ["pandoc", str(in_path), "-o", str(out_path)],
                    check=True,
                    capture_output=True,
                    text=True,
                    cwd=str(in_path.parent),
                )
                return ConversionResult(
                    output_path=out_path,
                    ir=ir,
                    generated_files={"docx": out_path},
                    warnings=warnings,
                    engine_used="pandoc",
                )
            except subprocess.SubprocessError as exc:
                logger.warning("Pandoc failed (%s); falling back to PaperForge native engine.", exc)

        generated_docx = self.docx_generator.generate(
            ir=ir,
            output_docx_path=out_path,
            template_name=template_name,
            custom_template_path=custom_template_path,
            source_input_path=in_path,
        )
        return ConversionResult(
            output_path=generated_docx,
            ir=ir,
            generated_files={"docx": generated_docx},
            warnings=warnings,
            engine_used="paperforge-native",
        )
