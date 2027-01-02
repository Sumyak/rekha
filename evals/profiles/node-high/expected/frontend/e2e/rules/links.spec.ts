// A link leads to what it names (R-NAV), with a test for each screen and role. Signed in as each role, on the demo
// data, the links from a screen to the page of one thing are followed, one of each kind (the same link in every row
// is one kind). The page that opens is the one the screen map gives for the address, holds no error, and shows what
// the link or its row says. So a link with the id of something else, or to a page that lost what it was for, fails
// here. The nav-map check reads which pages are linked at all; this opens them, so a list needs a few rows in
// the backend's seed file. A link that can't be judged, as the only "Open" on a page without rows, only has to open.
import type { Page } from "@playwright/test";

import { isDetail, screenAt, screensFor } from "../../src/app/nav";
import { roles } from "../../src/shared/roles";
import { addressOf } from "../../src/test/address";
import { expect, test } from "../fixtures";

type Link = { href: string; says: string; row: string };

const pathOf = (href: string) => href.replace(/[?#].*$/, "");

/** The page has its heading and its answer: nothing on it is still loading. */
async function settled(page: Page, what: string) {
  await expect(
    page.getByRole("heading", { level: 1 }),
    `${what}: a page with a heading`,
  ).toBeVisible();
  await expect(page.locator('main [data-state="loading"]'), `${what}: done loading`).toHaveCount(
    0,
    {
      timeout: 15_000,
    },
  );
}

/** Every link into the app, with the row it stands in, if any. */
function linksOn(page: Page): Promise<Link[]> {
  return page.locator('main a[href^="/"]').evaluateAll((links) =>
    links.map((link) => ({
      href: link.getAttribute("href") ?? "",
      says: (link as HTMLElement).innerText,
      row: link.closest<HTMLElement>("tr, li, dl, article")?.innerText ?? "",
    })),
  );
}

/** What the page says, with what stands in its fields: a form shows its thing there. */
function shownOn(page: Page): Promise<string> {
  return page.locator("main").evaluate((main: HTMLElement) => {
    const fields = main.querySelectorAll<HTMLInputElement>("input, textarea, select");
    return [main.innerText, ...[...fields].map((field) => field.value)].join("\n");
  });
}

/** The links to the page of one thing, by kind: the screen or tab they lead to, or the address when there is none. */
function byKind(links: Link[]): Link[][] {
  const kinds = new Map<string, Link[]>();
  for (const link of links) {
    const place = screenAt(pathOf(link.href));
    if (place && !isDetail(place.screen)) continue; // the menus' screens are opened in roles.spec.ts
    const kind = place ? (place.tab ?? place.screen).to : pathOf(link.href).replace(/[^/]+$/, "");
    kinds.set(kind, [...(kinds.get(kind) ?? []), link]);
  }
  return [...kinds.values()];
}

const words = (text: string) => [
  ...new Set(text.toLowerCase().match(/[\p{L}\d][\p{L}\d.,:'-]*[\p{L}\d]|[\p{L}\d]/gu) ?? []),
];

const ENOUGH = 0.34; // not every word: "12 on the way" leads to a purchase, which shows the product its row names

/** Whether the page a link opened (`there`) is the one it names, beside the other links of its kind. */
function leadsToWhatItNames(link: Link, kind: Link[], there: Set<string>): boolean {
  const share = (all: string[]) => all.filter((w) => there.has(w)).length / Math.max(all.length, 1);
  const others = kind.filter((other) => pathOf(other.href) !== pathOf(link.href));
  const said = share(words(link.says));
  if (others.length === 0) {
    return link.row === "" || Math.max(said, share(words(link.row))) > ENOUGH;
  }
  // The page shows this link's words, and another's less: "Mint tea" beside "Rye loaf".
  const theirs = others.map((other) => share(words(other.says)));
  const tells = theirs.some((other) => other !== said);
  if (tells && said > 0 && theirs.every((other) => other <= said)) return true;
  // "Open" in every row tells nothing, so it is up to what only this row says.
  const elsewhere = new Set(words(others.map((other) => other.row).join("\n")));
  const own = words(link.row).filter((word) => !elsewhere.has(word));
  return own.length > 0 ? share(own) > ENOUGH : !tells;
}

for (const role of roles) {
  for (const screen of screensFor(role)) {
    test(`${role}: the links on ${screen.id} lead to what they name`, async ({ page, asRole }) => {
      await asRole(role);
      await page.goto(addressOf(screen.to));
      await settled(page, screen.id);
      for (const kind of byKind(await linksOn(page))) {
        const link = kind.at(-1); // not the first: in a first row, two ids are often the same number
        if (!link) continue;
        const named = `"${link.says.trim()}" on ${screen.id} leads to ${link.href}`;
        await page.goto(link.href);
        await settled(page, named);
        await expect(page.getByText("That page doesn't exist"), named).toHaveCount(0);
        await expect(page.locator('main [role="alert"]'), named).toHaveCount(0);
        const meant = screenAt(pathOf(link.href));
        if (meant) {
          const opened = screenAt(new URL(page.url()).pathname)?.screen.id;
          expect(opened, `${named}, and ${role} is sent on from there`).toBe(meant.screen.id);
        }
        expect(
          leadsToWhatItNames(link, kind, new Set(words(await shownOn(page)))),
          `${named}, and that page shows nearly nothing of what the link and its row say: the wrong page, or the wrong id?`,
        ).toBe(true);
      }
    });
  }
}
