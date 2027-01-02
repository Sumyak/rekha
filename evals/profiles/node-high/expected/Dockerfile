# The one image the live site runs, on any host that runs containers (docs/deploy.md). It is started in three ways:
#   node backend/config/migrate.ts   once for each release, before the new version starts
#   node backend/config/server.ts    the app, which listens on $PORT (its own command)
#   node backend/config/worker.ts    the background jobs
# Settings come from the host: none is in here. Try a change with `make try-image`.

FROM node:24.24.0-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6 AS packages
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY frontend/package.json frontend/
# The pnpm that package.json pins.
RUN npm install --global "$(node -p 'require("./package.json").packageManager')"

FROM packages AS frontend
RUN pnpm install --frozen-lockfile
COPY frontend frontend
# The pages alone: `make verify` has checked the types, and its tests read files that aren't here.
RUN pnpm --dir frontend exec vite build

FROM packages AS backend
RUN pnpm install --frozen-lockfile --prod --filter app-workspace

FROM node:24.24.0-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6
WORKDIR /app
# production, also where DATABASE_URL was forgotten: then it stops and says so, and never runs as on a laptop.
ENV NODE_ENV=production APP_ENV=production PORT=8080
COPY package.json ./
COPY --from=backend /app/node_modules node_modules
COPY backend backend
COPY --from=frontend /app/frontend/dist frontend/dist
USER node
CMD ["node", "backend/config/server.ts"]
