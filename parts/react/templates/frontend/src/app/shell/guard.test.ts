import { describe, expect, it } from "vitest";

import { roles } from "../../shared/roles";
import type { Screen } from "../nav";
import { decide } from "./guard";

const [first, ...others] = roles;
const screen: Screen = { id: "x", label: "X", to: "/", roles: [first], states: [] };

describe("decide", () => {
  it("sends anyone who is not signed in to the sign-in page", () => {
    expect(decide(screen, null)).toEqual({ kind: "sign-in" });
    expect(decide(undefined, null)).toEqual({ kind: "sign-in" });
  });

  it("lets a role in to a screen it has", () => {
    expect(decide(screen, first)).toEqual({ kind: "allow" });
  });

  it("sends a role to its own home from a screen it doesn't have", () => {
    for (const other of others) {
      expect(decide(screen, other)).toEqual({ kind: "home", role: other });
    }
  });

  it("sends a role home from a path that is on no screen", () => {
    expect(decide(undefined, first)).toEqual({ kind: "home", role: first });
  });
});
