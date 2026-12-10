"""Citation and bibliography integrity validator."""

from __future__ import annotations

import re

from paperforge.extraction.reference_extractor import detect_duplicate_references
from paperforge.models import ResearchPaperIR, ValidationIssue


CITE_NUM_RE = re.compile(r"\[(\d+(?:\s*[-–,]\s*\d+)*)\]")


class CitationValidator:
    """Validates in-text citations, bibliography entries, duplicates, and metadata completeness."""

    def validate(self, ir: ResearchPaperIR) -> tuple[list[ValidationIssue], list[str]]:
        issues: list[ValidationIssue] = []
        passed: list[str] = []

        bib_keys = {e.key for e in ir.bibliography}
        bib_nums = {e.number or idx for idx, e in enumerate(ir.bibliography, start=1)}

        cited_keys: set[str] = set()
        cited_nums: set[int] = set()

        for blk in ir.all_blocks():
            for run in blk.runs:
                for ck in run.citation_keys:
                    if ck.startswith("ref_") and ck[4:].isdigit():
                        cited_nums.add(int(ck[4:]))
                    else:
                        cited_keys.add(ck)
            # Also scan plain text for [n] citations
            if blk.text:
                for m in CITE_NUM_RE.finditer(blk.text):
                    for part in m.group(1).split(","):
                        part = part.strip()
                        if part.isdigit():
                            cited_nums.add(int(part))

        # Broken citations
        broken_keys = sorted(k for k in cited_keys if k not in bib_keys)
        broken_nums = sorted(n for n in cited_nums if n not in bib_nums)
        if broken_keys:
            issues.append(
                ValidationIssue(
                    code="CITE_BROKEN_KEY",
                    category="citation",
                    severity="error",
                    message=f"Citation key(s) have no matching bibliography entry: {', '.join(broken_keys)}.",
                    recommendation="Add missing entries to the bibliography or fix citation keys.",
                )
            )
        if broken_nums:
            issues.append(
                ValidationIssue(
                    code="CITE_BROKEN_NUMBER",
                    category="citation",
                    severity="error",
                    message=f"In-text citation number(s) [{', '.join(map(str, broken_nums))}] have no matching reference.",
                    recommendation="Verify reference numbering matches all in-text [n] citations.",
                )
            )
        if not broken_keys and not broken_nums and (cited_keys or cited_nums):
            passed.append("All in-text citations resolve to bibliography entries.")

        # Uncited (orphan) bibliography entries
        if ir.bibliography:
            uncited: list[str] = []
            for idx, entry in enumerate(ir.bibliography, start=1):
                num = entry.number or idx
                if entry.key not in cited_keys and num not in cited_nums:
                    uncited.append(f"[{num}] {entry.key}")
            if uncited:
                issues.append(
                    ValidationIssue(
                        code="CITE_UNCITED_REF",
                        category="citation",
                        severity="warning",
                        message=f"Uncited bibliography entries found: {', '.join(uncited[:8])}.",
                        recommendation="Cite every reference in the paper body or remove unused entries.",
                    )
                )
            else:
                passed.append("Every bibliography entry is cited in the text.")

        # Duplicate references
        dup_refs = detect_duplicate_references(ir.bibliography)
        if dup_refs:
            for orig, dup in dup_refs:
                issues.append(
                    ValidationIssue(
                        code="CITE_DUPLICATE_REF",
                        category="citation",
                        severity="warning",
                        message=f"Duplicate bibliography entry detected: '{dup.key}' duplicates '{orig.key}'.",
                        recommendation="Merge duplicate bibliography entries and update citation keys.",
                    )
                )
        elif ir.bibliography:
            passed.append("No duplicate bibliography entries detected.")

        # Incomplete bibliographic metadata
        for entry in ir.bibliography:
            if entry.incomplete_fields:
                issues.append(
                    ValidationIssue(
                        code="CITE_INCOMPLETE_METADATA",
                        category="citation",
                        severity="info",
                        message=f"Reference '{entry.key}' is missing field(s): {', '.join(entry.incomplete_fields)}.",
                        recommendation="Verify reference metadata against original publication without fabricating details.",
                    )
                )

        return issues, passed
