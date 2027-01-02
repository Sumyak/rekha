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
/** An address that opens as it is written, so a menu can link to it. The page of one thing has none: a `$` stands
 * where its number goes (`/orders/$orderId`). */
export type MenuPath = Exclude<RoutePath, `${string}$${string}`>;

/** What a screen must handle besides showing data. Each declared state is rendered by a test. */
export type ScreenState = "loading" | "empty" | "error";

type Common = {
  id: string;
  label: string;
  roles: readonly Role[];
  /** Parts of this screen with an address of their own. A page of one thing is no tab: it is a screen. */
  tabs?: { id: string; label: string; to: RoutePath }[];
  /** The one page for this entity; reach it through `shared/links.ts`. */
  canonicalFor?: Entity;
  /** Addresses this screen had before, or a page it replaced: what people saved still opens, here. One with a `$`
   * names the same parts as `to`: `/stock/$productId` for `/products/$productId`. */
  movedFrom?: readonly string[];
  states: ScreenState[];
};

/** A screen in the menu of its roles. */
export type MenuScreen = Common & {
  to: MenuPath;
  /** Where these roles land after signing in. Every role has exactly one. */
  homeFor?: readonly Role[];
  under?: never;
  openedFrom?: never;
};

/** A page no menu shows, because other pages link to it: the page of one thing, such as one order, and any
 * other that belongs to a screen, such as `/orders/new`. */
export type LinkedScreen = Common & {
  to: RoutePath;
  /** The id of the screen it is reached from: its breadcrumb, and the menu item that stays lit. */
  under: string;
  /** Where it opens from when no page links to it, in words: "the order email". */
  openedFrom?: string;
  homeFor?: never;
};

export type Screen = MenuScreen | LinkedScreen;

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

/** Whether a screen is the page of one thing: its address holds a `$`. */
export function isDetail(screen: Screen): boolean {
  return screen.to.includes("$");
}

/** Whether the menu shows a screen: not when it is reached from another (`under`). */
export function inMenu(screen: Screen): screen is MenuScreen {
  return screen.under === undefined;
}

/** Every screen a role may open, in map order. */
export function screensFor(role: Role): Screen[] {
  return screens.filter((screen) => screen.roles.includes(role));
}

/** The screens a role sees in its menu, in map order. */
export function menuFor(role: Role): MenuScreen[] {
  return screensFor(role).filter(inMenu);
}

/** The screens a page is reached through (`under`), the menu's one first. */
export function above(screen: Screen): Screen[] {
  const parent = screen.under === undefined ? undefined : screenById(screen.under);
  return parent ? [...above(parent), parent] : [];
}

/** Where a role lands after signing in. */
export function homeScreenFor(role: Role): MenuScreen | undefined {
  return menuFor(role).find((screen) => screen.homeFor?.includes(role));
}

export type Place = { screen: Screen; tab?: NonNullable<Screen["tabs"]>[number] };

/** Whether `path` is an address of `to`: a part of `to` with a `$` takes any value. */
function fits(to: string, path: string): boolean {
  const parts = path.split("/");
  const wanted = to.split("/");
  return (
    wanted.length === parts.length &&
    wanted.every((part, i) => (part.startsWith("$") ? parts[i] !== "" : part === parts[i]))
  );
}

/** The screen (and tab, if on one) a path belongs to. `/orders/new` is never the order called "new". */
export function screenAt(pathname: string): Place | undefined {
  const path = pathname.length > 1 ? pathname.replace(/\/$/, "") : pathname;
  const places = screens.flatMap((screen): Place[] => [
    { screen },
    ...(screen.tabs ?? []).map((tab) => ({ screen, tab })),
  ]);
  return places
    .filter((place) => fits(addressAt(place), path))
    .sort((a, b) => open(addressAt(a)) - open(addressAt(b)))[0];
}

const addressAt = ({ screen, tab }: Place) => (tab ?? screen).to;

/** How many values an address takes: where two fit a path, the one that is written out more is meant. */
const open = (to: string) => to.split("$").length;

/**
 * Where an address that is gone leads now (`movedFrom`), with its numbers, search and hash as they were:
 * `/stock/7?page=2` is `/products/7?page=2`. Undefined when it isn't one. The root route asks for every address.
 */
export function movedTo(href: string): string | undefined {
  const [, path = "", rest = ""] = /^([^?#]*?)\/?([?#].*)?$/.exec(href) ?? [];
  const old = screens
    .flatMap(({ movedFrom = [], to }) => movedFrom.map((from) => ({ from, to })))
    .filter(({ from }) => fits(encodeURI(from), path)) // the address bar's own writing of "/café"
    .sort((a, b) => open(a.from) - open(b.from))[0];
  const live = screenAt(path); // `/orders/late` was a list of its own; `/orders/$orderId` fits it too
  if (!old || (live && open(addressAt(live)) <= open(old.from))) return undefined;
  const given = path.split("/");
  const names = old.from.split("/");
  const now = old.to.split("/").map((part) => {
    return part.startsWith("$") ? (given[names.indexOf(part)] ?? part) : part;
  });
  return now.join("/") + rest;
}
