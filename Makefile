# Rekha's own commands. Run these, never the bare tools.
.PHONY: setup fix lint typecheck test verify golden

setup:
	uv sync --locked

fix:
	uv run ruff format .
	uv run ruff check --fix .

lint:
	uv run ruff format --check .
	uv run ruff check .

typecheck:
	uv run pyright

test:
	uv run pytest -q

verify: lint typecheck test

# Rewrite the golden trees (evals/profiles/*/expected/) from a fresh render; read their diff before committing.
golden:
	uv run pytest tests/render/test_golden.py --update-golden
