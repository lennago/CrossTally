/**
 * On the phone a wide table scrolls in its frame, and the page stands still.
 *
 * Until 12/2026 the heading only for the screen reader ("Aktionen") hung on
 * the page instead of on the table's frame, and nine pages could be pushed
 * sideways, some by more than two screens.
 */

import { expect, test } from "@playwright/test";

import { signInWebsite } from "./helpers.js";

test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

//: The demo's manager, see DEMO.md.
const MANAGER = { username: "leitung", password: "demo1234" };

//: The pages with a table wider than a phone, by their entry in the bar.
const LISTS = [
    "/katalog/waren/",
    "/katalog/warengruppen/",
    "/katalog/inventurarten/",
    "/katalog/behaelter/",
];

test("no list pushes the page sideways", async ({ page }) => {
    await signInWebsite(page, MANAGER);
    // The articles stand per house, under a number the demo hands out.
    await page.goto("/haeuser/");
    const house = await page
        .locator('main a[href^="/haeuser/"]')
        .evaluateAll((links) =>
            links.map((link) => link.getAttribute("href")).find((href) => /\d+\/$/.test(href)),
        );
    const articles = `/katalog${house}hausartikel/`;
    for (const address of [articles, ...LISTS]) {
        const response = await page.goto(address);
        expect(response?.status(), address).toBe(200);
        const beyond = await page.evaluate(() => {
            const root = document.documentElement;
            return root.scrollWidth - root.clientWidth;
        });
        expect(beyond, address).toBe(0);
    }
});
