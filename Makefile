# Rekha's own commands. Run these, never the bare tools.
.PHONY: setup fix lint typecheck test verify

# Python files copied as is into rendered repos (core/templates is excluded from the plain run).
COPIED_PY = core/templates/tools/decision.py core/templates/tools/rules.py

setup:
	uv sync --locked

fix:
	uv run ruff format . $(COPIED_PY)
	uv run ruff check --fix . $(COPIED_PY)

lint:
	uv run ruff format --check . $(COPIED_PY)
	uv run ruff check . $(COPIED_PY)

typecheck:
	uv run pyright

test:
	uv run pytest -q

verify: lint typecheck test
