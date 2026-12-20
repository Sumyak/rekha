// The sign-in page itself: it explains a wrong password in words, it passes axe in both states,
// and it looks right at both widths.
import AxeBuilder from "@axe-core/playwright";

import { roles } from "../src/shared/roles";
import { DEMO_PASSWORD, demoEmail, expect, test, useSeedRestore } from "./fixtures";
import { screenshot } from "./screenshot";

// The axe tags the accessibility level (aa) asks for, the same as rules/a11y.spec.ts runs.
const AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

useSeedRestore();

const [role] = roles;

test("the sign-in page has no accessibility problems and says what a wrong password means", async ({
  page,
}) => {
  await page.goto("/sign-in");
  await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();
  // The product's name is the tab's title and is in the header.
  const name = await page.title();
  expect(name).not.toBe("");
  await expect(page.getByRole("banner")).toContainText(name);
  const clean = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze();
  expect(clean.violations).toEqual([]);
  await screenshot(page, "sign-in");

  await page.getByLabel("Email").fill(demoEmail(role));
  await page.getByLabel("Password").fill(`${DEMO_PASSWORD}-wrong`);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("That email and password don't match.");
  await expect(page).toHaveURL(/\/sign-in$/);
  const withError = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze();
  expect(withError.violations).toEqual([]);
  await screenshot(page, "sign-in-error");
});

test("someone who is signed out is sent to the sign-in page from a screen", async ({ page }) => {
  await page.goto(`/${role}/home`);
  await expect(page).toHaveURL(/\/sign-in$/);
});
