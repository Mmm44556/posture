.PHONY: check lint licenses test test-fast bench

check: lint licenses test

lint:
	uv run ruff check .
	uv run ruff format --check .

licenses:
	uv run python tools/check_licenses.py -q

test:
	uv run pytest -q

test-fast:
	uv run pytest -q -m "not slow"

bench:
	@mkdir -p reports
	uv run python tools/bench.py --out reports/bench.json
