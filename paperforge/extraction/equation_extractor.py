"""Bidirectional OMML <-> LaTeX mathematical expression extraction and conversion."""

from __future__ import annotations

import re
from typing import Optional

from lxml import etree

from paperforge.models import EquationBlock


OMML_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NSMAP = {"m": OMML_NS, "w": W_NS}


UNICODE_TO_LATEX: dict[str, str] = {
    "α": r"\alpha",
    "β": r"\beta",
    "γ": r"\gamma",
    "δ": r"\delta",
    "ε": r"\epsilon",
    "ϵ": r"\varepsilon",
    "ζ": r"\zeta",
    "η": r"\eta",
    "θ": r"\theta",
    "ϑ": r"\vartheta",
    "ι": r"\iota",
    "κ": r"\kappa",
    "λ": r"\lambda",
    "μ": r"\mu",
    "ν": r"\nu",
    "ξ": r"\xi",
    "π": r"\pi",
    "ρ": r"\rho",
    "σ": r"\sigma",
    "τ": r"\tau",
    "υ": r"\upsilon",
    "φ": r"\phi",
    "ϕ": r"\varphi",
    "χ": r"\chi",
    "ψ": r"\psi",
    "ω": r"\omega",
    "Γ": r"\Gamma",
    "Δ": r"\Delta",
    "Θ": r"\Theta",
    "Λ": r"\Lambda",
    "Ξ": r"\Xi",
    "Π": r"\Pi",
    "Σ": r"\Sigma",
    "Φ": r"\Phi",
    "Ψ": r"\Psi",
    "Ω": r"\Omega",
    "±": r"\pm",
    "∓": r"\mp",
    "×": r"\times",
    "÷": r"\div",
    "·": r"\cdot",
    "∗": r"\ast",
    "≤": r"\leq",
    "≥": r"\geq",
    "≠": r"\neq",
    "≈": r"\approx",
    "≡": r"\equiv",
    "∼": r"\sim",
    "∝": r"\propto",
    "∞": r"\infty",
    "∂": r"\partial",
    "∇": r"\nabla",
    "∑": r"\sum",
    "∏": r"\prod",
    "∫": r"\int",
    "∬": r"\iint",
    "∮": r"\oint",
    "∈": r"\in",
    "∉": r"\notin",
    "⊂": r"\subset",
    "⊆": r"\subseteq",
    "∪": r"\cup",
    "∩": r"\cap",
    "∀": r"\forall",
    "∃": r"\exists",
    "¬": r"\neg",
    "∧": r"\land",
    "∨": r"\lor",
    "→": r"\rightarrow",
    "←": r"\leftarrow",
    "⇒": r"\Rightarrow",
    "⇐": r"\Leftarrow",
    "⇔": r"\Leftrightarrow",
    "↦": r"\mapsto",
    "…": r"\dots",
    "⋯": r"\cdots",
    "⋮": r"\vdots",
    "⋱": r"\ddots",
    "√": r"\sqrt",
    "°": r"^{\circ}",
    "′": "'",
    "″": "''",
    "‖": r"\|",
}

LATEX_TO_UNICODE: dict[str, str] = {
    v: k for k, v in UNICODE_TO_LATEX.items() if not v.startswith("^") and v != r"\sqrt"
}
LATEX_TO_UNICODE.update(
    {
        r"\le": "≤",
        r"\ge": "≥",
        r"\ne": "≠",
        r"\to": "→",
        r"\gets": "←",
        r"\implies": "⇒",
        r"\iff": "⇔",
        r"\langle": "⟨",
        r"\rangle": "⟩",
        r"\ldots": "…",
    }
)

KNOWN_MATH_FUNCS = {
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "log", "ln", "exp", "lim", "limsup", "liminf",
    "max", "min", "sup", "inf", "arg", "det", "dim", "gcd", "Pr",
    "argmax", "argmin",
}


def _mtag(local: str) -> str:
    return f"{{{OMML_NS}}}{local}"


def _wtag(local: str) -> str:
    return f"{{{W_NS}}}{local}"


