// The screen map's manifest tests (R-NAV): every screen has a route and every route a screen,
// every role has a home, one canonical page per entity, and the server's copy is in step.
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import roleScreens from "../../../backend/modules/accounts/role_screens.json";
import { entities } from "../shared/links";
import { roles } from "../shared/roles";
import { addressOf } from "../test/address";
import {
  homeScreenFor,
  isDetail,
  menuFor,
  movedTo,
  screenAt,
  screenById,
  screens,
  screensFor,
  type Screen,
} from "./nav";
import { createAppRouter } from "./router";
import { crumbsFor } from "./shell/Breadcrumbs";

const NOT_SCREENS = ["/", "/sign-in"]; // routes that are not pages of the map

describe("the screen map", () => {
  it("has unique ids and paths", () => {
    expect(new Set(screens.map((s) => s.id)).size).toBe(screens.length);
    expect(new Set(screens.map((s) => s.to)).size).toBe(screens.length);
  });

  it("has a route for every screen and a screen for every route", () => {
    const routes = Object.keys(createAppRouter(new QueryClient()).routesByPath).filter(
      (path) => !NOT_SCREENS.includes(path),
    );
    const mapped = screens.flatMap((s) => [s.to, ...(s.tabs?.map((t) => t.to) ?? [])]);
    expect([...routes].sort()).toEqual([...mapped].sort());
  });

  it("gives every role exactly one home screen that the role has", () => {
    for (const role of roles) {
      const homes = screens.filter((s) => s.homeFor?.includes(role));
      expect(homes, role).toHaveLength(1);
      expect(homes[0]?.roles, role).toContain(role);
      expect(homeScreenFor(role)).toBe(homes[0]);
    }
  });

  it("has one canonical screen for each entity, and none for anything else", () => {
    const canonical = screens.flatMap((s) => (s.canonicalFor ? [s.canonicalFor] : []));
    expect([...canonical].sort()).toEqual([...entities].sort());
  });

  it("finds a screen from a path, tabs included", () => {
    for (const screen of screens) {
      expect(screenAt(addressOf(screen.to))?.screen).toBe(screen);
      expect(screenAt(`${addressOf(screen.to)}/`)?.screen).toBe(screen);
      for (const tab of screen.tabs ?? []) {
        expect(screenAt(addressOf(tab.to))).toEqual({ screen, tab });
      }
    }
    expect(screenAt("/no-such-page")).toBeUndefined();
    expect(screenById("no-such-id")).toBeUndefined();
  });

  it("has a screen to go back to from every page no menu shows", () => {
    for (const screen of screens) {
      if (isDetail(screen)) expect(screen.under, screen.id).toBeDefined();
      if (screen.under !== undefined) expect(screenById(screen.under), screen.id).toBeDefined();
    }
  });

  it("is the server's map too: role_screens.json is written from it", () => {
    const expected = Object.fromEntries(
      roles.map((role) => [role, screensFor(role).map((s) => s.id)]),
    );
    expect(roleScreens).toEqual(expected);
  });
});

describe("an address that moved", () => {
  const role = roles[0];
  const planted = [
    {
      id: "goods",
      label: "Goods",
      to: "/moved-goods",
      roles: [role],
      movedFrom: ["/old-stock", "/moved-goods/1/all", "/café"],
    },
    {
      id: "good",
      label: "Good",
      to: "/moved-goods/$shelf/$goodId",
      under: "goods",
      roles: [role],
      movedFrom: ["/old-stock/$goodId/on/$shelf"],
    },
  ] as unknown as Screen[]; // no route makes these addresses, so the types would refuse them

  beforeEach(() => {
    screens.push(...planted);
  });
  afterEach(() => {
    screens.length -= planted.length;
  });

  it("leads to the screen that says so, with its numbers, search and hash as they were", () => {
    expect(movedTo("/old-stock")).toBe("/moved-goods");
    expect(movedTo("/old-stock/")).toBe("/moved-goods");
    expect(movedTo("/moved-goods/1/all?q=a%20b&page=2#low")).toBe(
      "/moved-goods?q=a%20b&page=2#low",
    );
    expect(movedTo("/caf%C3%A9")).toBe("/moved-goods"); // as the address bar gives it
    expect(movedTo("/old-stock/7%2F8/on/3?page=2")).toBe("/moved-goods/3/7%2F8?page=2");
  });

  it("is no other address", () => {
    for (const href of [
      "/",
      "/moved-goods",
      "/moved-goods/1/2",
      "/old-stock/7",
      "/old-stocks",
      "/Old-stock",
      "/sign-in?next=/old-stock",
    ]) {
      expect(movedTo(href), href).toBeUndefined();
    }
  });

  it("leads on from every one in the screen map", () => {
    for (const screen of screens) {
      for (const from of screen.movedFrom ?? []) {
        expect(movedTo(encodeURI(addressOf(from))), from).toBe(addressOf(screen.to));
      }
    }
  });
});

describe("the page of one thing", () => {
  const role = roles[0];
  const things = { id: "things", label: "Things", to: "/things", roles: [role] };
  const thing = { id: "thing", label: "Thing", to: "/things/$thingId", under: "things" };
  const planted = [
    things,
    { ...thing, roles: [role] },
    { id: "new-thing", label: "New thing", to: "/things/new", under: "things", roles: [role] },
    { id: "all-things", label: "All things", to: "/things/all", roles: [role] },
  ] as unknown as Screen[]; // no route makes these addresses, so the types would refuse them

  beforeEach(() => {
    screens.push(...planted);
  });
  afterEach(() => {
    screens.length -= planted.length;
  });

  it("is a screen the role has, and no item of its menu", () => {
    expect(screensFor(role).map((s) => s.id)).toContain("thing");
    const menu = menuFor(role).map((s) => s.id);
    expect(menu).toEqual(expect.arrayContaining(["things", "all-things"]));
    expect(menu).not.toContain("thing");
    expect(menu).not.toContain("new-thing"); // `under` alone keeps an ordinary address out of it
  });

  it("opens at any number, and never at an address that is written out in the map", () => {
    expect(screenAt("/things/7")?.screen.id).toBe("thing");
    expect(screenAt("/things/new")?.screen.id).toBe("new-thing");
    expect(screenAt("/things")?.screen.id).toBe("things");
    expect(screenAt("/things/7/more")).toBeUndefined();
  });

  it("leads back to the screen it is reached from", () => {
    const home = homeScreenFor(role)?.label;
    expect(crumbsFor(role, screenAt("/things/7")).map((crumb) => crumb.label)).toEqual([
      home,
      "Things",
      "Thing",
    ]);
    expect(crumbsFor(role, screenAt("/things/new")).map((crumb) => crumb.label)).toEqual([
      home,
      "Things",
      "New thing",
    ]);
  });
});
