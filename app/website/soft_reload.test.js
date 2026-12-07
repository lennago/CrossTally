/**
 * "Refresh" keeps what is typed ('soft_reload.js'), and says what got lost.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

import { messageTemplate, page, runScript, serve } from "./run_script.js";

const TEXTS = {
    fehlgeschlagen: "Neu laden ging nicht.",
    weggefallen: "{anzahl} Zeilen sind inzwischen weg, ihre Eingaben auch.",
};

/** A list with the given rows, each with a quantity field. */
function list(rows) {
    const items = rows
        .map((row) => `<li data-kennung="${row}"><input name="menge-${row}" value=""></li>`)
        .join("");
    return `<ul data-liste>${items}</ul>`;
}

describe("soft_reload.js", () => {
    beforeEach(() => {
        document.body.innerHTML = `
            <div data-meldungen></div>
            ${messageTemplate()}
            <button data-neu-laden hidden>Neu laden</button>
            ${list(["a", "b"])}`;
        runScript("shared");
        runScript("soft_reload", TEXTS);
    });

    it("carries typed values over and keeps the warning about lost rows", async () => {
        document.querySelector("[name=menge-a]").value = "3";
        document.querySelector("[name=menge-b]").value = "4";
        serve(page(list(["a"])));

        document.querySelector("[data-neu-laden]").click();

        const message = await vi.waitFor(() => {
            const found = document.querySelector("[data-meldungen] .alert");
            expect(found).not.toBeNull();
            return found;
        });
        expect(document.querySelector("[name=menge-a]").value).toBe("3");
        expect(message.textContent).toContain("1 Zeilen sind inzwischen weg");
        // A warning stays until it is clicked away ('messages.js').
        expect(message.hasAttribute("data-vergaenglich")).toBe(false);
        expect(message.classList.contains("alert-warning")).toBe(true);
        expect(message.querySelector(".btn-close")).not.toBeNull();
    });

    it("says so when the refresh fails", async () => {
        serve(page("", { status: 500 }));
        document.querySelector("[data-neu-laden]").click();
        await vi.waitFor(() =>
            expect(document.querySelector("[data-meldungen]").textContent).toContain(
                TEXTS.fehlgeschlagen,
            ),
        );
    });
});
