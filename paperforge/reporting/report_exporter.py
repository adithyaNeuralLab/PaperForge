"""Exports PaperForge reports in HTML, PDF, DOCX, and JSON and tracks processing telemetry."""

from __future__ import annotations

import html
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from docx import Document
from pydantic import BaseModel, Field

from paperforge.utils.file_manager import ensure_dir, safe_output_path


class TelemetrySummary(BaseModel):
    """Execution telemetry for project dashboard analytics."""

    operation: str
    elapsed_seconds: float = 0.0
    model_provider: str = "none"
    model_name: str = "offline-deterministic"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    issues_detected: int = 0
    issues_resolved: int = 0
    artifacts_generated: list[str] = Field(default_factory=list)


class TelemetryTracker:
    """Context-friendly timer and token/cost estimator for PaperForge pipelines."""

    def __init__(self, operation: str, provider: str = "none", model: str = "offline-deterministic") -> None:
        self.operation = operation
        self.provider = provider
        self.model = model
        self._start = time.perf_counter()
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.issues_detected = 0
        self.issues_resolved = 0
        self.artifacts: list[str] = []

    def add_tokens(self, prompt_toks: int, completion_toks: int) -> None:
        self.prompt_tokens += prompt_toks
        self.completion_tokens += completion_toks

    def finish(self) -> TelemetrySummary:
        elapsed = round(time.perf_counter() - self._start, 3)
        # Conservative API cost estimate (0.0 for offline/local models)
        rate_per_1k = 0.0 if self.provider in ("none", "ollama", "huggingface", "llamacpp") else 0.002
        cost = round(((self.prompt_tokens + self.completion_tokens) / 1000.0) * rate_per_1k, 6)
        return TelemetrySummary(
            operation=self.operation,
            elapsed_seconds=elapsed,
            model_provider=self.provider,
            model_name=self.model,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            estimated_cost_usd=cost,
            issues_detected=self.issues_detected,
            issues_resolved=self.issues_resolved,
            artifacts_generated=list(self.artifacts),
        )


def export_report_bundle(
    title: str,
    sections: dict[str, Any],
    output_dir: str | Path,
    stem: str = "paperforge_report",
    formats: tuple[str, ...] = ("json", "html", "docx", "pdf"),
) -> dict[str, Path]:
    """Export any structured report payload to JSON, HTML, DOCX, and PDF."""
    out_dir = ensure_dir(Path(output_dir))
    exported: dict[str, Path] = {}

    if "json" in formats:
        jp = safe_output_path(out_dir / f"{stem}.json")
        jp.write_text(json.dumps({"title": title, "sections": sections}, indent=2, default=str), encoding="utf-8")
        exported["json"] = jp

    html_body = _build_report_html(title, sections)
    if "html" in formats:
        hp = safe_output_path(out_dir / f"{stem}.html")
        hp.write_text(html_body, encoding="utf-8")
        exported["html"] = hp

    if "docx" in formats:
        dp = safe_output_path(out_dir / f"{stem}.docx")
        doc = Document()
        doc.add_heading(title, level=0)
        for sec_name, content in sections.items():
            doc.add_heading(sec_name.replace("_", " ").title(), level=1)
            if isinstance(content, list):
                for item in content:
                    doc.add_paragraph(str(item), style="List Bullet")
            elif isinstance(content, dict):
                for k, v in content.items():
                    doc.add_paragraph(f"{k}: {v}")
            else:
                doc.add_paragraph(str(content))
        doc.save(str(dp))
        exported["docx"] = dp

    if "pdf" in formats:
        import pymupdf

        pp = safe_output_path(out_dir / f"{stem}.pdf")
        writer = pymupdf.DocumentWriter(str(pp))
        story = pymupdf.Story(html=html_body)
        rect = pymupdf.Rect(50, 50, 562, 742)
        more = True
        pages = 0
        while more and pages < 30:
            pages += 1
            dev = writer.begin_page(pymupdf.Rect(0, 0, 612, 792))
            more, _ = story.place(rect)
            story.draw(dev, None)
            writer.end_page()
        writer.close()
        exported["pdf"] = pp

    return exported


def _build_report_html(title: str, sections: dict[str, Any]) -> str:
    parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'/>",
        f"<title>{html.escape(title)}</title>",
        "<style>body{font-family:Arial,sans-serif;margin:32px;color:#1f2933;line-height:1.45;}",
        "h1{color:#102a43;border-bottom:2px solid #243b53;padding-bottom:6px;}",
        "h2{color:#243b53;margin-top:18px;} pre{background:#f0f4f8;padding:10px;border-radius:6px;white-space:pre-wrap;}</style>",
        f"</head><body><h1>{html.escape(title)}</h1>",
    ]
    for sec_name, content in sections.items():
        parts.append(f"<h2>{html.escape(sec_name.replace('_', ' ').title())}</h2>")
        if isinstance(content, list):
            items = "".join(f"<li>{html.escape(str(x))}</li>" for x in content)
            parts.append(f"<ul>{items}</ul>")
        elif isinstance(content, dict):
            rows = "".join(f"<li><b>{html.escape(str(k))}:</b> {html.escape(str(v))}</li>" for k, v in content.items())
            parts.append(f"<ul>{rows}</ul>")
        else:
            parts.append(f"<p>{html.escape(str(content))}</p>")
    parts.append("</body></html>")
    return "".join(parts)
