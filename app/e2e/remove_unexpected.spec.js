/**
 * An article fetched through the search by mistake goes again.
 *
 * A recipe article has neither pack nor scale: its piece count is its only
 * row, and until 12/2026 the form offered no way to remove it. It then stood
 * in the running inventory with a 0. Checked against the server, because the
 * row has to go there too.
 */

import { expect, test } from "@playwright/test";

import { articleHeading, openArticles, rowTitles, text, watchErrors } from "./helpers.js";

//: A recipe article of the demo that its first location does not expect.
const ARTICLE = "Nachos mit Käse";

test("a recipe article added by mistake can be removed again", async ({ page }) => {
    const errors = watchErrors(page);
    const articles = await openArticles(page);
    expect(articles).not.toContain(ARTICLE);
    const heading = articleHeading(page);
    const remove = page.getByRole("button", { name: text("entry.remove"), exact: true });

    /** To the list. Behind the last article "Done" leads there by itself. */
    const toList = async () => {
        const search = page.locator("input[type=search]");
        await page.locator("button.next").click();
        await expect(heading.filter({ hasText: ARTICLE })).toHaveCount(0);
        await expect(heading.or(search).first()).toBeVisible();
        if (await heading.isVisible()) await page.locator("button.back").click();
        await expect(search).toBeVisible();
    };

    await test.step("added through the plus, with a 0", async () => {
        await page.locator("button.add").click();
        const dialog = page.locator(".dialog");
        await dialog.locator("input[type=search]").fill(ARTICLE);
        await dialog.locator("button.hit").filter({ hasText: ARTICLE }).first().click();
        await expect(heading).toHaveText(ARTICLE);
        // Nothing is there yet, so there is nothing to remove either.
        await expect(remove).toHaveCount(0);

        const created = page.waitForResponse(
            (answer) =>
                answer.request().method() === "PATCH" &&
                answer.url().includes("/api/v1/zaehlpositionen/"),
        );
        await page.locator(".count-row input").fill("0");
        await toList();
        expect((await created).status()).toBe(200);
        await expect.poll(() => rowTitles(page)).toContain(ARTICLE);
    });

    await test.step("and removed again, here and on the server", async () => {
        await page.locator("button.row", { hasText: ARTICLE }).click();
        await expect(heading).toHaveText(ARTICLE);
        await remove.click();
        await expect(page.getByText(text("entry.piece_removed"))).toBeVisible();

        const deleted = page.waitForResponse((answer) => answer.request().method() === "DELETE");
        await toList();
        expect((await deleted).status()).toBe(204);
        await expect.poll(() => rowTitles(page)).toEqual(articles);
    });

    expect(errors).toEqual([]);
});
