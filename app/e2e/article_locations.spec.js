/**
 * A house article's page says per location in which packs it is counted there.
 *
 * Every location has a form of its own with a box to tick, and after each click the
 * list comes anew ('instant_actions.js'). Ticks set at another location and
 * not sent yet have to survive that: otherwise its button would then send
 * other packs than the ones someone chose.
 */

import { expect, test } from "@playwright/test";

import { signInWebsite, watchErrors } from "./helpers.js";

// The names and accounts below come from the demo stock ('manage.py demo').
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

//: The demo's manager, see DEMO.md.
const MANAGER = { username: "leitung", password: "demo1234" };
//: A product with three packs, kept in Kino Nord.
const PRODUCT = "Schokoriegel";

test.use({ viewport: { width: 1280, height: 900 } });

/** The names of the ticked packs of a location. */
function ticked(row) {
    return row
        .locator("input[type=checkbox]:checked")
        .evaluateAll((ticks) => ticks.map((tick) => tick.labels[0].textContent.trim()));
}

test("packs are chosen per location, and other ticks stay", async ({ page }) => {
    const errors = watchErrors(page);
    await signInWebsite(page, MANAGER);
    await page.goto(`/katalog/waren/?q=${encodeURIComponent(PRODUCT)}`);
    await page
        .locator("[data-liste]")
        .getByRole("link", { name: "Kino Nord", exact: true })
        .click();
    await expect(page).toHaveURL(/\/katalog\/hausartikel\/\d+\//);
    await page.waitForLoadState("domcontentloaded");

    const free = page
        .locator("li[data-kennung]")
        .filter({ has: page.getByRole("checkbox", { name: /^Kommt vor an/, checked: false }) });
    const [one, two] = await Promise.all(
        [0, 1].map(async (index) => {
            const key = await free.nth(index).getAttribute("data-kennung");
            return page.locator(`li[data-kennung="${key}"]`);
        }),
    );
    const all = await ticked(one);
    expect(all.length).toBeGreaterThan(1);
    const [first, ...rest] = all;

    // Choose at both, then add only at the first.
    await one.getByLabel(first, { exact: true }).uncheck();
    await two.getByLabel(all.at(-1), { exact: true }).uncheck();
    const here = one.getByRole("checkbox", { name: /^Kommt vor an/ });
    await here.click();
    await expect(here).toBeChecked();
    expect(await ticked(one)).toEqual(rest);
    expect(await ticked(two)).toEqual(all.slice(0, -1));

    // Changed afterwards, it is stored: a fresh page shows it.
    await one.getByLabel(first, { exact: true }).check();
    await one.getByRole("button", { name: "Speichern" }).click();
    await expect(page.getByText(/Gebinde von .* gespeichert/)).toBeVisible();
    await page.reload();
    expect(await ticked(one)).toEqual(all);
    expect(await ticked(two)).toEqual(all);

    // Enter in a pack's tick saves, it does not take the article off the list.
    await one.getByLabel(first, { exact: true }).press("Enter");
    await expect(page.getByText(/Gebinde von .* gespeichert/)).toBeVisible();
    await expect(here).toBeChecked();

    // The stock stays as the other tests know it.
    await here.click();
    await expect(here).not.toBeChecked();
    expect(errors).toEqual([]);
});
