"""Unified template registry and configurable IEEE style specifications."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field

from paperforge.utils.exceptions import ConfigurationError


class TemplateSpec(BaseModel):
    """Configurable specification for IEEE Conference, Journal, Transactions, or custom templates."""

    name: str
    display_name: str
    template_kind: Literal["conference", "journal", "transactions", "custom"] = "conference"
    latex_document_class: str = "IEEEtran"
    latex_class_options: list[str] = Field(default_factory=lambda: ["conference"])
    # Page geometry (inches)
    page_width_in: float = 8.5
    page_height_in: float = 11.0
    margin_top_in: float = 0.75
    margin_bottom_in: float = 1.0
    margin_left_in: float = 0.625
    margin_right_in: float = 0.625
    columns: int = 2
    column_spacing_in: float = 0.25
    # Typography
    font_family: str = "Times New Roman"
    title_size_pt: float = 24.0
    author_size_pt: float = 11.0
    affiliation_size_pt: float = 10.0
    abstract_size_pt: float = 9.0
    body_size_pt: float = 10.0
    heading1_size_pt: float = 10.0
    heading2_size_pt: float = 10.0
    heading3_size_pt: float = 10.0
    caption_size_pt: float = 8.0
    reference_size_pt: float = 8.0
    line_spacing: float = 1.0
    first_line_indent_in: float = 0.14
    # IEEE structural rules
    use_roman_numerals_h1: bool = True
    use_alpha_h2: bool = True
    table_caption_above: bool = True
    figure_caption_below: bool = True
    abstract_max_words: int = 250
    min_keywords: int = 3
    max_keywords: int = 8
    header_running_title: str = ""
    journal_name: str = ""


class StyleManager:
    """Registry for built-in and custom YAML/JSON IEEE templates."""

    def __init__(self) -> None:
        from paperforge.formatting.ieee_conference import get_ieee_conference_spec
        from paperforge.formatting.ieee_journal import (
            get_ieee_journal_spec,
            get_ieee_transactions_spec,
        )
        from paperforge.formatting.publishers import (
            get_acm_spec,
            get_arxiv_spec,
            get_elsevier_spec,
            get_mdpi_spec,
            get_springer_lncs_spec,
            get_wiley_spec,
        )

        self._registry: dict[str, TemplateSpec] = {
            "ieee-conference": get_ieee_conference_spec(),
            "ieee-journal": get_ieee_journal_spec(),
            "ieee-transactions": get_ieee_transactions_spec(),
            "springer-lncs": get_springer_lncs_spec(),
            "elsevier": get_elsevier_spec(),
            "acm": get_acm_spec(),
            "mdpi": get_mdpi_spec(),
            "wiley": get_wiley_spec(),
            "arxiv": get_arxiv_spec(),
        }

    def list_templates(self) -> list[str]:
        return sorted(self._registry.keys())

    def get(self, name: str, custom_path: Optional[str | Path] = None) -> TemplateSpec:
        """Retrieve a template specification by name or load a custom YAML template."""
        if custom_path is not None:
            return self.load_custom_template(custom_path)
        key = name.strip().lower()
        if key in self._registry:
            return self._registry[key]
        # Allow passing a file path directly as template name
        p = Path(name)
        if p.exists() and p.is_file():
            return self.load_custom_template(p)
        raise ConfigurationError(
            f"Unknown IEEE template '{name}'. Available: {self.list_templates()}"
        )

    def register(self, spec: TemplateSpec) -> None:
        self._registry[spec.name.lower()] = spec

    def load_custom_template(self, path: str | Path) -> TemplateSpec:
        """Load and validate a custom IEEE template YAML file."""
        p = Path(path)
        if not p.exists():
            raise ConfigurationError(f"Custom template file not found: {p}")
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            spec = TemplateSpec.model_validate(data)
            self.register(spec)
            return spec
        except Exception as exc:
            raise ConfigurationError(f"Failed to load custom template {p}: {exc}") from exc
