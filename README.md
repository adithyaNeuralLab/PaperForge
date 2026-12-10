# PaperForge AI (`paperforge-ai`)

**PaperForge AI** is a modular, AI-powered Research Paper Development, Editing, Verification, and Publication Automation Platform built around a common Intermediate Representation (`ResearchPaperIR`) with strict provenance tracking (`OriginType`).

---

## Modular Platform Architecture

PaperForge AI is organized into extensible subsystems discoverable via `paperforge.plugins.ModuleRegistry`:

1. **`paperforge-converter`** (`paperforge.conversion`, `paperforge.extraction.multi_format_parser`): Multi-format ingestion (`.docx`, `.doc`, `.pdf`, `.odt`, `.rtf`, `.md`, `.html`, `.txt`, `.tex`), layout-aware PDF extraction + OCR hook, batch parsing & document merging, and deterministic DOCX/LaTeX/PDF/ZIP/JSON generation.
2. **`paperforge-structure`** (`paperforge.intelligence`): Semantic section classification, duplicate/redundancy removal, adaptive restructuring, topic-to-paper generation, multi-paper literature review comparison matrices, section-wise regeneration/expansion/summarization/paraphrasing, discipline-specific language editing, multilingual protected translation, and hardware-aware local AI (`Ollama`, `HuggingFace`, `llama.cpp`).
3. **`paperforge-templates`** (`paperforge.formatting`, `paperforge.conversion.latex_intelligence`): IEEE Conference/Journal/Transactions, Springer LNCS, Elsevier (`elsarticle`), ACM (`acmart`), MDPI, Wiley, arXiv, custom YAML templates, LaTeX package resolution, syntax repair engine, and Overleaf ZIP export.
4. **`paperforge-citations`** (`paperforge.citations`): Crossref, Semantic Scholar, OpenAlex, PubMed, and arXiv API clients; DOI & retraction verification; claim-support & placement audits; BibTeX, RIS, EndNote, CSL-JSON, IEEE, APA, MLA, Vancouver, Chicago, and Harvard formatting; non-auto-inserting reference recommendations.
5. **`paperforge-integrity`** (`paperforge.integrity`): Local TF-IDF + MinHash + embedding similarity, self-plagiarism detection across manuscript versions, suspicious repetition, numerical inconsistency, and citation fabrication flags (explicitly distinguishing similarity metrics from plagiarism determination).
6. **`paperforge-reviewer`** (`paperforge.reviewer`): 13-dimension paper quality scoring engine, IEEE rubrics, and constructive reviewer-style feedback (without predicting acceptance).
7. **`paperforge-experiments`** (`paperforge.experiments`): CSV/XLSX/JSON/SQLite ingestion, metric extraction, publication-ready matplotlib plots (comparison bars, confusion matrices, ROC, PR), cross-section numerical consistency checking, and reproducibility summaries.
8. **`paperforge-figures` & `paperforge-equations`**: Subfigures, multi-page `longtable`, landscape tables, SVG/PNG/PDF handling, bidirectional OMML ↔ LaTeX ↔ MathML ↔ Unicode math conversion, and mathematical OCR hook.
9. **`paperforge-submission` & Workspace/Collaboration** (`paperforge.submission`, `paperforge.workspace`, `paperforge.collaboration`): Recoverable project workspaces, version checkpoints, granular word/sentence/paragraph diffs, section locking, approval workflows, submission guideline validation, cover letters/declarations, and submission ZIP bundles.
10. **Enterprise Reporting & FastAPI Dashboard** (`paperforge.reporting`, `paperforge.server`): HTML/PDF/DOCX/JSON report exports, telemetry/cost tracking, REST API, interactive web dashboard, `Dockerfile`, and GitHub Actions CI.

---

## Installation

```bash
pip install -e .
# With REST API & Web Dashboard:
pip install -e ".[api]"
```

---

## CLI Quick Reference

```bash
paperforge modules
paperforge templates
paperforge hardware
paperforge convert -i research.docx -o paper.tex
paperforge generate -i research_content.docx -f all -t ieee-conference
paperforge topic-generate --topic "Edge Anomaly Detection" --methodology "Quantized CNN"
paperforge batch-merge -i part1.md -i part2.docx -o merged_out
paperforge repair-latex -i broken.tex --overleaf-zip overleaf.zip
paperforge cite-search -q "graph attention edge anomaly"
paperforge integrity -i paper.docx --compare-to old_draft.docx
paperforge review -i paper.docx --rubric ieee-conference --export-dir reports/
paperforge experiments -d results.csv -o exp_figs/
paperforge submit -i paper.docx -v ieee-conference -o sub_pkg/
paperforge translate -i paper.docx -l hi -o paper_hi.docx
paperforge serve --host 127.0.0.1 --port 8000
```
