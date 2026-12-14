// The screen map's manifest tests (R-NAV): every screen has a route and every route a screen,
// every role has a home, one canonical page per entity, and the server's copy is in step.
import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import roleScreens from "../../../backend/modules/accounts/role_screens.json";
import { entities } from "../shared/links";
import { roles } from "../shared/roles";
import { homeScreenFor, screenAt, screenById, screens, screensFor } from "./nav";
import { createAppRouter } from "./router";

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
      expect(screenAt(screen.to)?.screen).toBe(screen);
      expect(screenAt(`${screen.to}/`)?.screen).toBe(screen);
      for (const tab of screen.tabs ?? []) expect(screenAt(tab.to)).toEqual({ screen, tab });
    }
    expect(screenAt("/no-such-page")).toBeUndefined();
    expect(screenById("no-such-id")).toBeUndefined();
  });

  it("is the server's map too: role_screens.json is written from it", () => {
    const expected = Object.fromEntries(
      roles.map((role) => [role, screensFor(role).map((s) => s.id)]),
    );
    expect(roleScreens).toEqual(expected);
  });
});
