// Screenshots as evidence of how a screen looks: always both widths, the one the product is
// designed for first (interview answer F2) coming first. Written to test-results/screenshots/.
import { mkdirSync } from "node:fs";

import type { Page } from "@playwright/test";

export const WIDTHS = [390, 1280] as const;

const HEIGHT = 900;
const FOLDER = "test-results/screenshots";

/** Take a full-page screenshot of `page` at each width; returns the files written, in the order taken. */
export async function screenshot(page: Page, name: string): Promise<string[]> {
  mkdirSync(FOLDER, { recursive: true });
  const before = page.viewportSize() ?? { width: WIDTHS[1], height: HEIGHT };
  const files: string[] = [];
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: HEIGHT });
    const path = `${FOLDER}/${name}-${width}.png`;
    await page.screenshot({ path, fullPage: true });
    files.push(path);
  }
  await page.setViewportSize(before);
  return files;
}
