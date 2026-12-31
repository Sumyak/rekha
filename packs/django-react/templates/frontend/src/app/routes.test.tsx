// Every screen, as each role that has it, rendered through the real router with the server faked
// by MSW; and what happens to everyone else.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import { roleName, roles } from "../shared/roles";
import { addressOf } from "../test/address";
import { server, signedInAs } from "../test/msw";
import { above, homeScreenFor, isDetail, menuFor, screens, screensFor, type Screen } from "./nav";
import { createAppRouter } from "./router";

function renderAt(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createAppRouter(queryClient, createMemoryHistory({ initialEntries: [path] }));
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

const heading = () => screen.findByRole("heading", { level: 1 });

/** A screen's heading is its label; the page of one thing says which one after it ("Order 1"). */
const isHeadingOf = (s: Screen) => (name: string) =>
  isDetail(s) ? name.startsWith(s.label) : name === s.label;

describe("screens", () => {
  for (const role of roles) {
    for (const s of screensFor(role)) {
      it(`${s.id}: ${role} sees it, with the main menu and no other role's screens`, async () => {
        signedInAs(role);
        renderAt(addressOf(s.to));
        expect(await heading()).toHaveTextContent(s.label);
        const menu = within(screen.getByRole("navigation", { name: "Main" }));
        expect(menu.getAllByRole("link").map((a) => a.textContent)).toEqual(
          menuFor(role).map((x) => x.label),
        );
        const lit = [...above(s), s].filter((x) => !isDetail(x) && x.roles.includes(role));
        const current = menu.queryAllByRole("link", { current: "page" });
        expect(current.map((a) => a.textContent)).toEqual(lit.map((x) => x.label));
      });
    }

    for (const s of screens.filter((x) => !x.roles.includes(role))) {
      it(`${s.id}: ${role} is sent to their own home`, async () => {
        signedInAs(role);
        const router = renderAt(addressOf(s.to));
        await heading();
        expect(router.state.location.pathname).toBe(homeScreenFor(role)?.to);
      });
    }
  }

  it("sends someone who is signed out to the sign-in page, from any screen", async () => {
    for (const s of screens) {
      const router = renderAt(addressOf(s.to));
      expect(await heading()).toHaveTextContent("Sign in");
      expect(router.state.location.pathname).toBe("/sign-in");
      document.body.innerHTML = "";
    }
  });

  it("answers an unknown path with a plain 'doesn't exist' page", async () => {
    signedInAs(roles[0]);
    renderAt("/no-such-page");
    expect(
      await screen.findByRole("heading", { name: "That page doesn't exist" }),
    ).toBeInTheDocument();
  });
});

describe("signing in", () => {
  it("lands each person on their own home", async () => {
    for (const role of roles) {
      server.use(
        http.post("*/_allauth/browser/v1/auth/login", () => {
          signedInAs(role);
          return HttpResponse.json({ status: 200 });
        }),
      );
      document.cookie = "csrftoken=t; path=/";
      const router = renderAt("/");
      expect(await heading()).toHaveTextContent("Sign in");
      await userEvent.type(screen.getByLabelText("Email"), `${role}@example.test`);
      await userEvent.type(screen.getByLabelText("Password"), "pw");
      await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
      expect(await screen.findByRole("heading", { level: 1, name: "Home" })).toBeInTheDocument();
      expect(router.state.location.pathname).toBe(homeScreenFor(role)?.to);
      expect(screen.getByRole("banner")).toHaveTextContent(`Signed in as ${roleName(role)}`);
      document.body.innerHTML = "";
      server.resetHandlers();
    }
  });

  it("opens the screen they asked for, or their own home when it isn't one of theirs", async () => {
    for (const role of roles) {
      for (const s of screens) {
        server.use(
          http.post("*/_allauth/browser/v1/auth/login", () => {
            signedInAs(role);
            return HttpResponse.json({ status: 200 });
          }),
        );
        document.cookie = "csrftoken=t; path=/";
        const router = renderAt(`${addressOf(s.to)}?saved=yes`);
        await userEvent.type(await screen.findByLabelText("Email"), `${role}@example.test`);
        await userEvent.type(screen.getByLabelText("Password"), "pw");
        await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
        const theirs = s.roles.includes(role);
        expect(
          await screen.findByRole("heading", { level: 1, name: theirs ? isHeadingOf(s) : "Home" }),
        ).toBeInTheDocument();
        expect(router.state.location.href).toBe(
          theirs ? `${addressOf(s.to)}?saved=yes` : homeScreenFor(role)?.to,
        );
        document.body.innerHTML = "";
        server.resetHandlers();
      }
    }
  });

  it("says so in words when the email and password don't match", async () => {
    document.cookie = "csrftoken=t; path=/";
    server.use(
      http.post("*/_allauth/browser/v1/auth/login", () =>
        HttpResponse.json({ status: 400 }, { status: 400 }),
      ),
    );
    renderAt("/sign-in");
    await userEvent.type(await screen.findByLabelText("Email"), "x@example.test");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That email and password don't match.",
    );
  });
});

describe("signing out", () => {
  it("returns to the sign-in page and forgets the person", async () => {
    signedInAs(roles[0]);
    document.cookie = "csrftoken=t; path=/";
    server.use(
      http.delete("*/_allauth/browser/v1/auth/session", () => {
        server.resetHandlers();
        return HttpResponse.json({ status: 401 }, { status: 401 });
      }),
    );
    const router = renderAt(homeScreenFor(roles[0])?.to ?? "/");
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await heading()).toHaveTextContent("Sign in");
    expect(router.state.location.pathname).toBe("/sign-in");
  });

  it("says so in words when the server can't sign them out, and stays put", async () => {
    signedInAs(roles[0]);
    document.cookie = "csrftoken=t; path=/";
    server.use(
      http.delete("*/_allauth/browser/v1/auth/session", () =>
        HttpResponse.json({}, { status: 500 }),
      ),
    );
    const router = renderAt(homeScreenFor(roles[0])?.to ?? "/");
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't sign out");
    expect(router.state.location.pathname).toBe(homeScreenFor(roles[0])?.to);
  });
});