def _localname(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _replace_unicode_math(text: str) -> str:
    out: list[str] = []
    for ch in text:
        mapped = UNICODE_TO_LATEX.get(ch)
        if mapped:
            out.append(mapped + " ")
        else:
            out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def omml_to_latex(omml_element: etree._Element) -> tuple[str, list[str]]:
    """Convert an OMML XML element (m:oMath or m:oMathPara) into clean LaTeX math."""
    warnings: list[str] = []

    def _convert(node: etree._Element) -> str:
        name = _localname(node.tag)

        if name in ("oMathPara", "oMath", "e", "num", "den", "sub", "sup", "lim", "deg"):
            return "".join(_convert(child) for child in node).strip()

        if name == "r":
            parts: list[str] = []
            for child in node:
                cname = _localname(child.tag)
                if cname == "t":
                    parts.append(_replace_unicode_math(child.text or ""))
            return "".join(parts)

        if name == "f":
            num_el = node.find("m:num", NSMAP)
            den_el = node.find("m:den", NSMAP)
            num = _convert(num_el) if num_el is not None else ""
            den = _convert(den_el) if den_el is not None else ""
            return rf"\frac{{{num}}}{{{den}}}"

        if name == "sSup":
            base_el = node.find("m:e", NSMAP)
            sup_el = node.find("m:sup", NSMAP)
            base = _convert(base_el) if base_el is not None else ""
            sup = _convert(sup_el) if sup_el is not None else ""
            if len(base) > 1 and not (base.startswith("{") or base.startswith("\\")):
                base = f"{{{base}}}"
            return f"{base}^{{{sup}}}"

        if name == "sSub":
            base_el = node.find("m:e", NSMAP)
            sub_el = node.find("m:sub", NSMAP)
            base = _convert(base_el) if base_el is not None else ""
            sub = _convert(sub_el) if sub_el is not None else ""
            if len(base) > 1 and not (base.startswith("{") or base.startswith("\\")):
                base = f"{{{base}}}"
            return f"{base}_{{{sub}}}"

        if name == "sSubSup":
            base_el = node.find("m:e", NSMAP)
            sub_el = node.find("m:sub", NSMAP)
            sup_el = node.find("m:sup", NSMAP)
            base = _convert(base_el) if base_el is not None else ""
            sub = _convert(sub_el) if sub_el is not None else ""
            sup = _convert(sup_el) if sup_el is not None else ""
            return f"{base}_{{{sub}}}^{{{sup}}}"

        if name == "rad":
            deg_el = node.find("m:deg", NSMAP)
            e_el = node.find("m:e", NSMAP)
            deg = _convert(deg_el) if deg_el is not None else ""
            inner = _convert(e_el) if e_el is not None else ""
            if deg:
                return rf"\sqrt[{deg}]{{{inner}}}"
            return rf"\sqrt{{{inner}}}"

        if name == "nary":
            pr = node.find("m:naryPr", NSMAP)
            chr_el = pr.find("m:chr", NSMAP) if pr is not None else None
            op_char = chr_el.get(_mtag("val"), "∑") if chr_el is not None else "∑"
            op_latex = UNICODE_TO_LATEX.get(op_char, r"\sum")
            sub_el = node.find("m:sub", NSMAP)
            sup_el = node.find("m:sup", NSMAP)
            e_el = node.find("m:e", NSMAP)
            sub = _convert(sub_el) if sub_el is not None else ""
            sup = _convert(sup_el) if sup_el is not None else ""
            body = _convert(e_el) if e_el is not None else ""
            parts = [op_latex]
            if sub:
                parts.append(f"_{{{sub}}}")
            if sup:
                parts.append(f"^{{{sup}}}")
            if body:
                parts.append(f" {body}")
            return "".join(parts)

        if name == "d":
            pr = node.find("m:dPr", NSMAP)
            beg_chr = "("
            end_chr = ")"
            if pr is not None:
                b = pr.find("m:begChr", NSMAP)
                e = pr.find("m:endChr", NSMAP)
                if b is not None and _mtag("val") in b.attrib:
                    beg_chr = b.attrib[_mtag("val")]
                if e is not None and _mtag("val") in e.attrib:
                    end_chr = e.attrib[_mtag("val")]
            beg_l = r"\{" if beg_chr == "{" else (beg_chr or ".")
            end_l = r"\}" if end_chr == "}" else (end_chr or ".")
            elems = [_convert(el) for el in node.findall("m:e", NSMAP)]
            return rf"\left{beg_l}{', '.join(elems)}\right{end_l}"

        if name == "m":
            rows_latex: list[str] = []
            for mr in node.findall("m:mr", NSMAP):
                cells = [_convert(cell) for cell in mr.findall("m:e", NSMAP)]
                rows_latex.append(" & ".join(cells))
            inner = r" \\ ".join(rows_latex)
            return rf"\begin{{bmatrix}} {inner} \end{{bmatrix}}"

        if name == "func":
            fname_el = node.find("m:fName", NSMAP)
            e_el = node.find("m:e", NSMAP)
            fname = _convert(fname_el).strip() if fname_el is not None else ""
            arg = _convert(e_el).strip() if e_el is not None else ""
            if fname in KNOWN_MATH_FUNCS:
                fname = f"\\{fname}"
            elif fname and not fname.startswith("\\"):
                fname = rf"\operatorname{{{fname}}}"
            return f"{fname} {arg}".strip()

        if name == "acc":
            pr = node.find("m:accPr", NSMAP)
            chr_el = pr.find("m:chr", NSMAP) if pr is not None else None
            acc_char = chr_el.get(_mtag("val"), "^") if chr_el is not None else "^"
            e_el = node.find("m:e", NSMAP)
            inner = _convert(e_el) if e_el is not None else ""
            acc_map = {"\u0302": "hat", "^": "hat", "\u0304": "bar", "\u20d7": "vec", "\u0303": "tilde", "\u0307": "dot"}
            cmd = acc_map.get(acc_char, "hat")
            return rf"\{cmd}{{{inner}}}"

        if name == "bar":
            e_el = node.find("m:e", NSMAP)
            inner = _convert(e_el) if e_el is not None else ""
            return rf"\overline{{{inner}}}"

        if name == "limLow":
            e_el = node.find("m:e", NSMAP)
            lim_el = node.find("m:lim", NSMAP)
            base = _convert(e_el) if e_el is not None else ""
            lim = _convert(lim_el) if lim_el is not None else ""
            if base in KNOWN_MATH_FUNCS:
                base = f"\\{base}"
            return f"{base}_{{{lim}}}"

        if name in ("rPr", "ctrlPr", "fPr", "dPr", "naryPr", "mPr", "radPr", "accPr", "barPr"):
            return ""

        # Fallback: traverse children
        child_text = "".join(_convert(child) for child in node)
        if name not in ("eqArr", "box", "borderBox", "groupChr"):
            warnings.append(f"Approximate conversion for OMML element <m:{name}>")
        return child_text

    latex = _convert(omml_element).strip()
    latex = re.sub(r"\s+", " ", latex)
    return latex, warnings


def _make_omml_run(text: str) -> etree._Element:
    r = etree.Element(_mtag("r"))
    rpr = etree.SubElement(r, _wtag("rPr"))
    rfonts = etree.SubElement(rpr, _wtag("rFonts"))
    rfonts.set(_wtag("ascii"), "Cambria Math")
    rfonts.set(_wtag("hAnsi"), "Cambria Math")
    t = etree.SubElement(r, _mtag("t"))
    t.text = text
    return r


def _wrap_e(children: list[etree._Element]) -> etree._Element:
    e = etree.Element(_mtag("e"))
    for ch in children:
        e.append(ch)
    return e


def latex_to_omml(latex: str, is_display: bool = True) -> tuple[etree._Element, list[str]]:
    """Convert LaTeX math string to an editable OMML element (m:oMathPara or m:oMath).

    Supports fractions, superscripts, subscripts, roots, n-ary sums/integrals,
    matrices, delimiters, Greek letters, and mathematical operators natively.
    """
    warnings: list[str] = []
    cleaned = latex.strip()
    for wrapper in (r"\[", r"\]", "$$", "$"):
        cleaned = cleaned.replace(wrapper, "")
    cleaned = cleaned.strip()

    # Tokenize simplified recursive descent parser for LaTeX math -> OMML
    pos = 0
    n = len(cleaned)

    def _skip_ws() -> None:
        nonlocal pos
        while pos < n and cleaned[pos].isspace():
            pos += 1

    def _read_group() -> str:
        nonlocal pos
        _skip_ws()
        if pos >= n:
            return ""
        if cleaned[pos] == "{":
            depth = 1
            pos += 1
            start = pos
            while pos < n and depth > 0:
                if cleaned[pos] == "{" and (pos == 0 or cleaned[pos - 1] != "\\"):
                    depth += 1
                elif cleaned[pos] == "}" and (pos == 0 or cleaned[pos - 1] != "\\"):
                    depth -= 1
                pos += 1
            return cleaned[start : pos - 1].strip()
        if cleaned[pos] == "\\":
            start = pos
            pos += 1
            while pos < n and cleaned[pos].isalpha():
                pos += 1
            return cleaned[start:pos]
        ch = cleaned[pos]
        pos += 1
        return ch

    def _parse_expr(stop_tokens: tuple[str, ...] = ()) -> list[etree._Element]:
        nonlocal pos
        nodes: list[etree._Element] = []
        while pos < n:
            for st in stop_tokens:
                if cleaned.startswith(st, pos):
                    return nodes

            ch = cleaned[pos]
            if ch.isspace():
                pos += 1
                continue

            if ch == "{":
                inner = _read_group()
                sub_nodes = _parse_subexpr(inner)
                nodes.extend(sub_nodes)
                nodes = _attach_scripts(nodes)
                continue

            if ch in ("_", "^"):
                nodes = _attach_scripts(nodes)
                continue

            if ch == "\\":
                # Check \begin{bmatrix} etc.
                if cleaned.startswith(r"\begin{", pos):
                    end_brace = cleaned.find("}", pos + 7)
                    if end_brace != -1:
                        env_name = cleaned[pos + 7 : end_brace]
                        end_tag = rf"\end{{{env_name}}}"
                        end_idx = cleaned.find(end_tag, end_brace + 1)
                        if end_idx != -1:
                            body = cleaned[end_brace + 1 : end_idx]
                            pos = end_idx + len(end_tag)
                            if "matrix" in env_name:
                                nodes.append(_build_matrix_omml(body))
                            else:
                                nodes.extend(_parse_subexpr(body))
                            continue

                start = pos
                pos += 1
                if pos < n and not cleaned[pos].isalpha():
                    cmd = cleaned[start : pos + 1]
                    pos += 1
                else:
                    while pos < n and cleaned[pos].isalpha():
                        pos += 1
                    cmd = cleaned[start:pos]

                if cmd in (r"\frac", r"\dfrac", r"\tfrac"):
                    num_str = _read_group()
                    den_str = _read_group()
                    f_el = etree.Element(_mtag("f"))
                    num_el = etree.SubElement(f_el, _mtag("num"))
                    for c in _parse_subexpr(num_str):
                        num_el.append(c)
                    den_el = etree.SubElement(f_el, _mtag("den"))
                    for c in _parse_subexpr(den_str):
                        den_el.append(c)
                    nodes.append(f_el)
                elif cmd == r"\sqrt":
                    _skip_ws()
                    deg_str = ""
                    if pos < n and cleaned[pos] == "[":
                        end_b = cleaned.find("]", pos)
                        if end_b != -1:
                            deg_str = cleaned[pos + 1 : end_b]
                            pos = end_b + 1
                    body_str = _read_group()
                    rad_el = etree.Element(_mtag("rad"))
                    rad_pr = etree.SubElement(rad_el, _mtag("radPr"))
                    deg_hide = etree.SubElement(rad_pr, _mtag("degHide"))
                    deg_hide.set(_mtag("val"), "0" if deg_str else "1")
                    deg_el = etree.SubElement(rad_el, _mtag("deg"))
                    if deg_str:
                        for c in _parse_subexpr(deg_str):
                            deg_el.append(c)
                    e_el = etree.SubElement(rad_el, _mtag("e"))
                    for c in _parse_subexpr(body_str):
                        e_el.append(c)
                    nodes.append(rad_el)
                elif cmd in (r"\sum", r"\prod", r"\int", r"\iint"):
                    op_map = {r"\sum": "∑", r"\prod": "∏", r"\int": "∫", r"\iint": "∬"}
                    sub_str, sup_str = _consume_scripts()
                    nary = etree.Element(_mtag("nary"))
                    npr = etree.SubElement(nary, _mtag("naryPr"))
                    chr_el = etree.SubElement(npr, _mtag("chr"))
                    chr_el.set(_mtag("val"), op_map[cmd])
                    sub_el = etree.SubElement(nary, _mtag("sub"))
                    for c in _parse_subexpr(sub_str):
                        sub_el.append(c)
                    sup_el = etree.SubElement(nary, _mtag("sup"))
                    for c in _parse_subexpr(sup_str):
                        sup_el.append(c)
                    e_el = etree.SubElement(nary, _mtag("e"))
                    nodes.append(nary)
                    # Attach following factor inside nary e if any? Leave sequential for compatibility.
                    continue
                elif cmd in (r"\hat", r"\bar", r"\overline", r"\vec", r"\tilde"):
                    body_str = _read_group()
                    if cmd in (r"\bar", r"\overline"):
                        bar_el = etree.Element(_mtag("bar"))
                        e_el = etree.SubElement(bar_el, _mtag("e"))
                        for c in _parse_subexpr(body_str):
                            e_el.append(c)
                        nodes.append(bar_el)
                    else:
                        acc_map = {r"\hat": "\u0302", r"\vec": "\u20d7", r"\tilde": "\u0303"}
                        acc_el = etree.Element(_mtag("acc"))
                        apr = etree.SubElement(acc_el, _mtag("accPr"))
                        achr = etree.SubElement(apr, _mtag("chr"))
                        achr.set(_mtag("val"), acc_map.get(cmd, "\u0302"))
                        e_el = etree.SubElement(acc_el, _mtag("e"))
                        for c in _parse_subexpr(body_str):
                            e_el.append(c)
                        nodes.append(acc_el)
                elif cmd in (r"\text", r"\mathrm", r"\mathbf", r"\operatorname", r"\mathcal"):
                    txt = _read_group()
                    nodes.append(_make_omml_run(txt))
                elif cmd in (r"\left", r"\right"):
                    # consume delimiter token cleanly
                    _skip_ws()
                    if pos < n:
                        if cleaned[pos] == "\\" and pos + 1 < n:
                            delim = cleaned[pos + 1]
                            pos += 2
                        else:
                            delim = cleaned[pos]
                            pos += 1
                        if delim != ".":
                            nodes.append(_make_omml_run(delim))
                elif cmd in LATEX_TO_UNICODE:
                    nodes.append(_make_omml_run(LATEX_TO_UNICODE[cmd]))
                elif cmd.lstrip("\\") in KNOWN_MATH_FUNCS:
                    nodes.append(_make_omml_run(cmd.lstrip("\\")))
                elif cmd in (r"\{", r"\}", r"\|", r"\,", r"\;", r"\!", r"\ "):
                    sym = {"\\{": "{", "\\}": "}", "\\|": "‖"}.get(cmd, " ")
                    nodes.append(_make_omml_run(sym))
                else:
                    warnings.append(f"Unmapped LaTeX math command '{cmd}' preserved as literal text")
                    nodes.append(_make_omml_run(cmd))

                nodes = _attach_scripts(nodes)
                continue

            # Regular character or identifier chunk
            start = pos
            while pos < n and cleaned[pos] not in "\\{}^_ \t\n\r":
                pos += 1
            token = cleaned[start:pos]
            if len(token) > 1 and token[-1] in ("_", "^"):
                token = token[:-1]
            # Emit individual chars or identifier
            nodes.append(_make_omml_run(token))
            nodes = _attach_scripts(nodes)

        return nodes

    def _consume_scripts() -> tuple[str, str]:
        nonlocal pos
        sub_s = ""
        sup_s = ""
        for _ in range(2):
            _skip_ws()
            if pos < n and cleaned[pos] == "_":
                pos += 1
                sub_s = _read_group()
            elif pos < n and cleaned[pos] == "^":
                pos += 1
                sup_s = _read_group()
        return sub_s, sup_s

    def _attach_scripts(nodes: list[etree._Element]) -> list[etree._Element]:
        _skip_ws()
        if not nodes or pos >= n or cleaned[pos] not in ("_", "^"):
            return nodes
        sub_s, sup_s = _consume_scripts()
        base = nodes.pop()
        if sub_s and sup_s:
            el = etree.Element(_mtag("sSubSup"))
            el.append(_wrap_e([base]))
            sub_el = etree.SubElement(el, _mtag("sub"))
            for c in _parse_subexpr(sub_s):
                sub_el.append(c)
            sup_el = etree.SubElement(el, _mtag("sup"))
            for c in _parse_subexpr(sup_s):
                sup_el.append(c)
            nodes.append(el)
        elif sub_s:
            el = etree.Element(_mtag("sSub"))
            el.append(_wrap_e([base]))
            sub_el = etree.SubElement(el, _mtag("sub"))
            for c in _parse_subexpr(sub_s):
                sub_el.append(c)
            nodes.append(el)
        elif sup_s:
            el = etree.Element(_mtag("sSup"))
            el.append(_wrap_e([base]))
            sup_el = etree.SubElement(el, _mtag("sup"))
            for c in _parse_subexpr(sup_s):
                sup_el.append(c)
            nodes.append(el)
        return nodes

    def _parse_subexpr(sub_latex: str) -> list[etree._Element]:
        if not sub_latex:
            return []
        el, sub_warn = latex_to_omml(sub_latex, is_display=False)
        warnings.extend(sub_warn)
        return list(el)

    def _build_matrix_omml(body: str) -> etree._Element:
        d_el = etree.Element(_mtag("d"))
        dpr = etree.SubElement(d_el, _mtag("dPr"))
        b = etree.SubElement(dpr, _mtag("begChr"))
        b.set(_mtag("val"), "[")
        e = etree.SubElement(dpr, _mtag("endChr"))
        e.set(_mtag("val"), "]")
        de = etree.SubElement(d_el, _mtag("e"))
        m_el = etree.SubElement(de, _mtag("m"))
        rows = [r.strip() for r in re.split(r"\\\\", body) if r.strip()]
        for row in rows:
            mr = etree.SubElement(m_el, _mtag("mr"))
            cols = [c.strip() for c in row.split("&")]
            for col in cols:
                cell_e = etree.SubElement(mr, _mtag("e"))
                for child in _parse_subexpr(col):
                    cell_e.append(child)
        return d_el

    parsed_nodes = _parse_expr()
    omath = etree.Element(_mtag("oMath"), nsmap={"m": OMML_NS, "w": W_NS})
    for node in parsed_nodes:
        omath.append(node)

    if is_display:
        omath_para = etree.Element(_mtag("oMathPara"), nsmap={"m": OMML_NS, "w": W_NS})
        omath_para.append(omath)
        return omath_para, warnings
    return omath, warnings


def validate_latex_math(latex: str) -> list[str]:
    """Validate LaTeX mathematical expression syntax and return issue messages."""
    issues: list[str] = []
    if not latex or not latex.strip():
        issues.append("Empty mathematical expression.")
        return issues

    # Check balanced braces (excluding escaped \{ \})
    depth = 0
    i = 0
    while i < len(latex):
        ch = latex[i]
        if ch == "\\" and i + 1 < len(latex):
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                issues.append("Unmatched closing brace '}' in math expression.")
                break
        i += 1
    if depth > 0:
        issues.append(f"Unclosed opening brace '{{' ({depth} unclosed) in math expression.")

    left_count = len(re.findall(r"\\left\b", latex))
    right_count = len(re.findall(r"\\right\b", latex))
    if left_count != right_count:
        issues.append(
            f"Mismatched \\left ({left_count}) and \\right ({right_count}) delimiters."
        )

    begins = re.findall(r"\\begin\{([^}]+)\}", latex)
    ends = re.findall(r"\\end\{([^}]+)\}", latex)
    if begins != ends:
        issues.append(f"Mismatched environments inside math: begin={begins}, end={ends}.")

    return issues


def extract_equation_from_omml(
    omml_el: etree._Element,
    eq_id: str,
    is_display: bool = True,
    number: Optional[int] = None,
) -> EquationBlock:
    """Create an EquationBlock from an OMML XML element."""
    latex, warnings = omml_to_latex(omml_el)
    omml_str = etree.tostring(omml_el, encoding="unicode")
    mathml_str = latex_to_mathml(latex)
    unicode_str = latex_to_unicode_math(latex)
    return EquationBlock(
        eq_id=eq_id,
        latex=latex,
        omml_xml=omml_str,
        mathml=mathml_str,
        unicode_math=unicode_str,
        is_display=is_display,
        number=number,
        conversion_warnings=warnings,
    )


def latex_to_mathml(latex: str) -> Optional[str]:
    """Convert a LaTeX math string to MathML XML using latex2mathml."""
    try:
        import latex2mathml.converter

        cleaned = latex.strip().strip("$")
        if not cleaned:
            return None
        return latex2mathml.converter.convert(cleaned)
    except Exception:
        return None


def mathml_to_latex(mathml_xml: str) -> str:
    """Convert basic MathML XML into LaTeX math expression."""
    try:
        root = etree.fromstring(mathml_xml.encode("utf-8"))
    except Exception:
        return ""

    def _walk(node: etree._Element) -> str:
        tag = _localname(node.tag)
        txt = (node.text or "").strip()
        if tag in ("math", "mrow", "mstyle"):
            return " ".join(_walk(c) for c in node).strip()
        if tag in ("mi", "mn", "mo", "mtext"):
            return UNICODE_TO_LATEX.get(txt, txt)
        if tag == "mfrac":
            kids = list(node)
            num = _walk(kids[0]) if len(kids) > 0 else ""
            den = _walk(kids[1]) if len(kids) > 1 else ""
            return rf"\frac{{{num}}}{{{den}}}"
        if tag == "msqrt":
            inner = " ".join(_walk(c) for c in node).strip()
            return rf"\sqrt{{{inner}}}"
        if tag == "msup":
            kids = list(node)
            b = _walk(kids[0]) if len(kids) > 0 else ""
            s = _walk(kids[1]) if len(kids) > 1 else ""
            return f"{b}^{{{s}}}"
        if tag == "msub":
            kids = list(node)
            b = _walk(kids[0]) if len(kids) > 0 else ""
            s = _walk(kids[1]) if len(kids) > 1 else ""
            return f"{b}_{{{s}}}"
        if tag == "msubsup":
            kids = list(node)
            b = _walk(kids[0]) if len(kids) > 0 else ""
            sb = _walk(kids[1]) if len(kids) > 1 else ""
            sp = _walk(kids[2]) if len(kids) > 2 else ""
            return f"{b}_{{{sb}}}^{{{sp}}}"
        return " ".join(_walk(c) for c in node).strip() or txt

    return re.sub(r"\s+", " ", _walk(root)).strip()


def latex_to_unicode_math(latex: str) -> str:
    """Convert LaTeX math symbols into readable Unicode mathematical notation."""
    out = latex.strip()
    for cmd, uni in sorted(LATEX_TO_UNICODE.items(), key=lambda kv: len(kv[0]), reverse=True):
        out = out.replace(cmd, uni)
    out = re.sub(r"\\frac\{([^}]*)\}\{([^}]*)\}", r"(\1)/(\2)", out)
    out = re.sub(r"\\sqrt\{([^}]*)\}", r"√(\1)", out)
    return re.sub(r"\s+", " ", out).strip()


def extract_equation_from_image(image_path: str) -> tuple[Optional[str], str]:
    """Attempt mathematical OCR on an equation image using installed OCR/math-OCR engines.

    Returns ``(latex_or_none, status_message)``.
    """
    try:
        from pix2tex.cli import LatexOCR  # type: ignore
        from PIL import Image

        model = LatexOCR()
        latex = str(model(Image.open(image_path))).strip()
        return latex, "pix2tex"
    except Exception:
        pass

    try:
        import pytesseract  # type: ignore
        from PIL import Image

        txt = pytesseract.image_to_string(Image.open(image_path)).strip()
        return (txt or None), "pytesseract-fallback"
    except Exception:
        return None, "Mathematical OCR unavailable (install pix2tex or pytesseract + Tesseract)."
