// Every screen in the screen map, as each role that has it (R-A11Y): it loads, has one main heading, axe
// finds nothing serious or critical against the WCAG tags the accessibility level asks for (aa),
// and every button, field and link outside running text is at least 44px each way. The sign-in page too.
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { screensFor } from "../../src/app/nav";
import { roles } from "../../src/shared/roles";
import { addressOf } from "../../src/test/address";
import { expect, test, useSeedRestore } from "../fixtures";
import { screenshot } from "../screenshot";

useSeedRestore();

const BLOCKING = new Set(["serious", "critical"]);

async function checkPage(page: Page, name: string) {
  // Judge the screen as people see it once it has its data, not its loading state.
  await expect(page.locator('main [data-state="loading"]')).toHaveCount(0, { timeout: 15_000 });
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    result.violations.filter((v) => BLOCKING.has(v.impact ?? "")),
    `${name}: serious or critical accessibility findings`,
  ).toEqual([]);
  const small = await page.evaluate(() =>
    [
      ...document.querySelectorAll<HTMLElement>(
        "button, [role=button], input:not([type=hidden]), select, textarea, a[href]",
      ),
    ]
      .filter((el) => !(el.tagName === "A" && el.closest("p")))
      .map((el) => ({ el, box: el.getBoundingClientRect() }))
      .filter(({ box }) => box.width > 1 && box.height > 1)
      .filter(({ box }) => box.width < 43.5 || box.height < 43.5)
      .map(
        ({ el, box }) =>
          `${el.tagName.toLowerCase()} "${el.textContent.trim()}" is ${Math.round(box.width)}x${Math.round(box.height)}px`,
      ),
  );
  expect(small, `${name}: targets under 44px`).toEqual([]);
}

test("the sign-in page has no serious accessibility problems", async ({ page }) => {
  await page.goto("/sign-in");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await checkPage(page, "sign-in");
});

for (const role of roles) {
  for (const screen of screensFor(role)) {
    test(`${screen.id} as ${role}: loads and has no serious accessibility problems`, async ({
      page,
      asRole,
    }) => {
      await asRole(role);
      await page.goto(addressOf(screen.to));
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await checkPage(page, `${screen.id} as ${role}`);
      await screenshot(page, `${screen.id}-${role}`);
    });
  }
}
