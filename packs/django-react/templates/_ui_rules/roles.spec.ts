// Each role sees exactly its menus and tabs, and the server agrees (R-ROLES): signed in as each role,
// the main menu is the committed snapshot (`__snapshots__/menu.<role>.aria.yml`, written from nav.ts by
// `make api`), every menu item, tab and page of one thing opens a real page (not "doesn't exist", not
// an error), and the screens of other roles send the person home. The server's half is backend/tests/rules/test_api_roles.py.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { Page } from "@playwright/test";

import {
  homeScreenFor,
  isDetail,
  menuFor,
  screens,
  screensFor,
  type Screen,
} from "../../src/app/nav";
import { roles } from "../../src/shared/roles";
import { addressOf } from "../../src/test/address";
import { expect, test, useSeedRestore } from "../fixtures";

useSeedRestore();

const snapshot = (role: string) =>
  readFileSync(
    fileURLToPath(new URL(`./__snapshots__/menu.${role}.aria.yml`, import.meta.url)),
    "utf8",
  );

const ending = (path: string) => new RegExp(`${path.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`);

/** A screen is judged once it has its answer: nothing on it is still loading (a failed request has retried
 * and shows its error by then). Checking sooner would pass a screen whose data is about to fail. */
async function settled(page: Page) {
  await expect(page.locator('main [data-state="loading"]')).toHaveCount(0, { timeout: 15_000 });
}

/** A page that opened: it has its heading and its answer, and is neither missing nor an error. */
async function opened(page: Page, to: string) {
  await expect(page).toHaveURL(ending(to));
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await settled(page);
  await expect(page.getByText("That page doesn't exist")).toHaveCount(0);
  await expect(page.locator('main [role="alert"]')).toHaveCount(0);
}

async function openTabs(page: Page, screen: Screen) {
  for (const tab of screen.tabs ?? []) {
    const to = addressOf(tab.to);
    await page.getByRole("navigation", { name: "Sections" }).locator(`a[href="${to}"]`).click();
    await opened(page, to);
  }
}

for (const role of roles) {
  test(`${role}: the menu is the committed one, and every item and tab opens`, async ({
    page,
    asRole,
  }) => {
    await asRole(role);
    await page.goto("/");
    const home = homeScreenFor(role);
    expect(home, `${role} has a home screen`).toBeDefined();
    await expect(page).toHaveURL(ending(home?.to ?? "/"));
    const menu = page.getByRole("navigation", { name: "Main" });
    await expect(menu).toMatchAriaSnapshot(snapshot(role));

    for (const screen of menuFor(role)) {
      await menu.locator(`a[href="${screen.to}"]`).click();
      await opened(page, screen.to);
      await openTabs(page, screen);
    }
    // No menu links to the page of one thing, so it opens at an address of its own. The seed data may not
    // hold that one: the page then says there is no such thing, which is no error.
    for (const screen of screensFor(role).filter(isDetail)) {
      await page.goto(addressOf(screen.to));
      await opened(page, addressOf(screen.to));
      await openTabs(page, screen);
    }
  });

  test(`${role}: a screen of another role sends them home`, async ({ page, asRole }) => {
    await asRole(role);
    const home = homeScreenFor(role);
    for (const screen of screens.filter((s) => !s.roles.includes(role))) {
      await page.goto(addressOf(screen.to));
      await expect(page).toHaveURL(ending(home?.to ?? "/"));
    }
  });
}
