// Every kind of link on a screen leads to what it names (R-NAV), with a test for each screen and role. Signed in
// as each role, on the demo data, the links from a screen to the page of one thing are followed, one of each kind
// (the same link in every row is one kind), and the page that opens holds no error and shows what the link or its
// row says. A link that carries the id of something else, or whose page lost what it was for, fails here.
// The nav-map check reads which pages are linked; this opens them, so a list needs a row or two in backend/seed.py.
import type { Page } from "@playwright/test";

import { screensFor } from "../../src/app/nav";
import { roles } from "../../src/shared/roles";
import { addressOf } from "../../src/test/address";
import { expect, test } from "../fixtures";

type Link = { href: string; says: string; row: string; rest: string };

/** The page has its heading and its answer: nothing on it is still loading. */
async function settled(page: Page) {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator('main [data-state="loading"]')).toHaveCount(0, { timeout: 15_000 });
}

/** The links to the page of one thing, the last of each kind (in the first row, two ids are often the same number),
 * each with the row it stands in, if any, and with what the page says besides. */
function linksOn(page: Page): Promise<Link[]> {
  return page.locator("main").evaluate((main) => {
    const kinds = new Map<string, HTMLAnchorElement>();
    for (const link of main.querySelectorAll<HTMLAnchorElement>('a[href^="/"]')) {
      const path = (link.getAttribute("href") ?? "").replace(/[?#].*$/, "");
      if (/\d/.test(path)) kinds.set(path.replace(/[^/]*\d[^/]*/g, ":id"), link);
    }
    return [...kinds.values()].map((link) => {
      const row = link.closest<HTMLElement>("tr, li, dl, article");
      const rest = row ? main.innerText.replace(row.innerText, " ") : "";
      const href = link.getAttribute("href") ?? "";
      return { href, says: link.innerText, row: row?.innerText ?? "", rest };
    });
  });
}

const words = (text: string) => [
  ...new Set(text.toLowerCase().match(/[\p{L}\d][\p{L}\d.,:'-]*[\p{L}\d]|[\p{L}\d]/gu) ?? []),
];

/** How much of what only this text says, and nothing else on its page, the page it leads to shows. */
function shown(text: string, rest: Set<string>, there: Set<string>): number {
  const all = words(text);
  const own = all.filter((word) => !rest.has(word));
  const judged = own.length > 0 ? own : all;
  return judged.filter((word) => there.has(word)).length / Math.max(judged.length, 1);
}

for (const role of roles) {
  for (const screen of screensFor(role)) {
    test(`${role}: the links on ${screen.id} lead to what they name`, async ({ page, asRole }) => {
      await asRole(role);
      await page.goto(addressOf(screen.to));
      await settled(page);
      for (const { href, says, row, rest } of await linksOn(page)) {
        await page.goto(href);
        await settled(page);
        const named = `"${says.trim()}" on ${screen.id} leads to ${href}`;
        await expect(page.getByText("That page doesn't exist"), named).toHaveCount(0);
        await expect(page.locator('main [role="alert"]'), named).toHaveCount(0);
        if (row === "") continue; // a button or a sentence of its own, as "Back to the order", names no one thing
        const there = new Set(words(await page.locator("main").innerText()));
        const others = new Set(words(rest));
        // Not every word: "12 on the way" leads to a purchase, which shows the product its row names.
        expect(
          Math.max(shown(says, others, there), shown(row, others, there)),
          `${named}, and that page shows nearly nothing of what the link and its row say: the wrong page, or the wrong id?`,
        ).toBeGreaterThan(0.34);
      }
    });
  }
}
