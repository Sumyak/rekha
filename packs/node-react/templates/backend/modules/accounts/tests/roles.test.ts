import { expect, test } from "vitest";

import { requireRole, requireScreen, ROLES, roleScreens } from "#modules/accounts/api.ts";

import { readRoleScreens } from "../roles.ts";

test("a route for a screen lets in the roles that have it", () => {
  const screen = roleScreens[ROLES[0]][0]!;
  expect(requireScreen(screen).roles).toContain(ROLES[0]);
  expect(requireRole(ROLES[0])).toEqual({ roles: [ROLES[0]] });
  expect(() => requireScreen("no-such-screen")).toThrow("No role has the screen");
});

test("role_screens.json names every role and no other", () => {
  const all = Object.fromEntries(ROLES.map((role) => [role, ["one"]]));
  expect(readRoleScreens(all)).toEqual(all);
  expect(() => readRoleScreens({ ...all, stranger: [] })).toThrow("make api");
  expect(() => readRoleScreens({ ...all, [ROLES[0]]: ["one", "one"] })).toThrow("make api");
});
