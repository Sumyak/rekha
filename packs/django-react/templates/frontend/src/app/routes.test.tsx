// Every screen, as each role that has it, rendered through the real router with the server faked
// by MSW; and what happens to everyone else.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import { roleName, roles } from "../shared/roles";
import { addressOf } from "../test/address";
import { server, signedInAs } from "../test/msw";
import {
  above,
  homeScreenFor,
  inMenu,
  isDetail,
  menuFor,
  screens,
  screensFor,
  type Screen,
} from "./nav";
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
        const router = renderAt(`${addressOf(s.to)}?saved=yes`);
        expect(await heading()).toHaveTextContent(s.label);
        expect(router.state.location.href).toBe(`${addressOf(s.to)}?saved=yes`);
        const menu = within(screen.getByRole("navigation", { name: "Main" }));
        expect(menu.getAllByRole("link").map((a) => a.textContent)).toEqual(
          menuFor(role).map((x) => x.label),
        );
        const lit = [...above(s), s].filter((x) => inMenu(x) && x.roles.includes(role));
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

  for (const s of screens) {
    it(`${s.id}: someone who is signed out is sent to the sign-in page, which knows what they asked for`, async () => {
      const asked = `${addressOf(s.to)}?saved=yes`;
      const router = renderAt(asked);
      expect(await heading()).toHaveTextContent("Sign in");
      expect(router.state.location.pathname).toBe("/sign-in");
      expect(router.state.location.state.next).toBe(asked);
    });
  }

  it("opens the page that took an old address's place, with the search it had", async () => {
    const [role] = roles;
    const home = homeScreenFor(role);
    if (!home) throw new Error("the role has no home");
    const before = home.movedFrom;
    home.movedFrom = ["/old-start"];
    try {
      signedInAs(role);
      const router = renderAt("/old-start?saved=yes");
      expect(await heading()).toHaveTextContent(home.label);
      expect(router.state.location.href).toBe(`${home.to}?saved=yes`);
    } finally {
      if (before) home.movedFrom = before;
      else delete home.movedFrom;
    }
  });

  it("answers an unknown path with a plain 'doesn't exist' page", async () => {
    signedInAs(roles[0]);
    renderAt("/no-such-page");
    expect(
      await screen.findByRole("heading", { name: "That page doesn't exist" }),
    ).toBeInTheDocument();
  });

  it("knows an address only as it is written in the screen map", async () => {
    signedInAs(roles[0]);
    renderAt((homeScreenFor(roles[0])?.to ?? "/").toUpperCase());
    expect(
      await screen.findByRole("heading", { name: "That page doesn't exist" }),
    ).toBeInTheDocument();
  });

  it("starts afresh on the page of another thing, and keeps what is typed between its tabs", async () => {
    const root = createRootRoute();
    const thing = createRoute({
      getParentRoute: () => root,
      path: "/things/$thingId",
      component: () => (
        <>
          <input aria-label="Note" />
          <Outlet />
        </>
      ),
    });
    const more = createRoute({ getParentRoute: () => thing, path: "/more" });
    const { defaultRemountDeps } = createAppRouter(new QueryClient()).options;
    const history = createMemoryHistory({ initialEntries: ["/things/1"] });
    const router = createRouter({
      routeTree: root.addChildren([thing.addChildren([more])]),
      history,
      defaultRemountDeps: (page): unknown => defaultRemountDeps?.(page as never),
    });
    const goTo = async (path: string) => {
      act(() => {
        history.push(path);
      });
      await waitFor(() => {
        expect(router.state.resolvedLocation?.pathname).toBe(path);
      });
    };
    render(<RouterProvider router={router} />);
    await userEvent.type(await screen.findByLabelText("Note"), "for the first one");
    await goTo("/things/1/more");
    expect(screen.getByLabelText("Note")).toHaveValue("for the first one");
    await goTo("/things/2");
    expect(screen.getByLabelText("Note")).toHaveValue("");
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

  // Signing in opens the address the sign-in page was given, and that it is given the right one is tested for
  // every screen above. So here one screen of each kind is enough for a role, however many the app has.
  for (const role of roles) {
    const mine = screensFor(role);
    const kinds = [
      mine.find((s) => inMenu(s) && s !== homeScreenFor(role)),
      mine.find((s) => !inMenu(s) && !isDetail(s)),
      mine.find(isDetail),
      screens.find((s) => !s.roles.includes(role)),
    ];
    for (const s of kinds.filter((x) => x !== undefined)) {
      const theirs = s.roles.includes(role);
      it(`${s.id}: ${role} lands on ${theirs ? "it" : "their own home"} when they asked for it`, async () => {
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
        expect(
          await screen.findByRole("heading", { level: 1, name: theirs ? isHeadingOf(s) : "Home" }),
        ).toBeInTheDocument();
        expect(router.state.location.href).toBe(
          theirs ? `${addressOf(s.to)}?saved=yes` : homeScreenFor(role)?.to,
        );
      });
    }
  }

  it("lands on the page that took the place of the old address they asked for", async () => {
    const [role] = roles;
    const home = homeScreenFor(role);
    if (!home) throw new Error("the role has no home");
    const before = home.movedFrom;
    home.movedFrom = ["/old-start"];
    try {
      server.use(
        http.post("*/_allauth/browser/v1/auth/login", () => {
          signedInAs(role);
          return HttpResponse.json({ status: 200 });
        }),
      );
      document.cookie = "csrftoken=t; path=/";
      const router = renderAt("/old-start?saved=yes");
      await userEvent.type(await screen.findByLabelText("Email"), `${role}@example.test`);
      await userEvent.type(screen.getByLabelText("Password"), "pw");
      await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
      expect(await screen.findByRole("heading", { level: 1, name: home.label })).toBeVisible();
      expect(router.state.location.href).toBe(`${home.to}?saved=yes`);
    } finally {
      if (before) home.movedFrom = before;
      else delete home.movedFrom;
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
