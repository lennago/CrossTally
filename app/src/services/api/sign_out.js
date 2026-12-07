/**
 * Signing out: here at once, on the server once it hears it.
 *
 * A sign-out the server did not hear stays owed ('SIGN_OUT_OWED'), and the
 * next start settles it before it takes anything over ('fromSession' in
 * 'sign_in.js'). The note names the refresh token by its id, never the token.
 */

import { fromBase64url } from "../passkey.js";
import { SIGN_OUT_OWED, clearAll, currentMark, forget, remember, remembered } from "../storage.js";
import { ApiError, SignedOutMeanwhile, call, guarded } from "./transport.js";

/**
 * The CSRF value from the cookie Django set on the website.
 *
 * Of two cookies of that name Django checks the last one, and so do the
 * website's scripts ('csrfMarke' in 'static/js/shared.js'). A second one can
 * come from a site on a parent domain. With the first one the server refuses
 * the takeover, and an app with its sign-in from the website signs itself
 * out.
 */
export function csrfValue() {
    const found = [...document.cookie.matchAll(/(?:^|;\s*)csrftoken=([^;]*)/g)].at(-1);
    return found ? decodeURIComponent(found[1]) : "";
}

/**
 * Sign out: here at once, and where possible on the website too.
 *
 * The storage goes first, before the server is asked, and 'cleared' runs
 * then: the interface lets go of the account too. Whoever takes the device
 * right after the tap finds nothing of it, however long a poor connection
 * keeps the request on its way.
 *
 * If the session remained, the app would fetch a token again at once on
 * the next start via 'fromSession'. The sign-out would have no effect. So
 * it stays owed until the server hears it, noted in the step that clears
 * the storage ('SIGN_OUT_OWED'), and the next start settles a note still
 * there first.
 *
 * 'withSession' false follows a sign-out on the website ('fromSession'):
 * that session is gone, and the one there by now may be someone else's.
 * It is not touched. Only the token goes, by its id alone ('blockToken'),
 * so it does not stay valid until it runs out.
 */
export async function signOut(withSession = true, cleared = () => {}) {
    // What the server needs, read in the step that clears: no request of
    // another account comes in between.
    /** @type {{ access?: string, refresh?: string, owed?: false | OwedNote }} */
    const held = {};
    await clearAll({
        signOutOwed: async () => {
            held.access = await remembered("access_token");
            held.refresh = await remembered("refresh_token");
            held.owed = owedNote(held.refresh, withSession);
            return held.owed;
        },
    });
    cleared();
    const owed = held.owed;
    if (!owed) return;
    const taken = currentMark();
    const heard = withSession
        ? await signOutThere({ ...held, owed }, taken)
        : await blockToken(taken, owed.jti);
    if (heard) await settleSignOut(taken);
}

/** @typedef {{ jti: string | null, csrf: string }} OwedNote */

/**
 * What the next start needs to settle a sign-out the server did not hear ('fromSession').
 *
 * Not the refresh token: on a shared phone it would stay behind as a
 * sign-in. Its id ('jti') names it to the server, which blocks it. The CSRF
 * value tells whether someone signed in on the website since: a session
 * ends only while the value is still the noted one. Empty, there was no
 * session, or none this sign-out may touch ('withSession'), and no start
 * ends one for it. 'false' where nothing is owed: without the session there
 * is only the token to name.
 *
 * @returns {false | OwedNote}
 */
function owedNote(refreshToken, withSession) {
    const jti = tokenId(refreshToken);
    if (!withSession) return jti ? { jti, csrf: "" } : false;
    return { jti, csrf: csrfValue() };
}

/** The owed sign-out as noted, or null. One from before 10/2026 is 'true': it ends the session. */
export function owedSignOut(noted) {
    if (!noted) return null;
    return { jti: noted.jti ?? null, csrf: noted.csrf ?? null };
}

/** The id in a refresh token's payload, unchecked: the server checks. Null for anything else. */
function tokenId(token) {
    try {
        const payload = JSON.parse(new TextDecoder().decode(fromBase64url(token.split(".")[1])));
        return typeof payload?.jti === "string" ? payload.jti : null;
    } catch {
        return null;
    }
}

/**
 * The server blocks the refresh token and ends the website's session. 'true' once it has.
 *
 * With the pair read before the storage went ('signOut'), held only here.
 * Without network the token stays valid until the next start settles it.
 * Locally it is gone nonetheless, because nobody here should see the
 * other's numbers.
 *
 * An access token that expired is renewed for this one request, and the
 * fresh pair is never stored. The renewal blocks the refresh token the note
 * names, so the fresh one is owed from then on. A sign-in the server no
 * longer knows ends nothing with its token, and the server refuses the call
 * before it could end the session. So once more without the token: then the
 * session alone signs out.
 */
