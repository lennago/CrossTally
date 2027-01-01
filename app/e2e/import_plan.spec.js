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
//: Carried as not countable in the demo.
const UNCOUNTABLE = "Becherpfand";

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
    await page.locator("[data-naechste-offene]").click();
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
    await expect(page.locator("[data-offene-zeilen]")).toBeHidden();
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
const hintOf = (page, number) =>
    rowOf(page, number).locator("xpath=following-sibling::*[1][@data-hinweis]");
const productOf = (page, number) => rowOf(page, number).locator("select[name$='-ware']");

/** Choose a product by hand: the field becomes searchable with the first click. */
async function choose(page, number, product) {
    const field = rowOf(page, number).locator(".ts-wrapper");
    if (await field.count()) await field.locator(".ts-control").click();
    else await productOf(page, number).click();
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

    // A house carries a product once: both rows say so at once, and the button waits.
    const submit = page.locator("[data-uebernehmen]");
    for (const [number, other] of [
        ["109902", "109903"],
        ["109903", "109902"],
    ]) {
        await expect(rowOf(page, number)).toHaveAttribute("data-stand", "offen");
        await expect(hintOf(page, number)).toContainText(other);
    }
    await expect(submit).toBeDisabled();
    await rowOf(page, "109903").getByText("Eingestellt", { exact: true }).click();
    await expect(rowOf(page, "109902")).toHaveAttribute("data-stand", "aktiv");
    await expect(rowOf(page, "109903")).toHaveAttribute("data-stand", "einstellen");
    await expect(submit).toBeEnabled();

    // What only the server sees comes back on top of the page.
    await rowOf(page, "109901").locator("textarea[name$='-gebinde']").fill("kaputt");
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await submit.click();
    await expect(page.locator("[data-von-oben]")).toBeVisible();
    await page.waitForLoadState("load");
    const first = page.locator("details[data-zaehlbereich]").first();
    await expect(first).toHaveAttribute("data-gruppe", "import:zuerst");
    await expect(rowOf(page, "109901")).toBeInViewport();
    await expect(productOf(page, "109902")).toHaveValue(chosen);
    await expect(productOf(page, "109903")).toHaveValue(chosen);

    // Open until someone touches it, then settled as far as the page can tell.
    await expect(submit).toBeDisabled();
    await expect(rowOf(page, "109901").locator("[data-offen-vermerk]")).toBeVisible();
    await expect(rowOf(page, "109901").locator("[data-geklaert-vermerk]")).toBeHidden();
    await rowOf(page, "109901").locator("textarea[name$='-gebinde']").fill("Karton = 24");
    await expect(rowOf(page, "109901").locator("[data-geklaert-vermerk]")).toBeVisible();
    await expect(rowOf(page, "109901").locator("[data-offen-vermerk]")).toBeHidden();
    await expect(submit).toBeEnabled();
    expect(errors).toEqual([]);
});

