"""Shared pytest fixtures generating synthetic DOCX, LaTeX, and image test assets."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Inches
from PIL import Image, ImageDraw

from paperforge.extraction.equation_extractor import latex_to_omml


def _make_sample_png(path: Path, label: str, color: tuple[int, int, int] = (40, 90, 160)) -> Path:
    img = Image.new("RGB", (400, 220), (245, 248, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 380, 200], outline=color, width=4)
    draw.text((45, 95), label, fill=color)
    img.save(path, format="PNG")
    return path


@pytest.fixture()
def sample_images(tmp_path: Path) -> list[Path]:
    return [
        _make_sample_png(tmp_path / "arch.png", "System Architecture Diagram", (30, 80, 150)),
        _make_sample_png(tmp_path / "perf.png", "Accuracy Comparison Plot", (20, 130, 80)),
    ]


@pytest.fixture()
def structured_docx(tmp_path: Path, sample_images: list[Path]) -> Path:
    """Create a properly structured DOCX paper with equations, merged table, images, hyperlinks, and refs."""
    doc = Document()
    doc.core_properties.title = "Adaptive Graph Attention for Edge Anomaly Detection"
    doc.core_properties.author = "Alice Verma; Bob Nair"

    t = doc.add_paragraph("Adaptive Graph Attention for Edge Anomaly Detection")
    t.style = doc.styles["Title"]

    doc.add_paragraph("Abstract: Edge networks experience stealthy telemetry anomalies that degrade reliability. We propose EdgeGAT, achieving 96.4% F1-score with 4.2 ms latency.")
    doc.add_paragraph("Index Terms: Anomaly detection, edge computing, graph attention networks, telemetry.")

    h1 = doc.add_heading("Introduction", level=1)
    assert h1 is not None
    p_intro = doc.add_paragraph("Modern industrial IoT deployments generate high-velocity telemetry streams [1]. Existing threshold-based detectors fail to capture spatial correlations across edge nodes [2].")
    p_intro.add_run(" More details are documented at ")
    # Bold/italic run
    r_emph = p_intro.add_run("EdgeGAT benchmark")
    r_emph.bold = True
    r_emph.italic = True

    doc.add_heading("Proposed Methodology", level=1)
    doc.add_paragraph("We propose EdgeGAT, a two-layer spatial-temporal attention encoder. The attention weight between node i and neighbor j is formulated as shown below:")
    p_eq = doc.add_paragraph()
    omml_el, _ = latex_to_omml(r"\alpha_{ij} = \frac{\exp(\sigma(a^{T}[W h_i]))}{\sum_{k} \exp(\sigma(a^{T}[W h_k]))}", is_display=True)
    p_eq._p.append(omml_el)

    p_fig = doc.add_paragraph()
    p_fig.add_run().add_picture(str(sample_images[0]), width=Inches(3.0))
    doc.add_paragraph("Fig. 1: Overall EdgeGAT system architecture pipeline.")

    doc.add_heading("Results and Discussion", level=1)
    doc.add_paragraph("As shown in Fig. 1 and Table I, EdgeGAT achieves 96.4% F1-score compared to 89.1% for the baseline GNN.")
    doc.add_paragraph("Table I: Performance comparison on EdgeTelemetry-2025.")
    tbl = doc.add_table(rows=3, cols=3)
    tbl.cell(0, 0).text = "Model"
    tbl.cell(0, 1).text = "F1-Score (%)"
    tbl.cell(0, 2).text = "Latency (ms)"
    # Merge cells in row 1 col 0..0 just test col span on a header note or row 2
    tbl.cell(1, 0).text = "Baseline GNN"
    tbl.cell(1, 1).text = "89.1"
    tbl.cell(1, 2).text = "11.5"
    tbl.cell(2, 0).text = "EdgeGAT (Ours)"
    tbl.cell(2, 1).text = "96.4"
    tbl.cell(2, 2).text = "4.2"

    doc.add_heading("Conclusion", level=1)
    doc.add_paragraph("In conclusion, EdgeGAT reduces inference latency to 4.2 ms while improving anomaly detection F1-score.")

    doc.add_heading("References", level=1)
    doc.add_paragraph('[1] J. Smith and K. Lee, "Graph anomaly detection in IoT," IEEE Internet Things J., vol. 10, no. 2, pp. 112--124, 2024.')
    doc.add_paragraph('[2] R. Patel, "Real-time edge telemetry," in Proc. IEEE INFOCOM, pp. 45--53, 2023.')

    out = tmp_path / "structured_paper.docx"
    doc.save(str(out))
    return out


@pytest.fixture()
def unstructured_messy_docx(tmp_path: Path, sample_images: list[Path]) -> Path:
    """Create an unstructured, randomly ordered DOCX with missing headings and duplicate paragraphs."""
    doc = Document()
    # No Title style, no headings, mixed/scrambled order, duplicate paragraph!
    doc.add_paragraph(
        "In conclusion, our proposed HybridNet pipeline demonstrated strong generalization and reduced inference overhead to 8.4 ms. Future work will explore quantized deployment on ARM microcontrollers."
    )
    doc.add_paragraph(
        "Experimental results show that HybridNet achieved 94.8% classification accuracy and 0.93 F1-score on the MedScan-10k benchmark, outperforming ResNet-50 baseline (90.2% accuracy)."
    )
    # Exact duplicate paragraph
    doc.add_paragraph(
        "Experimental results show that HybridNet achieved 94.8% classification accuracy and 0.93 F1-score on the MedScan-10k benchmark, outperforming ResNet-50 baseline (90.2% accuracy)."
    )
    # Mixed paragraph (dataset + preprocessing + setup)
    doc.add_paragraph(
        "The MedScan-10k dataset contains 10,000 annotated radiography images split 70/15/15 for training, validation, and testing. All images were preprocessed via CLAHE contrast normalization and resized to 224x224 pixels. Models were trained using PyTorch on an NVIDIA A100 GPU with Adam optimizer, learning rate 0.0003, batch size 32, for 50 epochs."
    )
    # Methodology + image
    doc.add_paragraph(
        "We propose HybridNet, a dual-branch architecture combining convolutional stem blocks with windowed self-attention modules to address multi-scale feature loss."
    )
    p_fig = doc.add_paragraph()
    p_fig.add_run().add_picture(str(sample_images[1]), width=Inches(2.8))
    doc.add_paragraph("Fig. 1: Classification accuracy comparison across architectures.")

    # Problem & research gaps
    doc.add_paragraph(
        "Automated triage in clinical imaging remains a critical challenge because conventional CNN models fail to capture long-range anatomical context. Existing approaches suffer from high false-negative rates on low-contrast scans."
    )
    # Related work
    doc.add_paragraph(
        "Literature review indicates that prior studies by Chen et al. [1] relied solely on local convolutions, while Vision Transformers [2] require large pretraining corpora."
    )
    # References buried at bottom without heading
    doc.add_paragraph('[1] L. Chen, "Convolutional triage networks," IEEE Trans. Med. Imaging, vol. 41, pp. 210--221, 2022.')
    doc.add_paragraph('[2] M. Dosovitskiy, "An image is worth 16x16 words," in Proc. ICLR, 2021.')

    out = tmp_path / "unstructured_research.docx"
    doc.save(str(out))
    return out


@pytest.fixture()
def sample_latex_paper(tmp_path: Path, sample_images: list[Path]) -> Path:
    """Create a multi-section IEEE LaTeX file with math, table, figure, bibitem, and an unsupported macro."""
    img_dir = tmp_path / "assets"
    img_dir.mkdir(exist_ok=True)
    target_img = img_dir / "arch.png"
    target_img.write_bytes(sample_images[0].read_bytes())

    tex = r"""\documentclass[conference]{IEEEtran}
