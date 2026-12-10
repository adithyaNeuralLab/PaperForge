# PaperForge AI Architecture & Workflow

## Architecture Overview

PaperForge AI uses a **hub-and-spoke Intermediate Representation (IR)** architecture centered on Pydantic v2 models (`paperforge.models.ResearchPaperIR`).

```mermaid
flowchart LR
    DOCX["Input .docx"] --> DP["DocxParser"]
    TEX["Input .tex"] --> LP["LatexParser"]
    DP --> IR["ResearchPaperIR"]
    LP --> IR

    IR --> CA["ContentAnalyzer\n(Deduplication + Hybrid Classifier)"]
    CA --> PR["PaperRestructurer\n(Adaptive IEEE Hierarchy)"]
    PR --> AR["AcademicRewriter\n(Grounded Polish & Synthesis)"]

    AR --> LG["LatexGenerator\n(.tex + .bib + assets/)"]
    AR --> DG["DocxGenerator\n(2-col IEEE .docx)"]
    AR --> EX["Exporters\n(PDF / ZIP / JSON)"]

    LG --> VAL["DocumentValidator\n(IEEE + Citations + Math + Content)"]
    DG --> VAL
    VAL --> QR["QualityReport & ComparisonReport"]
```

## Module Breakdown

1. **`paperforge.extraction`**:
   - `docx_parser.py`: Inspects WordprocessingML (`w:p`, `w:tbl`, `w:hyperlink`, `word/footnotes.xml`, `m:oMath`, `m:oMathPara`, `a:blip`) and checks ZIP/OLE2 headers to detect corrupted or encrypted files.
   - `latex_parser.py`: Brace-aware parser extracting preamble metadata, IEEEtran author blocks, sections, math environments, figures, tables, BibTeX/`.bbl` references, and tracking unsupported macros.
   - `equation_extractor.py`: Native XML bidirectional OMML ↔ LaTeX math converter and syntax validator.
   - `table_extractor.py`: Preserves `w:gridSpan`/`w:vMerge` and `\multicolumn`/`\multirow`.
   - `image_extractor.py`: Extracts SHA-256 deduplicated images and inspects DPI/dimensions via Pillow (plus PDF figure rasterization via PyMuPDF).
   - `reference_extractor.py`: Parses raw IEEE references, `.bib` files, detects duplicates, and formats IEEE citations & BibTeX without fabricating missing fields.

2. **`paperforge.intelligence`**:
   - `llm_provider.py`: Unified interface for OpenAI-compatible APIs, Google Gemini, Anthropic, local Ollama, and deterministic offline mode (`none`).
   - `semantic_analyzer.py`: SentenceTransformer (optional) or offline TF-IDF cosine similarity for duplicate detection and keyphrase extraction.
   - `section_classifier.py`: Combines rule patterns, heading hints, prototype cosine similarity, and optional chunked LLM refinement across 25+ semantic roles.
   - `paper_restructurer.py`: Splits mixed multi-section paragraphs cleanly, orders blocks logically, constructs adaptive IEEE sections (never forcing empty sections), and renumbers figures/tables/equations.
   - `academic_rewriter.py`: Applies deterministic or guarded LLM prose polish (verifying numeric/math/citation preservation) and grounded abstract/keyword/title suggestions.

3. **`paperforge.formatting` & `paperforge.conversion`**:
   - `style_manager.py`, `ieee_conference.py`, `ieee_journal.py`: Defines configurable `TemplateSpec` rules (custom YAML supported).
   - `docx_generator.py` & `latex_generator.py`: Deterministic generators producing equivalent IEEE research papers.
   - `exporters.py`: Exports DOCX, TEX, PDF (`pdflatex` or PyMuPDF `fitz.Story` fallback), ZIP, and JSON.

4. **`paperforge.validation`**:
   - `document_validator.py`, `citation_validator.py`, `content_validator.py`, `ieee_validator.py`, `quality_report.py`: Produces actionable `QualityReport` and `ComparisonReport` objects distinguishing automated checks from manual verification items.