// Another house had sorted the product out as not countable, so both numbers
// of the file came with it preselected. Exactly there the second field
// took it from the first, and choosing it again only moved the gap.
test("two numbers with the same uncountable product go through as proposed", async ({ page }) => {
    await openUpload(page);
    await page.setInputFiles(
        "input[type=file]",
        exportOf([
            ["109931", UNCOUNTABLE, 24],
            ["109932", UNCOUNTABLE, 24],
        ]),
    );
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(page.locator("[data-importplan]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    const chosen = await productOf(page, "109931").inputValue();
    expect(chosen).not.toBe("");
    // Chosen by hand once more in both, as one did who was told it is missing.
    await choose(page, "109931", UNCOUNTABLE);
    await choose(page, "109932", UNCOUNTABLE);
    await choose(page, "109931", UNCOUNTABLE);
    for (const number of ["109931", "109932"]) {
        await expect(productOf(page, number)).toHaveValue(chosen);
        await expect(rowOf(page, number)).toHaveAttribute("data-stand", "ignorieren");
    }
    await expect(page.locator("[data-uebernehmen]")).toBeEnabled();
});

test("a taken name speaks up while typing, and Enter adopts nothing", async ({ page }) => {
    await openUpload(page);
    await page.setInputFiles(
        "input[type=file]",
        exportOf([
            ["109941", "Probe fünf", 24],
            ["109942", "Probe sechs", 24],
        ]),
    );
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(page.locator("[data-importplan]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    const name = (number) => rowOf(page, number).locator("input[name$='-neuer_ware']");

    await name("109941").fill("popcorneimer");
    await expect(hintOf(page, "109941")).toContainText("Popcorneimer");
    await expect(rowOf(page, "109941")).toHaveAttribute("data-stand", "offen");
    await name("109941").fill("Probe fünf neu");
    await expect(rowOf(page, "109941")).toHaveAttribute("data-stand", "aktiv");
    await expect(page.locator("[data-uebernehmen]")).toBeEnabled();

    // Nothing is open, and still Enter only goes on. It used to write the import.
    let sent = 0;
    page.on("request", (request) => {
        if (request.method() === "POST" && request.isNavigationRequest()) sent += 1;
    });
    await name("109941").press("Enter");
    await expect(name("109942")).toBeFocused();
    await name("109942").press("Enter");
    await rowOf(page, "109942").locator("[name$='-vorgehen']").first().press("Enter");
    await page.waitForTimeout(300);
    expect(sent).toBe(0);
    await expect(page.locator("[data-importplan]")).toBeVisible();
});

test("a reload loses nothing: the draft comes back, or is thrown away", async ({ page }) => {
    const errors = watchErrors(page);
    await openUpload(page);
    await expect(page.locator("[data-entwurf-angebot]")).toBeHidden();
    await page.setInputFiles(
        "input[type=file]",
        exportOf([
            ["109951", "Probe sieben", 24],
            ["109952", "Probe acht", 24],
        ]),
    );
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(page.locator("[data-importplan]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    await choose(page, "109951", "Popcorneimer");
    const chosen = await productOf(page, "109951").inputValue();
    await rowOf(page, "109952").getByText("Inaktiv", { exact: true }).click();
    await expect(page.locator("[data-entwurf-stand]")).toContainText("Entwurf gespeichert");

    page.on("dialog", (dialog) => dialog.accept());
    await page.reload();
    const offer = page.locator("[data-entwurf-angebot]");
    await expect(offer).toBeVisible();
    await offer.getByRole("button", { name: "Mit dem Entwurf weitermachen" }).click();
    await expect(page.locator("[data-importplan]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    await expect(productOf(page, "109951")).toHaveValue(chosen);
    await expect(rowOf(page, "109952")).toHaveAttribute("data-stand", "inaktiv");

    await page.reload();
    await offer.getByRole("button", { name: "Entwurf verwerfen" }).click();
    await expect(offer).toBeHidden();
    await page.reload();
    await expect(offer).toBeHidden();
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
    // The reason goes with the problem, and nothing is left to say below the row.
    await expect(rowOf(page, "109911").locator("[data-geklaert-vermerk]")).toBeVisible();
    await expect(page.locator("[data-klaerung]")).toBeHidden();
    await expect(hintOf(page, "109911")).toBeHidden();
});

test("only a number that converts something settles the conversion", async ({ page }) => {
    await openUpload(page);
    const file = exportOf([["109961", "Probe neun", 24]]);
    file.buffer = Buffer.from(file.buffer.toString().replace("Stück(e)", "Liter"));
    await page.setInputFiles("input[type=file]", file);
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(page.locator("[data-importplan]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    await choose(page, "109961", "Popcorneimer");
    const row = rowOf(page, "109961");
    const factor = row.locator("input[name$='-faktor_zur_ware']");
    for (const [typed, state] of [
        ["", "offen"],
        ["abc", "offen"],
        ["0", "offen"],
        ["0,5", "aktiv"],
        ["0,0", "offen"],
        ["1.000,5", "aktiv"],
    ]) {
        await factor.fill(typed);
        await expect(row, `"${typed}"`).toHaveAttribute("data-stand", state);
    }
});

/** Upload these new articles and leave the page again, with the plan as a draft. */
async function leaveDraft(page, articles, change) {
    await openUpload(page);
    await page.setInputFiles("input[type=file]", exportOf(articles));
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(page.locator("[data-importplan]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    await rowOf(page, change).getByText("Inaktiv", { exact: true }).click();
    await expect(page.locator("[data-entwurf-stand]")).toContainText("Entwurf gespeichert");
    return page.evaluate(() => JSON.stringify(window.localStorage));
}

/** Adopt the plan in front, then put an older draft back, as if it lay on this device. */
async function adoptAndRestore(page, draft) {
    await page.locator("[data-uebernehmen]").click();
    await expect(page).not.toHaveURL(/import/);
    await page.goto("/haeuser/");
    await page.evaluate((kept) => {
        for (const [key, value] of Object.entries(JSON.parse(kept)))
            window.localStorage.setItem(key, value);
    }, draft);
    await page.getByRole("link", { name: HOUSE, exact: true }).first().click();
    await page.getByRole("link", { name: "Importieren", exact: true }).click();
    await page.getByRole("button", { name: "Mit dem Entwurf weitermachen" }).click();
    await page.waitForLoadState("domcontentloaded");
}

// These two really adopt, so a second run on the same server needs other numbers.
const freshNumber = (start) => `${start}${String(Date.now()).slice(-6)}`;

// One changed article used to refuse the whole plan, and the draft with it, until 01/2027.
test("rows overtaken in a draft are skipped, and the others go through", async ({ page }) => {
    const errors = watchErrors(page);
    page.on("dialog", (dialog) => dialog.accept());
    const [taken, free] = [freshNumber("78"), freshNumber("79")];
    const first = [taken, `Probe ${taken}`, 24];
    const draft = await leaveDraft(page, [first, [free, `Probe ${free}`, 24]], free);

    // Meanwhile the first of the two arrives from elsewhere.
    await leaveDraft(page, [first], taken);
    await adoptAndRestore(page, draft);

    await expect(page.locator(".alert[data-von-oben]", { hasText: taken })).toContainText(
        "1 Zeile passt nicht mehr zum Bestand",
    );
    const row = rowOf(page, taken);
    await expect(row).toHaveAttribute("data-stand", "ueberholt");
    await expect(row).toContainText("Wird übersprungen");
    await expect(row.locator("input:visible, select:visible, textarea:visible")).toHaveCount(0);
    // The button for the whole product group passes it by.
    await page.locator("[data-alle-setzen='einstellen']").first().click();
    await expect(rowOf(page, free)).toHaveAttribute("data-stand", "einstellen");
    await expect(row).toHaveAttribute("data-stand", "ueberholt");
    await expect(row.locator("input[name$='-vorgehen']")).toHaveValue("aktiv");

    const submit = page.locator("[data-uebernehmen]");
    await expect(submit).toBeEnabled();
    await submit.click();
    await expect(page).not.toHaveURL(/import/);
    // A message of its own, and one that stays.
    await expect(page.locator(".meldungen .alert-success")).not.toContainText(taken);
    await expect(page.locator(".meldungen .alert-warning")).toContainText(taken);
    await expect(page.locator(".meldungen .alert-warning")).not.toContainText(free);
    expect(errors).toEqual([]);
});

test("a draft with nothing left to adopt is not offered again", async ({ page }) => {
    page.on("dialog", (dialog) => dialog.accept());
    const number = freshNumber("77");
    const draft = await leaveDraft(page, [[number, `Probe ${number}`, 24]], number);
    await adoptAndRestore(page, draft);
    await expect(page.locator("[data-von-oben]")).toContainText("nichts mehr zu übernehmen");
    await expect(rowOf(page, number)).toHaveAttribute("data-stand", "ueberholt");
    await expect(page.locator("[data-uebernehmen]")).toHaveCount(0);
    // What the file lacks still fits, on "Leave". Nothing can be chosen there any more.
    const missing = page.locator("details[data-gruppe='import:fehlt'] [data-zeile]").first();
    await expect(missing).toHaveAttribute("data-stand", "uebergehen");
    await expect(missing.locator("[name$='-vorgehen']").first()).toBeDisabled();
    await expect(page.locator("[data-alle-setzen]")).toHaveCount(0);
    await page.getByRole("link", { name: "Datei neu einlesen" }).click();
    await expect(page.locator("input[type=file]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    await expect(page.locator("[data-entwurf-angebot]")).toBeHidden();
});

test("while the file is read the page says so", async ({ page }) => {
    await openUpload(page);
    // The offer of a draft has one of its own.
    const notice = page.locator("form[enctype] [data-warten]");
    await expect(notice).toBeHidden();
    await page.setInputFiles("input[type=file]", exportOf([["109921", "Probe vier", 24]]));
    // Held back on the page: Playwright reads nothing while a page is changing.
    await page.evaluate(() => window.addEventListener("submit", (event) => event.preventDefault()));
    await page.getByRole("button", { name: "Einlesen", exact: true }).click();
    await expect(notice).toBeVisible();
    await expect(page.getByRole("button", { name: "Wird eingelesen …" })).toBeDisabled();
});
