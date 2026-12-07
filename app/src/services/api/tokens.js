/**
 * Requests with the token, and its renewal.
 *
 * Signed in is via JWT: an access token for an hour, a refresh token for two
 * weeks. A request that meets a 401 renews once and tries again.
 */

import { forget, remember, remembered, currentMark } from "../storage.js";
import { ApiError, call, guarded, rememberedAt } from "./transport.js";

/**
 * The sign-in could not be renewed this time, and it still holds.
 *
 * The server took no decision on the token: too many requests (429), or a
 * request it did not take as sent (400). The tokens stay ('refreshOnce'),
 * and what wanted the renewal waits like a request without network: no job
 * counts as refused for it.
 */
class NotRenewed extends ApiError {
    get isTemporary() {
        return true;
    }
}

/**
 * Like 'call', but with an attempt at refreshing the access token.
 *
 * The access token lives an hour, the refresh token two weeks. Whoever
 * opens the app again the next morning should still not have to sign in anew.
 *
 * The attempt after refreshing belongs to the same storage as the first.
 * Until 10/2026 it took the storage of the moment, and a job of the account
 * of before went out with the token of the next one.
 *
 * A request that names the refresh token in its body passes 'options' as a
 * function of it. They are built anew for every attempt: the refresh swaps
 * the token and blocks the old one. Built once, the attempt after it named
 * the blocked one, and the new one stayed valid (until 10/2026).
 */
export async function request(path, options = {}, taken = currentMark()) {
    try {
        return await call(path, await optionsNow(options, taken), true, taken);
    } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 401) throw error;
        if (!(await refresh(taken))) throw error;
        return await call(path, await optionsNow(options, taken), true, taken);
    }
}

/** The options of a request, built with the refresh token the storage of 'taken' holds now. */
async function optionsNow(options, taken) {
    if (typeof options !== "function") return options;
    return options(await rememberedAt(taken, "refresh_token"));
}

export function get(path, taken = currentMark()) {
    return request(path, {}, taken);
}

export function send(path, payload, method = "POST", taken = currentMark()) {
    return request(path, { method, body: JSON.stringify(payload) }, taken);
}

export function remove(path, taken = currentMark()) {
    return request(path, { method: "DELETE" }, taken);
}

/** The pair of a sign-in and who signed in. Inside a guarded step. */
export async function storePair(data, me) {
    await remember("access_token", data.access);
    await remember("refresh_token", data.refresh);
    await remember("me", me);
    await forget("from_session");
}

/**
 * The token pair as the server sends it, into the storage of 'taken'.
 *
 * For a pair that comes with another answer of the same account. A sign-in
 * stores its pair together with who signed in ('adopt').
 */
export async function storeTokens(data, taken) {
    await guarded(taken, async () => {
        await remember("access_token", data.access);
        await remember("refresh_token", data.refresh);
    });
}

/** Both tokens out of the storage: the sign-in is over. Inside a guarded step. */
async function dropTokens() {
    await forget("access_token");
    await forget("refresh_token");
}

//: The running refresh and the storage it belongs to. Two requests that get
//: a 401 at once share one attempt: the server swaps the refresh token every
//: time, the second would come with the one just blocked and throw away the
//: fresh pair. A request of another storage starts its own.
let refreshing = null;

function refresh(taken) {
    if (refreshing?.taken !== taken) {
        const running = { taken, done: null };
        running.done = refreshOnce(taken).finally(() => {
            if (refreshing === running) refreshing = null;
        });
        refreshing = running;
    }
    return refreshing.done;
}

/**
 * 'true': there is a new access token. 'false': the server refused the
 * token (401), and the tokens are gone. The app then leads to the login form.
 *
 * Only that refusal ends the sign-in. No network, a server that fails, a
 * proxy that restarts (502, 503), too many requests (429) or a request the
 * server did not take as sent (400) are no verdict on the token. It stays,
 * and the error counts as "again later" ('isTemporary'). Until 10/2026 every
 * answer but a success dropped the tokens, a 500 too, after a phone had once
 * stayed "offline" behind an error page of the refresh. The server answers
 * that case with 401 since ('TokenErneuernView'). Dropped on a passing error,
 * the requests after it went out without a token, and the website's session
 * answered them.
 *
 * The new pair is written only into the storage the refresh belongs to.
 * Until 10/2026 a refresh in a second window that answered after a sign-out
 * here wrote the previous account's pair back, and the next start was
 * signed in as that account.
 */
async function refreshOnce(taken) {
    const token = await rememberedAt(taken, "refresh_token");
    if (!token) return false;
    try {
        const data = await call(
            "/token/erneuern/",
            { method: "POST", body: JSON.stringify({ refresh: token }) },
            false,
            taken,
        );
        await guarded(taken, async () => {
            await remember("access_token", data.access);
            // The server swaps the refresh token every time and puts the old
            // one on the blocklist. So the new one has to come along.
            if (data.refresh) await remember("refresh_token", data.refresh);
        });
        return true;
    } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 401) throw againLater(error);
        // Fresh tokens have arrived in the meantime, from a new password or
        // a new sign-in. The rejection was meant for the old one, and
        // clearing would throw away the new ones.
        return await guarded(taken, async () => {
            const current = await remembered("refresh_token");
            if (current && current !== token) return true;
            await dropTokens();
            return false;
        });
    }
}

/** What a failed renewal says to the request that wanted it: always "again later". */
function againLater(error) {
    if (!(error instanceof ApiError) || error.isTemporary) return error;
    return new NotRenewed(error.status, error.data);
}

export async function isSignedIn() {
    return Boolean(await remembered("refresh_token"));
}
