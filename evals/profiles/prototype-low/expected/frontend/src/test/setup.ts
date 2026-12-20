import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll } from "vitest";

import { configureApiClient } from "../shared/http";
import { server } from "./msw";

beforeAll(() => {
  window.scrollTo = () => undefined; // jsdom doesn't implement it; the router calls it on navigation
  server.listen({ onUnhandledFrame: "error" });
  configureApiClient();
});
afterEach(() => {
  cleanup();
  server.resetHandlers();
  document.cookie = "csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});
afterAll(() => {
  server.close();
});
