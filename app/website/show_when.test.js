/**
 * A part of a form shows only while its field says so ('show_when.js').
 */

import { describe, expect, it } from "vitest";

import { runScript } from "./run_script.js";

/** Change the field as a person would, and let the page hear it. */
function choose(field, value) {
    if (field.type === "checkbox") field.checked = value;
    else field.value = value;
    field.dispatchEvent(new Event("change"));
}

describe("show_when.js", () => {
    it("shows a part while the box is ticked", () => {
        document.body.innerHTML = `
            <input type="checkbox" id="for-all">
            <fieldset data-zeigen-wenn="for-all"></fieldset>`;
        runScript("show_when");
        const part = document.querySelector("fieldset");
        const box = document.getElementById("for-all");

        expect(part.hidden).toBe(true);
        choose(box, true);
        expect(part.hidden).toBe(false);
        choose(box, false);
        expect(part.hidden).toBe(true);
    });

    it("shows a new entry only while nothing existing is chosen", () => {
        document.body.innerHTML = `
            <select id="product"><option value=""></option><option value="7">Ware N</option></select>
            <div data-zeigen-wenn-nicht="product"><input name="new" value="Ware R"></div>`;
        runScript("show_when");
        const part = document.querySelector("[data-zeigen-wenn-nicht]");

        expect(part.hidden).toBe(false);
        choose(document.getElementById("product"), "7");
        expect(part.hidden).toBe(true);
        // Hidden, not emptied.
        expect(part.querySelector("input").value).toBe("Ware R");
    });

    it("compares with a value: equal to it or anything but it", () => {
        document.body.innerHTML = `
            <select id="type">
                <option value="1">A</option><option value="2">B</option>
            </select>
            <div data-zeigen-wenn="type" data-zeigen-gleich="1" id="same"></div>
            <div data-zeigen-wenn="type" data-zeigen-ausser="1" id="other"></div>`;
        runScript("show_when");
        const same = document.getElementById("same");
        const other = document.getElementById("other");

        expect([same.hidden, other.hidden]).toEqual([false, true]);
        choose(document.getElementById("type"), "2");
        expect([same.hidden, other.hidden]).toEqual([true, false]);
    });

    it("leaves a part alone whose field is not on the page", () => {
        document.body.innerHTML = `<div data-zeigen-wenn="missing"></div>`;
        runScript("show_when");
        expect(document.querySelector("div").hidden).toBe(false);
    });
});
