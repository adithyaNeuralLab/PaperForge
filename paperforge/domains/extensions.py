"""Domain packs (ML, DL, CV, NLP, IoT, Cybersecurity, Blockchain, Healthcare, Data Science)."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches

from paperforge.models import ResearchPaperIR
from paperforge.utils.file_manager import ensure_dir


DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "deep_learning": ("neural network", "transformer", "backpropagation", "epoch", "attention", "pytorch", "tensorflow"),
    "machine_learning": ("random forest", "xgboost", "svm", "classification", "regression", "hyperparameter", "cross-validation"),
    "computer_vision": ("image", "segmentation", "object detection", "cnn", "resnet", "pixel", "bounding box"),
    "nlp": ("token", "language model", "bert", "llm", "bleu", "rouge", "embedding", "corpus"),
    "iot": ("sensor", "edge device", "mqtt", "gateway", "telemetry", "microcontroller", "wireless sensor"),
    "cybersecurity": ("intrusion", "malware", "anomaly detection", "encryption", "authentication", "threat", "vulnerability"),
    "blockchain": ("smart contract", "consensus", "ledger", "ethereum", "proof of stake", "merkle"),
    "healthcare": ("clinical", "patient", "diagnosis", "radiography", "mri", "ecg", "ehr"),
    "data_science": ("exploratory", "feature engineering", "correlation", "pandas", "clustering", "etl"),
}

DOMAIN_CHECKLISTS: dict[str, list[str]] = {
    "machine_learning": ["Report train/validation/test split ratios", "Include random seeds and statistical variance across runs", "Specify baseline hyperparameters"],
    "deep_learning": ["Document model parameter count and GPU hardware", "Report optimizer, learning rate schedule, and epochs", "Provide ablation studies for proposed modules"],
    "computer_vision": ["Specify input image resolution and normalization", "Include augmentation policy and qualitative failure cases"],
    "nlp": ["Specify tokenizer, maximum sequence length, and pre-trained checkpoint version"],
    "iot": ["Report power consumption, latency, and packet overhead on target edge hardware"],
    "cybersecurity": ["Detail threat model, adversarial assumptions, and false-positive rate"],
    "blockchain": ["Report gas cost, transaction throughput (TPS), and security audit properties"],
    "healthcare": ["Document IRB/ethics approval, de-identification, and class imbalance handling"],
    "data_science": ["Specify missing-value imputation, leakage prevention, and feature selection"],
}


def detect_research_domain(ir: ResearchPaperIR) -> str:
    """Detect the primary research domain from manuscript text."""
    text = (ir.title + " " + ir.abstract + " " + " ".join(b.text for b in ir.all_blocks())).lower()
    best_domain = "general"
    best_hits = 0
    for dom, kws in DOMAIN_KEYWORDS.items():
        hits = sum(1 for k in kws if k in text)
        if hits > best_hits:
            best_hits = hits
            best_domain = dom
    ir.detected_domain = best_domain
    return best_domain


def get_domain_reproducibility_checklist(domain: str) -> list[str]:
    return DOMAIN_CHECKLISTS.get(domain, DOMAIN_CHECKLISTS["machine_learning"])


def code_to_pseudocode_and_description(source_code: str) -> tuple[str, str]:
    """Parse Python source code via AST into LaTeX algorithmic pseudocode and methodology prose."""
    tree = ast.parse(source_code)
    pseudo_lines = [r"\begin{algorithm}[htbp]", r"\caption{Extracted Algorithmic Procedure}", r"\begin{algorithmic}[1]"]
    prose_parts: list[str] = []

    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            args = ", ".join(a.arg for a in node.args.args)
            pseudo_lines.append(rf"\REQUIRE Inputs: ${args}$")
            prose_parts.append(f"The procedure `{node.name}` accepts parameters ({args}).")
            for stmt in node.body:
                if isinstance(stmt, ast.For):
                    target = ast.unparse(stmt.target)
                    it = ast.unparse(stmt.iter)
                    pseudo_lines.append(rf"\FOR{{each ${target}$ in ${it}$}}")
                    pseudo_lines.append(r"\STATE Update intermediate state")
                    pseudo_lines.append(r"\ENDFOR")
                    prose_parts.append(f"It iterates over `{it}` via `{target}`.")
                elif isinstance(stmt, ast.If):
                    cond = ast.unparse(stmt.test)
                    pseudo_lines.append(rf"\IF{{${cond}$}}")
                    pseudo_lines.append(r"\STATE Execute conditional branch")
                    pseudo_lines.append(r"\ENDIF")
                elif isinstance(stmt, ast.Return):
                    val = ast.unparse(stmt.value) if stmt.value else "None"
                    pseudo_lines.append(rf"\RETURN ${val}$")
                    prose_parts.append(f"Finally, it returns `{val}`.")

    pseudo_lines.extend([r"\end{algorithmic}", r"\end{algorithm}"])
    return "\n".join(pseudo_lines), " ".join(prose_parts) or "Algorithmic steps extracted from supplied source code."


def generate_architecture_diagram(
    stages: list[str],
    output_image_path: str | Path,
    title: str = "System Architecture",
) -> tuple[Path, str]:
    """Generate both a clean PNG/SVG block diagram and Mermaid flowchart from stage names."""
    out = Path(output_image_path)
    ensure_dir(out.parent)
    n = max(1, len(stages))
    fig, ax = plt.subplots(figsize=(max(6.0, n * 1.9), 2.4), dpi=300)
    ax.set_xlim(0, n * 2.2)
    ax.set_ylim(0, 2.0)
    ax.axis("off")

    mermaid_lines = ["flowchart LR"]
    for i, stage in enumerate(stages):
        x = i * 2.2 + 0.2
        rect = patches.FancyBboxPatch(
            (x, 0.55), 1.6, 0.9, boxstyle="round,pad=0.08", linewidth=1.5, edgecolor="#1F4E79", facecolor="#EAF1FB"
        )
        ax.add_patch(rect)
        ax.text(x + 0.8, 1.0, stage, ha="center", va="center", fontsize=8.5, fontweight="bold", color="#102A43", wrap=True)
        if i < n - 1:
            ax.annotate("", xy=(x + 2.15, 1.0), xytext=(x + 1.65, 1.0), arrowprops=dict(arrowstyle="->", lw=1.6, color="#1F4E79"))
            mermaid_lines.append(f'    S{i}["{stage}"] --> S{i+1}["{stages[i+1]}"]')
    if n == 1:
        mermaid_lines.append(f'    S0["{stages[0]}"]')

    ax.set_title(title, fontsize=10, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)
    return out, "\n".join(mermaid_lines)
