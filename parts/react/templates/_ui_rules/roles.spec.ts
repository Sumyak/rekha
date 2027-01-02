// Each role sees exactly its menus and tabs, and the server agrees (R-ROLES), with a test for each screen
// and role, so that no test grows with the app. They run several at once (playwright.config.ts) and only
// open pages: a test that changes something belongs in a spec outside this folder. Signed in as each role,
// the main menu is the committed snapshot (`__snapshots__/menu.<role>.aria.yml`, written from nav.ts by
// `make api`), every menu item, tab and page no menu shows opens a real page (not "doesn't exist", not
// an error), and the screens of other roles send the person home. The server's half is a backend test that
// calls every API route as every role.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import type { Page } from "@playwright/test";

import {
  homeScreenFor,
  inMenu,
  menuFor,
  screens,
  screensFor,
  type Screen,
} from "../../src/app/nav";
import { roles } from "../../src/shared/roles";
import { addressOf } from "../../src/test/address";
import { expect, test } from "../fixtures";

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
  const openHome = async (page: Page) => {
    await page.goto("/");
    const home = homeScreenFor(role);
    expect(home, `${role} has a home screen`).toBeDefined();
    await expect(page).toHaveURL(ending(home?.to ?? "/"));
    const menu = page.getByRole("navigation", { name: "Main" });
    return menu;
  };

  test(`${role}: the menu is the committed one`, async ({ page, asRole }) => {
    await asRole(role);
    await expect(await openHome(page)).toMatchAriaSnapshot(snapshot(role));
  });

  for (const screen of menuFor(role)) {
    test(`${role}: ${screen.id} opens from the menu, with its tabs`, async ({ page, asRole }) => {
      await asRole(role);
      await (await openHome(page)).locator(`a[href="${screen.to}"]`).click();
      await opened(page, screen.to);
      await openTabs(page, screen);
    });
  }

  // A page no menu shows opens at its own address. The seed data may not hold the one thing it is about:
  // the page then says there is no such thing, which is no error.
  for (const screen of screensFor(role).filter((s) => !inMenu(s))) {
    test(`${role}: ${screen.id} opens at its address, with its tabs`, async ({ page, asRole }) => {
      await asRole(role);
      await page.goto(addressOf(screen.to));
      await opened(page, addressOf(screen.to));
      await openTabs(page, screen);
    });
  }

  for (const screen of screens.filter((s) => !s.roles.includes(role))) {
    test(`${role}: ${screen.id}, a screen of another role, sends them home`, async ({
      page,
      asRole,
    }) => {
      await asRole(role);
      await page.goto(addressOf(screen.to));
      await expect(page).toHaveURL(ending(homeScreenFor(role)?.to ?? "/"));
    });
  }
}
