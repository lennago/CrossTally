/**
 * Signing in: with a password, with a passkey, or by taking over the website's sign-in.
 *
 * Whose the storage is, is decided before the new pair goes in ('adopt'):
 * another account's unsent numbers neither go out under the new name nor
 * vanish without a question.
 */

import { credentialToJSON, getCredential } from "../passkey.js";
import {
    SIGN_OUT_OWED,
    clearAll,
    currentMark,
    remember,
    remembered,
    unsavedCount,
    unsentCount,
} from "../storage.js";
import { call, guarded } from "./transport.js";
import { storePair } from "./tokens.js";
import { csrfValue, owedSignOut, settleOwed, signOut } from "./sign_out.js";

/**
 * Unsent things of another account still lie on the device.
 *
 * A switch clears the storage, and the numbers would be gone. Sending them
 * out under the new account would not work either, because someone else
 * counted. So ask first. 'count' and 'who' tell the login form what to name,
 * 'unsaved' the forms the app left behind ('unsavedCount').
 */
export class ForeignEntries extends Error {
    constructor(count, who, unsaved = 0) {
        super("Ungesendete Eingaben eines anderen Kontos");
        this.count = count;
        this.who = who;
        this.unsaved = unsaved;
    }
}

/**
 * Sign in with user name and password.
 *
 * If the account changes in the process, the app clears its storage. If
 * something from the previous account still waits in it, it aborts with
 * 'ForeignEntries' instead and leaves everything as it was, its tokens too.
 * Only with 'discard' does it go on nonetheless.
 */
export async function signIn(username, password, { discard = false } = {}) {
    const taken = currentMark();
    const data = await call(
        "/token/",
        {
            method: "POST",
            body: JSON.stringify({ username, password }),
        },
        false,
        taken,
    );
    // Who signed in, asked with the new token in hand and not from the
    // storage: until the switch is decided, the storage holds the previous
    // account's state, and its unsent numbers must not go out under the new
    // name. Until 10/2026 the new pair lay there during this answer, and a
    // sync in another window sent them.
    const me = await call(
        "/ich/",
        { headers: { Authorization: `Bearer ${data.access}` } },
        false,
        taken,
    );
    return await adopt(data, me, discard, taken);
}

/**
 * Sign in with a passkey, without a user name.
 *
 * Two steps: the server's question, the device's signature. The browser
 * does the asking (face, finger, PIN) and throws if the person cancels or
 * the device has no key for this address. The server answers with the
 * token pair and who it is, like the website's sign-in does. The rest is
 * the same as with a password, the question about a switched account too.
 *
 * For Django the call is anonymous. A refusal comes in the app's language
 * all the same: 'call' sends it in the header, as with every request. Until
 * 10/2026 it also stood in the address, and a call without it asked in German.
 */
export async function signInWithPasskey({ discard = false } = {}) {
    const taken = currentMark();
    const step = await call(
        "/passkey/anmelden/optionen/",
        { method: "POST", body: "{}" },
        false,
        taken,
    );
    const credential = await getCredential(step.options);
    const data = await call(
        "/passkey/anmelden/",
        {
            method: "POST",
            body: JSON.stringify({
                credential: credentialToJSON(credential),
                challenge: step.challenge,
            }),
        },
        false,
        taken,
    );
    return await adopt(data, data.ich, discard, taken);
}

/**
 * The new sign-in takes over, unless someone else's numbers still wait.
 *
 * Another account does not see the previous one's state and must certainly
 * not send it on as its own. With unsent things, or a form the app left
 * behind unsaved, it aborts with 'ForeignEntries' and leaves the storage as
 * it was, unless 'discard' says to go on. After a switch the storage is a
 * new one, and so is the mark.
 *
 * Decided before anything of the new sign-in is stored: its pair goes in
 * with 'me', in one step, after the clearing. Stored first, it lay next to
 * the previous account's numbers until the decision (until 10/2026).
 *
 * Whose the storage is, is read in the guarded step that decides, and the
 * pair of the same account goes in with it. Read before the sign-in's
 * requests, a second window could sign in another account meanwhile and
 * count. Until 10/2026 the decision then saw nobody, and the pair went in
 * next to that account's numbers.
 */
