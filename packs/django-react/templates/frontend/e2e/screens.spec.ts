// Every screen in the screen map, as each role that has it: it loads, it has one main heading,
// and axe finds no serious accessibility problem (R-A11Y).
import AxeBuilder from "@axe-core/playwright";

import { roles } from "../src/shared/roles";
import { screensFor } from "../src/app/nav";
import { expect, test, useSeedRestore } from "./fixtures";
import { screenshot } from "./screenshot";

useSeedRestore();

for (const role of roles) {
  for (const screen of screensFor(role)) {
    test(`${screen.id} as ${role}: loads and has no accessibility problems`, async ({
      page,
      asRole,
    }) => {
      await asRole(role);
      await page.goto(screen.to);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
      expect(result.violations).toEqual([]);
      await screenshot(page, `${screen.id}-${role}`);
    });
  }
}
