/**
 * The way to a new version: noticed, offered, and loaded only on a tap.
 *
 * The PWA plugin's module ('virtual:pwa-register') exists only in the build.
 * Here it is replaced, with the calls it promises: 'registerSW' takes the
 * callbacks and gives back the function that loads the new version. If an
 * update of the plugin changed that, the notice would vanish without a word,
 * and the devices would stay on the old version.
 */

import { afterEach, beforeEach, expect, it, vi } from "vitest";

const plugin = vi.hoisted(() => ({ options: null, update: null }));

vi.mock("virtual:pwa-register", () => ({
    registerSW(options) {
        plugin.options = options;
        plugin.update = vi.fn();
        return plugin.update;
    },
}));

const { newVersion } = await import("./version.svelte.js");

beforeEach(() => {
    vi.useFakeTimers();
    Object.defineProperty(navigator, "serviceWorker", { value: {}, configurable: true });
    plugin.options = null;
    plugin.update = null;
    newVersion.ready = false;
});

afterEach(() => {
    vi.useRealTimers();
    delete navigator.serviceWorker;
});

it("offers a new version and loads it only on a tap", async () => {
    await newVersion.register();
    expect(plugin.options.immediate).toBe(true);
    expect(newVersion.ready).toBe(false);

    // Waiting is no reload: the person may be typing a draft right now.
    plugin.options.onNeedRefresh();
    expect(newVersion.ready).toBe(true);
    expect(plugin.update).not.toHaveBeenCalled();

    newVersion.apply();
    expect(newVersion.ready).toBe(false);
    expect(plugin.update).toHaveBeenCalledWith(true);
});

it("checks every hour and whenever the app comes back", async () => {
    await newVersion.register();
    const registration = { update: vi.fn(() => Promise.resolve()) };
    plugin.options.onRegisteredSW("/sw.js", registration);

    vi.advanceTimersByTime(60 * 60 * 1000);
    expect(registration.update).toHaveBeenCalledTimes(1);

    const visibility = vi.spyOn(document, "visibilityState", "get");
    visibility.mockReturnValue("hidden");
    document.dispatchEvent(new Event("visibilitychange"));
    expect(registration.update).toHaveBeenCalledTimes(1);
    visibility.mockReturnValue("visible");
    document.dispatchEvent(new Event("visibilitychange"));
    expect(registration.update).toHaveBeenCalledTimes(2);
    visibility.mockRestore();
});

it("checks nothing where the service worker did not register", async () => {
    await newVersion.register();
    // The plugin names no registration where the browser refused it.
    expect(() => plugin.options.onRegisteredSW("/sw.js", undefined)).not.toThrow();
});

it("registers nothing where the browser has no service worker", async () => {
    delete navigator.serviceWorker;
    await newVersion.register();
    expect(plugin.options).toBeNull();
});
