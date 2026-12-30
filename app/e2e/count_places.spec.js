/**
 * From a deviation to the shelf: where an article was counted.
 *
 * On the website the counted number of the check list opens the locations,
 * in the app the article does. From there a link leads into the entry form,
 * and in the app the way back leads to the check list again.
 */
import { expect, test } from "@playwright/test";

import { ACCOUNT, inventoryAndRow, signIn, signInWebsite, text, watchErrors } from "./helpers.js";

// The names and accounts below come from the demo stock ('manage.py demo').
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

const ADMIN = { username: "admin", password: "demo1234" };

test("the counted number opens its locations, and a link leads into the app", async ({
    page,
    request,
}) => {
    const errors = watchErrors(page);
    const { inventory, row } = await inventoryAndRow(request);
    await signInWebsite(page, ADMIN);
    await page.goto(`/inventuren/${inventory.id}/pruefen/?zuruecksetzen=1`);

    const number = page.locator(`[data-fundorte$="/${row.artikel_id}/fundorte/"]`);
    await number.click();
    await expect(number).toHaveAttribute("aria-expanded", "true");
    const places = page.locator("[data-fundortzeile] li");
    const place = places.filter({ hasText: row.ort.name }).first();
    await expect(place).toContainText(row.ort.bereich);

    const link = place.getByRole("link", { name: "In der App zählen" });
    const target = new URL(await link.getAttribute("href"), page.url());
    expect(decodeURIComponent(target.hash)).toBe(
        `#/inventory/${inventory.id}/area/${row.ort.bereich}/location/${row.ort.id}/article/${row.artikel_id}`,
    );

    await number.click();
    await expect(page.locator("[data-fundortzeile]")).toHaveCount(0);
    expect(errors).toEqual([]);
});

test("in the app an article leads to its count and back to the check list", async ({ page }) => {
    const errors = watchErrors(page);
    await signIn(page, ACCOUNT);
    await page
        .locator("button.row")
        .filter({ hasText: "Kino Nord" })
        .filter({ hasText: /· Monatsinventur \+ Becherinventur ·/ })
        .click();
    await page
        .locator("button.row")
        .filter({ hasText: text("review.entry") })
        .click();
    const article = page.locator("li.row").nth(10);
    const name = await article.locator(".name strong").innerText();
    await article.locator("button.name").click();
    await article.locator(".places button").first().click();

    await expect(page.locator("header.article-header h1")).toHaveText(name);
    await page.locator("button.back").click();
    // The same article, still open and in sight.
    const again = page.locator("li.row").filter({ has: page.locator(".places") });
    await expect(again.locator(".name strong")).toHaveText(name);
    await expect(again).toBeInViewport();
    expect(errors).toEqual([]);
});
