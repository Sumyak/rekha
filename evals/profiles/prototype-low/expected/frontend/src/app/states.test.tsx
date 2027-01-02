// Every screen with the server slow, with it answering an empty list (404 on the page of one thing, which
// says there is no such thing) and with it answering 500 (R-STATES):
// a screen that asks the server for data shows the loading, empty and error states, and its entry in nav.ts
// declares all three. A screen that asks for nothing is judged by what it declares (tools/checks/ui_states.py
// reads the code for that half). Where an endpoint's empty answer isn't a bare list, say so in
// `src/test/states.ts`, and there too what the frame around every screen asks for.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { afterEach, describe, expect, it } from "vitest";

import { roles } from "../shared/roles";
import { addressOf } from "../test/address";
import { server, signedInAs } from "../test/msw";
import * as given from "../test/states";
import { isDetail, screens, type Screen } from "./nav";
import { createAppRouter } from "./router";

const { emptyAnswers } = given;
// An app made before Rekha 0.4.4 has no such list until somebody takes it in.
const frame = (given as { askedByTheFrame?: string[] }).askedByTheFrame ?? ["/api/accounts/me"];
let asked: string[] = [];

server.events.on("request:start", ({ request }) => {
  const { pathname } = new URL(request.url);
  if (pathname.startsWith("/api/") && !frame.includes(pathname)) asked.push(pathname);
});
afterEach(() => {
  asked = [];
});

function show(path: string, role: (typeof roles)[number]) {
  signedInAs(role);
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createAppRouter(queryClient, createMemoryHistory({ initialEntries: [path] }));
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

const anything = (resolver: Parameters<typeof http.all>[1]) => http.all("*/api/*", resolver);
const heading = () => screen.findByRole("heading", { level: 1 });

function slow() {
  server.use(
    anything(async () => {
      await delay("infinite");
      return HttpResponse.json([]);
    }),
  );
}

function empty(s: Screen) {
  server.use(
    anything(({ request }) => {
      const { pathname } = new URL(request.url);
      if (isDetail(s) && !(pathname in emptyAnswers)) {
        return HttpResponse.json({ detail: "There is no such thing." }, { status: 404 });
      }
      return HttpResponse.json(emptyAnswers[pathname] ?? []);
    }),
  );
}

function failing() {
  server.use(anything(() => HttpResponse.json({ detail: "planted failure" }, { status: 500 })));
}

/** The first role that has the screen: the states don't depend on who is looking. */
const roleOf = (s: Screen) => s.roles[0] ?? roles[0];

/** Gives the first request a moment to leave: the heading is on screen before the query has asked. Only a
 *  screen that asks for nothing waits the whole moment, so that an app of 300 screens is checked in seconds. */
async function settle() {
  const end = performance.now() + 100;
  while (asked.length === 0 && performance.now() < end) await delay(5);
}

function stateShown(state: "loading" | "empty" | "error") {
  return waitFor(() => {
    const element = document.querySelector<HTMLElement>(`main [data-state="${state}"]`);
    if (element === null) throw new Error(`the ${state} state isn't shown`);
    return element;
  });
}

describe.each(screens)("$id", (s) => {
  const role = roleOf(s);

  it("shows the loading state while the server is slow", async () => {
    slow();
    show(addressOf(s.to), role);
    await heading();
    await settle();
    if (asked.length > 0) expect(await stateShown("loading")).toHaveAttribute("role", "status");
  });

  it("shows the empty state when there is nothing", async () => {
    empty(s);
    show(addressOf(s.to), role);
    await heading();
    await settle();
    if (asked.length > 0) await stateShown("empty");
  });

  it("shows the error state, with a way to try again, when the server fails", async () => {
    failing();
    show(addressOf(s.to), role);
    await heading();
    await settle();
    if (asked.length > 0) {
      const alert = await stateShown("error");
      expect(alert).toHaveAttribute("role", "alert");
      expect(alert).toHaveTextContent(/try again/i);
    }
  });

  it("declares every state when it asks the server for data", async () => {
    empty(s);
    show(addressOf(s.to), role);
    await heading();
    await settle();
    if (asked.length > 0) expect([...s.states].sort()).toEqual(["empty", "error", "loading"]);
    await delay(20); // a second request, which waited for the first, isn't the next screen's
  });
});
