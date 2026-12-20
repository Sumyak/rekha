// The first flow, as the "customer" role: placeholder until the product's own first flow is
// written. It signs in with the keyboard alone, lands on the role's home screen, and checks the
// menu, the page's accessibility (axe) and how it looks at both widths.
import AxeBuilder from "@axe-core/playwright";

import { DEMO_PASSWORD, demoEmail, expect, test, useSeedRestore } from "./fixtures";
import { screenshot } from "./screenshot";

useSeedRestore();

const ROLE = "customer";

test(`${ROLE} signs in with the keyboard and lands on their home screen`, async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/sign-in$/);

  await page.keyboard.press("Tab"); // the skip link comes first
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Email")).toBeFocused();
  await page.keyboard.type(demoEmail(ROLE));
  await page.keyboard.press("Tab");
  await page.keyboard.type(DEMO_PASSWORD);
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/\/customer\/home$/);
  await expect(page.getByRole("heading", { level: 1, name: "Home" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" })).toMatchAriaSnapshot(`
    - list:
      - listitem:
        - link "Home":
          - /url: /customer/home
  `);

  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(result.violations).toEqual([]);
  await screenshot(page, "customer-home");
});

test(`${ROLE} can sign out again`, async ({ page, asRole }) => {
  await asRole(ROLE);
  await page.goto("/");
  await expect(page).toHaveURL(/\/customer\/home$/);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
});
