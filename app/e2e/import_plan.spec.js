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

/** The upload page of the house, signed in as the manager. */
async function openUpload(page) {
    await signInWebsite(page, MANAGER);
    await page.goto("/haeuser/");
    await page.getByRole("link", { name: HOUSE, exact: true }).first().click();
    await page.getByRole("link", { name: "Importieren", exact: true }).click();
    await page.waitForLoadState("domcontentloaded");
}

/** An export with these new articles, each in a pack of its own size. */
function exportOf(articles) {
    const lines = ["Artikel;Lieferant", "202 VK - Getränke - Lokal;"];
    for (const [number, name, count] of articles)
        lines.push(`${number};${name}`, `;gekauft in Karton zu ${count} Stück(e)`);
    return { name: "neu.csv", mimeType: "text/csv", buffer: Buffer.from(lines.join("\n")) };
}

const rowOf = (page, number) =>
    page.locator("[data-zeile]", { has: page.locator(`input[value='${number}']`) });
const productOf = (page, number) => rowOf(page, number).locator("select[name$='-ware']");

/** Choose a product by hand: the field becomes searchable with the first click. */
async function choose(page, number, product) {
    await productOf(page, number).click();
    const field = rowOf(page, number).locator(".ts-wrapper");
    await field.locator(".ts-dropdown .option", { hasText: product }).first().click();
    await expect(field.locator(".item")).toContainText(product);
}

// Every field used the same entries, and among them Tom Select keeps the
// <option>. The second row took it from the first, which went on showing its
// product and sent none. The server refused it over and over, until 01/2027.
test("two rows with the same product both keep it, and what is refused leads", async ({ page }) => {
    const errors = watchErrors(page);
    await openUpload(page);
    await page.setInputFiles(
        "input[type=file]",
        exportOf([
            ["109901", "Probe eins", 24],
            ["109902", "Probe zwei", 24],
            ["109903", "Probe drei", 24],
        ]),
    );
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(page.locator("[data-importplan]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    // No searchable field before someone needs it: 500 of them froze the page.
    await expect(page.locator("[data-importplan] .ts-wrapper")).toHaveCount(0);

    // Its packs stand in the field at once, without a round over the server.
    const product = "Popcorneimer";
    await choose(page, "109902", product);
    await expect(rowOf(page, "109902").locator("input[name$='-gebinde_von']")).toHaveValue(/\d+/);
    await choose(page, "109903", product);
    const chosen = await productOf(page, "109902").inputValue();
    expect(chosen).not.toBe("");
    await expect(productOf(page, "109903")).toHaveValue(chosen);

    // Back to a new one: the empty entry stands in the list.
    await productOf(page, "109901").click();
    await expect(rowOf(page, "109901").locator(".ts-dropdown [data-value='']")).toBeVisible();
    await page.keyboard.press("Escape");

    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await page.locator("[data-uebernehmen]").click();
    await expect(page.locator("[data-von-oben]")).toBeVisible();
    await page.waitForLoadState("load");
    const first = page.locator("details[data-zaehlbereich]").first();
    await expect(first).toHaveAttribute("data-gruppe", "import:zuerst");
    await expect(first.locator("[data-zeile]").first()).toBeInViewport();
    await expect(productOf(page, "109902")).toHaveValue(chosen);
    await expect(productOf(page, "109903")).toHaveValue(chosen);
    expect(errors).toEqual([]);
});

test("the offered product is taken with one click", async ({ page }) => {
    await openUpload(page);
    await page.setInputFiles("input[type=file]", exportOf([["109911", "Cola 0,5 l", 24]]));
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(page.locator("details[data-gruppe='import:zuerst']")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    await page.locator("[data-ware-nehmen]").click();
    await expect(productOf(page, "109911")).toHaveValue(/\d+/);
    await expect(rowOf(page, "109911")).toHaveAttribute("data-stand", "einstellen");
});

test("while the file is read the page says so", async ({ page }) => {
    await openUpload(page);
    await expect(page.locator("[data-warten]")).toBeHidden();
    await page.setInputFiles("input[type=file]", exportOf([["109921", "Probe vier", 24]]));
    // Held back on the page: Playwright reads nothing while a page is changing.
    await page.evaluate(() => window.addEventListener("submit", (event) => event.preventDefault()));
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(page.locator("[data-warten]")).toBeVisible();
    await expect(page.getByRole("button", { name: "Wird eingelesen …" })).toBeDisabled();
});
