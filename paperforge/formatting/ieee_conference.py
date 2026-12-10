"""IEEE Conference template specification and canonical section order."""

from __future__ import annotations

from paperforge.formatting.style_manager import TemplateSpec
from paperforge.models import IEEESectionRole


IEEE_CONFERENCE_SECTION_ORDER: list[tuple[IEEESectionRole, str]] = [
    (IEEESectionRole.INTRODUCTION, "Introduction"),
    (IEEESectionRole.RELATED_WORK, "Related Work"),
    (IEEESectionRole.METHODOLOGY, "Proposed Methodology"),
    (IEEESectionRole.EXPERIMENTAL_SETUP, "Experimental Setup"),
    (IEEESectionRole.RESULTS_DISCUSSION, "Results and Discussion"),
    (IEEESectionRole.CONCLUSION, "Conclusion"),
]


def to_roman(num: int) -> str:
    """Convert positive integer to uppercase Roman numeral."""
    if num <= 0:
        return str(num)
    val = [1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1]
    syms = ["M", "CM", "D", "CD", "C", "XC", "L", "XL", "X", "IX", "V", "IV", "I"]
    res = []
    n = num
    for v, s in zip(val, syms):
        while n >= v:
            res.append(s)
            n -= v
    return "".join(res)


def to_alpha_label(index: int) -> str:
    """Convert 1-based index to IEEE subsection letter (A, B, C...)."""
    if index <= 0:
        return "A"
    return chr(ord("A") + ((index - 1) % 26))


def get_ieee_conference_spec() -> TemplateSpec:
    """Return standard IEEEtran Conference specification."""
    return TemplateSpec(
        name="ieee-conference",
        display_name="IEEE Conference (IEEEtran conference)",
        template_kind="conference",
        latex_document_class="IEEEtran",
        latex_class_options=["conference"],
        page_width_in=8.5,
        page_height_in=11.0,
        margin_top_in=0.75,
        margin_bottom_in=1.0,
        margin_left_in=0.625,
        margin_right_in=0.625,
        columns=2,
        column_spacing_in=0.25,
        font_family="Times New Roman",
        title_size_pt=24.0,
        author_size_pt=11.0,
        affiliation_size_pt=10.0,
        abstract_size_pt=9.0,
        body_size_pt=10.0,
        heading1_size_pt=10.0,
        heading2_size_pt=10.0,
        heading3_size_pt=10.0,
        caption_size_pt=8.0,
        reference_size_pt=8.0,
        abstract_max_words=250,
    )
