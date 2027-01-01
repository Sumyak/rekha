import tailwindcss from "@tailwindcss/vite";
import { tanstackRouter } from "@tanstack/router-plugin/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

import { worktree } from "./worktree.ts";

const { webPort, frontendPort } = worktree();
const backend = `http://127.0.0.1:${webPort}`;

// The dev server runs on the backend's port + 1000 and sends the API's addresses to the backend, so the
// browser sees one origin (cookies and CSRF work as in production). Host is left as the browser
// sent it, which is what the backend's check of a request's origin compares against.
const proxy = {
  // With the last slash: "/api" alone would also take a screen like /api-keys.
  "/api/": backend,
  "/_allauth/": backend,
};

export default defineConfig({
  // One cache for each port: `make dev` and the browser tests' own server may run at the same time.
  cacheDir: `node_modules/.vite-${frontendPort}`,
  plugins: [
    tanstackRouter({
      target: "react",
      routesDirectory: "./src/app/routes",
      generatedRouteTree: "./src/app/routeTree.gen.ts",
    }),
    react(),
    tailwindcss(),
  ],
  server: { host: "127.0.0.1", port: frontendPort, strictPort: true, proxy },
  preview: { host: "127.0.0.1", proxy }, // the browser tests open the built pages this way
  build: { outDir: "dist", sourcemap: true },
});
