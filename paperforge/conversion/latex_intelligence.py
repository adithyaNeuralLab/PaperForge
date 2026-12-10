"""Advanced LaTeX intelligence: package resolution, diagnostics, syntax repair, and Overleaf export."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from paperforge.utils.file_manager import create_zip_archive, ensure_dir, safe_output_path


PACKAGE_TRIGGERS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\\begin\{tikzpicture\}|\\tikz\b"), r"\usepackage{tikz}"),
    (re.compile(r"\\begin\{algorithm\}|\\begin\{algorithmic\}"), r"\usepackage{algorithm,algorithmic}"),
    (re.compile(r"\\begin\{algorithm2e\}"), r"\usepackage[ruled,vlined]{algorithm2e}"),
    (re.compile(r"\\begin\{(?:theorem|lemma|definition|proposition|corollary|proof)\}"), r"\usepackage{amsthm}"),
    (re.compile(r"\\begin\{lstlisting\}|\\lstinputlisting"), r"\usepackage{listings}"),
    (re.compile(r"\\begin\{minted\}"), r"\usepackage{minted}"),
    (re.compile(r"\\ce\{"), r"\usepackage[version=4]{mhchem}"),
    (re.compile(r"\\chemfig\{"), r"\usepackage{chemfig}"),
    (re.compile(r"\\begin\{longtable\}"), r"\usepackage{longtable}"),
    (re.compile(r"\\begin\{sidewaystable\}|\\begin\{landscape\}"), r"\usepackage{rotating,pdflscape}"),
    (re.compile(r"\\begin\{subfigure\}|\\subfloat\b"), r"\usepackage{subcaption}"),
    (re.compile(r"\\toprule|\\midrule|\\bottomrule"), r"\usepackage{booktabs}"),
    (re.compile(r"\\multirow\{"), r"\usepackage{multirow}"),
    (re.compile(r"\\includegraphics"), r"\usepackage{graphicx}"),
    (re.compile(r"\\href\{|\\url\{"), r"\usepackage[hidelinks]{hyperref}"),
    (re.compile(r"\\frac\{|\\begin\{align|\\mathcal\{|\\mathbb\{"), r"\usepackage{amsmath,amssymb,amsfonts}"),
]


@dataclass
class LatexDiagnostic:
    """Diagnostic issue detected in LaTeX source."""

    code: str
    severity: str  # "error" | "warning" | "info"
    message: str
    line_number: Optional[int] = None
    auto_fixable: bool = False


@dataclass
class LatexRepairResult:
    """Output of interactive/automated LaTeX syntax repair."""

    repaired_tex: str
    diagnostics_before: list[LatexDiagnostic] = field(default_factory=list)
    diagnostics_after: list[LatexDiagnostic] = field(default_factory=list)
    applied_fixes: list[str] = field(default_factory=list)
    resolved_packages: list[str] = field(default_factory=list)
    recognized_special_constructs: list[str] = field(default_factory=list)


class LatexIntelligenceEngine:
    """Inspects, repairs, resolves packages, and packages LaTeX projects for Overleaf."""

    def analyze_dependencies(self, tex_source: str) -> tuple[list[str], list[str]]:
        """Detect required packages and special constructs (TikZ, algorithms, theorems, listings, chemistry)."""
        needed: list[str] = []
        specials: list[str] = []
        for pat, pkg_stmt in PACKAGE_TRIGGERS:
            if pat.search(tex_source):
                if pkg_stmt not in needed:
                    needed.append(pkg_stmt)
                if "tikz" in pkg_stmt:
                    specials.append("tikz")
                elif "algorithm" in pkg_stmt:
                    specials.append("algorithms")
                elif "amsthm" in pkg_stmt:
                    specials.append("theorems")
                elif "listings" in pkg_stmt or "minted" in pkg_stmt:
                    specials.append("code_listings")
                elif "mhchem" in pkg_stmt or "chemfig" in pkg_stmt:
                    specials.append("chemistry")
                elif "longtable" in pkg_stmt:
                    specials.append("multipage_table")
                elif "rotating" in pkg_stmt:
                    specials.append("landscape_table")
                elif "subcaption" in pkg_stmt:
                    specials.append("subfigures")
        return needed, sorted(set(specials))

    def diagnose(self, tex_source: str, project_dir: Optional[Path] = None) -> list[LatexDiagnostic]:
        """Detect missing packages, undefined references, missing citations, and syntax errors."""
        diagnostics: list[LatexDiagnostic] = []

        # 1. Missing \documentclass or \begin{document}
        if r"\documentclass" not in tex_source:
            diagnostics.append(
                LatexDiagnostic("TEX_NO_DOC_CLASS", "error", "Missing \\documentclass declaration.", auto_fixable=False)
            )
        if r"\begin{document}" not in tex_source or r"\end{document}" not in tex_source:
            diagnostics.append(
                LatexDiagnostic("TEX_MISSING_DOC_ENV", "error", "Missing \\begin{document} or \\end{document}.", auto_fixable=True)
            )

        # 2. Missing package imports
        needed_pkgs, _ = self.analyze_dependencies(tex_source)
        declared_pkgs = set(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", tex_source))
        declared_flat = {p.strip() for grp in declared_pkgs for p in grp.split(",")}

        for stmt in needed_pkgs:
            m = re.search(r"\{([^}]+)\}", stmt)
            if m:
                pkgs = [p.strip() for p in m.group(1).split(",")]
                missing = [p for p in pkgs if p not in declared_flat]
                if missing:
                    diagnostics.append(
                        LatexDiagnostic(
                            "TEX_MISSING_PACKAGE",
                            "warning",
                            f"Constructs require missing package(s): {', '.join(missing)}.",
                            auto_fixable=True,
                        )
                    )

        # 3. Undefined \ref / \eqref labels
        defined_labels = set(re.findall(r"\\label\{([^}]+)\}", tex_source))
        used_refs = set(re.findall(r"\\(?:eq|auto|page)?ref\{([^}]+)\}", tex_source))
        for r in sorted(used_refs - defined_labels):
            diagnostics.append(
                LatexDiagnostic("TEX_UNDEFINED_REF", "warning", f"Undefined cross-reference \\ref{{{r}}}.")
            )

        # 4. Missing bibliography keys if inline \bibitem used or .bib present
        bib_keys = set(re.findall(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", tex_source))
        if project_dir:
            for bib_file in project_dir.glob("*.bib"):
                bib_txt = bib_file.read_text(encoding="utf-8", errors="ignore")
                bib_keys.update(re.findall(r"@\w+\s*\{\s*([^,\s]+)\s*,", bib_txt))
        cited = set()
        for grp in re.findall(r"\\cite[pt]?\{([^}]+)\}", tex_source):
            for k in grp.split(","):
                if k.strip():
                    cited.add(k.strip())
        if bib_keys:
            for ck in sorted(cited - bib_keys):
                diagnostics.append(
                    LatexDiagnostic("TEX_UNDEFINED_CITE", "warning", f"Undefined citation key '{ck}'.")
                )

        # 5. Mismatched \begin{...} and \end{...}
        stack: list[str] = []
        for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", tex_source):
            kind, env = m.group(1), m.group(2)
            if kind == "begin":
                stack.append(env)
            else:
                if not stack or stack[-1] != env:
                    diagnostics.append(
                        LatexDiagnostic("TEX_MISMATCHED_ENV", "error", f"Mismatched \\end{{{env}}} environment.", auto_fixable=True)
                    )
                else:
                    stack.pop()
        for unclosed in stack:
            diagnostics.append(
                LatexDiagnostic("TEX_UNCLOSED_ENV", "error", f"Unclosed environment \\begin{{{unclosed}}}.", auto_fixable=True)
            )

        # 6. Unbalanced curly braces
        bal = 0
        i = 0
        while i < len(tex_source):
            if tex_source[i] == "\\" and i + 1 < len(tex_source):
                i += 2
                continue
            if tex_source[i] == "{":
                bal += 1
            elif tex_source[i] == "}":
                bal -= 1
            i += 1
        if bal != 0:
            diagnostics.append(
                LatexDiagnostic("TEX_UNBALANCED_BRACES", "error", f"Unbalanced curly braces (delta={bal}).", auto_fixable=(bal > 0))
            )

        return diagnostics

    def repair_latex(
        self,
        tex_source: str,
        project_dir: Optional[Path] = None,
        interactive_decisions: Optional[dict[str, bool]] = None,
    ) -> LatexRepairResult:
        """Repair common LaTeX syntax & dependency errors cleanly and deterministically."""
        before = self.diagnose(tex_source, project_dir=project_dir)
        repaired = tex_source
        fixes: list[str] = []
        decisions = interactive_decisions or {}

        # 1. Inject missing required \usepackage statements after \documentclass
        if decisions.get("add_missing_packages", True):
            needed_pkgs, specials = self.analyze_dependencies(repaired)
            declared_pkgs = set(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", repaired))
            declared_flat = {p.strip() for grp in declared_pkgs for p in grp.split(",")}
            to_insert: list[str] = []
            for stmt in needed_pkgs:
                m = re.search(r"\{([^}]+)\}", stmt)
                if m:
                    pkgs = [p.strip() for p in m.group(1).split(",")]
                    if any(p not in declared_flat for p in pkgs):
                        to_insert.append(stmt)
                        declared_flat.update(pkgs)
            if to_insert:
                dc_m = re.search(r"(\\documentclass(?:\[[^\]]*\])?\{[^}]+\})", repaired)
                block = "\n".join(to_insert)
                if dc_m:
                    idx = dc_m.end()
                    repaired = repaired[:idx] + "\n" + block + repaired[idx:]
                else:
                    repaired = block + "\n" + repaired
                fixes.append(f"Added missing packages: {', '.join(to_insert)}")
        else:
            _, specials = self.analyze_dependencies(repaired)

        # 2. Close unclosed environments before \end{document}
        if decisions.get("close_unclosed_envs", True):
            stack: list[str] = []
            for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", repaired):
                if m.group(1) == "begin":
                    stack.append(m.group(2))
                elif stack and stack[-1] == m.group(2):
                    stack.pop()
            if stack:
                closings = "\n".join(rf"\end{{{env}}}" for env in reversed(stack))
                if r"\end{document}" in repaired and "document" not in stack:
                    repaired = repaired.replace(r"\end{document}", closings + "\n" + r"\end{document}")
                else:
                    repaired = repaired.rstrip() + "\n" + closings + "\n"
                fixes.append(f"Closed unclosed environment(s): {', '.join(stack)}")

        # 3. Balance positive missing closing braces
        if decisions.get("balance_braces", True):
            bal = 0
            i = 0
            while i < len(repaired):
                if repaired[i] == "\\" and i + 1 < len(repaired):
                    i += 2
                    continue
                if repaired[i] == "{":
                    bal += 1
                elif repaired[i] == "}":
                    bal -= 1
                i += 1
            if bal > 0:
                repaired = repaired.rstrip() + ("}" * bal) + "\n"
                fixes.append(f"Appended {bal} missing closing brace(s) '}}'.")

        after = self.diagnose(repaired, project_dir=project_dir)
        resolved_pkgs, _ = self.analyze_dependencies(repaired)
        return LatexRepairResult(
            repaired_tex=repaired,
            diagnostics_before=before,
            diagnostics_after=after,
            applied_fixes=fixes,
            resolved_packages=resolved_pkgs,
            recognized_special_constructs=specials,
        )

    def export_overleaf_project(
        self,
        tex_path: str | Path,
        output_zip: str | Path,
    ) -> Path:
        """Create an Overleaf-ready ZIP project with normalized relative paths and instructions."""
        src_tex = Path(tex_path)
        proj_dir = src_tex.parent
        out_zip = safe_output_path(output_zip)

        # Write Overleaf quickstart guide alongside project
        readme = proj_dir / "OVERLEAF_README.txt"
        readme.write_text(
            f"Overleaf Import Guide (PaperForge AI)\n"
            f"Main LaTeX file: {src_tex.name}\n"
            f"1. Upload this ZIP in Overleaf -> New Project -> Upload Project.\n"
            f"2. Set Compiler to pdfLaTeX (or XeLaTeX for Unicode/non-Latin scripts).\n"
            f"3. Ensure Main document is set to {src_tex.name}.\n",
            encoding="utf-8",
        )
        return create_zip_archive(proj_dir, out_zip)
