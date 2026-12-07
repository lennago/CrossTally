/**
 * Runs a script of the website ('server/static/js/') in jsdom, as a page would.
 *
 * The website's scripts are classic ones, not modules: they hang their helpers
 * on 'window' and read their texts from their own tag ('document.currentScript').
 * So each one is read as text and run in the global scope, with a tag of its
 * own standing in as the current script. Its texts are that tag's data
 * attributes, as the template would set them.
 *
 * What a script hangs on 'document' and 'window' would stay there after the
 * case, and the next case would hear it twice. So every listener is noted and
 * removed after the case, together with the page.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";

import { afterEach, vi } from "vitest";

const SERVER = join(import.meta.dirname, "..", "..", "server");
const FOLDER = join(SERVER, "static", "js");

const listeners = [];
for (const target of [document, window]) {
    const add = target.addEventListener.bind(target);
    target.addEventListener = (type, listener, options) => {
        listeners.push([target, type, listener, options]);
        add(type, listener, options);
    };
}

// jsdom knows no 'CSS.escape'. The scripts only escape names and numbers.
globalThis.CSS ??= { escape: (text) => String(text).replace(/["\\]/g, "\\$&") };

afterEach(() => {
    for (const [target, type, listener, options] of listeners.splice(0))
        target.removeEventListener(type, listener, options);
    document.body.innerHTML = "";
    window.sessionStorage.clear();
    vi.useRealTimers();
});

/** Run 'server/static/js/<name>.js', with 'texts' as the data attributes of its tag. */
export function runScript(name, texts = {}) {
    const source = readFileSync(join(FOLDER, `${name}.js`), "utf-8");
    const tag = document.createElement("script");
    Object.assign(tag.dataset, texts);
    Object.defineProperty(document, "currentScript", { configurable: true, get: () => tag });
    try {
        new Function(source)();
    } finally {
        delete document.currentScript;
    }
}

/** A page as the server answers a request in the background. */
export function page(html, { status = 200, url = window.location.href } = {}) {
    return {
        ok: status >= 200 && status < 300,
        status,
        url,
        text: () => Promise.resolve(`<!doctype html><html><body>${html}</body></html>`),
        json: () => Promise.resolve(JSON.parse(html)),
    };
}

/** 'fetch' answering with these answers in turn, the last one for every request after it. */
export function serve(...answers) {
    const spy = vi.fn(() => Promise.resolve(answers.length > 1 ? answers.shift() : answers[0]));
    globalThis.fetch = spy;
    return spy;
}

/**
 * The template of a message as 'base.html' holds it for the scripts, unrendered.
 *
 * Taken from the template itself, so the case sees the markup the page has.
 * Its '{% translate %}' stays as text, which does no harm here.
 */
export function messageTemplate() {
    const base = readFileSync(join(SERVER, "templates", "base.html"), "utf-8");
    return base.match(/<template data-meldungsvorlage>[\s\S]*?<\/template>/)?.[0] ?? "";
}
