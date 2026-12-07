/**
 * "Refresh values" on the check list ('refresh.js') after the list came anew.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

import { page, runScript, serve } from "./run_script.js";

const TEXTS = {
    aktuell: "Keine neuen Werte",
    veraltet: "Neue Werte holen",
    laeuft: "Holt …",
    abgemeldet: "Abgemeldet",
    veraltetHinweis: "Erst neue Werte holen",
    geaendert: "{anzahl} geändert",
    unveraendert: "Nichts geändert",
};

/** The check list with one row and a row button, at the given count state. */
function checkList(state, count) {
    return `
        <div data-meldungen></div>
        <a href="?" class="btn" data-auffrischen data-zaehlstand="${state}">x</a>
        <button data-abschliessen>Abschließen</button>
        <div data-seite>
            <div data-liste>
                <form method="post" action="/pruefliste/" data-sofort>
                    <span data-pruefwert="familiensumme-1">${count}</span>
                    <span data-pruefwert="ist-1">${count}</span>
                    <button name="aktion" value="1">Knopf</button>
                </form>
            </div>
        </div>`;
}

describe("refresh.js", () => {
    beforeEach(() => {
        document.body.innerHTML = checkList("a", "3");
        runScript("shared");
        runScript("refresh", TEXTS);
        runScript("instant_actions");
    });

    it("hears a row button that brought newer numbers", async () => {
        serve(page(checkList("b", "4")));
        const button = document.querySelector("[name=aktion]");
        button.form.requestSubmit(button);

        const refresh = document.querySelector("[data-auffrischen]");
        await vi.waitFor(() => expect(refresh.textContent).toBe(TEXTS.veraltet));
        // The numbers of this page apply until fetched, the family sum stays open.
        expect(document.querySelector('[data-pruefwert="ist-1"]').textContent).toBe("3");
        expect(document.querySelector('[data-pruefwert="familiensumme-1"]').textContent).toBe("…");
        expect(document.querySelector("[data-abschliessen]").disabled).toBe(true);
    });

    it("leaves the tag of another script alone", async () => {
        // 'components/script.html' passes a text as 'data-wert'. Until 12/2026
        // the numbers of the check list had the same name.
        const tag = document.createElement("script");
        tag.dataset.wert = "familiensumme-1";
        document.body.append(tag);
        serve(page(checkList("b", "4")));
        const button = document.querySelector("[name=aktion]");
        button.form.requestSubmit(button);

        const refresh = document.querySelector("[data-auffrischen]");
        await vi.waitFor(() => expect(refresh.textContent).toBe(TEXTS.veraltet));
        expect(tag.textContent).toBe("");
    });
});
