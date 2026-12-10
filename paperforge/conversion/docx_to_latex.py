"""Direct Word (.docx) to LaTeX (.tex) project converter."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from paperforge.conversion.latex_generator import LatexGenerator
from paperforge.extraction.docx_parser import DocxParser
from paperforge.models import ResearchPaperIR
from paperforge.utils.exceptions import ConversionError
from paperforge.utils.file_manager import ensure_dir, safe_output_path
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class ConversionResult:
    """Result returned by DOCX <-> LaTeX conversion."""

    output_path: Path
    ir: ResearchPaperIR
    generated_files: dict[str, Path] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    engine_used: str = "paperforge-native"


class DocxToLatexConverter:
    """Converts a .docx document into a compilable IEEE LaTeX project."""

    def __init__(self, prefer_pandoc: bool = False) -> None:
        self.prefer_pandoc = prefer_pandoc
        self.latex_generator = LatexGenerator()

    def convert(
        self,
        input_docx: str | Path,
        output_tex: str | Path,
        template_name: str = "ieee-conference",
        custom_template_path: Optional[str | Path] = None,
        use_bibtex: bool = True,
    ) -> ConversionResult:
        """Convert ``input_docx`` to a complete LaTeX project at ``output_tex``."""
        in_path = Path(input_docx)
        out_path = safe_output_path(output_tex, input_path=in_path)
        assets_dir = ensure_dir(out_path.parent / "assets")

        parser = DocxParser(assets_dir=assets_dir)
        ir = parser.parse(in_path)

        if self.prefer_pandoc and shutil.which("pandoc"):
            try:
                subprocess.run(
                    [
                        "pandoc",
                        str(in_path),
                        "-o",
                        str(out_path),
                        "--standalone",
                        f"--extract-media={out_path.parent}",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                return ConversionResult(
                    output_path=out_path,
                    ir=ir,
                    generated_files={"tex": out_path, "assets_dir": assets_dir},
                    warnings=list(ir.conversion_warnings),
                    engine_used="pandoc",
                )
            except subprocess.SubprocessError as exc:
                logger.warning("Pandoc conversion failed (%s); falling back to PaperForge native engine.", exc)

        generated = self.latex_generator.generate(
            ir=ir,
            output_tex_path=out_path,
            template_name=template_name,
            custom_template_path=custom_template_path,
            use_bibtex=use_bibtex,
            source_input_path=in_path,
        )
        return ConversionResult(
            output_path=generated["tex"],
            ir=ir,
            generated_files=generated,
            warnings=list(ir.conversion_warnings),
            engine_used="paperforge-native",
        )
