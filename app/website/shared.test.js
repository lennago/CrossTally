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
            const { antwort, seite } = await window.seiteHolen("/liste/?q=1");
            expect(antwort.status).toBe(200);
            expect(seite.querySelector("#hier").textContent).toBe("Inhalt");
            const [adresse, optionen] = spy.mock.calls[0];
            expect(adresse).toBe("/liste/?q=1");
            expect(optionen.headers["X-Requested-With"]).toBe("fetch");
            expect(optionen.credentials).toBe("same-origin");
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
            const frisch = new DOMParser().parseFromString(
                '<span data-ersetzen="anzahl">3</span>',
                "text/html",
            );
            const gehoert = vi.fn();
            document.addEventListener("liste:ersetzt", gehoert);

            window.ersetzen(frisch);

            expect(document.querySelector('[data-ersetzen="anzahl"]').textContent).toBe("3");
            expect(document.querySelector('[data-ersetzen="fehlt"]').textContent).toBe("bleibt");
            expect(gehoert.mock.calls[0][0].detail).toBe(frisch);
        });
    });

    describe("schleier", () => {
        it("turns grey only after a while and goes with the last request", () => {
            vi.useFakeTimers();
            const bereich = document.createElement("div");
            const erstesAus = window.schleier(bereich);
            vi.advanceTimersByTime(100);
            expect(bereich.classList.contains("opacity-50")).toBe(false);
            const zweitesAus = window.schleier(bereich);
            vi.advanceTimersByTime(100);
            expect(bereich.classList.contains("opacity-50")).toBe(true);

            erstesAus();
            erstesAus();
            expect(bereich.classList.contains("opacity-50")).toBe(true);
            zweitesAus();
            expect(bereich.classList.contains("opacity-50")).toBe(false);
        });

        it("does not flicker on a quick answer", () => {
            vi.useFakeTimers();
            const bereich = document.createElement("div");
            window.schleier(bereich)();
            vi.advanceTimersByTime(500);
            expect(bereich.classList.contains("opacity-50")).toBe(false);
        });
    });

    describe("vorDemErsetzen", () => {
        it("asks every holder in turn and stops at the first that brings the list itself", async () => {
            const gefragt = [];
            window.vorDemErsetzen(() => gefragt.push("a") && true);
            window.vorDemErsetzen(async () => gefragt.push("b") && false);
            window.vorDemErsetzen(() => gefragt.push("c") && true);
            expect(await window.ersetzenAbwarten()).toBe(false);
            expect(gefragt).toEqual(["a", "b"]);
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
            const zweiter = vi.fn(() => false);
            window.beiAbmeldung(() => true);
            window.beiAbmeldung(zweiter);
            expect(window.abgemeldetGehen()).toBe(false);
            expect(zweiter).toHaveBeenCalled();
            // No mark: the page stays, and a later sign-in must not say it had expired.
            expect(window.abmeldungAbholen()).toBe(false);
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
            let meldung = document.querySelector("[data-meldungen] .alert");
            expect(meldung.textContent).toBe("Gespeichert");
            expect(meldung.classList.contains("alert-success")).toBe(true);
            expect(meldung.hasAttribute("data-vergaenglich")).toBe(true);

            window.meldungZeigen("<b>Achtung</b>");
            meldung = document.querySelector("[data-meldungen] .alert");
            expect(meldung.textContent).toBe("<b>Achtung</b>");
            expect(meldung.classList.contains("alert-warning")).toBe(true);
            expect(meldung.hasAttribute("data-vergaenglich")).toBe(false);
            expect(document.querySelectorAll("[data-meldungen] .alert")).toHaveLength(1);
        });
    });
});
