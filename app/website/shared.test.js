/**
 * The core every script of the website shares ('shared.js').
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

import { page, runScript, serve } from "./run_script.js";

describe("shared.js", () => {
    beforeEach(() => {
        runScript("shared");
    });

    describe("seiteHolen", () => {
        it("asks as a script and returns the parsed page", async () => {
            const spy = serve(page('<p id="hier">Inhalt</p>'));
            const { antwort: answer, seite: parsed } = await window.seiteHolen("/liste/?q=1");
            expect(answer.status).toBe(200);
            expect(parsed.querySelector("#hier").textContent).toBe("Inhalt");
            const [address, options] = spy.mock.calls[0];
            expect(address).toBe("/liste/?q=1");
            expect(options.headers["X-Requested-With"]).toBe("fetch");
            expect(options.credentials).toBe("same-origin");
        });

        it("throws with the status of every other answer", async () => {
            serve(page("", { status: 401 }));
            await expect(window.seiteHolen("/liste/")).rejects.toMatchObject({ status: 401 });
        });
    });

    describe("ersetzen", () => {
        it("takes over the places that follow and announces the fresh page", () => {
            document.body.innerHTML = `
                <span data-ersetzen="anzahl">2</span>
                <span data-ersetzen="fehlt">bleibt</span>`;
            const fresh = new DOMParser().parseFromString(
                '<span data-ersetzen="anzahl">3</span>',
                "text/html",
            );
            const heard = vi.fn();
            document.addEventListener("liste:ersetzt", heard);

            window.ersetzen(fresh);

            expect(document.querySelector('[data-ersetzen="anzahl"]').textContent).toBe("3");
            expect(document.querySelector('[data-ersetzen="fehlt"]').textContent).toBe("bleibt");
            expect(heard.mock.calls[0][0].detail).toBe(fresh);
        });
    });

    describe("schleier", () => {
        it("turns grey only after a while and goes with the last request", () => {
            vi.useFakeTimers();
            const area = document.createElement("div");
            const firstOff = window.schleier(area);
            vi.advanceTimersByTime(100);
            expect(area.classList.contains("opacity-50")).toBe(false);
            const secondOff = window.schleier(area);
            vi.advanceTimersByTime(100);
            expect(area.classList.contains("opacity-50")).toBe(true);

            firstOff();
            firstOff();
            expect(area.classList.contains("opacity-50")).toBe(true);
            secondOff();
            expect(area.classList.contains("opacity-50")).toBe(false);
        });

        it("does not flicker on a quick answer", () => {
            vi.useFakeTimers();
            const area = document.createElement("div");
            window.schleier(area)();
            vi.advanceTimersByTime(500);
            expect(area.classList.contains("opacity-50")).toBe(false);
        });
    });

    describe("vorDemErsetzen", () => {
        it("asks every holder in turn and stops at the first that brings the list itself", async () => {
            const asked = [];
            window.vorDemErsetzen(() => asked.push("a") && true);
            window.vorDemErsetzen(async () => asked.push("b") && false);
            window.vorDemErsetzen(() => asked.push("c") && true);
            expect(await window.ersetzenAbwarten()).toBe(false);
            expect(asked).toEqual(["a", "b"]);
        });

        it("lets go without holders", async () => {
            expect(await window.ersetzenAbwarten()).toBe(true);
        });
    });

    describe("abgemeldetGehen", () => {
        it("leaves the mark for the sign-in, which reads it once", () => {
            expect(window.abgemeldetGehen()).toBe(true);
            expect(window.abmeldungAbholen()).toBe(true);
            expect(window.abmeldungAbholen()).toBe(false);
        });

        it("stays where a holder keeps the page, and every holder hears it", () => {
            const second = vi.fn(() => false);
            window.beiAbmeldung(() => true);
            window.beiAbmeldung(second);
            expect(window.abgemeldetGehen()).toBe(false);
            expect(second).toHaveBeenCalled();
            // No mark: the page stays, and a later sign-in must not say it had expired.
            expect(window.abmeldungAbholen()).toBe(false);
        });
    });

    describe("umrechnungRichten", () => {
        function block() {
            const element = document.createElement("div");
            element.innerHTML = '<label>alt</label><input value="12">';
            return element;
        }

        it("shows and labels the conversion between two dimensions", () => {
            const element = block();
            const label = vi.fn();
            expect(window.umrechnungRichten(element, "stueck", "volumen", label)).toBe(true);
            expect(element.hidden).toBe(false);
            expect(element.querySelector("input").value).toBe("12");
            expect(label).toHaveBeenCalled();
        });

        it("hides and clears it within one dimension or without a choice", () => {
            for (const [own, other] of [
                ["masse", "masse"],
                [null, "masse"],
                ["masse", null],
            ]) {
                const element = block();
                const label = vi.fn();
                expect(window.umrechnungRichten(element, own, other, label)).toBe(false);
                expect(element.hidden).toBe(true);
                expect(element.querySelector("input").value).toBe("");
                expect(label).not.toHaveBeenCalled();
            }
        });
    });

    describe("ansichtsablage", () => {
        it("keeps the view per tab, on the check list beyond it", () => {
            expect(window.ansichtsablage()).toBe(window.sessionStorage);
            document.body.innerHTML = "<div data-ansicht-dauerhaft></div>";
            expect(window.ansichtsablage()).toBe(window.localStorage);
        });
    });

    describe("einsortieren", () => {
        it("puts a row back at its old place", () => {
            document.body.innerHTML = `
                <ul id="target"><li data-reihe="1"></li><li data-reihe="4"></li></ul>
                <ul><li data-reihe="2" id="row"></li></ul>`;
            const row = document.getElementById("row");
            window.einsortieren(row, document.getElementById("target"));
            const order = [...document.querySelectorAll("#target li")].map(
                (item) => item.dataset.reihe,
            );
            expect(order).toEqual(["1", "2", "4"]);
        });
    });

    describe("meldungZeigen", () => {
        it("lets success go and keeps a warning", () => {
            document.body.innerHTML = `
                <div data-meldungen></div>
                <template data-meldungsvorlage>
                    <div class="meldungen"><div class="alert"><span data-meldungstext></span></div></div>
                </template>`;
            window.meldungZeigen("Gespeichert", "success");
            let message = document.querySelector("[data-meldungen] .alert");
            expect(message.textContent).toBe("Gespeichert");
            expect(message.classList.contains("alert-success")).toBe(true);
            expect(message.hasAttribute("data-vergaenglich")).toBe(true);

            window.meldungZeigen("<b>Achtung</b>");
            message = document.querySelector("[data-meldungen] .alert");
            expect(message.textContent).toBe("<b>Achtung</b>");
            expect(message.classList.contains("alert-warning")).toBe(true);
            expect(message.hasAttribute("data-vergaenglich")).toBe(false);
            expect(document.querySelectorAll("[data-meldungen] .alert")).toHaveLength(1);
        });
    });
});
