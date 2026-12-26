# Two images from one file:
#   docker build -t askdocs-api .                 -> the API (last stage, the default)
#   docker build -t askdocs-tools --target tools .  -> ingestion and eval scripts (adds git)

FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
# Dependencies first, so code changes don't reinstall packages on every build.
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY common ./common
COPY db ./db
COPY api ./api

FROM base AS tools
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY ingest ./ingest
COPY eval ./eval
COPY scripts ./scripts
CMD ["python", "-m", "eval.run_eval"]

FROM base AS api
RUN useradd --create-home --uid 10001 app
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"
# One worker: the rate limiter lives in memory, so it must see every request.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
