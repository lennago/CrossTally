/**
 * A changed form of the website is not left without a word.
 *
 * The browser asks, and only where something would be lost: not on an
 * untouched page, not after "Cancel", not on saving. The difference by hand
 * is saved on the side, and a value that is no number is marked at its
 * field. Going back to an import plan leads to the page for the file.
 */

import path from "node:path";

import { expect, test } from "@playwright/test";

import { runningInventory, signInWebsite } from "./helpers.js";

// The names and accounts below come from the demo stock ('manage.py demo').
test.skip(!!process.env.E2E_BASE_URL, "needs the demo stock");

//: The demo's manager, see DEMO.md.
const MANAGER = { username: "leitung", password: "demo1234" };
const FILE = path.resolve("../server/demo/exports/artikel_kino_ost.csv");

test.use({ viewport: { width: 1280, height: 900 } });

/** Counts the questions, and answers each with "Leave". */
function questions(page) {
    const asked = [];
    page.on("dialog", (dialog) => {
        asked.push(dialog.type());
        void dialog.accept();
    });
    return asked;
}

test("leaving a changed form asks, an untouched or cancelled one does not", async ({ page }) => {
    await signInWebsite(page, MANAGER);
    const asked = questions(page);
    const menu = page.getByRole("link", { name: "Auswertungen" });

    await page.goto("/katalog/waren/add/");
    await page.waitForLoadState("domcontentloaded");
    const name = page.locator("#id_name");
    await name.click();
    await menu.click();
    await expect(page).toHaveURL(/auswertung/);
    expect(asked).toEqual([]);

    await page.goto("/katalog/waren/add/");
    await page.waitForLoadState("domcontentloaded");
    // Typed and not filled in: the script takes the state at the first key.
    await name.pressSequentially("Ware N");
    await menu.click();
    await expect(page).toHaveURL(/auswertung/);
    expect(asked).toEqual(["beforeunload"]);

    await page.goto("/katalog/waren/add/");
    await page.waitForLoadState("domcontentloaded");
    await name.pressSequentially("Ware N");
    await page.getByRole("link", { name: "Abbrechen" }).click();
    await expect(page).toHaveURL(/\/waren\/$/);
    expect(asked).toEqual(["beforeunload"]);
});

test("changing the language or signing out asks as well", async ({ page }) => {
    await signInWebsite(page, MANAGER);
    const asked = [];
    page.on("dialog", (dialog) => {
        asked.push(dialog.type());
        void dialog.dismiss();
    });
    await page.goto("/katalog/waren/add/");
    await page.waitForLoadState("domcontentloaded");
    const name = page.locator("#id_name");
    await name.pressSequentially("Ware N");

    // Answered with "Stay": the entry is still there, and so is the session.
    // Real clicks: the browser only asks someone who touched the page.
    for (const button of [
        page.locator("[data-sprache=en]"),
        page.locator("form[action$='/logout/'] button"),
    ]) {
        const before = asked.length;
        if (!(await button.isVisible()))
            await page.getByRole("button", { name: MANAGER.username }).click();
        await button.click({ noWaitAfter: true });
        await expect.poll(() => asked.length).toBe(before + 1);
        await expect(name).toHaveValue("Ware N");
    }
    await expect(page).toHaveURL(/waren\/add/);
    expect(asked).toEqual(["beforeunload", "beforeunload"]);
});

test("a difference that is no number is marked at its field", async ({ page, request }) => {
    const inventory = await runningInventory(request, "Kino Nord", "Becherinventur");
    await signInWebsite(page, MANAGER);
    await page.goto(`/inventuren/${inventory.id}/pruefen/`);
    await page.waitForLoadState("domcontentloaded");
    const field = page.locator("input[name^=differenz_]:not([name*=vorher])").first();
    const before = await field.inputValue();
    await field.fill("abc");
    await field.blur();
    await expect(field).toHaveAttribute("aria-invalid", "true");
    await field.fill(before);
    await expect(field).not.toHaveAttribute("aria-invalid", "true");
    await field.blur();
});

test("back into an import plan leads to the choice of the file", async ({ page }) => {
    await signInWebsite(page, MANAGER);
    questions(page);
    await page.goto("/haeuser/");
    await page.getByRole("link", { name: "Kino Ost", exact: true }).first().click();
    await page.getByRole("link", { name: "Importieren", exact: true }).click();
    await page.locator("input[type=file]").setInputFiles(FILE);
    await page.getByRole("button", { name: "Einlesen" }).click();
    await expect(page.locator("form[data-importplan]")).toBeVisible();
    await page.waitForLoadState("domcontentloaded");
    await page.getByRole("link", { name: "Auswertungen" }).click();
    await expect(page).toHaveURL(/auswertung/);

    await page.goBack();
    await expect(page.locator("input[type=file]")).toBeVisible();
});
