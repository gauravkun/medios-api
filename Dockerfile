# syntax=docker/dockerfile:1
FROM python:3.14.11-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1
RUN pip install --no-cache-dir uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# --no-cache: uv would otherwise leave ~400 MB of its download cache in this layer.
RUN uv sync --locked --no-dev --no-cache
COPY . .
# Every upload is opened in a new process (ADR-033). Without compiled files each one compiles PyMuPDF and the standard
# library again, about 20 seconds on a tenth of a CPU. The base image ships its standard library uncompiled.
RUN python -m compileall -q -x site-packages /usr/local/lib/python3.* /app
RUN useradd --system --uid 10001 --no-create-home app && mkdir -p /app/.models && chown app /app/.models
USER app
# The app user has no home directory, so point the Hugging Face cache and logs at writable places.
ENV PATH="/opt/venv/bin:$PATH" PORT=8001 APP_ENV=production HF_HOME=/app/.models/hf HOME=/tmp
# Bake the embedding model into the image: a host that sleeps loses its disk, and the first knowledge search
# would otherwise download ~130 MB on every wake.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/app/.models')"
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,os,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8001'), timeout=3).status==200 else 1)"
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
