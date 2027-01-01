// The first flow with the keyboard only (R-A11Y): the skip link comes first, every stop of Tab shows where
// the focus is, the menu can be reached and used, and Tab never gets stuck.
import { homeScreenFor, menuFor } from "../../src/app/nav";
import { roles } from "../../src/shared/roles";
import { expect, test } from "../fixtures";

const role = roles[0];
const MAX_STOPS = 500; // more than any page has: a long menu and a long list together

test(`${role}: Tab reaches the skip link, then the menu, with the focus always visible`, async ({
  page,
  asRole,
}) => {
  await asRole(role);
  await page.goto(homeScreenFor(role)?.to ?? "/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  const stops: { text: string; href: string | null; visible: boolean }[] = [];
  for (let i = 0; i < MAX_STOPS; i++) {
    await page.keyboard.press("Tab");
    const stop = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      const style = getComputedStyle(el);
      const ring =
        (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) ||
        style.boxShadow !== "none";
      return {
        text: el.textContent.trim() || el.getAttribute("aria-label") || el.tagName,
        href: el.getAttribute("href"),
        visible: ring,
      };
    });
    if (stop === null) break; // focus left the page: the loop is complete
    stops.push(stop);
  }
  expect(stops.length, "Tab should leave the page's controls and come back").toBeLessThan(
    MAX_STOPS,
  );
  expect(stops[0]?.href, "the skip link is the first stop").toBe("#main");
  expect(
    stops.filter((s) => !s.visible).map((s) => s.text),
    "every stop shows where the focus is",
  ).toEqual([]);
  const reached = stops.map((s) => s.href);
  for (const screen of menuFor(role)) {
    expect(reached, `Tab reaches the menu item for ${screen.id}`).toContain(screen.to);
  }
});

test(`${role}: Enter opens a menu item`, async ({ page, asRole }) => {
  await asRole(role);
  await page.goto(homeScreenFor(role)?.to ?? "/");
  const menu = page.getByRole("navigation", { name: "Main" });
  for (const screen of menuFor(role)) {
    await menu.locator(`a[href="${screen.to}"]`).focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`${screen.to}$`));
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  }
});
