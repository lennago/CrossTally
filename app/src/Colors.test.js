/**
 * The colours of the difference: a choice of the account, in the app too.
 *
 * What the frame does without network and with a waiting choice says
 * 'Theme.test.js'. Here stands that this choice hangs in it.
 */
import { beforeEach, expect, it } from "vitest";

import { apply, choose, colors, fromAccount } from "./services/colors.svelte.js";
import { remember } from "./services/storage.js";
import { clearStorage, responds } from "./test_support.js";

beforeEach(async () => {
    localStorage.clear();
    await clearStorage();
    apply("alle");
});

it("takes the choice from the account and puts it on the page", () => {
    fromAccount({ id: 7, differenzfarben: "aus" });

    expect(colors.choice).toBe("aus");
    expect(document.documentElement.dataset.colors).toBe("aus");
    expect(localStorage.getItem("colors")).toBe("aus");
});

it("keeps what it has when an older server names no colours", () => {
    apply("abweichungen");
    fromAccount({ id: 7 });
    expect(colors.choice).toBe("abweichungen");
});

it("writes a choice to the account", async () => {
    await remember("access_token", "a");
    const network = responds({ id: 7, differenzfarben: "abweichungen" });
    globalThis.fetch = network;

    await choose("abweichungen");

    const [address, options] = network.mock.calls[0];
    expect(address).toBe("/api/v1/ich/");
    expect(options.method).toBe("PATCH");
    expect(JSON.parse(options.body)).toEqual({ differenzfarben: "abweichungen" });
});
