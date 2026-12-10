"""Publisher template definitions for Springer LNCS, Elsevier, ACM, MDPI, Wiley, and arXiv."""

from __future__ import annotations

from paperforge.formatting.style_manager import TemplateSpec


def get_springer_lncs_spec() -> TemplateSpec:
    return TemplateSpec(
        name="springer-lncs",
        display_name="Springer LNCS (Lecture Notes in Computer Science)",
        template_kind="conference",
        latex_document_class="llncs",
        latex_class_options=["runningheads"],
        page_width_in=6.0,
        page_height_in=9.25,
        margin_top_in=0.85,
        margin_bottom_in=0.85,
        margin_left_in=0.85,
        margin_right_in=0.85,
        columns=1,
        column_spacing_in=0.0,
        font_family="Times New Roman",
        title_size_pt=14.0,
        author_size_pt=10.0,
        affiliation_size_pt=9.0,
        abstract_size_pt=9.0,
        body_size_pt=10.0,
        use_roman_numerals_h1=False,
        use_alpha_h2=False,
        abstract_max_words=250,
    )


def get_elsevier_spec() -> TemplateSpec:
    return TemplateSpec(
        name="elsevier",
        display_name="Elsevier Article (elsarticle)",
        template_kind="journal",
        latex_document_class="elsarticle",
        latex_class_options=["preprint", "12pt"],
        page_width_in=8.27,
        page_height_in=11.69,
        margin_top_in=1.0,
        margin_bottom_in=1.0,
        margin_left_in=1.0,
        margin_right_in=1.0,
        columns=1,
        column_spacing_in=0.0,
        font_family="Times New Roman",
        title_size_pt=18.0,
        author_size_pt=11.0,
        body_size_pt=11.0,
        use_roman_numerals_h1=False,
        use_alpha_h2=False,
        abstract_max_words=300,
    )


def get_acm_spec() -> TemplateSpec:
    return TemplateSpec(
        name="acm",
        display_name="ACM SIGCONF (acmart)",
        template_kind="conference",
        latex_document_class="acmart",
        latex_class_options=["sigconf"],
        page_width_in=8.5,
        page_height_in=11.0,
        margin_top_in=0.75,
        margin_bottom_in=1.0,
        margin_left_in=0.75,
        margin_right_in=0.75,
        columns=2,
        column_spacing_in=0.33,
        font_family="Times New Roman",
        title_size_pt=18.0,
        author_size_pt=11.0,
        body_size_pt=9.0,
        use_roman_numerals_h1=False,
        use_alpha_h2=False,
        abstract_max_words=250,
    )


def get_mdpi_spec() -> TemplateSpec:
    return TemplateSpec(
        name="mdpi",
        display_name="MDPI Journal Article",
        template_kind="journal",
        latex_document_class="mdpi",
        latex_class_options=["journal", "article", "submit", "moreauthors"],
        page_width_in=8.27,
        page_height_in=11.69,
        margin_top_in=0.75,
        margin_bottom_in=0.75,
        margin_left_in=0.8,
        margin_right_in=0.8,
        columns=1,
        column_spacing_in=0.0,
        font_family="Palatino Linotype",
        title_size_pt=18.0,
        body_size_pt=10.0,
        use_roman_numerals_h1=False,
        abstract_max_words=200,
    )


def get_wiley_spec() -> TemplateSpec:
    return TemplateSpec(
        name="wiley",
        display_name="Wiley Research Article",
        template_kind="journal",
        latex_document_class="article",
        latex_class_options=["11pt"],
        page_width_in=8.5,
        page_height_in=11.0,
        margin_top_in=1.0,
        margin_bottom_in=1.0,
        margin_left_in=1.0,
        margin_right_in=1.0,
        columns=1,
        column_spacing_in=0.0,
        font_family="Times New Roman",
        title_size_pt=18.0,
        body_size_pt=11.0,
        use_roman_numerals_h1=False,
        abstract_max_words=250,
    )


def get_arxiv_spec() -> TemplateSpec:
    return TemplateSpec(
        name="arxiv",
        display_name="arXiv Preprint (Two-Column)",
        template_kind="conference",
        latex_document_class="article",
        latex_class_options=["10pt", "twocolumn"],
        page_width_in=8.5,
        page_height_in=11.0,
        margin_top_in=0.75,
        margin_bottom_in=0.85,
        margin_left_in=0.65,
        margin_right_in=0.65,
        columns=2,
        column_spacing_in=0.25,
        font_family="Times New Roman",
        title_size_pt=18.0,
        body_size_pt=10.0,
        use_roman_numerals_h1=False,
        abstract_max_words=300,
    )
