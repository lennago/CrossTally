/**
 * What the browser prints of the check list, for recounting on paper.
 *
 * Until 12/2026 the bars of the page came along, the dark theme printed pale
 * text on white, and the table ran off the page before "Difference". Only the
 * browser lays a page out for print, no other test sees it.
 */

import { expect, test } from "@playwright/test";

import { inventoryAndRow, signInWebsite } from "./helpers.js";

// The names and accounts below come from the demo stock ('manage.py demo').
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

//: The demo's manager, see DEMO.md.
const MANAGER = { username: "leitung", password: "demo1234" };

test("the check list prints with every column, in light, without its controls", async ({
    page,
    request,
}) => {
    const { inventory } = await inventoryAndRow(request);
    await signInWebsite(page, MANAGER);
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto(`/inventuren/${inventory.id}/pruefen/?zuruecksetzen=1`);
    const root = page.locator("html");
    await expect(root).toHaveAttribute("data-bs-theme", "dark");

    // An upright A4 page less its margins, as wide as a phone in landscape.
    await page.setViewportSize({ width: 718, height: 1000 });
    await page.emulateMedia({ media: "print", colorScheme: "dark" });
    await page.evaluate(() => window.dispatchEvent(new Event("beforeprint")));

    await expect(root).toHaveAttribute("data-bs-theme", "light");
    await expect(page.locator(".navbar-fest")).toBeHidden();
    await expect(page.locator(".fussleiste")).toBeHidden();
    // The path names the house and the date.
    await expect(page.locator(".pfadleiste")).toBeVisible();
    const row = page.locator("tr.zahlenzeile").first();
    // A table and no card: the head names the columns.
    await expect(row).toHaveCSS("display", "table-row");
    const edge = await row.evaluate((line) => line.getBoundingClientRect().right);
    expect(edge).toBeLessThanOrEqual(718);

    await page.evaluate(() => window.dispatchEvent(new Event("afterprint")));
    await expect(root).toHaveAttribute("data-bs-theme", "dark");
});
