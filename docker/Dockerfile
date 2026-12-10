FROM ghcr.io/astral-sh/uv:0.12.1 AS uv

FROM python:3.12-slim AS builder
COPY --from=uv /uv /uvx /bin/
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.12-slim AS runtime
RUN groupadd --system supportmesh && useradd --system --gid supportmesh --create-home supportmesh
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=builder --chown=supportmesh:supportmesh /app/.venv /app/.venv
COPY --chown=supportmesh:supportmesh src ./src
COPY --chown=supportmesh:supportmesh data ./data
COPY --chown=supportmesh:supportmesh migrations ./migrations
COPY --chown=supportmesh:supportmesh alembic.ini ./alembic.ini
COPY --chown=supportmesh:supportmesh docker/render-start.sh ./render-start.sh
USER supportmesh
EXPOSE 8000
CMD ["uvicorn", "supportmesh.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
