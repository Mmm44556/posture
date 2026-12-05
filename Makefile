.PHONY: check lint test test-fast bench

check: lint test

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest -q

test-fast:
	uv run pytest -q -m "not slow"

bench:
	@mkdir -p reports
	uv run python tools/bench.py --out reports/bench.json
