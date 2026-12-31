import { QueryClient } from "@tanstack/react-query";
import { createMemoryHistory, RouterContextProvider } from "@tanstack/react-router";
import { render as plainRender } from "@testing-library/react";
import type { ReactNode } from "react";

import { createAppRouter } from "../app/router";

/** Renders a part of a page with the app's router around it, which a `<Link>` in it needs. */
export function render(ui: ReactNode) {
  const router = createAppRouter(new QueryClient(), createMemoryHistory());
  return plainRender(<RouterContextProvider router={router}>{ui}</RouterContextProvider>);
}
