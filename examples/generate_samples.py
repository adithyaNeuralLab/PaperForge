"""Generate sample input documents and PaperForge AI IEEE outputs in examples/."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.shared import Inches
from PIL import Image, ImageDraw

from paperforge.extraction.equation_extractor import latex_to_omml
from paperforge.pipeline import PaperForgePipeline


def build_samples(base_dir: Path | None = None) -> None:
    root = base_dir or Path(__file__).resolve().parent
    inputs_dir = root / "inputs"
    outputs_dir = root / "outputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    outputs_dir.mkdir(parents=True, exist_ok=True)

    # Create sample diagram image
    img_path = inputs_dir / "sample_architecture.png"
    img = Image.new("RGB", (520, 260), (248, 250, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 160, 120], outline=(30, 80, 160), width=3)
    draw.text((40, 62), "Input Stream", fill=(30, 80, 160))
    draw.rectangle([200, 20, 340, 120], outline=(20, 120, 80), width=3)
    draw.text((225, 62), "Encoder", fill=(20, 120, 80))
    draw.rectangle([380, 20, 500, 120], outline=(160, 60, 40), width=3)
    draw.text((405, 62), "Detector", fill=(160, 60, 40))
    draw.line([(160, 70), (200, 70)], fill=(50, 50, 50), width=3)
    draw.line([(340, 70), (380, 70)], fill=(50, 50, 50), width=3)
    img.save(img_path)

    # 1. Sample unstructured Word document
    messy_doc = Document()
    messy_doc.add_paragraph(
        "In conclusion, LightAnomaly achieves 95.1% F1-score while reducing edge memory footprint by 42%. Future work will extend this framework to multi-modal sensor streams."
    )
    messy_doc.add_paragraph(
        "Experimental results demonstrate that LightAnomaly achieves 95.1% F1-score and 3.8 ms latency on the TelemetryBench dataset, outperforming LSTM-AD (88.4% F1-score)."
    )
    messy_doc.add_paragraph(
        "We propose LightAnomaly, a quantized residual attention architecture tailored for resource-constrained industrial gateways."
    )
    p_eq = messy_doc.add_paragraph()
    omml_el, _ = latex_to_omml(r"s_t = \frac{\|x_t - \hat{x}_t\|_2^2}{\sigma_t^2}", is_display=True)
    p_eq._p.append(omml_el)

    p_fig = messy_doc.add_paragraph()
    p_fig.add_run().add_picture(str(img_path), width=Inches(3.1))
    messy_doc.add_paragraph("Fig. 1: End-to-end LightAnomaly architecture.")

    messy_doc.add_paragraph(
        "Industrial IoT edge nodes suffer from constrained RAM and intermittent connectivity, making heavy cloud-based anomaly detection infeasible. Existing deep recurrent models fail to meet sub-10 ms latency constraints."
    )
    messy_doc.add_paragraph(
        "Literature review shows that Malhotra et al. [1] introduced LSTM encoder-decoders for time-series anomalies, whereas Audibert et al. [2] proposed USAD using adversarial autoencoders."
    )
    messy_doc.add_paragraph(
        "The TelemetryBench dataset comprises 120,000 multivariate sensor windows across 18 channels. Data preprocessing applies z-score standardization and sliding-window segmentation (W=64). Models were trained on an NVIDIA T4 GPU using Adam (lr=0.001, batch_size=64)."
    )
    messy_doc.add_paragraph(
        '[1] P. Malhotra, "LSTM-based encoder-decoder for multi-sensor anomaly detection," in Proc. ICML Workshop, 2016.'
    )
    messy_doc.add_paragraph(
        '[2] J. Audibert et al., "USAD: Unsupervised anomaly detection on multivariate time series," in Proc. ACM SIGKDD, pp. 3395--3404, 2020.'
    )

    sample_docx = inputs_dir / "unstructured_edge_research.docx"
    messy_doc.save(str(sample_docx))

    pipeline = PaperForgePipeline()
    pipeline.generate_ieee_paper(
        input_path=sample_docx,
        output_dir=outputs_dir / "ieee_edge_paper",
        output_format="all",
        template_name="ieee-conference",
    )


if __name__ == "__main__":
    build_samples()
    print("Sample documents generated in examples/inputs and examples/outputs.")
