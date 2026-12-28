# syntax=docker/dockerfile:1.7
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DEMO_MOCK_ONLY=1

RUN groupadd --system appuser && useradd --system --gid appuser --create-home appuser
WORKDIR /app

COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

COPY pipeline ./pipeline
COPY prompts ./prompts
COPY demo ./demo
COPY api ./api
COPY run_pipeline.py run_batches.py merge_outputs.py qa_audit.py ./

RUN mkdir -p /app/outputs && chown -R appuser:appuser /app

USER appuser
EXPOSE 8001

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health').read()"

CMD ["uvicorn", "demo.app:app", "--host", "0.0.0.0", "--port", "8001"]
