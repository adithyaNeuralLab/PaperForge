"""Ingests CSV/XLSX/JSON/SQLite experiments, generates publication plots, and checks numeric consistency."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from paperforge.models import (
    FigureBlock,
    ImageAsset,
    OriginType,
    ProvenanceRecord,
    ResearchPaperIR,
    TableBlock,
    TableCell,
)
from paperforge.utils.exceptions import UnsupportedFormatError
from paperforge.utils.file_manager import ensure_dir


METRIC_ALIASES: dict[str, tuple[str, ...]] = {
    "accuracy": ("accuracy", "acc", "top1_acc"),
    "precision": ("precision", "prec"),
    "recall": ("recall", "rec", "sensitivity"),
    "f1_score": ("f1", "f1_score", "f1-score", "macro_f1"),
    "auc": ("auc", "roc_auc", "auroc"),
    "rmse": ("rmse", "root_mean_squared_error"),
    "mae": ("mae", "mean_absolute_error"),
    "execution_time": ("latency", "execution_time", "runtime", "time_ms", "inference_ms"),
}


@dataclass
class ExperimentAnalysisResult:
    """Extracted metrics, generated LaTeX/DOCX tables and figures, and consistency findings."""

    dataframe_rows: int = 0
    extracted_metrics: dict[str, dict[str, float]] = field(default_factory=dict)
    generated_tables: list[TableBlock] = field(default_factory=list)
    generated_figures: list[FigureBlock] = field(default_factory=list)
    consistency_warnings: list[str] = field(default_factory=list)
    reproducibility_summary: str = ""


class ExperimentalResultsEngine:
    """Processes experimental data files into publication tables, plots, and consistency checks."""

    def load_results_table(
        self,
        source_path: str | Path,
        sql_table: Optional[str] = None,
    ) -> pd.DataFrame:
        """Load experimental results from CSV, XLSX, JSON, or SQLite database."""
        p = Path(source_path)
        ext = p.suffix.lower()
        if ext == ".csv":
            return pd.read_csv(p)
        if ext in (".xlsx", ".xls"):
            return pd.read_excel(p)
        if ext == ".json":
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and "results" in raw:
                raw = raw["results"]
            return pd.DataFrame(raw)
        if ext in (".db", ".sqlite", ".sqlite3"):
            with sqlite3.connect(str(p)) as conn:
                if not sql_table:
                    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' LIMIT 1")
                    row = cur.fetchone()
                    if not row:
                        return pd.DataFrame()
                    sql_table = row[0]
                return pd.read_sql_query(f'SELECT * FROM "{sql_table}"', conn)
        raise UnsupportedFormatError(f"Unsupported experiment data format: {ext}")

    def extract_metrics_and_table(
        self,
        df: pd.DataFrame,
        caption: str = "Experimental Performance Comparison",
        table_number: int = 1,
    ) -> tuple[dict[str, dict[str, float]], TableBlock]:
        """Normalize metric columns and convert DataFrame into a provenance-tagged TableBlock."""
        metrics_by_model: dict[str, dict[str, float]] = {}
        model_col = next((c for c in df.columns if c.lower() in ("model", "method", "approach", "variant", "system")), df.columns[0] if len(df.columns) else None)

        if model_col is not None:
            for _, row in df.iterrows():
                m_name = str(row[model_col])
                m_vals: dict[str, float] = {}
                for col in df.columns:
                    if col == model_col:
                        continue
                    try:
                        val = float(row[col])
                    except (TypeError, ValueError):
                        continue
                    norm_key = col.lower()
                    for canonical, aliases in METRIC_ALIASES.items():
                        if norm_key in aliases:
                            norm_key = canonical
                            break
                    m_vals[norm_key] = val
                metrics_by_model[m_name] = m_vals

        rows: list[list[TableCell]] = [[TableCell(text=str(c), is_header=True) for c in df.columns]]
        for _, r in df.iterrows():
            cells = []
            for c in df.columns:
                val = r[c]
                txt = f"{val:.4g}" if isinstance(val, float) else str(val)
                cells.append(TableCell(text=txt))
            rows.append(cells)

        tbl = TableBlock(
            table_id=f"tbl_exp_{table_number:03d}",
            label=f"tab:exp_{table_number}",
            caption=caption,
            rows=rows,
            num_cols=len(df.columns),
            number=table_number,
            provenance=ProvenanceRecord(
                item_id=f"tbl_exp_{table_number:03d}",
                item_kind="table",
                origin=OriginType.COMPUTED_EXPERIMENT,
                tool_or_model="ExperimentalResultsEngine",
            ),
        )
        return metrics_by_model, tbl

    def plot_model_comparison(
        self,
        df: pd.DataFrame,
        output_path: str | Path,
        caption: str = "Model Comparison Across Evaluation Metrics",
        fig_number: int = 1,
    ) -> FigureBlock:
        """Generate a publication-quality grouped bar chart from experimental DataFrame."""
        out = Path(output_path)
        ensure_dir(out.parent)
        model_col = next((c for c in df.columns if c.lower() in ("model", "method", "approach", "variant")), df.columns[0])
        num_cols = [c for c in df.columns if c != model_col and pd.api.types.is_numeric_dtype(df[c])]
        if not num_cols:
            num_cols = [c for c in df.columns if c != model_col][:3]

        fig, ax = plt.subplots(figsize=(6.5, 3.8), dpi=300)
        x = np.arange(len(df))
        width = 0.75 / max(1, len(num_cols))
        for i, col in enumerate(num_cols[:5]):
            vals = pd.to_numeric(df[col], errors="coerce").fillna(0.0).to_numpy()
            ax.bar(x + (i - len(num_cols) / 2 + 0.5) * width, vals, width, label=str(col))

        ax.set_xticks(x)
        ax.set_xticklabels([str(v) for v in df[model_col]], rotation=15, ha="right", fontsize=8)
        ax.set_ylabel("Score / Value", fontsize=9)
        ax.set_title(caption, fontsize=10)
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        if num_cols:
            ax.legend(fontsize=8, frameon=True)
        fig.tight_layout()
        fig.savefig(out, dpi=300)
        plt.close(fig)

        return self._make_fig_block(out, caption, fig_number, "fig_exp_cmp")

    def plot_confusion_matrix(
        self,
        cm: list[list[int | float]],
        class_names: list[str],
        output_path: str | Path,
        caption: str = "Confusion Matrix",
        fig_number: int = 2,
    ) -> FigureBlock:
        out = Path(output_path)
        ensure_dir(out.parent)
        arr = np.asarray(cm, dtype=float)
        fig, ax = plt.subplots(figsize=(4.5, 4.0), dpi=300)
        im = ax.imshow(arr, cmap="Blues")
        ax.set_xticks(range(len(class_names)))
        ax.set_yticks(range(len(class_names)))
        ax.set_xticklabels(class_names, fontsize=8)
        ax.set_yticklabels(class_names, fontsize=8)
        ax.set_xlabel("Predicted", fontsize=9)
        ax.set_ylabel("True", fontsize=9)
        for i in range(arr.shape[0]):
            for j in range(arr.shape[1]):
                ax.text(j, i, f"{arr[i, j]:.0f}", ha="center", va="center", color="black", fontsize=8)
        fig.colorbar(im, ax=ax, fraction=0.046)
        fig.tight_layout()
        fig.savefig(out, dpi=300)
        plt.close(fig)
        return self._make_fig_block(out, caption, fig_number, "fig_cm")

    def plot_roc_curve(
        self,
        curves: dict[str, tuple[list[float], list[float], float]],
        output_path: str | Path,
        caption: str = "Receiver Operating Characteristic (ROC) Curves",
        fig_number: int = 3,
    ) -> FigureBlock:
        out = Path(output_path)
        ensure_dir(out.parent)
        fig, ax = plt.subplots(figsize=(5.0, 4.0), dpi=300)
        for name, (fpr, tpr, auc_val) in curves.items():
            ax.plot(fpr, tpr, lw=1.8, label=f"{name} (AUC = {auc_val:.3f})")
        ax.plot([0, 1], [0, 1], "k--", lw=1.0, alpha=0.6)
        ax.set_xlabel("False Positive Rate", fontsize=9)
        ax.set_ylabel("True Positive Rate", fontsize=9)
        ax.set_title(caption, fontsize=10)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8, loc="lower right")
        fig.tight_layout()
        fig.savefig(out, dpi=300)
        plt.close(fig)
        return self._make_fig_block(out, caption, fig_number, "fig_roc")

    def plot_pr_curve(
        self,
        curves: dict[str, tuple[list[float], list[float], float]],
        output_path: str | Path,
        caption: str = "Precision-Recall Curves",
        fig_number: int = 4,
    ) -> FigureBlock:
        out = Path(output_path)
        ensure_dir(out.parent)
        fig, ax = plt.subplots(figsize=(5.0, 4.0), dpi=300)
        for name, (recall, precision, ap_val) in curves.items():
            ax.plot(recall, precision, lw=1.8, label=f"{name} (AP = {ap_val:.3f})")
        ax.set_xlabel("Recall", fontsize=9)
        ax.set_ylabel("Precision", fontsize=9)
        ax.set_title(caption, fontsize=10)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8, loc="lower left")
        fig.tight_layout()
        fig.savefig(out, dpi=300)
        plt.close(fig)
        return self._make_fig_block(out, caption, fig_number, "fig_pr")

    def _make_fig_block(self, img_path: Path, caption: str, number: int, prefix: str) -> FigureBlock:
        return FigureBlock(
            fig_id=f"{prefix}_{number:03d}",
            label=f"fig:{prefix}_{number}",
            caption=caption,
            number=number,
            asset=ImageAsset(
                asset_id=f"img_{prefix}_{number:03d}",
                filename=img_path.name,
                extracted_path=str(img_path),
                dpi=(300, 300),
            ),
            provenance=ProvenanceRecord(
                item_id=f"{prefix}_{number:03d}",
                item_kind="figure",
                origin=OriginType.COMPUTED_EXPERIMENT,
                tool_or_model="ExperimentalResultsEngine",
            ),
        )

    def check_numerical_consistency(
        self,
        ir: ResearchPaperIR,
        extracted_metrics: Optional[dict[str, dict[str, float]]] = None,
    ) -> list[str]:
        """Verify numerical consistency across abstract, body sections, tables, and conclusions."""
        warnings: list[str] = []
        blocks = ir.all_blocks()
        body_text = " ".join(b.text for b in blocks if b.block_type in ("paragraph", "list_item"))

        # Check abstract percentages against body + table values
        table_nums: set[str] = set()
        for tbl in ir.tables:
            for row in tbl.rows:
                for cell in row:
                    table_nums.update(re.findall(r"\b\d+(?:\.\d+)?\b", cell.text))

        abs_nums = set(re.findall(r"\b\d+(?:\.\d+)?%\b", ir.abstract))
        for n in sorted(abs_nums):
            bare = n.rstrip("%")
            if n not in body_text and bare not in table_nums:
                warnings.append(f"Abstract reports '{n}' which is absent from body results and tables.")

        # Check extracted dataset metrics against paper claims
        if extracted_metrics:
            all_paper_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", ir.abstract + " " + body_text)) | table_nums
            for model, m_dict in extracted_metrics.items():
                for metric_name, val in m_dict.items():
                    s_val = f"{val:.1f}"
                    s_val2 = f"{val:.2f}"
                    if str(val) not in all_paper_nums and s_val not in all_paper_nums and s_val2 not in all_paper_nums:
                        warnings.append(
                            f"Dataset value {model}.{metric_name}={val} is not reflected in manuscript text or tables."
                        )
        return warnings

    def generate_reproducibility_summary(
        self,
        ir: ResearchPaperIR,
        config_metadata: Optional[dict[str, Any]] = None,
    ) -> str:
        """Build a structured reproducibility summary from extracted manuscript cues & config metadata."""
        body = " ".join(b.text for b in ir.all_blocks())
        datasets = re.findall(r"\b([A-Z][A-Za-z0-9\-]+(?:-\d+k?|Bench|Dataset))\b", body)
        gpus = re.findall(r"\b(NVIDIA\s+[A-Za-z0-9\s\-]+|A100|V100|T4|RTX\s*\d+)\b", body, re.I)
        lrs = re.findall(r"learning rate\s*(?:=|of)?\s*([0-9.eE\-]+)", body, re.I)
        batches = re.findall(r"batch size\s*(?:=|of)?\s*(\d+)", body, re.I)
        epochs = re.findall(r"(\d+)\s+epochs?", body, re.I)

        lines = [
            "## Reproducibility Summary",
            f"- **Datasets Detected:** {', '.join(sorted(set(datasets))) or 'Not explicitly named'}",
            f"- **Hardware Detected:** {', '.join(sorted(set(gpus))) or 'Not specified'}",
            f"- **Learning Rate:** {', '.join(lrs) or 'Not specified'}",
            f"- **Batch Size:** {', '.join(batches) or 'Not specified'}",
            f"- **Epochs:** {', '.join(epochs) or 'Not specified'}",
        ]
        if config_metadata:
            for k, v in config_metadata.items():
                lines.append(f"- **{k}:** {v}")
        return "\n".join(lines)

    def run_pipeline(
        self,
        data_path: str | Path,
        assets_dir: str | Path,
        ir: Optional[ResearchPaperIR] = None,
    ) -> ExperimentAnalysisResult:
        """End-to-end experiment ingestion -> table + plot generation -> consistency audit."""
        df = self.load_results_table(data_path)
        metrics, tbl = self.extract_metrics_and_table(df)
        out_img = Path(assets_dir) / "fig_model_comparison.png"
        fig = self.plot_model_comparison(df, out_img)
        warnings = self.check_numerical_consistency(ir, metrics) if ir else []
        repro = self.generate_reproducibility_summary(ir) if ir else ""
        return ExperimentAnalysisResult(
            dataframe_rows=len(df),
            extracted_metrics=metrics,
            generated_tables=[tbl],
            generated_figures=[fig],
            consistency_warnings=warnings,
            reproducibility_summary=repro,
        )
