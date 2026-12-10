"""Brace-aware LaTeX parser extracting structure, math, figures, tables, citations, and unsupported commands."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from paperforge.extraction.image_extractor import ImageExtractor
from paperforge.extraction.reference_extractor import parse_bibtex_file, parse_raw_reference
from paperforge.extraction.table_extractor import parse_latex_tabular
from paperforge.models import (
    AuthorInfo,
    BibliographyEntry,
    ContentBlock,
    EquationBlock,
    FigureBlock,
    FootnoteItem,
    IEEESectionRole,
    InlineRun,
    PaperSection,
    ResearchPaperIR,
    UnsupportedConstruct,
)
from paperforge.utils.exceptions import CorruptedDocumentError
from paperforge.utils.file_manager import validate_input_file
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)

SUPPORTED_COMMANDS = {
    "documentclass", "usepackage", "title", "author", "date", "maketitle",
    "IEEEpeerreviewmaketitle", "IEEEauthorblockN", "IEEEauthorblockA", "thanks",
    "section", "subsection", "subsubsection", "paragraph", "label", "ref", "eqref",
    "autoref", "cite", "citep", "citet", "textbf", "textit", "emph", "texttt",
    "underline", "textsuperscript", "textsubscript", "footnote", "href", "url",
    "includegraphics", "caption", "centering", "toprule", "midrule", "bottomrule",
    "hline", "cline", "multicolumn", "multirow", "item", "bibliography",
    "bibliographystyle", "addbibresource", "printbibliography", "bibitem",
    "keywords", "begin", "end", "text", "mathrm", "mathbf", "mathcal",
    "frac", "sqrt", "sum", "prod", "int", "left", "right", "alpha", "beta",
    "gamma", "delta", "epsilon", "theta", "lambda", "mu", "sigma", "omega",
    "leq", "geq", "neq", "approx", "times", "cdot", "pm", "infty", "partial",
    "nabla", "in", "forall", "exists", "rightarrow", "leftarrow", "dots", "ldots",
    "hline", "newline", "clearpage", "newpage", "vspace", "hspace", "noindent",
    "IEEEPARstart", "appendices", "appendix", "acknowledgment",
}


def _strip_comments(tex: str) -> str:
    lines: list[str] = []
    for line in tex.splitlines():
        # Strip unescaped % comments
        m = re.search(r"(?<!\\)%", line)
        if m:
            lines.append(line[: m.start()])
        else:
            lines.append(line)
    return "\n".join(lines)


def _find_matching_brace(text: str, open_idx: int) -> int:
    """Return index of matching '}' for '{' at open_idx, or -1."""
    if open_idx < 0 or open_idx >= len(text) or text[open_idx] != "{":
        return -1
    depth = 0
    i = open_idx
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _extract_command_arg(text: str, cmd: str) -> Optional[str]:
    """Extract first brace argument of \\cmd{...} or \\cmd[opt]{...}."""
    pattern = re.compile(rf"\\{re.escape(cmd)}\*?(?:\[[^\]]*\])?\s*\{{")
    m = pattern.search(text)
    if not m:
        return None
    brace_start = m.end() - 1
    brace_end = _find_matching_brace(text, brace_start)
    if brace_end == -1:
        return None
    return text[brace_start + 1 : brace_end].strip()


def _extract_environment(text: str, env_names: tuple[str, ...]) -> list[tuple[str, str, int, int]]:
    """Find top-level occurrences of any env in env_names -> (env, body, start, end)."""
    matches: list[tuple[str, str, int, int]] = []
    alt = "|".join(re.escape(e) for e in env_names)
    begin_re = re.compile(rf"\\begin\{{({alt})\}}")
    pos = 0
    while True:
        m = begin_re.search(text, pos)
        if not m:
            break
        env = m.group(1)
        end_tag = rf"\end{{{env}}}"
        end_idx = text.find(end_tag, m.end())
        if end_idx == -1:
            break
        body = text[m.end() : end_idx]
        matches.append((env, body, m.start(), end_idx + len(end_tag)))
        pos = end_idx + len(end_tag)
    return matches


def _clean_latex_inline(text: str) -> str:
    """Convert basic LaTeX inline markup into clean readable text while preserving inline math."""
    out = text
    out = re.sub(r"\\IEEEPARstart\{([^}]*)\}\{([^}]*)\}", r"\1\2", out)
    for cmd in ("textbf", "textit", "emph", "texttt", "underline", "textsuperscript", "textsubscript"):
        out = re.sub(rf"\\{cmd}\{{([^{{}}]*)\}}", r"\1", out)
    out = re.sub(r"\\href\{([^}]*)\}\{([^}]*)\}", r"\2 (\1)", out)
    out = re.sub(r"\\url\{([^}]*)\}", r"\1", out)
    out = out.replace("~", " ")
    out = out.replace(r"\&", "&").replace(r"\%", "%").replace(r"\_", "_").replace(r"\#", "#")
    out = re.sub(r"\\label\{[^}]*\}", "", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def _parse_inline_runs(
    text: str,
    footnotes: list[FootnoteItem],
    fn_counter_ref: list[int],
) -> tuple[list[InlineRun], str]:
    """Parse inline formatting, citations, refs, hyperlinks, footnotes, and inline math."""
    runs: list[InlineRun] = []
    plain_parts: list[str] = []

    # Extract footnotes cleanly first
    def _fn_repl(m: re.Match) -> str:
        fn_counter_ref[0] += 1
        num = fn_counter_ref[0]
        footnotes.append(
            FootnoteItem(footnote_id=f"fn_{num}", number=num, text=_clean_latex_inline(m.group(1)))
        )
        return f"[^{num}]"

    working = re.sub(r"\\footnote\{([^{}]*)\}", _fn_repl, text)

    # Tokenize inline math ($...$ or \(...\)) and key commands
    token_re = re.compile(
        r"(\\\(.+?\\\)|(?<!\\)\$[^$]+(?<!\\)\$|"
        r"\\(?:textbf|textit|emph|texttt|underline)\{[^{}]*\}|"
        r"\\href\{[^{}]*\}\{[^{}]*\}|\\url\{[^{}]*\}|"
        r"\\cite[pt]?\{[^{}]*\}|\\(?:eq)?ref\{[^{}]*\})"
    )

    last = 0
    for m in token_re.finditer(working):
        if m.start() > last:
            prefix = _clean_latex_inline(working[last : m.start()])
            if prefix:
                runs.append(InlineRun(text=prefix))
                plain_parts.append(prefix)

        tok = m.group(0)
        if tok.startswith("$") or tok.startswith(r"\("):
            math_inner = tok[2:-2].strip() if tok.startswith(r"\(") else tok[1:-1].strip()
            runs.append(InlineRun(text=f"${math_inner}$", inline_math_latex=math_inner))
            plain_parts.append(f"${math_inner}$")
        elif tok.startswith(r"\textbf{"):
            inner = _clean_latex_inline(tok[8:-1])
            runs.append(InlineRun(text=inner, bold=True))
            plain_parts.append(inner)
        elif tok.startswith(r"\textit{") or tok.startswith(r"\emph{"):
            inner = _clean_latex_inline(tok.split("{", 1)[1][:-1])
            runs.append(InlineRun(text=inner, italic=True))
            plain_parts.append(inner)
        elif tok.startswith(r"\texttt{"):
            inner = _clean_latex_inline(tok[8:-1])
            runs.append(InlineRun(text=inner, code=True))
            plain_parts.append(inner)
        elif tok.startswith(r"\underline{"):
            inner = _clean_latex_inline(tok[11:-1])
            runs.append(InlineRun(text=inner, underline=True))
            plain_parts.append(inner)
        elif tok.startswith(r"\href{"):
            hm = re.match(r"\\href\{([^}]*)\}\{([^}]*)\}", tok)
            if hm:
                url, lbl = hm.group(1), _clean_latex_inline(hm.group(2))
                runs.append(InlineRun(text=lbl, hyperlink_url=url))
                plain_parts.append(lbl)
        elif tok.startswith(r"\url{"):
            url = tok[5:-1]
            runs.append(InlineRun(text=url, hyperlink_url=url))
            plain_parts.append(url)
        elif tok.startswith(r"\cite"):
            cm = re.match(r"\\cite[pt]?\{([^}]*)\}", tok)
            keys = [k.strip() for k in cm.group(1).split(",") if k.strip()] if cm else []
            display = "[" + ", ".join(keys) + "]"
            runs.append(InlineRun(text=display, citation_keys=keys))
            plain_parts.append(display)
        elif tok.startswith(r"\ref{") or tok.startswith(r"\eqref{"):
            rm = re.match(r"\\(eq)?ref\{([^}]*)\}", tok)
            lbl = rm.group(2).strip() if rm else ""
            disp = f"({lbl})" if tok.startswith(r"\eqref") else lbl
            runs.append(InlineRun(text=disp, ref_label=lbl))
            plain_parts.append(disp)

        last = m.end()

    if last < len(working):
        tail = _clean_latex_inline(working[last:])
        if tail:
            runs.append(InlineRun(text=tail))
            plain_parts.append(tail)

    return runs, " ".join(p for p in plain_parts if p).strip()


def _parse_authors(author_raw: str) -> list[AuthorInfo]:
    """Parse \\author{...} supporting IEEEauthorblockN/A and \\and separators."""
    if not author_raw:
        return []
    authors: list[AuthorInfo] = []

    # Check IEEEtran style \IEEEauthorblockN{...} \IEEEauthorblockA{...}
    blocks_n = re.findall(r"\\IEEEauthorblockN\{([^}]*)\}", author_raw, re.DOTALL)
    blocks_a = re.findall(r"\\IEEEauthorblockA\{([^}]*)\}", author_raw, re.DOTALL)
    if blocks_n:
        for idx, name_raw in enumerate(blocks_n):
            aff_raw = blocks_a[idx] if idx < len(blocks_a) else ""
            name = _clean_latex_inline(re.sub(r"\\IEEEauthorrefmark\{[^}]*\}", "", name_raw))
            aff = _clean_latex_inline(aff_raw.replace(r"\\", ", "))
            email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", aff)
            authors.append(
                AuthorInfo(
                    name=name.strip(" ,"),
                    affiliation=aff,
                    email=email_m.group(0) if email_m else "",
                )
            )
        return authors

    # Standard \and separated authors
    chunks = re.split(r"\\and\b", author_raw)
    for chunk in chunks:
        cleaned = _clean_latex_inline(re.sub(r"\\thanks\{[^}]*\}", "", chunk.replace(r"\\", ", ")))
        if cleaned:
            parts = [p.strip() for p in cleaned.split(",") if p.strip()]
            email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", cleaned)
            authors.append(
                AuthorInfo(
                    name=parts[0] if parts else cleaned,
                    affiliation=", ".join(parts[1:]) if len(parts) > 1 else "",
                    email=email_m.group(0) if email_m else "",
                )
            )
    return authors


def _map_sec_title_role(title: str) -> IEEESectionRole:
    low = title.lower()
    if "related" in low or "literature" in low:
        return IEEESectionRole.RELATED_WORK
    if "method" in low or "approach" in low or "architecture" in low or "proposed" in low:
        return IEEESectionRole.METHODOLOGY
    if "experiment" in low or "setup" in low or "dataset" in low or "material" in low:
        return IEEESectionRole.EXPERIMENTAL_SETUP
    if "result" in low or "discussion" in low or "evaluation" in low:
        return IEEESectionRole.RESULTS_DISCUSSION
    if "conclusion" in low or "future" in low:
        return IEEESectionRole.CONCLUSION
    if "acknowledg" in low:
        return IEEESectionRole.ACKNOWLEDGMENT
    if "reference" in low:
        return IEEESectionRole.REFERENCES
    return IEEESectionRole.INTRODUCTION


class LatexParser:
    """Parses .tex files into ResearchPaperIR and reports unsupported commands."""

    def __init__(self, assets_dir: Optional[str | Path] = None) -> None:
        self.assets_dir = Path(assets_dir) if assets_dir else None

    def parse(self, tex_path: str | Path) -> ResearchPaperIR:
        """Parse a LaTeX .tex document into ResearchPaperIR."""
        path = validate_input_file(tex_path, [".tex"])
        try:
            raw_tex = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise CorruptedDocumentError(f"Unable to read LaTeX file '{path}': {exc}") from exc

        if not raw_tex.strip():
            raise CorruptedDocumentError(f"LaTeX file '{path}' is empty.")

        return self.parse_string(raw_tex, base_dir=path.parent, source_path=str(path))

    def parse_string(
        self,
        raw_tex: str,
        base_dir: Optional[Path] = None,
        source_path: Optional[str] = None,
    ) -> ResearchPaperIR:
        """Parse raw LaTeX source text into ResearchPaperIR."""
        tex = _strip_comments(raw_tex)
        ir = ResearchPaperIR(source_format="latex", source_path=source_path)

        # Separate preamble and document body
        doc_match = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", tex, re.DOTALL)
        if doc_match:
            preamble = tex[: doc_match.start()]
            body = doc_match.group(1)
        else:
            preamble = ""
            body = tex

        # Detect documentclass & template hint
        dc_m = re.search(r"\\documentclass(?:\[([^\]]*)\])?\{([^}]*)\}", preamble)
        if dc_m:
            ir.metadata["documentclass"] = dc_m.group(2).strip()
            ir.metadata["documentclass_options"] = dc_m.group(1) or ""

        # Extract title, author
        title_arg = _extract_command_arg(tex, "title")
        if title_arg:
            ir.title = _clean_latex_inline(title_arg)
        author_arg = _extract_command_arg(tex, "author")
        if author_arg:
            ir.authors = _parse_authors(author_arg)

        # Extract abstract
        abs_envs = _extract_environment(body, ("abstract",))
        if abs_envs:
            ir.abstract = _clean_latex_inline(abs_envs[0][1])
            body = body[: abs_envs[0][2]] + body[abs_envs[0][3] :]

        # Extract IEEEkeywords or \keywords{}
        kw_envs = _extract_environment(body, ("IEEEkeywords", "keywords"))
        if kw_envs:
            kw_text = _clean_latex_inline(kw_envs[0][1])
            ir.keywords = [k.strip(" .;") for k in re.split(r"[,;]", kw_text) if k.strip(" .;")]
            body = body[: kw_envs[0][2]] + body[kw_envs[0][3] :]
        else:
            kw_arg = _extract_command_arg(tex, "keywords")
            if kw_arg:
                ir.keywords = [k.strip(" .;") for k in re.split(r"[,;]", kw_arg) if k.strip(" .;")]

        # Extract external .bib references if \bibliography{...} or \addbibresource{...}
        bib_refs = re.findall(r"\\(?:bibliography|addbibresource)\{([^}]*)\}", tex)
        if base_dir and bib_refs:
            for ref_group in bib_refs:
                for bname in ref_group.split(","):
                    bname = bname.strip()
                    if not bname:
                        continue
                    candidate = base_dir / (bname if bname.endswith(".bib") else f"{bname}.bib")
                    if candidate.exists():
                        ir.bibliography.extend(parse_bibtex_file(candidate))

        # Extract inline \begin{thebibliography}
        thebib_envs = _extract_environment(body, ("thebibliography",))
        if thebib_envs:
            bib_body = thebib_envs[0][1]
            body = body[: thebib_envs[0][2]] + body[thebib_envs[0][3] :]
            parts = re.split(r"\\bibitem(?:\[[^\]]*\])?\{([^}]*)\}", bib_body)
            idx = len(ir.bibliography)
            for j in range(1, len(parts), 2):
                key = parts[j].strip()
                raw_entry = _clean_latex_inline(parts[j + 1]) if j + 1 < len(parts) else ""
                idx += 1
                ir.bibliography.append(parse_raw_reference(raw_entry, index=idx, explicit_key=key))

        # Clean boilerplate commands
        body = re.sub(r"\\(maketitle|IEEEpeerreviewmaketitle)\b", "", body)

        # Scan for unsupported commands in body before stripping
        seen_unsupported: set[str] = set()
        for cmd_m in re.finditer(r"\\([A-Za-z@]+)", body):
            cmd_name = cmd_m.group(1)
            if cmd_name not in SUPPORTED_COMMANDS and cmd_name not in seen_unsupported:
                seen_unsupported.add(cmd_name)
                ctx_start = max(0, cmd_m.start() - 25)
                ctx_end = min(len(body), cmd_m.end() + 35)
                ir.unsupported_constructs.append(
                    UnsupportedConstruct(
                        command=f"\\{cmd_name}",
                        context=body[ctx_start:ctx_end].replace("\n", " ").strip(),
                        location="document body",
                        fallback_applied="Preserved inner text or literal command",
                    )
                )

        # Tokenize body into sequential structural blocks (headings, figures, tables, equations, lists, paragraphs)
        image_extractor = ImageExtractor(assets_dir=self.assets_dir)
        fn_counter = [0]
        raw_blocks: list[ContentBlock] = []
        eq_counter = 0
        fig_counter = 0
        tbl_counter = 0
        blk_counter = 0

        # Replace structured environments with placeholders so paragraph splitting doesn't shred them
        placeholders: dict[str, ContentBlock] = {}

        def _register_placeholder(block: ContentBlock) -> str:
            nonlocal blk_counter
            blk_counter += 1
            block.block_id = f"blk_{blk_counter:04d}"
            block.source_index = blk_counter
            token = f"\n\n@@PAPERFORGE_BLK_{blk_counter:04d}@@\n\n"
            placeholders[f"@@PAPERFORGE_BLK_{blk_counter:04d}@@"] = block
            return token

        # 1) Figures
        for env_name, env_body, s, e in reversed(_extract_environment(body, ("figure", "figure*"))):
            fig_counter += 1
            img_m = re.search(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]*)\}", env_body)
            cap_arg = _extract_command_arg(env_body, "caption") or ""
            lbl_arg = _extract_command_arg(env_body, "label") or f"fig:{fig_counter}"
            asset = (
                image_extractor.resolve_latex_image(img_m.group(1).strip(), base_dir=base_dir)
                if img_m
                else None
            )
            fig = FigureBlock(
                fig_id=f"fig_{fig_counter:03d}",
                label=lbl_arg,
                caption=_clean_latex_inline(cap_arg),
                asset=asset,
                number=fig_counter,
            )
            ir.figures.append(fig)
            ph = _register_placeholder(
                ContentBlock(
                    block_id="",
                    block_type="figure",
                    text=f"Fig. {fig_counter}: {fig.caption}",
                    figure=fig,
                )
            )
            body = body[:s] + ph + body[e:]

        # 2) Tables
        for env_name, env_body, s, e in reversed(_extract_environment(body, ("table", "table*"))):
            tbl_counter += 1
            cap_arg = _extract_command_arg(env_body, "caption") or ""
            lbl_arg = _extract_command_arg(env_body, "label") or f"tab:{tbl_counter}"
            tab_m = re.search(
                r"\\begin\{tabularx?\}(?:\{[^}]*\})?\{([^}]*)\}(.*?)\\end\{tabularx?\}",
                env_body,
                re.DOTALL,
            )
            if tab_m:
                tbl = parse_latex_tabular(
                    tabular_body=tab_m.group(2),
                    col_spec=tab_m.group(1),
                    table_id=f"tbl_{tbl_counter:03d}",
                    caption=_clean_latex_inline(cap_arg),
                    label=lbl_arg,
                    number=tbl_counter,
                )
                ir.tables.append(tbl)
                ph = _register_placeholder(
                    ContentBlock(
                        block_id="",
                        block_type="table",
                        text=f"Table {tbl_counter}: {tbl.caption}",
                        table=tbl,
                    )
                )
                body = body[:s] + ph + body[e:]

        # 3) Display math environments
        math_envs = ("equation", "equation*", "align", "align*", "gather", "gather*", "multline", "eqnarray")
        for env_name, env_body, s, e in reversed(_extract_environment(body, math_envs)):
            eq_counter += 1
            lbl_arg = _extract_command_arg(env_body, "label") or f"eq:{eq_counter}"
            clean_math = re.sub(r"\\label\{[^}]*\}", "", env_body).strip()
            eq = EquationBlock(
                eq_id=f"eq_{eq_counter:03d}",
                label=lbl_arg,
                latex=clean_math,
                is_display=True,
                number=None if env_name.endswith("*") else eq_counter,
            )
            ir.equations.append(eq)
            ph = _register_placeholder(
                ContentBlock(block_id="", block_type="equation", text=clean_math, equation=eq)
            )
            body = body[:s] + ph + body[e:]

        # 4) \[ ... \] and $$ ... $$ display math
        def _disp_math_repl(m: re.Match) -> str:
            nonlocal eq_counter
            eq_counter += 1
            inner = m.group(1).strip()
            eq = EquationBlock(
                eq_id=f"eq_{eq_counter:03d}",
                label=f"eq:{eq_counter}",
                latex=inner,
                is_display=True,
                number=eq_counter,
            )
            ir.equations.append(eq)
            return _register_placeholder(
                ContentBlock(block_id="", block_type="equation", text=inner, equation=eq)
            )

        body = re.sub(r"\\\[(.*?)\\\]", _disp_math_repl, body, flags=re.DOTALL)
        body = re.sub(r"\$\$(.*?)\$\$", _disp_math_repl, body, flags=re.DOTALL)

        # 5) Lists (itemize / enumerate)
        for env_name, env_body, s, e in reversed(_extract_environment(body, ("itemize", "enumerate"))):
            is_ord = env_name == "enumerate"
            items = [it.strip() for it in re.split(r"\\item\b", env_body) if it.strip()]
            phs: list[str] = []
            for it in items:
                runs, plain = _parse_inline_runs(it, ir.footnotes, fn_counter)
                phs.append(
                    _register_placeholder(
                        ContentBlock(
                            block_id="",
                            block_type="list_item",
                            text=plain,
                            runs=runs,
                            list_ordered=is_ord,
                        )
                    )
                )
            body = body[:s] + "".join(phs) + body[e:]

        # 6) Section headings
        heading_re = re.compile(r"\\(section|subsection|subsubsection)\*?\{([^{}]*)\}")

        def _heading_repl(m: re.Match) -> str:
            kind, title = m.group(1), _clean_latex_inline(m.group(2))
            lvl = {"section": 1, "subsection": 2, "subsubsection": 3}[kind]
            return _register_placeholder(
                ContentBlock(
                    block_id="",
                    block_type="heading",
                    text=title,
                    heading_level=lvl,
                )
            )

        body = heading_re.sub(_heading_repl, body)

        # Split remaining body into paragraphs and resolve placeholders
        sections: list[PaperSection] = []
        current_sec: Optional[PaperSection] = None
        current_sub: Optional[PaperSection] = None
        sec_idx = 0

        for chunk in re.split(r"\n\s*\n", body):
            chunk = chunk.strip()
            if not chunk:
                continue
            if chunk in placeholders:
                blk = placeholders[chunk]
            else:
                # Ignore stray label-only chunks
                if re.fullmatch(r"(\\label\{[^}]*\}\s*)+", chunk):
                    continue
                runs, plain = _parse_inline_runs(chunk, ir.footnotes, fn_counter)
                if not plain:
                    continue
                blk_counter += 1
                blk = ContentBlock(
                    block_id=f"blk_{blk_counter:04d}",
                    block_type="paragraph",
                    text=plain,
                    runs=runs,
                    source_index=blk_counter,
                )

            raw_blocks.append(blk)

            if blk.block_type == "heading":
                role = _map_sec_title_role(blk.text)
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
            else:
                if current_sub is not None:
                    blk.source_heading = current_sub.title
                    current_sub.blocks.append(blk)
                elif current_sec is not None:
                    blk.source_heading = current_sec.title
                    current_sec.blocks.append(blk)
                else:
                    sec_idx += 1
                    current_sec = PaperSection(
                        section_id=f"sec_{sec_idx:02d}",
                        title="Introduction",
                        ieee_role=IEEESectionRole.INTRODUCTION,
                        level=1,
                        blocks=[blk],
                    )
                    sections.append(current_sec)

        ir.raw_blocks = raw_blocks
        ir.sections = sections
        return ir
