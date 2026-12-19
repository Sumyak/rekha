import { describe, expect, it } from "vitest";

import { roleName, roles, type Role } from "./roles";

describe("roleName", () => {
  it("reads as words, with a capital first letter", () => {
    expect(roleName("shop_owner" as Role)).toBe("Shop owner");
    expect(roleName("clinic_administrator" as Role)).toBe("Clinic administrator");
  });

  it("never shows a role's code name", () => {
    for (const role of roles) expect(roleName(role)).not.toMatch(/_|^[a-z]/);
  });
});
