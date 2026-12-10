"""FastAPI REST API and interactive HTML dashboard for PaperForge AI."""

from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from paperforge import __version__
from paperforge.conversion.latex_intelligence import LatexIntelligenceEngine
from paperforge.domains.extensions import detect_research_domain
from paperforge.extraction.multi_format_parser import MultiFormatParser
from paperforge.formatting.style_manager import StyleManager
from paperforge.integrity.plagiarism_analyzer import PlagiarismIntegrityAnalyzer
from paperforge.intelligence.local_ai import profile_hardware
from paperforge.intelligence.paper_generator import TopicBrief, TopicPaperGenerator
from paperforge.pipeline import PaperForgePipeline
from paperforge.plugins import ModuleRegistry
from paperforge.reporting.report_exporter import TelemetryTracker
from paperforge.reviewer.quality_scorer import PaperQualityScorer


JOBS_ROOT = Path(tempfile.gettempdir()) / "paperforge_jobs"
JOBS_ROOT.mkdir(parents=True, exist_ok=True)


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>PaperForge AI Dashboard</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 0; background: #f4f7fb; color: #102a43; }
  header { background: linear-gradient(120deg, #102a43, #243b53); color: #fff; padding: 20px 32px; }
  main { max-width: 1080px; margin: 24px auto; padding: 0 20px; display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
  .card { background: #fff; border-radius: 10px; padding: 20px; box-shadow: 0 2px 8px rgba(16,42,67,0.08); }
  .full { grid-column: 1 / -1; }
  label { display: block; font-weight: 600; margin-top: 10px; margin-bottom: 4px; font-size: 13px; }
  input, select, textarea, button { width: 100%; padding: 8px 10px; border-radius: 6px; border: 1px solid #cbd2d9; box-sizing: border-box; font-size: 14px; }
  button { background: #1f6feb; color: #fff; border: none; font-weight: 600; margin-top: 14px; cursor: pointer; }
  button:hover { background: #1659c7; }
  pre { background: #f0f4f8; padding: 12px; border-radius: 6px; overflow: auto; max-height: 320px; font-size: 12px; }
  .badge { display: inline-block; background: #e3f2fd; color: #0b5394; padding: 2px 8px; border-radius: 12px; font-size: 12px; margin: 2px; }
</style>
</head>
<body>
<header>
  <h1 style="margin:0;">PaperForge AI Platform</h1>
  <p style="margin:6px 0 0 0;opacity:0.85;">Research Paper Conversion, Semantic Restructuring, Quality Scoring &amp; Submission Automation</p>
</header>
<main>
  <div class="card">
    <h2>Generate Publication Paper</h2>
    <form id="genForm">
      <label>Upload Manuscript (.docx, .pdf, .tex, .md, .odt, .rtf, .txt)</label>
      <input type="file" name="file" required />
      <label>Publisher Template</label>
      <select name="template" id="tplSelect">
        <option value="ieee-conference">IEEE Conference</option>
        <option value="ieee-journal">IEEE Journal</option>
        <option value="ieee-transactions">IEEE Transactions</option>
        <option value="springer-lncs">Springer LNCS</option>
        <option value="elsevier">Elsevier (elsarticle)</option>
        <option value="acm">ACM SIGCONF</option>
        <option value="mdpi">MDPI</option>
        <option value="wiley">Wiley</option>
        <option value="arxiv">arXiv Preprint</option>
      </select>
      <label>Output Format</label>
      <select name="output_format">
        <option value="both">Both (DOCX + LaTeX)</option>
        <option value="all">All (DOCX, LaTeX, PDF, ZIP, JSON)</option>
        <option value="latex">LaTeX Only</option>
        <option value="word">Word DOCX Only</option>
      </select>
      <button type="submit">Generate &amp; Validate</button>
    </form>
  </div>
  <div class="card">
    <h2>AI Quality &amp; Integrity Review</h2>
    <form id="revForm">
      <label>Upload Manuscript for Review</label>
      <input type="file" name="file" required />
      <label>Assessment Rubric</label>
      <select name="rubric">
        <option value="ieee-conference">IEEE Conference</option>
        <option value="ieee-journal">IEEE Journal</option>
        <option value="ieee-transactions">IEEE Transactions</option>
      </select>
      <button type="submit">Run Quality &amp; Integrity Audit</button>
    </form>
  </div>
  <div class="card full">
    <h2>Results &amp; Downloads</h2>
    <div id="downloads"></div>
    <pre id="output">Ready. Upload a research document above or call /docs for OpenAPI endpoints.</pre>
  </div>
</main>
<script>
async function postForm(url, form) {
  const out = document.getElementById('output');
  const dl = document.getElementById('downloads');
  out.textContent = 'Processing...';
  dl.innerHTML = '';
  const resp = await fetch(url, { method: 'POST', body: new FormData(form) });
  const data = await resp.json();
  out.textContent = JSON.stringify(data, null, 2);
  if (data.download_urls) {
    for (const [k, u] of Object.entries(data.download_urls)) {
      const a = document.createElement('a');
      a.href = u;
      a.textContent = 'Download ' + k.toUpperCase();
      a.className = 'badge';
      dl.appendChild(a);
    }
  }
}
document.getElementById('genForm').onsubmit = (e) => { e.preventDefault(); postForm('/api/generate', e.target); };
document.getElementById('revForm').onsubmit = (e) => { e.preventDefault(); postForm('/api/review', e.target); };
</script>
</body>
</html>
"""


def create_app() -> FastAPI:
    app = FastAPI(
        title="PaperForge AI Platform API",
        version=__version__,
        description="REST API and Web Dashboard for PaperForge AI research document platform.",
    )

    @app.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        return DASHBOARD_HTML

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/modules")
    def list_modules() -> list[dict]:
        return [m.__dict__ for m in ModuleRegistry().list_modules()]

    @app.get("/api/templates")
    def list_templates() -> list[str]:
        return StyleManager().list_templates()

    @app.get("/api/hardware")
    def hardware_profile() -> dict:
        return profile_hardware().__dict__

    @app.post("/api/analyze")
    async def analyze_upload(file: UploadFile = File(...)) -> dict:
        job_dir = JOBS_ROOT / uuid.uuid4().hex
        job_dir.mkdir(parents=True, exist_ok=True)
        in_path = job_dir / (file.filename or "upload.docx")
        in_path.write_bytes(await file.read())

        ir = MultiFormatParser(assets_dir=job_dir / "assets").parse(in_path)
        pipeline = PaperForgePipeline()
        analyzed_ir, summary = pipeline.analyzer.analyze(ir)
        domain = detect_research_domain(analyzed_ir)
        return {
            "title": analyzed_ir.title,
            "detected_domain": domain,
            "total_blocks": summary.total_blocks,
            "duplicates_found": len(summary.duplicate_pairs),
            "role_counts": summary.role_counts,
            "missing_sections": summary.missing_ieee_sections,
            "missing_information": [m.model_dump() for m in analyzed_ir.missing_information],
        }

    @app.post("/api/generate")
    async def generate_upload(
        file: UploadFile = File(...),
        template: str = Form("ieee-conference"),
        output_format: str = Form("both"),
    ) -> dict:
        job_id = uuid.uuid4().hex
        job_dir = JOBS_ROOT / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        in_path = job_dir / (file.filename or "upload.docx")
        in_path.write_bytes(await file.read())

        tracker = TelemetryTracker("api_generate")
        # Parse multi-format input and normalize to intermediate or direct pipeline
        parser = MultiFormatParser(assets_dir=job_dir / "assets")
        parsed_ir = parser.parse(in_path)
        pipeline = PaperForgePipeline()
        if in_path.suffix.lower() not in (".docx", ".tex"):
            # Persist intermediate DOCX so standard pipeline works uniformly
            tmp_docx = job_dir / f"{in_path.stem}_staged.docx"
            pipeline.docx_generator.generate(parsed_ir, tmp_docx, template_name=template)
            target_in = tmp_docx
        else:
            target_in = in_path

        out_dir = job_dir / "output"
        res = pipeline.generate_ieee_paper(
            input_path=target_in,
            output_dir=out_dir,
            output_format=output_format,  # type: ignore[arg-type]
            template_name=template,
        )
        downloads: dict[str, str] = {}
        for key, path_obj in (
            ("docx", res.docx_path),
            ("tex", res.tex_path),
            ("bib", res.bib_path),
            ("pdf", res.pdf_path),
            ("zip", res.zip_path),
            ("json", res.json_path),
            ("report_md", res.report_markdown_path),
        ):
            if path_obj and path_obj.exists():
                rel = path_obj.relative_to(out_dir).as_posix()
                downloads[key] = f"/api/download/{job_id}/{rel}"
                tracker.artifacts.append(path_obj.name)

        telemetry = tracker.finish()
        return {
            "job_id": job_id,
            "title": res.restructured_ir.title,
            "sections": [s.title for s in res.restructured_ir.sections],
            "duplicates_removed": res.comparison_report.duplicates_removed,
            "download_urls": downloads,
            "telemetry": telemetry.model_dump(),
        }

    @app.post("/api/review")
    async def review_upload(
        file: UploadFile = File(...),
        rubric: str = Form("ieee-conference"),
    ) -> dict:
        job_dir = JOBS_ROOT / uuid.uuid4().hex
        job_dir.mkdir(parents=True, exist_ok=True)
        in_path = job_dir / (file.filename or "upload.docx")
        in_path.write_bytes(await file.read())

        ir = MultiFormatParser().parse(in_path)
        quality = PaperQualityScorer().evaluate(ir, rubric=rubric)
        integrity = PlagiarismIntegrityAnalyzer().analyze(ir)
        return {
            "title": ir.title,
            "quality_score_100": quality.overall_score_100,
            "readiness_status": quality.readiness_status,
            "dimensions": [d.__dict__ for d in quality.dimension_scores],
            "strengths": quality.strengths,
            "major_concerns": quality.major_concerns,
            "minor_concerns": quality.minor_concerns,
            "integrity_disclaimer": integrity.disclaimer,
            "internal_repetition_matches": len(integrity.matches),
            "inconsistent_values": integrity.inconsistent_values,
            "unsupported_claims": integrity.unsupported_claims,
        }

    @app.post("/api/topic-generate")
    def topic_generate(brief: TopicBrief) -> dict:
        ir = TopicPaperGenerator().generate_from_topic(brief)
        return {
            "title": ir.title,
            "title_suggestions": ir.title_suggestions,
            "abstract": ir.abstract,
            "keywords": ir.keywords,
            "sections": [s.title for s in ir.sections],
            "missing_information": [m.model_dump() for m in ir.missing_information],
            "provenance_count": len(ir.provenance_log),
        }

    @app.post("/api/latex/repair")
    def repair_latex(payload: dict) -> dict:
        tex_source = payload.get("tex", "")
        if not tex_source:
            raise HTTPException(status_code=400, detail="Field 'tex' is required.")
        res = LatexIntelligenceEngine().repair_latex(tex_source)
        return {
            "repaired_tex": res.repaired_tex,
            "applied_fixes": res.applied_fixes,
            "resolved_packages": res.resolved_packages,
            "recognized_special_constructs": res.recognized_special_constructs,
            "diagnostics_before": [d.__dict__ for d in res.diagnostics_before],
            "diagnostics_after": [d.__dict__ for d in res.diagnostics_after],
        }

    @app.get("/api/download/{job_id}/{filepath:path}")
    def download_artifact(job_id: str, filepath: str) -> FileResponse:
        target = (JOBS_ROOT / job_id / "output" / filepath).resolve()
        base = (JOBS_ROOT / job_id / "output").resolve()
        if base not in target.parents or not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="Artifact not found.")
        return FileResponse(str(target), filename=target.name)

    return app


app = create_app()
