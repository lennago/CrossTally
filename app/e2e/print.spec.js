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

/** Lays a page out as the browser prints it, on upright A4 less its margins. */
async function printed(page, path) {
    await page.goto(path);
    await page.setViewportSize({ width: 718, height: 1000 });
    await page.emulateMedia({ media: "print" });
}

/** The right edge of the widest table, in pixels of the page. */
function tableEdge(page) {
    return page
        .locator("main table")
        .evaluateAll((tables) =>
            Math.max(...tables.map((table) => table.getBoundingClientRect().right)),
        );
}

test("the lists print every value and nothing runs into the next column", async ({ page }) => {
    await signInWebsite(page, MANAGER);

    await printed(page, "/katalog/waren/");
    const product = page.locator(".listenkarten tbody tr").first();
    // Type, weighing and status are menus on the screen. Hidden with the
    // buttons, their columns were empty.
    await expect(product.locator(".wertmenue")).toHaveCount(3);
    for (const value of await product.locator(".wertmenue").all())
        await expect(value).toBeVisible();
    // What a cell holds stays inside it: the packs once ran into the houses.
    const overlaps = await page.locator(".listenkarten tbody td").evaluateAll(
        (cells) =>
            cells.filter((cell) => {
                const content = document.createRange();
                content.selectNodeContents(cell);
                const inner = content.getBoundingClientRect();
                return inner.width && inner.right > cell.getBoundingClientRect().right + 1;
            }).length,
    );
    expect(overlaps).toBe(0);
    // One part of a longer list says so, though nothing on paper leads on.
    await expect(page.getByText(/^\s*Seite 1 von \d+\s*$/).first()).toBeVisible();
    expect(await tableEdge(page)).toBeLessThanOrEqual(718);

    await printed(page, "/haeuser/");
    expect(await tableEdge(page)).toBeLessThanOrEqual(718);
});

test("an article prints at which locations it occurs", async ({ page }) => {
    await signInWebsite(page, MANAGER);
    await page.goto("/katalog/waren/");
    await page.goto(
        await page.locator('main a[href*="/hausartikel/"]').first().getAttribute("href"),
    );
    await printed(page, page.url());

    const ticked = page.locator('.ort-haken[aria-checked="true"]').first();
    await expect(ticked).toBeVisible();
    // The tick is white on a green ground, and browsers leave grounds out.
    await expect(ticked).toHaveCSS("print-color-adjust", "exact");
});

test("the counting list prints its values below their heads", async ({ page }) => {
    await signInWebsite(page, MANAGER);
    await printed(page, "/katalog/orte/1/zaehlliste/");

    const shown = (row) =>
        row.evaluate((line) => [...line.cells].filter((cell) => cell.offsetWidth).length);
    const head = await shown(page.locator("main thead tr").first());
    const row = page.locator("tr[data-kennung]").first();
    // Without the handle in both. Only the cells hidden, every value moved
    // one column to the left.
    expect(await shown(row)).toBe(head);
    await expect(row.locator("[data-griff]")).toBeHidden();
    await expect(page.getByText("Ziehen", { exact: true })).toBeHidden();
});
