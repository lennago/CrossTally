/**
 * The product's settings on the page of a house article.
 *
 * The scale delivers grams, so a product in pieces needs its weight per unit
 * as soon as it is weighed. That field stands in a fold. On this page the
 * form has no unit, and the script broke off there.
 */
import { expect, test } from "@playwright/test";

import { signInWebsite, watchErrors } from "./helpers.js";

// The names and accounts below come from the demo stock ('manage.py demo').
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

const MANAGER = { username: "leitung", password: "demo1234" };

test("the tick for weighing opens the fold with the weight", async ({ page }) => {
    const errors = watchErrors(page);
    await signInWebsite(page, MANAGER);
    await page.goto("/haeuser/");
    await page.getByRole("link", { name: "Kino Ost", exact: true }).first().click();
    await page.getByRole("link", { name: "Hausartikel", exact: true }).first().click();
    await page.getByRole("link", { name: "Zitronenlimonade 0,5 l" }).first().click();
    await page.getByRole("link", { name: "Bearbeiten", exact: true }).first().click();
    await page.waitForLoadState("domcontentloaded");

    await page.locator("summary", { hasText: "Einstellungen der Ware" }).click();
    const fold = page.locator("details[data-umrechnungen]");
    // It stands open where a conversion is stored. Closed, the tick opens it.
    if ((await fold.getAttribute("open")) !== null) await fold.locator("summary").click();
    await expect(fold).not.toHaveAttribute("open", "");
    await page.locator("input[id$='abwiegbar']").check();

    await expect(page.locator("input[id$='faktor_MASSE']")).toBeVisible();
    expect(errors).toEqual([]);
});
