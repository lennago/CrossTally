/**
 * The website's number tables on the phone, and the row menu of the counting list.
 *
 * Until 12/2026 the check list was a table there as well, and the difference
 * lay outside the screen: the number the page is opened for. Now every
 * article is a card ('zahlenkarten' in 'site.css'). The counting list keeps
 * two arrows per row, everything rarer stands in a menu.
 */

import { expect, test } from "@playwright/test";

import { signInWebsite, watchErrors } from "./helpers.js";

// The names and accounts below come from the demo stock ('manage.py demo').
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

//: The demo's manager, see DEMO.md.
const MANAGER = { username: "leitung", password: "demo1234" };

/** The page of the first inventory of the list in this state. */
async function openInventory(page, state) {
    await page.goto("/inventuren/");
    const address = await page
        .locator("tr", { hasText: state })
        .locator("a")
        .evaluateAll((links) =>
            links
                .map((link) => link.getAttribute("href"))
                .find((href) => /\/inventuren\/\d+\/$/.test(href)),
        );
    await page.goto(address);
    return address;
}

test.describe("on the phone", () => {
    test.use({ viewport: { width: 360, height: 740 } });

    for (const [name, state, path] of [
        ["check list", "Zählung läuft", "pruefen/"],
        ["result", "Abgeschlossen", ""],
    ])
        test(`the ${name} shows counted, target and difference side by side`, async ({ page }) => {
            const errors = watchErrors(page);
            await signInWebsite(page, MANAGER);
            await page.goto((await openInventory(page, state)) + path);

            const card = page.locator(".zahlenzeile").first();
            const boxes = await Promise.all(
                ["ist", "soll", "differenz"].map((field) =>
                    card.locator(`.feld-${field}`).boundingBox(),
                ),
            );
            for (const box of boxes) {
                expect(box.y).toBe(boxes[0].y);
                expect(box.x).toBeGreaterThanOrEqual(0);
                expect(box.x + box.width).toBeLessThanOrEqual(360);
            }
            // Nothing pushes the page sideways.
            expect(
                await page.evaluate(() => document.documentElement.scrollWidth),
            ).toBeLessThanOrEqual(360);
            expect(errors).toEqual([]);
        });
});

test.describe("at the desk", () => {
    test.use({ viewport: { width: 1280, height: 900 } });

    test("the row menu sends a row to the top and gives the focus back", async ({ page }) => {
        const errors = watchErrors(page);
        await signInWebsite(page, MANAGER);
        await page.goto("/haeuser/");
        await page.getByRole("link", { name: "Eistruhe", exact: true }).click();
        await page.getByRole("link", { name: "Zählliste bearbeiten" }).click();
        await page.waitForLoadState("domcontentloaded");

        const rows = page.locator("[data-sortierbar]").first().locator("tr");
        const last = await rows.last().getAttribute("data-kennung");
        const row = page.locator(`tr[data-kennung="${last}"]`);
        await row.getByRole("button", { name: /^Mehr zu/ }).click();
        await row.getByRole("button", { name: "Ganz nach oben" }).click();

        await expect(rows.first()).toHaveAttribute("data-kennung", last);
        await expect(row.getByRole("button", { name: /^Mehr zu/ })).toBeFocused();
        // At the top there is no way further up.
        await row.getByRole("button", { name: /^Mehr zu/ }).click();
        await expect(row.getByRole("button", { name: "Ganz nach oben" })).toBeDisabled();
        expect(errors).toEqual([]);
    });
});
