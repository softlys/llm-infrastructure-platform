FROM python:3.15-slim AS build
WORKDIR /app
RUN pip install --no-cache-dir uv==0.14.0
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache

FROM python:3.15-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --create-home gateway && mkdir data && chown gateway:gateway data
COPY --from=build /app/.venv .venv
COPY alembic.ini .
COPY migrations migrations
COPY app app
USER gateway
EXPOSE 8100
HEALTHCHECK --interval=10s --timeout=6s --start-period=45s --retries=8 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health/ready', timeout=5)"
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8100 --no-access-log"]
