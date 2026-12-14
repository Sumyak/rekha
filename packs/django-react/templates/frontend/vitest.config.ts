import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// No router or Tailwind plugin here: the tests render components, not the built app.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
    // An absolute base URL, because Node's fetch (which jsdom's window uses in tests) can't
    // resolve a relative one. MSW answers the requests; nothing leaves the machine.
    env: { VITE_API_BASE: "http://localhost" },
  },
});
