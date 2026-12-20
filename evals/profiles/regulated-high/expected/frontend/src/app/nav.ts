// THE screen map: every screen's id, label, link, roles, tabs, canonical entity and states.
// Menus, tabs, breadcrumbs and route guards are all built from `screens`; no label or path is
// written anywhere else. Add a screen with `make new-screen`, not by hand.
//
// `backend/modules/accounts/role_screens.json` is written from this file (`make api`): the server
// enforces the same map, because hiding a menu item is not protection.
import type { Entity } from "../shared/links";
import type { Role } from "../shared/roles";
import type { FileRoutesByTo } from "./routeTree.gen";

/** A path that really is a route: a link to a page that doesn't exist is a compile error. */
export type RoutePath = keyof FileRoutesByTo;

/** What a screen must handle besides showing data. Each declared state is rendered by a test. */
export type ScreenState = "loading" | "empty" | "error";

export type Screen = {
  id: string;
  label: string;
  to: RoutePath;
  roles: readonly Role[];
  tabs?: { id: string; label: string; to: RoutePath }[];
  /** The one page for this entity; reach it through `shared/links.ts`. */
  canonicalFor?: Entity;
  /** Where these roles land after signing in. Every role has exactly one. */
  homeFor?: readonly Role[];
  states: ScreenState[];
};

export const screens: Screen[] = [
  // screens:begin (`make new-screen` adds entries here)
  {
    id: "owner-home",
    label: "Home",
    to: "/owner/home",
    roles: ["owner"],
    homeFor: ["owner"],
    states: ["empty"],
  },
  {
    id: "staff-home",
    label: "Home",
    to: "/staff/home",
    roles: ["staff"],
    homeFor: ["staff"],
    states: ["empty"],
  },
  {
    id: "customer-home",
    label: "Home",
    to: "/customer/home",
    roles: ["customer"],
    homeFor: ["customer"],
    states: ["empty"],
  },
  {
    id: "place-order",
    label: "Place order",
    to: "/place-order",
    roles: ["staff", "customer"],
    canonicalFor: "place_order",
    states: ["loading", "empty", "error"],
  },
  // screens:end
];

export function screenById(id: string): Screen | undefined {
  return screens.find((screen) => screen.id === id);
}

/** The screens a role sees in its menu, in map order. */
export function screensFor(role: Role): Screen[] {
  return screens.filter((screen) => screen.roles.includes(role));
}

/** Where a role lands after signing in. */
export function homeScreenFor(role: Role): Screen | undefined {
  return screens.find((screen) => screen.homeFor?.includes(role));
}

/** The screen (and tab, if on one) a path belongs to. */
export function screenAt(
  pathname: string,
): { screen: Screen; tab?: NonNullable<Screen["tabs"]>[number] } | undefined {
  const path = pathname.length > 1 ? pathname.replace(/\/$/, "") : pathname;
  for (const screen of screens) {
    if (screen.to === path) return { screen };
    const tab = screen.tabs?.find((candidate) => candidate.to === path);
    if (tab) return { screen, tab };
  }
  return undefined;
}
