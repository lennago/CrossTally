/**
 * What the account changes from the app: password, address, passkeys.
 *
 * Never queued: whoever changes them wants to know at once whether it
 * worked, and a password does not belong in the storage.
 */

import { createCredential, credentialToJSON, getCredential } from "../passkey.js";
import { currentMark, remember } from "../storage.js";
import { guarded } from "./transport.js";
import { get, request, send, storeTokens } from "./tokens.js";

/** The passkeys of the account, as the server lists them. */
export function passkeys() {
    return get("/passkey/");
}

/**
 * The confirmation with a passkey came to nothing, refused by the device or by the server.
 *
 * What was thrown stands in 'cause'. The forms tell it from a refusal of
 * their own: the device's refusal means here what it means at the sign-in,
 * and so does the server's sentence, which is meant for the person.
 */
export class NotConfirmed extends Error {
    constructor(cause) {
        super("Mit dem Passkey nicht bestätigt");
        this.cause = cause;
    }
}

//: How long the server takes a passkey's confirmation: two minutes, less
//: a little for the request that still has to arrive. Older, the form asks
//: for a new one instead of sending one the server would refuse.
const CONFIRMATION_HOLDS = 110_000;

/**
 * Whoever holds the device shows that the account is theirs, for an account without a password.
 *
 * A token does not say who holds the device, so a new key and a new address
 * want the password. An account without one confirms with one of its
 * passkeys instead, in the two steps of signing in: the server's question,
 * the device's signature. Back comes the server's confirmation ('token'),
 * and until when it holds ('until'). Asked nothing, whoever found the app
 * open could add a key of their own or move the address to a mailbox of
 * their own.
 */
export async function confirmWithPasskey(taken = currentMark()) {
    try {
        const step = await send("/passkey/bestaetigen/optionen/", {}, "POST", taken);
        const credential = await getCredential(step.options);
        const answer = await send(
            "/passkey/bestaetigen/",
            { credential: credentialToJSON(credential), challenge: step.challenge },
            "POST",
            taken,
        );
        return { token: answer.bestaetigung, until: Date.now() + CONFIRMATION_HOLDS };
    } catch (cause) {
        throw new NotConfirmed(cause);
    }
}

/** Whether a confirmation from 'confirmWithPasskey' still holds. */
export function confirmationHolds(confirmation) {
    return Boolean(confirmation) && Date.now() < confirmation.until;
}

/**
 * What proves the person: the password, or a passkey's confirmation.
 *
 * @typedef {{ password?: string, confirmation?: { token: string, until: number } | null }} Proof
 */

/**
 * The password, or for an account without one ('password' undefined) the
 * passkey's confirmation the form holds already.
 *
 * @param {Proof} proof
 */
function proofOf({ password, confirmation }) {
    if (password !== undefined) return { passwort: password };
    return { bestaetigung: confirmation?.token };
}

/** Like 'proofOf', with a confirmation asked for now: the form has none. */
async function freshProof(password, taken) {
    if (password !== undefined) return proofOf({ password });
    return proofOf({ confirmation: await confirmWithPasskey(taken) });
}

/**
 * A new passkey for this device, named by the person or by its provider.
 *
 * Needs network, like the password: the device's half arises here and now,
 * and the server has to learn the public half at once. The account's
 * password goes with the question, before the device's dialog: without the
 * right one the server asks nothing, and the device is not asked either. An
 * account without a password sends a passkey's confirmation instead, from
 * 'confirmWithPasskey' on a tap of its own. On the same tap as the new key,
 * the device would be asked twice, and Safari on the iPhone may refuse the
 * second question.
 *
 * @param {Proof} [proof]
 */
export async function createPasskey(name, proof = {}) {
    const taken = currentMark();
    const step = await send("/passkey/anlegen/optionen/", proofOf(proof), "POST", taken);
    const credential = await createCredential(step.options);
    return await send(
        "/passkey/anlegen/",
        {
            credential: credentialToJSON(credential),
            challenge: step.challenge,
            name,
        },
        "POST",
        taken,
    );
}

/**
 * Removes a key of the account, and this device stays signed in.
 *
 * Against the account's password, as a new key: removing signs the account
 * out everywhere else ('accounts/sign_out.py' on the server), and whoever
 * only has the device in their hand should do neither. An account without
 * a password ('password' undefined) sends a passkey's confirmation instead,
 * from 'confirmWithPasskey' on a tap of its own.
 *
 * The device names its own refresh token, the one of the moment
 * ('request'), and the server spares it and this session: the device keeps
 * its pair, and the answer is empty. A token the server does not know
 * removes nothing, and its sentence asks to sign in anew. The dialog shows
 * it. Not through 'remove': that sends no body.
 *
 * A server from before 10/2026 ignores the token and the password, signs
 * this device out too and sends it a fresh pair instead, as after a new
 * password. Stored, the device stays signed in there as well.
 *
 * @param {Proof} [proof]
 */
export async function removePasskey(id, proof = {}) {
    const taken = currentMark();
    const sent = proofOf(proof);
    const data = await request(
        `/passkey/${id}/`,
        (refreshToken) => ({
            method: "DELETE",
            body: JSON.stringify({ refresh: refreshToken, ...sent }),
        }),
        taken,
    );
    if (data?.access) await storeTokens(data, taken);
    return data;
}

/**
 * Change the password and stay signed in on this device.
 *
 * A new password ends every sign-in made with the old one, the one of this
 * device too. The server therefore sends a fresh token pair along, and what
 * waits in the queue goes out with it.
 *
 * Never queued for later: a password does not belong in the storage, and
 * whoever changes it wants to know at once whether it worked.
 */
export async function changePassword(oldPassword, newPassword) {
    const taken = currentMark();
    const data = await send(
        "/passwort/",
        {
            altes_passwort: oldPassword,
            neues_passwort: newPassword,
        },
        "POST",
        taken,
    );
    await storeTokens(data, taken);
}

/**
 * Who is signed in, fresh from the server, and remembered for the storage it came for.
 *
 * Remembered after a sign-out, the next start named the account of before.
 */
export async function fetchMe() {
    const taken = currentMark();
    const fresh = await get("/ich/", taken);
    await guarded(taken, () => remember("me", fresh));
    return fresh;
}

/**
 * A new e-mail address, given against the password.
 *
 * An account without a password ('password' undefined) confirms with a
 * passkey before the address goes out ('confirmWithPasskey'). With a mail
 * server the address applies only once the person confirmed it through the
 * link in the mail. The answer says which of the two happened
 * ('bestaetigung'). Never queued: whoever changes it wants to know at once.
 */
export async function changeEmail(email, password) {
    const taken = currentMark();
    return await send("/email/", { email, ...(await freshProof(password, taken)) }, "POST", taken);
}

/** The account's name as the app shows it: the first name, else the user name, else "". */
export function displayName(who) {
    return who?.vorname || who?.benutzername || "";
}
