/**
 * The answers of the closing page ('inventur_closing.js').
 */

import { beforeEach, describe, expect, it } from "vitest";

import { runScript } from "./run_script.js";

describe("inventur_closing.js", () => {
    beforeEach(() => {
        document.body.innerHTML = `
            <input type="checkbox" data-alle-gruppe="aufnehmen">
            <input type="checkbox" name="aufnehmen" value="1">
            <input type="checkbox" name="aufnehmen" value="2" disabled>
            <button type="button" data-setze="inaktiv">alle inaktiv</button>
            <table>
                <tr>
                    <td>
                        <input type="radio" name="ungezaehlt_7" data-ungezaehlt value="" checked>
                        <input type="radio" name="ungezaehlt_7" data-ungezaehlt value="inaktiv">
                        <input type="radio" name="ungezaehlt_7" data-ungezaehlt value="art_3" data-wechsel>
                        <div data-geltung-frage></div>
                    </td>
                </tr>
                <tr>
                    <td>
                        <input type="radio" name="soll_8" data-soll="8" value="" checked>
                        <input type="radio" name="soll_8" data-soll="8" value="wert">
                        <input type="text" name="sollwert_8" data-sollwert="8">
                    </td>
                </tr>
            </table>`;
        runScript("inventur_closing", { wert: "wert" });
    });

    it("ticks every box of a group that can be chosen", () => {
        const all = document.querySelector("[data-alle-gruppe]");
        all.click();
        const [open, locked] = document.querySelectorAll("[name=aufnehmen]");
        expect(open.checked).toBe(true);
        expect(locked.checked).toBe(false);
    });

    it("sets one answer for every row", () => {
        document.querySelector("[data-setze]").click();
        expect(document.querySelector('[data-ungezaehlt][value="inaktiv"]').checked).toBe(true);
    });

    it("means the own target once one is typed", () => {
        const field = document.querySelector("[data-sollwert]");
        field.value = "10";
        field.dispatchEvent(new Event("input", { bubbles: true }));
        expect(document.querySelector('[data-soll="8"][value="wert"]').checked).toBe(true);
    });

    it("asks for whom a switch applies only while one is chosen", () => {
        const question = document.querySelector("[data-geltung-frage]");
        expect(question.hidden).toBe(true);
        document.querySelector("[data-wechsel]").click();
        expect(question.hidden).toBe(false);
    });
});