async function adopt(data, me, discard, taken) {
    const switching = await guarded(taken, async () => {
        const before = await remembered("me");
        if (!before || before.id === me.id) {
            await storePair(data, me);
            return false;
        }
        const pending = await unsentCount();
        const unsaved = await unsavedCount();
        if ((pending || unsaved) && !discard) throw new ForeignEntries(pending, before, unsaved);
        return true;
    });
    if (switching) {
        await clearAll();
        await guarded(currentMark(), () => storePair(data, me));
    }
    return me;
}

/**
 * Take over the website's sign-in if there is one.
 *
 * Otherwise whoever has the web interface open and opens the app next to it
 * types the same password. Runs on every start. In the process a **switch**
 * also stands out: if someone else signs in on the website, the local state
 * no longer belongs to the account that sees it and has to go.
 *
 * Returns who is signed in now, or null if there is no session, or if a
 * sign-out owed to it ended it just now or still waits. No network changes
 * nothing: whoever has a token keeps counting offline.
 *
 * If unsent things still wait here, it stays with the previous account: the
 * switch would otherwise delete numbers without anyone being asked. They go
 * out under the account that counted them. Whoever wants to switch signs out
 * in the app and is asked there.
 *
 * A form the app left behind unsaved keeps nobody signed in. It holds no
 * number yet, no sync ever empties it, and it goes with the storage it
 * belongs to. Until 10/2026 it kept the previous account signed in, the
 * website's sign-out too: on a shared tablet the next person worked as that
 * account, saw its inventories and counted under its name.
 */
export async function fromSession() {
    const csrf = csrfValue();
    const taken = currentMark();
    // A sign-out here that never reached the server left the website's
    // session behind ('signOut'), and its refresh token valid. Taken over,
    // the session signed the same account in again without anyone asking,
    // on a shared phone as the next person's (until 10/2026). So the token
    // goes and the session ends first, and this start takes nothing over.
    // Whoever signed in on the website since keeps their session: Django
    // swaps the CSRF value with every sign-in. Until 10/2026 it ended too.
    const owed = owedSignOut(await remembered(SIGN_OUT_OWED));
    if (owed) {
        const signedInSince = Boolean(csrf) && owed.csrf !== null && owed.csrf !== csrf;
        if (!(await settleOwed(taken, owed, csrf, signedInSince))) return null;
        if (!signedInSince) return null;
    }
    // Without the CSRF cookie there is no session either, because Django
    // sets both together. Then do not even ask, the answer would be 403 anyway.
    if (!csrf) return null;
    const before = await remembered("me");
    let data;
    try {
        data = await call(
            "/token/aus-sitzung/",
            { method: "POST", headers: { "X-CSRFToken": csrf }, body: "{}" },
            false,
            taken,
        );
    } catch (error) {
        // 401/403 means: no session. If the app fetched its token from there,
        // signing out on the website is one here too. A self-signed-in token,
        // by contrast, stays. Likewise as long as something still waits here:
        // signing out would clear the storage, and the numbers would be gone.
        // They go out as long as the token still applies, after that after the
        // next sign-in. On this path the website's session is not touched:
        // the one there by now may be someone else's ('signOut' without it).
        if (error.status === 401 || error.status === 403) {
            const fromThere = before && (await remembered("from_session"));
            if (fromThere && (await unsentCount()) === 0) await signOut(false);
        }
        return null;
    }
    let now = taken;
    if (before && before.id !== data.ich.id) {
        if ((await unsentCount()) > 0) return null;
        await clearAll();
        now = currentMark();
    }
    await guarded(now, async () => {
        await remember("access_token", data.access);
        await remember("refresh_token", data.refresh);
        await remember("me", data.ich);
        await remember("from_session", true);
    });
    return data.ich;
}
