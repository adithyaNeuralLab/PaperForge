FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml requirements.txt README.md LICENSE ./
COPY paperforge/ ./paperforge/

RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir fastapi uvicorn openpyxl python-multipart \
    && pip install --no-cache-dir --no-deps .

EXPOSE 8000

CMD ["uvicorn", "paperforge.server.app:app", "--host", "0.0.0.0", "--port", "8000"]
