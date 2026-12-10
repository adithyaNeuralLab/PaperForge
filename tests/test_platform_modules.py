"""Comprehensive tests for all expanded PaperForge AI platform modules."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from paperforge.citations.api_clients import ScholarlyRecord
from paperforge.citations.citation_manager import CitationManager
from paperforge.collaboration.editor import CollaborationManager, compute_granular_diff
from paperforge.conversion.latex_generator import LatexGenerator
from paperforge.conversion.latex_intelligence import LatexIntelligenceEngine
from paperforge.domains.extensions import (
    code_to_pseudocode_and_description,
    detect_research_domain,
    generate_architecture_diagram,
)
from paperforge.experiments.results_engine import ExperimentalResultsEngine
from paperforge.extraction.equation_extractor import (
    latex_to_mathml,
    latex_to_unicode_math,
    mathml_to_latex,
)
from paperforge.extraction.multi_format_parser import MultiFormatParser, merge_documents
from paperforge.formatting.style_manager import StyleManager
from paperforge.integrity.plagiarism_analyzer import PlagiarismIntegrityAnalyzer
from paperforge.intelligence.language_editor import LanguageEditor
from paperforge.intelligence.local_ai import LocalInferenceCache, profile_hardware
from paperforge.intelligence.multilingual import MultilingualProcessor, detect_script_language
from paperforge.intelligence.paper_generator import TopicBrief, TopicPaperGenerator
from paperforge.models import AuthorInfo, BibliographyEntry, ContentBlock, FigureBlock, ImageAsset, SubfigureItem, TableBlock
from paperforge.plugins import ModuleRegistry
from paperforge.reporting.report_exporter import TelemetryTracker, export_report_bundle
from paperforge.reviewer.quality_scorer import PaperQualityScorer
from paperforge.server.app import create_app
from paperforge.submission.package_builder import SubmissionDeclarations, SubmissionPackageBuilder
from paperforge.workspace.project_manager import ResearchWorkspace


def test_multiformat_extraction_and_batch_merge(tmp_path: Path) -> None:
    md_file = tmp_path / "draft.md"
    md_file.write_text(
        "# Edge Transformer Study\n\n## Introduction\nWe propose a compact CNN detector.\n\n"
        "$$y = \\frac{x}{2}$$\n\n| Model | Acc |\n|---|---|\n| Baseline | 88.5 |\n| Ours | 95.1 |\n",
        encoding="utf-8",
    )
    html_file = tmp_path / "notes.html"
    html_file.write_text("<html><head><title>Notes</title></head><body><h2>Results</h2><p>Latency was 3.1 ms.</p></body></html>", encoding="utf-8")
    txt_file = tmp_path / "extra.txt"
    txt_file.write_text("In conclusion, the compact CNN detector saves energy.", encoding="utf-8")
    rtf_file = tmp_path / "memo.rtf"
    rtf_file.write_text(r"{\rtf1\ansi {\fonttbl{\f0 Arial;}}This is an RTF research note.\par}", encoding="utf-8")

    # Build a valid ODT zip
    odt_file = tmp_path / "note.odt"
    with zipfile.ZipFile(odt_file, "w") as zf:
        zf.writestr(
            "content.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            '<office:body><office:text><text:h text:outline-level="1">Setup</text:h>'
            '<text:p>Dataset has 5000 samples.</text:p></office:text></office:body></office:document-content>',
        )

    parser = MultiFormatParser()
    irs = parser.batch_parse([md_file, html_file, txt_file, rtf_file, odt_file])
    assert len(irs) == 5
    assert irs[0].tables and irs[0].equations

    merged = merge_documents(irs, merged_title="Combined Study")
    assert merged.title == "Combined Study"
    assert len(merged.raw_blocks) >= 5
    assert all(b.provenance is not None for b in merged.raw_blocks)


def test_mathml_unicode_and_publisher_templates_and_latex_repair(tmp_path: Path) -> None:
    mml = latex_to_mathml(r"\frac{\alpha}{\beta}")
    assert mml is not None and "<mfrac>" in mml
    back = mathml_to_latex(mml)
    assert r"\frac" in back
    uni = latex_to_unicode_math(r"\alpha \leq \beta")
    assert "α" in uni and "≤" in uni

    sm = StyleManager()
    for tpl in ("springer-lncs", "elsevier", "acm", "mdpi", "wiley", "arxiv"):
        assert tpl in sm.list_templates()

    # Broken LaTeX missing packages & unclosed env & missing brace
    broken_tex = (
        "\\documentclass{article}\n\\begin{document}\n"
        "\\begin{tikzpicture}\\draw (0,0)--(1,1);\n"
        "\\ce{H2O} + \\textbf{bold\n"
        "\\end{document}"
    )
    eng = LatexIntelligenceEngine()
    rep = eng.repair_latex(broken_tex)
    assert r"\usepackage{tikz}" in rep.repaired_tex
    assert r"\usepackage[version=4]{mhchem}" in rep.repaired_tex
    assert r"\end{tikzpicture}" in rep.repaired_tex
    assert "tikz" in rep.recognized_special_constructs
    assert "chemistry" in rep.recognized_special_constructs

    # Subfigures & multipage table in LatexGenerator
    ir = TopicPaperGenerator().generate_from_topic(TopicBrief(topic="Test Subfigures", methodology="CNN method."))
    ir.sections[0].blocks.append(
        ContentBlock(
            block_id="blk_subfig",
            block_type="figure",
            figure=FigureBlock(
                fig_id="fig_sub",
                caption="Multi-panel figure",
                subfigures=[
                    SubfigureItem(subfig_id="sf1", caption="Panel A", asset=ImageAsset(asset_id="a1", filename="a.png")),
                    SubfigureItem(subfig_id="sf2", caption="Panel B", asset=ImageAsset(asset_id="a2", filename="b.png")),
                ],
            ),
        )
    )
    ir.sections[0].blocks.append(
        ContentBlock(
            block_id="blk_mp_tbl",
            block_type="table",
            table=TableBlock(table_id="tbl_mp", caption="Long Table", is_multipage=True, num_cols=2, rows=[]),
        )
    )
    gen_files = LatexGenerator().generate(ir, tmp_path / "springer" / "paper.tex", template_name="springer-lncs")
    tex_txt = gen_files["tex"].read_text(encoding="utf-8")
    assert r"\documentclass[runningheads]{llncs}" in tex_txt
    assert r"\begin{subfigure}" in tex_txt
    assert r"\begin{longtable}" in tex_txt

    overleaf_zip = eng.export_overleaf_project(gen_files["tex"], tmp_path / "overleaf.zip")
    assert overleaf_zip.exists()


def test_topic_lit_review_language_multilingual_and_local_ai(tmp_path: Path) -> None:
    gen = TopicPaperGenerator()
    brief = TopicBrief(
        topic="federated intrusion detection in IoT gateways",
        objectives=["Minimize communication overhead", "Preserve device privacy"],
        methodology="We propose FedGuard using quantized CNN encoders.",
        datasets=["Bot-IoT"],
        experimental_results="FedGuard achieved 96.2% F1-score with 2.1 ms latency.",
        authors=[AuthorInfo(name="R. Rao", affiliation="IISc", is_corresponding=True)],
    )
    ir = gen.generate_from_topic(brief)
    assert len(ir.title_suggestions) >= 2
    assert "96.2%" in ir.abstract
    assert len(ir.provenance_log) >= 3

    # Literature review matrix
    sec, matrix, summaries = gen.build_literature_review([ir, ir])
    assert len(summaries) == 2
    assert len(matrix.rows) == 3

    # Language editor
    ed_rep = LanguageEditor().analyze_and_edit(ir, discipline="iot", voice_mode="active")
    assert "CNN" in ed_rep.acronyms_expanded

    # Multilingual protected translation consistency
    assert detect_script_language("ಕನ್ನಡ ಪಠ್ಯ") == "kn"
    assert detect_script_language("हिन्दी पाठ") == "hi"
    tr_ir, cons = MultilingualProcessor().translate_ir(ir, target_language="hi")
    assert tr_ir.language == "hi"
    assert not cons.inconsistencies

    # Hardware profiler & cache
    hp = profile_hardware()
    assert hp.cpu_cores >= 1 and hp.ram_total_gb > 0
    cache = LocalInferenceCache(tmp_path / "cache")
    cache.set("test", "k1", "v1")
    assert cache.get("test", "k1") == "v1"


def test_citations_integrity_and_reviewer_scorer() -> None:
    cm = CitationManager()
    entry = BibliographyEntry(
        key="rao2024",
        raw_text='R. Rao, "Edge Security," IEEE IoT J., 2024.',
        authors=["R. Rao"],
        title="Edge Security",
        venue="IEEE IoT J.",
        year="2024",
        volume="11",
        pages="10--20",
        doi="10.1109/JIOT.2024.0001",
        number=1,
    )
    for style in ("ieee", "apa", "mla", "vancouver", "chicago", "harvard"):
        assert "Edge Security" in cm.format_entry(entry, style=style)  # type: ignore[arg-type]
    assert "TY  - JOUR" in cm.export_ris([entry])
    assert "%T Edge Security" in cm.export_endnote([entry])
    assert "Edge Security" in cm.export_csl_json([entry])

    ir = TopicPaperGenerator().generate_from_topic(
        TopicBrief(
            topic="Edge Intrusion Detection",
            methodology="Uses CNN architecture and hyperparameter tuning.",
            datasets=["EdgeBench"],
            experimental_results="Achieved 95.0% accuracy compared to prior studies.",
        )
    )
    ir.bibliography = [entry]
    audit = cm.audit_and_recommend(ir, query_external_apis=False)
    assert audit.uncited_claim_sentences  # "prior studies" without [n]

    # Integrity & self-plagiarism
    integ = PlagiarismIntegrityAnalyzer().analyze(ir, previous_versions=[ir])
    assert integ.self_plagiarism_overlap_percent == 100.0
    assert "NOT constitute" in integ.disclaimer

    # Reviewer scorer
    fb = PaperQualityScorer().evaluate(ir, rubric="ieee-conference")
    assert 0.0 <= fb.overall_score_100 <= 100.0
    assert "does NOT predict" in fb.disclaimer


def test_experiments_domains_collaboration_workspace_submission_reporting(tmp_path: Path) -> None:
    # 1. Experimental CSV + SQLite + matplotlib plots
    csv_p = tmp_path / "results.csv"
    csv_p.write_text("model,accuracy,f1_score,latency\nBaseline,88.0,0.86,12.4\nOurs,95.4,0.94,3.8\n", encoding="utf-8")
    db_p = tmp_path / "exp.sqlite"
    with sqlite3.connect(str(db_p)) as conn:
        conn.execute("CREATE TABLE runs (model TEXT, accuracy REAL)")
        conn.execute("INSERT INTO runs VALUES ('Ours', 95.4)")
        conn.commit()

    eng = ExperimentalResultsEngine()
    df_sql = eng.load_results_table(db_p)
    assert len(df_sql) == 1

    ir = TopicPaperGenerator().generate_from_topic(
        TopicBrief(topic="Anomaly Detection", methodology="CNN", datasets=["SensorBench"], experimental_results="Achieved 95.4% accuracy.")
    )
    exp_res = eng.run_pipeline(csv_p, assets_dir=tmp_path / "exp_assets", ir=ir)
    assert exp_res.extracted_metrics["Ours"]["accuracy"] == 95.4
    assert Path(exp_res.generated_figures[0].asset.extracted_path).exists()
    cm_fig = eng.plot_confusion_matrix([[45, 5], [3, 47]], ["Neg", "Pos"], tmp_path / "exp_assets" / "cm.png")
    roc_fig = eng.plot_roc_curve({"Ours": ([0.0, 0.1, 1.0], [0.0, 0.92, 1.0], 0.94)}, tmp_path / "exp_assets" / "roc.png")
    pr_fig = eng.plot_pr_curve({"Ours": ([0.0, 0.9, 1.0], [1.0, 0.94, 0.8], 0.93)}, tmp_path / "exp_assets" / "pr.png")
    assert all(Path(f.asset.extracted_path).exists() for f in (cm_fig, roc_fig, pr_fig))

    # 2. Domain & AST pseudocode & architecture diagram
    assert detect_research_domain(ir) in ("machine_learning", "deep_learning", "computer_vision", "cybersecurity", "general")
    pseudo, prose = code_to_pseudocode_and_description("def train_step(x, y):\n    for epoch in range(10):\n        pass\n    return x\n")
    assert r"\begin{algorithm}" in pseudo and "train_step" in prose
    diag_p, mermaid = generate_architecture_diagram(["Ingest", "Encoder", "Classifier"], tmp_path / "arch_diag.png")
    assert diag_p.exists() and "flowchart LR" in mermaid

    # 3. Collaboration diff, checkpoints, section lock
    collab = CollaborationManager(tmp_path / "collab", "edge_paper")
    cp1 = collab.save_checkpoint(ir, "Alice", "initial draft")
    collab.lock_section("sec_01", "Alice")
    ir2 = ir.model_copy(deep=True)
    ir2.sections[0].blocks[0].text += " Updated sentence."
    diff = compute_granular_diff(ir, ir2)
    assert diff.word_similarity < 1.0
    assert cp1.version_id == "v001"
    collab.approve_manuscript("Alice")
    assert collab.state.approval_status == "approved_for_submission"

    # 4. Workspace backup & restore
    ws = ResearchWorkspace(tmp_path / "ws")
    ws.init_project("Edge Paper")
    ws.add_dataset_file(csv_p)
    ws.save_ir(ir)
    bk = ws.create_backup("v1")
    assert bk.exists()
    ws.restore_backup(bk)

    # 5. Submission bundle + multi-format report export
    sub_zip, readiness = SubmissionPackageBuilder().build_submission_package(
        ir,
        tmp_path / "sub_out",
        profile_name="ieee-conference",
        declarations=SubmissionDeclarations(target_journal_or_conference="IEEE INFOCOM", conflict_of_interest="None"),
    )
    assert sub_zip.exists() and readiness.checklist_markdown

    tracker = TelemetryTracker("full_test")
    t_sum = tracker.finish()
    rep_files = export_report_bundle(
        "Platform Audit",
        {"telemetry": t_sum.model_dump(), "readiness": readiness.passed_checks},
        tmp_path / "reports",
    )
    assert all(p.exists() for p in rep_files.values())


def test_plugin_registry_and_fastapi_endpoints() -> None:
    mods = {m.name for m in ModuleRegistry().list_modules()}
    assert {"paperforge-converter", "paperforge-structure", "paperforge-citations", "paperforge-integrity", "paperforge-reviewer", "paperforge-templates", "paperforge-experiments", "paperforge-submission"}.issubset(mods)

    client = TestClient(create_app())
    assert client.get("/health").status_code == 200
    assert "PaperForge AI Platform" in client.get("/").text
    assert len(client.get("/api/modules").json()) >= 10
    assert "springer-lncs" in client.get("/api/templates").json()

    r_topic = client.post("/api/topic-generate", json={"topic": "Neural Compression", "methodology": "Autoencoder"})
    assert r_topic.status_code == 200
    assert r_topic.json()["provenance_count"] >= 2

    r_rep = client.post("/api/latex/repair", json={"tex": "\\documentclass{article}\n\\begin{document}\n\\ce{CO2}\n\\end{document}"})
    assert r_rep.status_code == 200
    assert r_rep.json()["applied_fixes"]
