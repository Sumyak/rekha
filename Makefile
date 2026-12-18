# Rekha's own commands. Run these, never the bare tools.
.PHONY: setup fix lint typecheck test verify golden

# Python files copied as is into rendered repos (core/templates is excluded from the plain run).
COPIED_PY = core/templates/tools/decision.py core/templates/tools/rules.py core/templates/tools/context.py core/templates/tools/change.py core/templates/tools/plan.py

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

# Rewrite the golden trees (evals/profiles/*/expected/) from a fresh render; read their diff before committing.
golden:
	uv run pytest tests/render/test_golden.py --update-golden
