/**
 * How much colour a difference carries in the check list.
 *
 * The same choice as in the account menu of the website, and it hangs **on
 * the account** as well: colour vision is personal, and red and green are
 * not distinct for everyone. Until 12/2026 only the website knew it, from
 * the time when the app showed no differences.
 *
 * The choice stands as 'data-colors' on the '<html>', the rules for it in
 * 'Review.svelte'. The rows keep their classes: what computes the difference
 * should not ask who is looking.
 */

import { accountSetting } from "./account_setting.svelte.js";

export const COLORS = [
    { value: "alle", key: "colors.all" },
    { value: "abweichungen", key: "colors.deviating" },
    { value: "aus", key: "colors.off" },
];

const setting = accountSetting({
    key: "colors",
    field: "differenzfarben",
    fallback: "alle",
    isValid: (choice) => COLORS.some((entry) => entry.value === choice),
    applied(choice) {
        document.documentElement.dataset.colors = choice;
    },
});

export const colors = setting.state;
/** Sets the colours and remembers them in the browser. It does not go to the account. */
export const apply = setting.apply;
/** Adopts what is on the account, unless an own choice still waits. */
export const fromAccount = setting.fromAccount;
/** The choice in the menu: apply at once, then to the account. */
export const choose = setting.choose;
/** Send out next time what was chosen without network. */
export const submitPending = setting.submitPending;
