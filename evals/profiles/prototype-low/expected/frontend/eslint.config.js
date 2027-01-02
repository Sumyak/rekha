// Typed lint and the frontend's import rules (shared -> features -> app; no feature imports
// another; no barrel files). The same layering as architecture/layers.toml, for the browser side.
import js from "@eslint/js";
import boundaries from "eslint-plugin-boundaries";
import globals from "globals";
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";

export default defineConfig(
  {
    ignores: [
      "dist",
      "node_modules",
      "playwright-report",
      "test-results",
      "src/shared/api",
      "src/app/routeTree.gen.ts",
    ],
  },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, tseslint.configs.strictTypeChecked],
    languageOptions: {
      globals: { ...globals.browser },
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    rules: {
      "@typescript-eslint/restrict-template-expressions": ["error", { allowNumber: true }],
      // `throw redirect(...)` is the router's way to send someone elsewhere from a route.
      "@typescript-eslint/only-throw-error": [
        "error",
        { allow: [{ from: "package", package: "@tanstack/router-core", name: "Redirect" }] },
      ],
      // The environment is read in one place: src/lib/config.ts.
      "no-restricted-syntax": [
        "error",
        {
          selector: "MemberExpression[object.type='MetaProperty'][property.name='env']",
        },
      ],
    },
  },
  {
    // The config files and the browser tests run in Node, not in the page.
    files: ["*.ts", "e2e/**/*.ts"],
    languageOptions: { globals: { ...globals.node } },
  },
  {
    files: ["**/*.js"],
    extends: [js.configs.recommended, tseslint.configs.disableTypeChecked],
    languageOptions: { globals: { ...globals.node } },
  },
  { files: ["public/**/*.js"], languageOptions: { globals: { ...globals.browser } } },
  { files: ["src/lib/config.ts"], rules: { "no-restricted-syntax": "off" } },
  {
    // Every kind of source file, so a .js file can't sit outside the import rules.
    files: ["src/**/*.{ts,tsx,mts,cts,js,jsx,mjs,cjs}"],
    // Tests, their fakes and the entry point may import from anywhere; type declarations import nothing.
    ignores: ["src/**/*.test.{ts,tsx}", "src/test/**", "src/main.tsx", "src/**/*.d.ts"],
    plugins: { boundaries },
    settings: {
      "import/resolver": { node: { extensions: [".ts", ".tsx", ".js", ".json"] } },
      "boundaries/elements": [
        { type: "shared", pattern: "src/shared/**" },
        { type: "lib", pattern: "src/lib/**" },
        { type: "styles", pattern: "src/styles/**" },
        { type: "feature", pattern: "src/features/*", capture: ["name"] },
        { type: "app", pattern: "src/app/**" },
      ],
    },
    rules: {
      // Every file in src belongs to shared, lib, styles, a feature or app. A file anywhere else
      // (src/utils, or loose in src/features) would be outside every rule below, so it isn't allowed.
      "boundaries/no-unknown-files": "error",
      "boundaries/no-unknown-dependencies": "error",
      "boundaries/dependencies": [
        "error",
        {
          default: "disallow",
          policies: [
            {
              from: { element: { type: "shared" } },
              allow: { to: { element: { types: ["shared", "lib"] } } },
            },
            {
              from: { element: { type: "lib" } },
              allow: { to: { element: { type: "lib" } } },
            },
            {
              // A feature's own files import each other freely; that isn't a dependency between elements.
              from: { element: { type: "feature" } },
              allow: { to: { element: { types: ["shared", "lib"] } } },
            },
            {
              from: { element: { type: "app" } },
              allow: { to: { element: { types: ["app", "feature", "shared", "lib", "styles"] } } },
            },
          ],
        },
      ],
    },
  },
);
