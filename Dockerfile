FROM python:3.14-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VIRTUALENVS_CREATE=false

WORKDIR /app

RUN pip install --no-cache-dir poetry==2.5.3
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root --no-interaction --no-ansi

COPY README.md alembic.ini ./
COPY alembic/ alembic/
COPY src/ src/
RUN poetry install --only-root --no-interaction --no-ansi

USER 65534:65534

FROM runtime AS tests

USER 0:0
RUN poetry install --only dev --no-root --no-interaction --no-ansi
COPY pytest.ini ruff.toml ./
COPY tests/ tests/
COPY tests_integration/ tests_integration/