\usepackage{amsmath,graphicx,booktabs,multirow}
\begin{document}
\title{Federated Spectral Compression for Sensor Grids}
\author{\IEEEauthorblockN{Priya Nair}\IEEEauthorblockA{Dept. of ECE, IIT Madras\\priya@iitm.ac.in}}
\maketitle
\begin{abstract}
Distributed acoustic sensors generate high-bandwidth streams. We introduce FedSpec, achieving 4.5x compression with negligible reconstruction error.
\end{abstract}
\begin{IEEEkeywords}
Federated learning, spectral compression, sensor networks
\end{IEEEkeywords}

\section{Introduction}
Wireless sensor grids face severe bandwidth bottlenecks \cite{smith2024}.
\customunsupportedmacro{note}

\section{Methodology}
We minimize the regularized reconstruction loss:
\begin{equation}\label{eq:loss}
\mathcal{L} = \frac{1}{N} \sum_{i=1}^{N} (y_i - \hat{y}_i)^2 + \lambda \|W\|_2^2
\end{equation}

\begin{figure}[htbp]
\centering
\includegraphics[width=0.9\linewidth]{assets/arch.png}
\caption{FedSpec architecture.}
\label{fig:arch}
\end{figure}

\begin{table}[htbp]
\centering
\caption{Compression Benchmark}
\label{tab:bench}
\begin{tabular}{lcc}
\toprule
Method & Ratio & SNR (dB) \\
\midrule
\multicolumn{2}{c}{Baseline Codec} & 21.4 \\
FedSpec & 4.5x & 28.9 \\
\bottomrule
\end{tabular}
\end{table}

\section{Conclusion}
FedSpec delivers 28.9 dB SNR at 4.5x compression as shown in Fig.~\ref{fig:arch} and Table~\ref{tab:bench}.

\begin{thebibliography}{9}
\bibitem{smith2024} J. Smith, "Spectral sensor compression," IEEE Sensors J., vol. 24, pp. 101--110, 2024.
\end{thebibliography}
\end{document}
"""
    tex_path = tmp_path / "fedspec.tex"
    tex_path.write_text(tex, encoding="utf-8")
    return tex_path
