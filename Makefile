.PHONY: all lint ruff mypy test test-integration test-all

SRC = src/billing_payment
RUFF_PATHS = $(SRC) tests tests_integration alembic
COVERAGE = --cov=$(SRC) --cov-report=term-missing

all:
	$(MAKE) ruff
	$(MAKE) mypy
	$(MAKE) test-all

ruff:
	poetry run ruff check --fix $(RUFF_PATHS)

mypy:
	poetry run mypy $(SRC)

test:
	poetry run pytest tests

test-integration:
	sh scripts/run-tests.sh pytest tests_integration $(COVERAGE)

test-all:
	sh scripts/run-tests.sh pytest tests tests_integration $(COVERAGE) --cov-fail-under=95
