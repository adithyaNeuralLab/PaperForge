# PaperForge AI REST API & Python SDK Reference

## REST API (`paperforge serve`)

Start the FastAPI server and interactive Web Dashboard:
```bash
paperforge serve --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/` for the interactive dashboard or `http://127.0.0.1:8000/docs` for Swagger OpenAPI documentation.

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Interactive HTML Dashboard |
| `GET` | `/health` | Server health & version |
| `GET` | `/api/modules` | List modular PaperForge components & plugins |
| `GET` | `/api/templates` | List available IEEE & publisher templates |
| `GET` | `/api/hardware` | Host RAM/CPU/CUDA VRAM profile & local model recommendation |
| `POST` | `/api/analyze` | Upload any supported document for semantic & domain analysis |
| `POST` | `/api/generate` | Upload manuscript to generate DOCX, LaTeX, PDF, ZIP, JSON |
| `POST` | `/api/review` | Run 13-dimension quality scoring & similarity/integrity audit |
| `POST` | `/api/topic-generate` | Generate provenance-tracked paper from `TopicBrief` JSON |
| `POST` | `/api/latex/repair` | Diagnose & repair LaTeX syntax & package dependencies |
| `GET` | `/api/download/{job_id}/{filepath}` | Download generated artifacts |
