"""IEEE Journal and IEEE Transactions template specifications."""

from __future__ import annotations

from paperforge.formatting.style_manager import TemplateSpec


def get_ieee_journal_spec() -> TemplateSpec:
    """Return standard IEEEtran Journal specification."""
    return TemplateSpec(
        name="ieee-journal",
        display_name="IEEE Journal (IEEEtran journal)",
        template_kind="journal",
        latex_document_class="IEEEtran",
        latex_class_options=["journal"],
        page_width_in=8.5,
        page_height_in=11.0,
        margin_top_in=0.75,
        margin_bottom_in=0.9,
        margin_left_in=0.65,
        margin_right_in=0.65,
        columns=2,
        column_spacing_in=0.22,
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
        abstract_max_words=300,
        journal_name="IEEE Journal",
    )


def get_ieee_transactions_spec() -> TemplateSpec:
    """Return IEEE Transactions specification."""
    return TemplateSpec(
        name="ieee-transactions",
        display_name="IEEE Transactions (IEEEtran journal, compsoc/transactions)",
        template_kind="transactions",
        latex_document_class="IEEEtran",
        latex_class_options=["journal"],
        page_width_in=8.5,
        page_height_in=11.0,
        margin_top_in=0.75,
        margin_bottom_in=0.9,
        margin_left_in=0.65,
        margin_right_in=0.65,
        columns=2,
        column_spacing_in=0.22,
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
        abstract_max_words=300,
        journal_name="IEEE Transactions",
    )
