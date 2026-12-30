/**
 * Working through a list by keyboard on the website: whoever carries numbers
 * over from the inventory management system does not reach for the mouse.
 */
import { expect, test } from "@playwright/test";

import { inventoryAndRow, signInWebsite, watchErrors } from "./helpers.js";

// The names and accounts below come from the demo stock ('manage.py demo').
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

const MANAGER = { username: "leitung", password: "demo1234" };

test.use({ viewport: { width: 1366, height: 768 } });

test("the check list goes by keyboard: from the search down, back and undone", async ({
    page,
    request,
}) => {
    const errors = watchErrors(page);
    const { inventory } = await inventoryAndRow(request);
    await signInWebsite(page, MANAGER);
    await page.goto(`/inventuren/${inventory.id}/pruefen/?zuruecksetzen=1`);
    const notes = page.locator('textarea[name^="notiz_"]:visible');

    // Enter in the search leads into the first row found.
    await page.getByRole("searchbox").first().fill("limonade");
    await page.getByRole("searchbox").first().press("Enter");
    await expect(notes.first()).toBeFocused();

    // Down, back up, and Escape takes back what was typed.
    await page.keyboard.press("Enter");
    await expect(notes.nth(1)).toBeFocused();
    const before = await notes.nth(1).inputValue();
    await page.keyboard.type("vertippt");
    await page.keyboard.press("Escape");
    await expect(notes.nth(1)).toHaveValue(before);
    await page.keyboard.press("Alt+ArrowUp");
    await expect(notes.first()).toBeFocused();
    expect(errors).toEqual([]);
});

test("no field hides behind the bars, and the column headers stay", async ({ page, request }) => {
    const { inventory } = await inventoryAndRow(request);
    await signInWebsite(page, MANAGER);
    await page.goto(`/inventuren/${inventory.id}/pruefen/?zuruecksetzen=1`);
    const notes = page.locator('textarea[name^="notiz_"]:visible');
    await notes.first().focus();

    for (let row = 1; row <= 25; row += 1) {
        await page.keyboard.press("Enter");
        const place = await page.evaluate(() => {
            const field = document.activeElement.getBoundingClientRect();
            const bar = document.querySelector(".fussleiste").getBoundingClientRect();
            const head = document.activeElement
                .closest("table")
                .querySelector("thead th")
                .getBoundingClientRect();
            return { field, bar: bar.top, head: head.bottom };
        });
        expect(place.field.bottom, `row ${row}`).toBeLessThanOrEqual(place.bar);
        expect(place.field.top, `row ${row}`).toBeGreaterThanOrEqual(place.head - 1);
    }
    const header = page.locator("thead th").last();
    await expect(header).toBeInViewport();
});

test("Enter in the target stock goes to the next row instead of saving the page", async ({
    page,
}) => {
    await signInWebsite(page, MANAGER);
    await page.goto("/inventuren/");
    const preparing = page.getByRole("row").filter({ hasText: "Vorbereitung" }).first();
    await preparing.getByRole("link").first().click();
    await page.waitForLoadState("domcontentloaded");
    await page.getByRole("link", { name: "Von Hand pflegen" }).click();
    await page.waitForURL(/soll/);
    // Targets that stand already are locked. Two of them are released.
    const release = page.locator("button[data-frei]:visible");
    if (await release.count()) {
        await release.first().click();
        await release.first().click();
    }
    const fields = page.locator("input[data-soll]:enabled");
    await fields.first().fill("5");
    await fields.first().press("Enter");

    await expect(fields.nth(1)).toBeFocused();
    await expect(fields.first()).toHaveValue("5");
    await page.keyboard.press("Shift+Enter");
    await expect(fields.first()).toBeFocused();
});
