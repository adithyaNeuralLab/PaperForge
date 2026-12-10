"""Deterministic IEEE-compatible LaTeX project generator (.tex, .bib, assets/)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Optional

from jinja2 import Environment, FileSystemLoader

from paperforge.conversion.latex_intelligence import LatexIntelligenceEngine
from paperforge.extraction.reference_extractor import entry_to_bibtex, format_ieee_reference
from paperforge.extraction.table_extractor import escape_latex_text, table_to_latex
from paperforge.formatting.style_manager import StyleManager, TemplateSpec
from paperforge.models import (
    AuthorInfo,
    ContentBlock,
    InlineRun,
    PaperSection,
    ResearchPaperIR,
)
from paperforge.utils.file_manager import ensure_dir, safe_output_path
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "assets" / "templates"


def _render_runs_to_latex(runs: list[InlineRun], bib_keys_by_num: dict[int, str]) -> str:
    """Render InlineRun sequence into clean LaTeX inline markup."""
    if not runs:
        return ""
    parts: list[str] = []
    for run in runs:
        if run.inline_math_latex is not None:
            parts.append(f"${run.inline_math_latex}$")
            continue
        if run.citation_keys:
            resolved_keys: list[str] = []
            for k in run.citation_keys:
                if k.startswith("ref_") and k[4:].isdigit():
                    num = int(k[4:])
                    resolved_keys.append(bib_keys_by_num.get(num, k))
                else:
                    resolved_keys.append(k)
            parts.append(rf"\cite{{{', '.join(resolved_keys)}}}")
            continue
        if run.ref_label:
            parts.append(rf"\ref{{{run.ref_label}}}")
            continue

        txt = escape_latex_text(run.text)
        if not txt:
            continue
        if run.hyperlink_url:
            url_esc = run.hyperlink_url.replace("%", r"\%").replace("#", r"\#")
            txt = rf"\href{{{url_esc}}}{{{txt}}}"
        if run.code:
            txt = rf"\texttt{{{txt}}}"
        if run.bold:
            txt = rf"\textbf{{{txt}}}"
        if run.italic:
            txt = rf"\textit{{{txt}}}"
        if run.underline:
            txt = rf"\underline{{{txt}}}"
        if run.superscript:
            txt = rf"\textsuperscript{{{txt}}}"
        if run.subscript:
            txt = rf"\textsubscript{{{txt}}}"
        parts.append(txt)

    rendered = "".join(parts)
    rendered = re.sub(r"[ \t]+", " ", rendered)
    return rendered


def _render_plain_with_inline_math(text: str, bib_keys_by_num: dict[int, str]) -> str:
    """Fallback renderer when a block has plain text (possibly with $math$ and [1] citations)."""
    if not text:
        return ""
    # Preserve $...$ segments untouched while escaping prose around them
    tokens = re.split(r"(\$[^$]+\$)", text)
    out: list[str] = []
    for tok in tokens:
        if tok.startswith("$") and tok.endswith("$") and len(tok) >= 2:
            out.append(tok)
        else:
            esc = escape_latex_text(tok)
            # Replace [1] or [1, 2] citation brackets if matching bibliography keys exist
            if bib_keys_by_num:
                def _cite_repl(m: re.Match) -> str:
                    nums = [n.strip() for n in m.group(1).split(",") if n.strip().isdigit()]
                    keys = [bib_keys_by_num.get(int(n), f"ref_{n}") for n in nums]
                    return rf"\cite{{{', '.join(keys)}}}" if keys else m.group(0)
                esc = re.sub(r"\[(\d+(?:\s*,\s*\d+)*)\]", _cite_repl, esc)
            out.append(esc)
    return "".join(out)


def _format_authors_ieee(authors: list[AuthorInfo]) -> str:
    if not authors:
        return ""
    blocks: list[str] = []
    for a in authors:
        name = escape_latex_text(a.name)
        aff_parts = [p for p in (a.department, a.organization, a.city, a.country) if p]
        if not aff_parts and a.affiliation:
            aff_parts = [a.affiliation]
        if a.email:
            aff_parts.append(a.email)
        aff_lines = r" \\ ".join(escape_latex_text(p) for p in aff_parts) if aff_parts else ""
        if aff_lines:
            blocks.append(rf"\IEEEauthorblockN{{{name}}}" + "\n" + rf"\IEEEauthorblockA{{{aff_lines}}}")
        else:
            blocks.append(rf"\IEEEauthorblockN{{{name}}}")
    return "\n\\and\n".join(blocks)


class LatexGenerator:
    """Generates a clean, modular, compilable IEEE LaTeX project from ResearchPaperIR."""

    def __init__(self, style_manager: Optional[StyleManager] = None) -> None:
        self.style_manager = style_manager or StyleManager()
        self.jinja_env = Environment(
            loader=FileSystemLoader(str(TEMPLATES_DIR)),
            autoescape=False,
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def generate(
        self,
        ir: ResearchPaperIR,
        output_tex_path: str | Path,
        template_name: str = "ieee-conference",
        custom_template_path: Optional[str | Path] = None,
        use_bibtex: bool = True,
        source_input_path: Optional[str | Path] = None,
    ) -> dict[str, Path]:
        """Generate .tex file, optional .bib file, and assets/ directory.

        Returns a dict mapping artifact roles ('tex', 'bib', 'assets_dir') to Paths.
        """
        spec: TemplateSpec = self.style_manager.get(template_name, custom_path=custom_template_path)
        tex_path = safe_output_path(output_tex_path, input_path=source_input_path)
        project_dir = tex_path.parent
        assets_dir = ensure_dir(project_dir / "assets")

        # Map bibliography numbers to keys
        bib_keys_by_num: dict[int, str] = {}
        for idx, entry in enumerate(ir.bibliography, start=1):
            num = entry.number or idx
            bib_keys_by_num[num] = entry.key

        # Copy figure image assets into project assets/
        fig_asset_relpaths: dict[str, str] = {}
        for fig in ir.figures:
            if fig.asset and fig.asset.extracted_path:
                src = Path(fig.asset.extracted_path)
                if src.exists():
                    dst = assets_dir / src.name
                    if src.resolve() != dst.resolve():
                        shutil.copy2(src, dst)
                    fig_asset_relpaths[fig.fig_id] = f"assets/{dst.name}"
            elif fig.asset and fig.asset.original_path and Path(fig.asset.original_path).exists():
                src = Path(fig.asset.original_path)
                dst = assets_dir / src.name
                if src.resolve() != dst.resolve():
                    shutil.copy2(src, dst)
                fig_asset_relpaths[fig.fig_id] = f"assets/{dst.name}"

        body_tex = self._render_sections(ir.sections, bib_keys_by_num, fig_asset_relpaths, spec)

        # Render bibliography
        bib_path: Optional[Path] = None
        bib_stem = ""
        bibitems_tex = ""
        if ir.bibliography:
            if use_bibtex:
                bib_stem = "references"
                bib_path = project_dir / f"{bib_stem}.bib"
                bib_content = "\n\n".join(entry_to_bibtex(e) for e in ir.bibliography) + "\n"
                bib_path.write_text(bib_content, encoding="utf-8")
            else:
                bib_lines = [
                    rf"\bibitem{{{e.key}}} {escape_latex_text(format_ieee_reference(e))}"
                    for e in ir.bibliography
                ]
                bibitems_tex = "\n".join(bib_lines)

        template_file = "ieee_paper.tex.j2" if spec.latex_document_class == "IEEEtran" else "publisher_paper.tex.j2"
        template = self.jinja_env.get_template(template_file)

        # Format authors cleanly per documentclass
        if spec.latex_document_class == "IEEEtran":
            authors_tex = _format_authors_ieee(ir.authors)
        elif spec.latex_document_class == "acmart":
            authors_tex = "\n".join(
                rf"\author{{{escape_latex_text(a.name)}}}"
                + (rf"\affiliation{{\institution{{{escape_latex_text(a.affiliation or a.organization)}}}}}" if (a.affiliation or a.organization) else "")
                for a in ir.authors
            )
        elif spec.latex_document_class == "elsarticle":
            authors_tex = "\n".join(
                rf"\author{{{escape_latex_text(a.name)}}}"
                + (rf"\address{{{escape_latex_text(a.affiliation or a.organization)}}}" if (a.affiliation or a.organization) else "")
                for a in ir.authors
            )
        else:
            authors_tex = r" \and ".join(
                escape_latex_text(a.name + (f" ({a.affiliation})" if a.affiliation else ""))
                for a in ir.authors
            )

        needed_pkgs, _ = LatexIntelligenceEngine().analyze_dependencies(body_tex)
        base_pkgs = [
            r"\usepackage{amsmath,amssymb,amsfonts}",
            r"\usepackage{graphicx}",
            r"\usepackage{booktabs}",
            r"\usepackage{multirow}",
            r"\usepackage[hidelinks]{hyperref}",
        ]
        all_pkgs = list(dict.fromkeys(base_pkgs + needed_pkgs))

        bib_style_map = {"elsarticle": "elsarticle-num", "acmart": "ACM-Reference-Format", "llncs": "splncs04"}
        rendered_tex = template.render(
            class_options=",".join(spec.latex_class_options),
            document_class=spec.latex_document_class,
            template_name=spec.display_name,
            packages=all_pkgs,
            journal_header=spec.journal_name if spec.template_kind in ("journal", "transactions") else "",
            running_title=escape_latex_text(ir.title[:60]),
            title=escape_latex_text(ir.title),
            authors_tex=authors_tex,
            abstract_tex=escape_latex_text(ir.abstract) if ir.abstract.strip() else "",
            keywords_tex=", ".join(escape_latex_text(k) for k in ir.keywords) if ir.keywords else "",
            body_tex=body_tex,
            acknowledgment_tex=escape_latex_text(ir.acknowledgment) if ir.acknowledgment.strip() else "",
            use_bibtex=use_bibtex and bool(ir.bibliography),
            bib_filename=bib_stem,
            bib_style=bib_style_map.get(spec.latex_document_class, "plain"),
            bibitems_tex=bibitems_tex,
        )

        tex_path.write_text(rendered_tex, encoding="utf-8")
        result: dict[str, Path] = {"tex": tex_path, "assets_dir": assets_dir}
        if bib_path is not None:
            result["bib"] = bib_path
        return result

    def _render_sections(
        self,
        sections: list[PaperSection],
        bib_keys_by_num: dict[int, str],
        fig_asset_relpaths: dict[str, str],
        spec: TemplateSpec,
    ) -> str:
        chunks: list[str] = []

        def _render_sec(sec: PaperSection) -> None:
            cmd = {1: "section", 2: "subsection", 3: "subsubsection"}.get(sec.level, "subsubsection")
            # Strip leading manual numbering if IEEEtran numbers sections automatically
            clean_title = re.sub(r"^(?:[IVXLCDM]+\.|[A-Z]\.|[0-9]+(?:\.[0-9]+)*[.)]?)\s+", "", sec.title).strip()
            chunks.append(rf"\{cmd}{{{escape_latex_text(clean_title or sec.title)}}}")
            if sec.label:
                chunks.append(rf"\label{{{sec.label}}}")
            chunks.append("")

            # Group consecutive list_items into itemize / enumerate environments
            i = 0
            blocks = sec.blocks
            while i < len(blocks):
                blk = blocks[i]
                if blk.block_type == "list_item":
                    env = "enumerate" if blk.list_ordered else "itemize"
                    chunks.append(rf"\begin{{{env}}}")
                    while i < len(blocks) and blocks[i].block_type == "list_item" and blocks[i].list_ordered == blk.list_ordered:
                        item_txt = (
                            _render_runs_to_latex(blocks[i].runs, bib_keys_by_num)
                            if blocks[i].runs
                            else _render_plain_with_inline_math(blocks[i].text, bib_keys_by_num)
                        )
                        chunks.append(rf"  \item {item_txt}")
                        i += 1
                    chunks.append(rf"\end{{{env}}}")
                    chunks.append("")
                    continue

                rendered_blk = self._render_block(blk, bib_keys_by_num, fig_asset_relpaths)
                if rendered_blk:
                    chunks.append(rendered_blk)
                    chunks.append("")
                i += 1

            for sub in sec.subsections:
                _render_sec(sub)

        for section in sections:
            _render_sec(section)

        return "\n".join(chunks).strip()

    def _render_block(
        self,
        blk: ContentBlock,
        bib_keys_by_num: dict[int, str],
        fig_asset_relpaths: dict[str, str],
    ) -> str:
        if blk.block_type == "paragraph":
            if blk.runs:
                return _render_runs_to_latex(blk.runs, bib_keys_by_num)
            return _render_plain_with_inline_math(blk.text, bib_keys_by_num)

        if blk.block_type == "quote":
            inner = _render_plain_with_inline_math(blk.text, bib_keys_by_num)
            return f"\\begin{{quote}}\n{inner}\n\\end{{quote}}"

        if blk.block_type == "code":
            return f"\\begin{{verbatim}}\n{blk.text}\n\\end{{verbatim}}"

        if blk.block_type == "equation" and blk.equation:
            eq = blk.equation
            env = "equation" if eq.number is not None else "equation*"
            lines = [rf"\begin{{{env}}}"]
            if eq.label and eq.number is not None:
                lines.append(rf"\label{{{eq.label}}}")
            lines.append(eq.latex)
            lines.append(rf"\end{{{env}}}")
            return "\n".join(lines)

        if blk.block_type == "figure" and blk.figure:
            fig = blk.figure
            lines = [rf"\begin{{figure}}[{fig.placement}]", r"\centering"]
            if fig.subfigures:
                panel_w = round(0.9 / max(1, len(fig.subfigures)), 2)
                for sf in fig.subfigures:
                    sf_name = f"assets/{sf.asset.filename}" if sf.asset else "assets/missing.png"
                    lines.append(rf"\begin{{subfigure}}[b]{{{panel_w:.2f}\linewidth}}")
                    lines.append(r"\centering")
                    lines.append(rf"\includegraphics[width=\linewidth]{{{sf_name}}}")
                    if sf.caption:
                        lines.append(rf"\caption{{{escape_latex_text(sf.caption)}}}")
                    if sf.label:
                        lines.append(rf"\label{{{sf.label}}}")
                    lines.append(r"\end{subfigure}")
            else:
                rel_img = fig_asset_relpaths.get(fig.fig_id)
                if rel_img:
                    lines.append(rf"\includegraphics[width={fig.width_fraction:.2f}\linewidth]{{{rel_img}}}")
                else:
                    fname = fig.asset.filename if fig.asset else "missing_image"
                    lines.append(rf"\fbox{{\parbox{{0.8\linewidth}}{{\centering Image asset not found: {escape_latex_text(fname)}}}}}")
            if fig.caption:
                lines.append(rf"\caption{{{escape_latex_text(fig.caption)}}}")
            if fig.label:
                lines.append(rf"\label{{{fig.label}}}")
            lines.append(r"\end{figure}")
            return "\n".join(lines)

        if blk.block_type == "table" and blk.table:
            return table_to_latex(blk.table, use_booktabs=True)

        return ""
