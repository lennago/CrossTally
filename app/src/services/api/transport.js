/**
 * The wire to the API: one request, its errors, and the guard of the storage.
 *
 * The app runs under the same origin as Django, so a relative path suffices
 * and there is no CORS. Every request and every write after an answer
 * belongs to the storage it started on ('taken', see 'storage.currentMark').
 * The token and its renewal are 'tokens.js'. This module asks for neither.
 */

import { currentMark, db, markHolds, markValue, remembered } from "../storage.js";
import { language, t } from "../language.svelte.js";

const BASE = "/api/v1";

export class ApiError extends Error {
    constructor(status, data) {
        super(`API ${status}`);
        this.status = status;
        this.data = data;
    }

    /** Whether it is worth trying again later. */
    get isTemporary() {
        return this.status === 0 || this.status >= 500 || this.isSignedOut;
    }

    /**
     * The server no longer knows the sign-in: the token has expired or is
     * blocked, or there is none left ('call'). That is no verdict on the
     * job: it waits until someone signs in anew, instead of counting as
     * rejected.
     *
     * A 403 is no such sign. A request that needs the sign-in carries its
     * token, and with one the server never asks the website's session. Its
     * 403 says that this account may not do this: only a manager decides
     * whether the target counts. Until 10/2026 a request could go out without
     * its token, and the session's "CSRF token missing" counted as a refusal.
     */
    get isSignedOut() {
        return this.status === 401;
    }

    /**
     * The inventory is not being counted right now, but will be again: it
     * was taken back into preparation. No verdict on the job either. It waits
     * on the device until the count runs again ('submit' in 'sync/queue.js').
     */
    get isOnHold() {
        return (
            this.status === 409 &&
            this.data?.konflikt === "status" &&
            this.data?.vorlaeufig === true
        );
    }
}

/**
 * Signed out or switched while this step was on its way, in this window or another one.
 *
 * What it brought, and what it would write or send, belongs to the account
 * of before. Status 0 makes it "again later" everywhere ('isTemporary'): no
 * job counts as refused for it, and nothing is noted. Its sentence can show,
 * in the form a window still had open before it loads anew, so it comes in
 * the app's language (until 10/2026 always German).
 */
export class SignedOutMeanwhile extends ApiError {
    constructor() {
        super(0, { detail: t("error.signed_out_meanwhile") });
    }
}

//: What this window does once another window cleared the storage under it:
//: it loads anew and shows what the storage holds now. Its state in memory
//: belongs to the account of before. Replaced in the tests.
export const thisWindow = { reload: () => window.location.reload() };

function signedOutMeanwhile(taken) {
    // Still this window's own mark: another window cleared, not this one.
    if (taken === currentMark()) thisWindow.reload();
    return new SignedOutMeanwhile();
}

/**
 * 'change' in one transaction, only while the storage is the one 'taken' was taken on.
 *
 * Every write that follows an answer goes this way, and every entry. The
 * check and the write are one step, so a sign-out in this window or another
 * comes before both or after both. Until 10/2026 one check after the answer
 * had to do for several writes, a refusal or a question was written without
 * any check, and the next account found the previous one's number and could
 * send it under its own name. 'change' only touches the storage: what it
 * awaits besides would end the transaction.
 */
export async function guarded(taken, change) {
    const expected = await markValue(taken);
    return await db.transaction("rw", db.tables, async () => {
        if (!(await markHolds(expected))) throw signedOutMeanwhile(taken);
        return await change();
    });
}

/** What the storage holds under 'key', read in one step with the check of 'taken'. */
export async function rememberedAt(taken, key) {
    const expected = await markValue(taken);
    return await db.transaction("r", db.state, async () => {
        if (!(await markHolds(expected))) throw signedOutMeanwhile(taken);
        return key === null ? null : await remembered(key);
    });
}

async function parse(response) {
    if (response.status === 204) return null;
    const text = await response.text();
    let data = null;
    try {
        data = text ? JSON.parse(text) : null;
    } catch (error) {
        // An error page of the server is HTML. Its status has to arrive
        // nonetheless, otherwise a 500 would look like "no network".
        if (response.ok) throw error;
    }
    if (!response.ok) throw new ApiError(response.status, data);
    return data;
}

/**
 * One request, for the storage 'taken' was taken on.
 *
 * Nothing goes out once that storage is cleared, and no answer comes back
 * from it, a refusal or a question no more than a success: it belongs to the
 * account of before ('SignedOutMeanwhile'). Until 10/2026 only a success was
 * held back. A 409 after signing out wrote its question into the cleared
 * storage, and the next account could answer it with the previous one's
 * number.
 */
export async function call(path, options = {}, withToken = true, taken = currentMark()) {
    const headers = {
        "Content-Type": "application/json",
        // For Django a call with a token is anonymous, and its messages would
        // come in the server's language. The device's language is the one the
        // account chose; the server reads the header ('SprachwahlMiddleware').
        "X-Sprache": language.choice,
        ...(options.headers ?? {}),
    };
    // The token in one read with the check: a sign-out in between sends
    // neither the token of before nor one of the next account.
    const access = await rememberedAt(taken, withToken ? "access_token" : null);
    // Meant to carry a token and none there: it stays here, as if the server
    // had refused the sign-in ('request' renews first where it can). Sent
    // without one, the browser's cookies went along, and the server answered
    // through the website's session, as whoever was signed in there, on a
    // shared computer someone else (until 10/2026).
    if (withToken && !access) throw new ApiError(401, { detail: t("error.signed_out_meanwhile") });
    if (access) headers.Authorization = `Bearer ${access}`;
    let data;
    try {
        data = await parse(await fetch(`${BASE}${path}`, { ...options, headers }));
    } catch (error) {
        await rememberedAt(taken, null);
        if (error instanceof ApiError) throw error;
        // No network, aborted, name resolution failed: status 0 means "again
        // later", not "rejected".
        throw new ApiError(0, { detail: String(error) });
    }
    await rememberedAt(taken, null);
    return data;
}
