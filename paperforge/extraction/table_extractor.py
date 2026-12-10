"""Table extraction and rendering for DOCX and LaTeX (preserving merged cells)."""

from __future__ import annotations

import re
from typing import Optional

from docx.table import Table as DocxTable
from lxml import etree

from paperforge.models import InlineRun, TableBlock, TableCell


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _wtag(local: str) -> str:
    return f"{{{W_NS}}}{local}"


def extract_docx_table(
    docx_table: DocxTable,
    table_id: str,
    caption: str = "",
    label: Optional[str] = None,
    number: Optional[int] = None,
) -> TableBlock:
    """Extract a python-docx Table into a TableBlock preserving gridSpan and vMerge."""
    tbl_el = docx_table._tbl
    tr_els = tbl_el.findall(_wtag("tr"))

    # Determine column count from tblGrid or first row
    grid = tbl_el.find(_wtag("tblGrid"))
    num_cols = len(grid.findall(_wtag("gridCol"))) if grid is not None else 0

    raw_rows: list[list[dict]] = []
    max_cols = num_cols
    for r_idx, tr in enumerate(tr_els):
        row_cells: list[dict] = []
        col_cursor = 0
        for tc in tr.findall(_wtag("tc")):
            tc_pr = tc.find(_wtag("tcPr"))
            col_span = 1
            v_merge: Optional[str] = None
            if tc_pr is not None:
                gs = tc_pr.find(_wtag("gridSpan"))
                if gs is not None and _wtag("val") in gs.attrib:
                    try:
                        col_span = max(1, int(gs.attrib[_wtag("val")]))
                    except ValueError:
                        col_span = 1
                vm = tc_pr.find(_wtag("vMerge"))
                if vm is not None:
                    v_merge = vm.attrib.get(_wtag("val"), "continue")

            # Extract text & runs from paragraphs inside cell
            para_texts: list[str] = []
            runs: list[InlineRun] = []
            for p in tc.findall(_wtag("p")):
                p_text = "".join(t.text or "" for t in p.iter(_wtag("t")))
                para_texts.append(p_text.strip())
                if p_text.strip():
                    runs.append(InlineRun(text=p_text.strip()))
            cell_text = "\n".join(t for t in para_texts if t).strip()

            row_cells.append(
                {
                    "text": cell_text,
                    "runs": runs,
                    "col_span": col_span,
                    "v_merge": v_merge,
                    "col_start": col_cursor,
                    "row_span": 1,
                    "skip": v_merge == "continue",
                }
            )
            col_cursor += col_span
        max_cols = max(max_cols, col_cursor)
        raw_rows.append(row_cells)

    # Compute row_span for vMerge=="restart" cells by scanning downward in the same column
    for r_idx, row in enumerate(raw_rows):
        for cell in row:
            if cell["v_merge"] == "restart":
                span = 1
                c_start = cell["col_start"]
                for nr in range(r_idx + 1, len(raw_rows)):
                    matched = next(
                        (c for c in raw_rows[nr] if c["col_start"] == c_start and c["v_merge"] == "continue"),
                        None,
                    )
                    if matched is not None:
                        span += 1
                    else:
                        break
                cell["row_span"] = span

    has_merged = any(
        c["col_span"] > 1 or c["row_span"] > 1 or c["skip"]
        for row in raw_rows
        for c in row
    )

    model_rows: list[list[TableCell]] = []
    for r_idx, row in enumerate(raw_rows):
        out_row: list[TableCell] = []
        for cell in row:
            if cell["skip"]:
                # Keep placeholder cell with row_span=0 so row grid aligns cleanly
                out_row.append(
                    TableCell(
                        text="",
                        runs=[],
                        row_span=0,
                        col_span=cell["col_span"],
                        is_header=(r_idx == 0),
                    )
                )
            else:
                out_row.append(
                    TableCell(
                        text=cell["text"],
                        runs=cell["runs"],
                        row_span=cell["row_span"],
                        col_span=cell["col_span"],
                        is_header=(r_idx == 0),
                    )
                )
        model_rows.append(out_row)

    return TableBlock(
        table_id=table_id,
        label=label,
        caption=caption,
        rows=model_rows,
        num_cols=max_cols,
        number=number,
        has_merged_cells=has_merged,
    )


