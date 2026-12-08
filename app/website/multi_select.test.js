/**
 * The three-state buttons of the house filter ('multi_select.js').
 */

import { describe, expect, it } from "vitest";

import { runScript } from "./run_script.js";

/** A filter with one house button, its words as the template passes them. */
function filter(words) {
    document.body.innerHTML = `
        <div data-sammelwahl>
            <button type="button" data-bs-toggle="dropdown"></button>
            <input type="hidden" name="haus_1" value="">
            <button type="button" data-hauszustand ${words}></button>
            <button type="submit" data-uebernehmen></button>
        </div>`;
    runScript("multi_select");
    return document.querySelector("[data-hauszustand]");
}

describe("multi_select.js", () => {
    it("shows the words the template passes and goes round", () => {
        const button = filter('data-text-egal="any" data-text-muss="must" data-text-nicht="not"');
        expect(button.textContent).toBe("any");
        button.click();
        expect(button.textContent).toBe("must");
        expect(button.previousElementSibling.value).toBe("mit");
        button.click();
        expect(button.textContent).toBe("not");
        button.click();
        expect(button.textContent).toBe("any");
    });

    it("has no words of its own", () => {
        // German words on an English interface would be worse than none.
        const button = filter("");
        expect(button.textContent).toBe("");
        button.click();
        expect(button.textContent).toBe("");
        expect(button.classList.contains("btn-success")).toBe(true);
    });
});
