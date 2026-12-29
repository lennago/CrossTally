/**
 * The value menus of the website: status, inventory type and weighing in the row.
 *
 * Chosen by keyboard, the focus has to come back to the menu of the same row.
 * The list comes anew after every change, and the chosen entry is hidden
 * again. Until 12/2026 the script looked for a button with the same name and
 * value, and with a type that was the one of the first row.
 */

import { expect, test } from "@playwright/test";

import { signInWebsite, watchErrors } from "./helpers.js";

// The names and accounts below come from the demo stock ('manage.py demo').
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

//: The demo's manager, see DEMO.md.
const MANAGER = { username: "leitung", password: "demo1234" };

// Like the lists a page for the desk.
test.use({ viewport: { width: 1280, height: 900 } });

test("a type chosen by keyboard stands in its row, and the focus stays there", async ({ page }) => {
    const errors = watchErrors(page);
    await signInWebsite(page, MANAGER);
    // The change is put back at the end, and it asks first ("in every house").
    page.on("dialog", (dialog) => dialog.accept());
    await page.goto("/katalog/waren/?q=Becher");
    await page.waitForLoadState("domcontentloaded");
    const row = page.locator("[data-liste] tbody tr").nth(1);
    const menu = row.getByTitle(/^Inventurart für/);
    const before = (await menu.textContent()).trim();
    const other = before === "Jahresinventur" ? "Monatsinventur" : "Jahresinventur";

    for (const type of [other, before]) {
        await menu.focus();
        await page.keyboard.press("Enter");
        await row.getByRole("button", { name: type, exact: true }).focus();
        await page.keyboard.press("Enter");
        await expect(menu).toHaveText(type);
        await expect(menu).toBeFocused();
    }
    expect(errors).toEqual([]);
});

test("the lists fit a laptop, and the status stays in view", async ({ page }) => {
    await signInWebsite(page, MANAGER);
    await page.goto("/haeuser/");
    const house = await page.getByRole("link", { name: "Kino Nord", exact: true }).first();
    const address = await house.getAttribute("href");
    for (const list of ["/katalog/waren/", `/katalog${address}hausartikel/`]) {
        await page.goto(list);
        const frame = page.locator("[data-liste] .table-responsive").first();
        expect(await frame.evaluate((box) => box.scrollWidth - box.clientWidth)).toBe(0);
        await expect(frame.getByTitle(/^Status von/).first()).toBeInViewport();
    }
});
