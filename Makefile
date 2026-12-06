.PHONY: check lint licenses test test-fast fixtures bench

# Python tracking service (tracker/). Unity tests run in each app's Test Runner.
check: lint licenses test

lint:
	cd tracker && uv run ruff check .
	cd tracker && uv run ruff format --check .

licenses:
	cd tracker && uv run python tools/check_licenses.py -q

test:
	cd tracker && uv run pytest -q

test-fast:
	cd tracker && uv run pytest -q -m "not slow"

# protocol fixtures shared with the Unity package (packages/com.armirror.tracking/Tests/Editor/Fixtures)
fixtures:
	cd tracker && uv run python tools/export_protocol_fixtures.py

# per-stage timings of the stream (T-101); numbers only meaningful on the Mac M4
bench:
	cd tracker && uv run python tools/bench.py
