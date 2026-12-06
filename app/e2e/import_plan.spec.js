/**
 * The import plan keeps every row in its place ('import_plan.js').
 *
 * A choice used to move the row into another block, often far down the
 * page, and the overview was lost. Now the row stays where it is and shows
 * its state: the filled button, the bar on the left ('data-stand') and the
 * count per state in the headings. An open conflict stands out, holds up the
 * adoption and can be found with a button. Nothing is adopted here.
 */

import path from "node:path";

import { expect, test } from "@playwright/test";

import { signInWebsite, watchErrors } from "./helpers.js";

// The house and the file come from the demo stock ('manage.py demo', DEMO.md).
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

//: The demo's manager, see DEMO.md.
const MANAGER = { username: "leitung", password: "demo1234" };
//: A maintained house whose new file brings every kind of row.
const HOUSE = "Kino Ost";
const FILE = path.resolve("../server/demo/exports/artikel_kino_ost.csv");

// A page for the desk.
test.use({ viewport: { width: 1280, height: 900 } });

/** Where every row stands: its number and the product group it is in. */
function places(page) {
    return page
        .locator("[data-zeile]")
        .evaluateAll((rows) =>
            rows.map(
                (row) =>
                    `${row.querySelector("td").innerText.trim()} ${row.closest("details[data-gruppe]").dataset.gruppe}`,
            ),
        );
}

/** The count of one state in the heading of a block. */
function count(page, block, state) {
    return page.locator(
        `details[data-gruppe='import:${block}'] > summary [data-stand-anzahl='${state}']`,
    );
}

test("rows keep their place and show their state", async ({ page }) => {
    const errors = watchErrors(page);
    await signInWebsite(page, MANAGER);
    await page.goto("/haeuser/");
    await page.getByRole("link", { name: HOUSE, exact: true }).first().click();
    await page.getByRole("link", { name: "Importieren", exact: true }).click();
    await page.setInputFiles("input[type=file]", FILE);
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await page.waitForLoadState("domcontentloaded");

    // The conflicts come first: only they must be decided.
    await expect(page.locator("details[data-zaehlbereich]").first()).toHaveAttribute(
        "data-gruppe",
        "import:konflikt",
    );
    const before = await places(page);
    const submit = page.locator("[data-uebernehmen]");
    await expect(submit).toBeDisabled();

    // A new row set to inactive stays where it was.
    const fresh = page.locator("details[data-gruppe='import:neu'] [data-zeile]").first();
    const number = await fresh.locator("td").first().innerText();
    await fresh.getByText("Inaktiv", { exact: true }).click();
    const row = page.locator("[data-zeile]", { hasText: number.trim() });
    await expect(row).toHaveAttribute("data-stand", "inaktiv");
    await expect(count(page, "neu", "inaktiv")).toContainText("1");

    // The button goes to an open conflict. Decided, it stays in its place too.
    const open = await page.locator("[data-zeile][data-stand='offen']").count();
    expect(open).toBeGreaterThan(0);
    await page.locator("[data-naechster-konflikt]").click();
    const conflict = page.locator("[data-zeile][data-stand='offen']").first();
    await expect(conflict.locator("[name$='-vorgehen']").first()).toBeFocused();
    await conflict.getByText("Ändern", { exact: true }).click();
    await expect(count(page, "konflikt", "aktualisieren")).toContainText("1");
    await expect(page.locator("[data-zeile][data-stand='offen']")).toHaveCount(open - 1);

    expect(await places(page)).toEqual(before);

    // Every conflict decided: the plan can be adopted.
    const rest = page.locator("[data-zeile][data-stand='offen']");
    for (let left = open - 1; left > 0; left--) {
        await rest.first().getByText("Lassen", { exact: true }).click();
        await expect(rest).toHaveCount(left - 1);
    }
    await expect(submit).toBeEnabled();
    await expect(page.locator("[data-offene-konflikte]")).toBeHidden();
    expect(errors).toEqual([]);
});
