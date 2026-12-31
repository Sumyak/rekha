// One link helper per entity, and the only place a path is written. Anything that points to a
// page calls a helper from here; `app/nav.ts` lists the screens the paths belong to. Remove a helper
// with its page: `make verify` names one that goes nowhere or that nothing uses.
import type { Role } from "./roles";

// entities:begin (`make new-screen ... ENTITY=x` adds one line here)
export const entities = ["place_order"] as const;
// entities:end

/** An entity that has one canonical page. */
export type Entity = (typeof entities)[number];

/** The start: the index route sends a person to their home, or to sign in. */
export function startLink() {
  return { to: "/" } as const;
}

/**
 * To sign in, and then on to `next`, the address somebody asked for while signed out. It travels in
 * the browser's history and not in the address, so no link from outside can choose where they land.
 */
export function signInLink(next?: string) {
  return { to: "/sign-in", state: { next } } as const;
}

export function homeLink(role: Role) {
  return { to: `/${role}/home` } as const;
}

// links:begin
export function placeOrderLink() {
  return { to: "/place-order" } as const;
}
// links:end