/** @param {{ access?: string, refresh?: string, owed: object }} pair */
async function signOutThere({ access, refresh, owed }, taken) {
    if (access) {
        const told = await tellSignOut(access, refresh, taken);
        if (told !== EXPIRED) return told;
    }
    if (refresh) {
        let fresh;
        try {
            const body = JSON.stringify({ refresh });
            fresh = await call("/token/erneuern/", { method: "POST", body }, false, taken);
        } catch (error) {
            // Refused: the token is dead already. Anything else stays owed.
            if (!(error instanceof ApiError) || error.status !== 401) return false;
            fresh = null;
        }
        if (fresh) {
            const renewed = fresh.refresh ?? refresh;
            await noteOwed(taken, { ...owed, jti: tokenId(renewed) });
            const told = await tellSignOut(fresh.access, renewed, taken);
            if (told !== EXPIRED) return told;
        }
    }
    return await endSession(taken);
}

//: What the server says to a sign-out with a token it no longer takes (401).
const EXPIRED = "expired";

/** The sign-out with this pair: 'true' once heard, 'EXPIRED' on a 401, 'false' otherwise. */
async function tellSignOut(access, refresh, taken) {
    try {
        await call(
            "/abmelden/",
            {
                method: "POST",
                headers: { Authorization: `Bearer ${access}`, "X-CSRFToken": csrfValue() },
                body: JSON.stringify({ refresh }),
            },
            false,
            taken,
        );
        return true;
    } catch (error) {
        return error instanceof ApiError && error.isSignedOut ? EXPIRED : false;
    }
}

/** Another token is owed from now on ('signOutThere'). */
async function noteOwed(taken, note) {
    await quietly(taken, () => remember(SIGN_OUT_OWED, note));
}

/**
 * Settles a sign-out the server did not hear ('signOut'). 'true' once nothing is owed any more.
 *
 * The token first, by its id at its own door ('blockToken'): the server
 * blocks it whoever's session there is, or none. Through the session it
 * would block it only for the session's account, and after someone else
 * signed in on the website the token would stay valid. Then the session ends, unless someone signed in since: then
 * it is theirs. Settled only once both are done. Without network, or with a
 * server that fails, it waits for the next start. A note from before
 * 10/2026 names no token, and without a cookie it waits for a session, as
 * it did.
 */
export async function settleOwed(taken, owed, csrf, signedInSince) {
    if (owed.jti && !(await blockToken(taken, owed.jti))) return false;
    if (csrf) {
        if (!signedInSince && !(await endSession(taken))) return false;
    } else if (!owed.jti) {
        return false;
    }
    await settleSignOut(taken);
    return true;
}

/**
 * Ends the website's session in this browser, by the session alone and without a token.
 *
 * 'true' once nothing is left to end: the server ended it, or 401 says
 * there is no session, 403 that this browser cannot use it (its CSRF value
 * does not fit). Then 'fromSession' could not take it over either. 'false'
 * without network, or with a server that fails: it stays owed.
 */
async function endSession(taken) {
    try {
        await call(
            "/abmelden/",
            { method: "POST", headers: { "X-CSRFToken": csrfValue() }, body: "{}" },
            false,
            taken,
        );
        return true;
    } catch (error) {
        return error instanceof ApiError && (error.status === 401 || error.status === 403);
    }
}

/**
 * Names a refresh token the app no longer holds to the server, by its id alone.
 *
 * For every owed sign-out ('settleOwed') and for one that follows the
 * website's ('signOut'): the server takes the id without any sign-in and
 * blocks the token, whoever's session there is. The browser's cookies stay
 * home ('omit'): a session would only ask for its CSRF value.
 * 'true' once the server took it (204), or refused it for good (400: the
 * id is malformed and never will be good). Without network, or with a
 * server that fails, it stays owed.
 */
async function blockToken(taken, jti) {
    try {
        await call(
            "/abmelden/nachgeholt/",
            { method: "POST", credentials: "omit", body: JSON.stringify({ jti }) },
            false,
            taken,
        );
        return true;
    } catch (error) {
        return error instanceof ApiError && error.status === 400;
    }
}

/** Nothing owed any more. */
async function settleSignOut(taken) {
    await quietly(taken, () => forget(SIGN_OUT_OWED));
}

/** A guarded step that keeps quiet where another window cleared meanwhile: it has decided. */
async function quietly(taken, change) {
    try {
        await guarded(taken, change);
    } catch (error) {
        if (!(error instanceof SignedOutMeanwhile)) throw error;
    }
}