def _strip_latex_formatting(text: str) -> str:
    text = re.sub(r"\\textbf\{([^}]*)\}", r"\1", text)
    text = re.sub(r"\\textit\{([^}]*)\}", r"\1", text)
    text = re.sub(r"\\emph\{([^}]*)\}", r"\1", text)
    text = re.sub(r"\\texttt\{([^}]*)\}", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_latex_tabular(
    tabular_body: str,
    col_spec: str,
    table_id: str,
    caption: str = "",
    label: Optional[str] = None,
    number: Optional[int] = None,
) -> TableBlock:
    """Parse a LaTeX tabular/tabularx body into a TableBlock."""
    # Remove rule commands
    cleaned = re.sub(r"\\(toprule|midrule|bottomrule|hline)\b", "", tabular_body)
    cleaned = re.sub(r"\\cline\{[^}]*\}", "", cleaned)
    cleaned = re.sub(r"\\cmidrule(?:\([^)]*\))?\{[^}]*\}", "", cleaned)

    raw_row_strs = [r.strip() for r in re.split(r"\\\\(?:\[[^\]]*\])?", cleaned) if r.strip()]
    rows: list[list[TableCell]] = []
    max_cols = 0
    has_merged = False

    for r_idx, r_str in enumerate(raw_row_strs):
        # Split on unescaped &
        raw_cells = re.split(r"(?<!\\)&", r_str)
        row_cells: list[TableCell] = []
        col_count = 0
        for raw_cell in raw_cells:
            c = raw_cell.strip()
            col_span = 1
            row_span = 1
            mc_match = re.match(r"\\multicolumn\{(\d+)\}\{([^}]*)\}\{(.*)\}$", c, re.DOTALL)
            if mc_match:
                col_span = max(1, int(mc_match.group(1)))
                c = mc_match.group(3).strip()
                if col_span > 1:
                    has_merged = True
            mr_match = re.match(r"\\multirow\{(\d+)\}\{([^}]*)\}\{(.*)\}$", c, re.DOTALL)
            if mr_match:
                row_span = max(1, int(mr_match.group(1)))
                c = mr_match.group(3).strip()
                if row_span > 1:
                    has_merged = True

            plain = _strip_latex_formatting(c.replace(r"\&", "&").replace(r"\%", "%"))
            row_cells.append(
                TableCell(
                    text=plain,
                    runs=[InlineRun(text=plain)] if plain else [],
                    row_span=row_span,
                    col_span=col_span,
                    is_header=(r_idx == 0),
                )
            )
            col_count += col_span
        max_cols = max(max_cols, col_count)
        rows.append(row_cells)

    if not max_cols and col_spec:
        max_cols = sum(1 for ch in col_spec if ch in "lcrpX")

    return TableBlock(
        table_id=table_id,
        label=label,
        caption=caption,
        rows=rows,
        num_cols=max_cols,
        number=number,
        has_merged_cells=has_merged,
    )


def escape_latex_text(text: str) -> str:
    """Escape special LaTeX characters in plain prose/table cells."""
    replacements = [
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    ]
    out = text
    for src, dst in replacements:
        out = out.replace(src, dst)
    return out


def table_to_latex(table: TableBlock, use_booktabs: bool = True, two_column_wide: bool = False) -> str:
    """Render a TableBlock into clean LaTeX supporting IEEE, multi-page longtable, and landscape tables."""
    num_cols = max(table.num_cols, max((len(r) for r in table.rows), default=1), 1)
    col_spec = " ".join(["l"] * num_cols)

    def _render_rows(start_idx: int = 0) -> list[str]:
        row_lines: list[str] = []
        for r_idx in range(start_idx, len(table.rows)):
            row = table.rows[r_idx]
            cell_strs: list[str] = []
            for cell in row:
                if cell.row_span == 0:
                    if cell.col_span > 1:
                        cell_strs.append(rf"\multicolumn{{{cell.col_span}}}{{c}}{{}}")
                    else:
                        cell_strs.append("")
                    continue
                txt = escape_latex_text(cell.text)
                if cell.is_header and txt:
                    txt = rf"\textbf{{{txt}}}"
                if cell.row_span > 1:
                    txt = rf"\multirow{{{cell.row_span}}}{{*}}{{{txt}}}"
                if cell.col_span > 1:
                    txt = rf"\multicolumn{{{cell.col_span}}}{{c}}{{{txt}}}"
                cell_strs.append(txt)
            row_lines.append(" & ".join(cell_strs) + r" \\")
            if r_idx == 0:
                row_lines.append(r"\midrule" if use_booktabs else r"\hline")
        return row_lines

    if table.is_multipage:
        lines = [rf"\begin{{longtable}}{{{col_spec}}}"]
        if table.caption:
            lines.append(rf"\caption{{{escape_latex_text(table.caption)}}}")
        if table.label:
            lines.append(rf"\label{{{table.label}}} \\")
        lines.append(r"\toprule" if use_booktabs else r"\hline")
        if table.rows:
            lines.extend(_render_rows(0)[:2])
        lines.append(r"\endfirsthead")
        cont_cap = table.continuation_caption or (f"{table.caption} (Continued)" if table.caption else "Continued")
        lines.append(rf"\multicolumn{{{num_cols}}}{{c}}{{\tablename\ \thetable\ -- {escape_latex_text(cont_cap)}}} \\")
        lines.append(r"\toprule" if use_booktabs else r"\hline")
        if table.rows:
            lines.extend(_render_rows(0)[:2])
        lines.append(r"\endhead")
        lines.append(r"\bottomrule" if use_booktabs else r"\hline")
        lines.append(r"\endfoot")
        lines.extend(_render_rows(1))
        lines.append(r"\bottomrule" if use_booktabs else r"\hline")
        lines.append(r"\end{longtable}")
        return "\n".join(lines)

    if table.is_landscape:
        env = "sidewaystable"
    else:
        env = "table*" if two_column_wide or num_cols >= 6 else "table"

    lines = [rf"\begin{{{env}}}[htbp]", r"\centering"]
    if table.caption:
        lines.append(rf"\caption{{{escape_latex_text(table.caption)}}}")
    if table.label:
        lines.append(rf"\label{{{table.label}}}")

    lines.append(rf"\begin{{tabular}}{{{col_spec}}}")
    lines.append(r"\toprule" if use_booktabs else r"\hline")
    lines.extend(_render_rows(0))
    lines.append(r"\bottomrule" if use_booktabs else r"\hline")
    lines.append(r"\end{tabular}")
    lines.append(rf"\end{{{env}}}")
    return "\n".join(lines)
