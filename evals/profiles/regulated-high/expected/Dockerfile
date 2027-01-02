# The one image the live site runs, on any host that runs containers (docs/deploy.md). It is started in three ways:
#   python backend/manage.py release    once for each release, before the new version starts
#   (its own command, at the end)       the app, which listens on $PORT
#   python backend/manage.py procrastinate worker --shutdown-graceful-timeout 30    the background jobs
# Settings come from the host: none is in here. Try a change with `make try-image`.

FROM node:24.24.0-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6 AS frontend
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY frontend/package.json frontend/
# The pnpm that package.json pins.
RUN npm install --global "$(node -p 'require("./package.json").packageManager')"
RUN pnpm install --frozen-lockfile
COPY frontend frontend
# The pages alone: `make verify` has checked the types, and its tests read files that aren't here.
RUN pnpm --dir frontend exec vite build

FROM ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb AS uv

FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS backend
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --compile-bytecode --no-python-downloads --no-cache

FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production \
    PORT=8080 \
    WEB_CONCURRENCY=2
WORKDIR /app
RUN useradd --system --uid 10001 --no-create-home app
COPY --from=backend /app/.venv .venv
COPY backend backend
COPY --from=frontend /app/frontend/dist frontend/dist
USER app
# Gunicorn reads PORT and WEB_CONCURRENCY (how many processes) by itself. It keeps an idle connection for longer than a
# host's proxy does (often 60 seconds), so none is closed just as a request comes in.
CMD ["gunicorn", "--chdir", "backend", "--worker-class", "gthread", "--threads", "4", "--keep-alive", "75", \
     "--graceful-timeout", "30", "--worker-tmp-dir", "/dev/shm", "--no-control-socket", "config.wsgi"]
