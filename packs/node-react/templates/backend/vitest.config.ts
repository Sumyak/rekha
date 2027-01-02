import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    root: import.meta.dirname,
    include: ["**/*.test.ts"],
    globalSetup: "tests/global.ts",
    setupFiles: "tests/setup.ts",
    testTimeout: 20_000,
    restoreMocks: true, // a spy goes with its test
  },
});
