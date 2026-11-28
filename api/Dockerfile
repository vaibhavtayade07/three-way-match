# Build context: repository root (see docker-compose.yml)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH

COPY --from=ghcr.io/astral-sh/uv:0.11.19 /uv /uvx /bin/

WORKDIR /app/api
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --frozen --no-dev --extra all-providers --extra langfuse --no-install-project

COPY api/ ./
COPY policy/ /app/policy/
COPY data/golden/ /app/data/golden/
COPY data/eval/ /app/data/eval/
COPY data/keys/test_einvoice_public.pem /app/data/keys/test_einvoice_public.pem

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/invoices \
    && chown -R app:app /data /app
USER app

EXPOSE 8000
# Migrate + seed (idempotent), then serve.
CMD ["sh", "-c", "python -m app.seed && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
