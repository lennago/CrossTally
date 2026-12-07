/**
 * The wire to the API, passed on from one place.
 *
 * The parts live in 'api/', one module per task: the request and its guard
 * ('transport.js'), the token and its renewal ('tokens.js'), signing in
 * ('sign_in.js'), signing out with what stays owed ('sign_out.js'), and what
 * the account changes ('account.js'). They import one another in one
 * direction only.
 *
 * The API speaks German: its paths ('/ich/', '/inventuren/') and the fields
 * of its rows keep their names here. Everything the app names itself is
 * English.
 */

export { ApiError, SignedOutMeanwhile, guarded, thisWindow } from "./api/transport.js";
export { get, isSignedIn, remove, request, send } from "./api/tokens.js";
export { ForeignEntries, fromSession, signIn, signInWithPasskey } from "./api/sign_in.js";
export { signOut } from "./api/sign_out.js";
export {
    NotConfirmed,
    changeEmail,
    changePassword,
    confirmWithPasskey,
    confirmationHolds,
    createPasskey,
    displayName,
    fetchMe,
    passkeys,
    removePasskey,
} from "./api/account.js";
