<script>
    /**
     * The passkeys of the account, from the app.
     *
     * The counters never get to see the website, and on the phone the
     * installed app has a storage of its own: a key made in the browser
     * does not reach it. So the key for the phone arises here, in the app
     * that will use it. The list shows what the account has, and a lost
     * device loses its key here.
     *
     * A new key asks for the account's password first, as a new address
     * does: whoever only has the device in their hand adds none. It goes
     * with the server's question, before the device's dialog, and its
     * message stands under its field. A wrong one counts like a failed
     * sign-in. An account without a password confirms with a passkey it
     * already has instead, on a tap of its own: one tap, one question of
     * the device. Safari on the iPhone, where the counters use the
     * installed app, may refuse a second question on the same tap. The
     * confirmation then holds for the new key, for two minutes.
     *
     * Removing a key asks the same, in the key's own box: it signs the
     * account out everywhere else, and whoever only has the device in their
     * hand should not do that either. Until 10/2026 a second tap sufficed.
     * The box has its own field and its own confirmation, so the form for
     * a new key keeps what was typed there.
     *
     * Needs network, like the password: nothing of this is queued.
     */
    import { onMount, tick } from "svelte";

    import Dialog from "./Dialog.svelte";
    import {
        NotConfirmed,
        confirmWithPasskey,
        confirmationHolds,
        createPasskey,
        passkeys,
        removePasskey,
    } from "../services/api.js";
    import { detailText, formErrors } from "../services/form_errors.js";
    import { locale, t } from "../services/language.svelte.js";
    import { alreadyExists, wasCancelled } from "../services/passkey.js";

    let {
        username,
        //: Whether the account signs in with a password. Without one a passkey confirms.
        hasPassword = true,
        //: The sign-in no longer applies: the frame leads to the login form.
        //: Told upwards like 'onclose', so the dialog needs no shared state for it.
        onsignedout,
        onclose,
    } = $props();

    //: What the server wants where the device thought otherwise ('formErrors'):
    //: true the password, false a passkey's confirmation. Null until it says.
    let passwordWanted = $state(null);
    let asksPassword = $derived(passwordWanted ?? hasPassword);
    let keys = $state(null);
    let name = $state("");
    let created = $state("");
    //: Which key's box is open: it asks before the key goes.
    let confirming = $state(null);

    /**
     * What one form needs to prove that the account is the person's: the
     * password, or for an account without one the server's confirmation.
     *
     * The new key has one, the removal's box another, so the form for a new
     * key keeps what was typed there. The rules are the same for both, so
     * they are written once ('confirmFor', 'proofHolds', 'explain').
     */
    function freshProof() {
        return {
            password: "",
            //: What the server says about the password, as a list of sentences.
            errors: [],
            //: The form's line.
            line: "",
            //: The server's confirmation, until the step it was for takes it.
            confirmed: null,
            //: The step on its way: "confirm", the form's own, or none.
            step: "",
            //: The buttons of both steps, for the focus ('onwards').
            confirmButton: null,
            goButton: null,
        };
    }

    const creating = $state(freshProof());
    const removing = $state(freshProof());

    onMount(() => void load());

    async function load() {
        try {
            keys = await passkeys();
        } catch (cause) {
            explain(cause, creating);
            keys = [];
        }
    }

    /** A passkey confirms, on a tap of its own: one tap, one question of the device. */
    async function confirmFor(form) {
        form.line = "";
        if (form === creating) created = "";
        form.step = "confirm";
        try {
            form.confirmed = await confirmWithPasskey();
        } catch (cause) {
            explain(cause, form);
        } finally {
            form.step = "";
        }
        await onwards(form);
    }

    /**
     * Whether the form may go: with the password always, without one only
     * while the confirmation holds. Older than the server takes it, it is
     * asked for once more, before anything goes out.
     */
    async function proofHolds(form) {
        form.line = "";
        form.errors = [];
        if (asksPassword || confirmationHolds(form.confirmed)) return true;
        if (form.confirmed) form.line = t("passkey.confirmation_expired");
        form.confirmed = null;
        await onwards(form);
        return false;
    }

    /** The proof as the server takes it ('createPasskey', 'removePasskey'). */
    function proofOf(form) {
        return asksPassword ? { password: form.password } : { confirmation: form.confirmed };
    }

    async function create() {
        created = "";
        if (!(await proofHolds(creating))) return;
        creating.step = "go";
        try {
            const key = await createPasskey(name.trim(), proofOf(creating));
            created = key.name;
            name = "";
            creating.password = "";
            // One confirmation, one key.
            creating.confirmed = null;
            await load();
        } catch (cause) {
            explain(cause, creating);
        } finally {
            creating.step = "";
        }
        await onwards(creating);
    }

    /**
     * The focus to the button of the next step, for an account without a password.
     *
     * The button of a step that is done goes, and the focus with it. The
     * dialog's keys hang on its element: Escape and Tab would not reach it.
     */
    async function onwards(form) {
        await tick();
        if (!asksPassword) (form.confirmed ? form.goButton : form.confirmButton)?.focus();
    }

    /** The box of this key, empty: what was typed or confirmed for another one goes. */
    function ask(key) {
        confirming = key.id;
        Object.assign(removing, { password: "", errors: [], line: "", confirmed: null });
    }

    async function remove(key) {
        creating.line = "";
        created = "";
        if (!(await proofHolds(removing))) return;
        removing.step = "go";
        try {
            await removePasskey(key.id, proofOf(removing));
            confirming = null;
            await load();
        } catch (cause) {
            // Gone already, removed elsewhere: what was wanted holds.
            if (cause?.status === 404) {
                confirming = null;
                await load();
            } else explain(cause, removing);
        } finally {
            removing.step = "";
        }
    }

    /** What went wrong, sorted for its form: the new key's, or the removal's box. */
    function explain(caught, form) {
        // What the confirmation with a passkey met stands inside.
        const fromConfirmation = caught instanceof NotConfirmed;
        const cause = fromConfirmation ? caught.cause : caught;
        const found = formErrors(cause, {
            fields: ["passwort", "bestaetigung"],
            shown: [asksPassword ? "passwort" : "bestaetigung"],
            lines: { 0: t("passkey.no_connection"), 429: t("error.locked") },
            otherwise: detailText(cause) || t("passkey.failed"),
        });
        if (found.signedOut) {
            onsignedout?.();
            onclose();
            return;
        }
        if (found.reveal.includes("passwort")) passwordWanted = true;
        if (found.reveal.includes("bestaetigung")) passwordWanted = false;
        // Refused by the server, the confirmation is asked for anew.
        if (found.errors.bestaetigung.length > 0) form.confirmed = null;
        form.errors = found.errors.passwort;
        // The device's refusals carry no status: they are named here, the
        // confirmation's as the sign-in names them. The confirmation has no
        // field, so what the server says about it stands in the line.
        let line = found.errors.bestaetigung.join(" ") || found.line;
        if (wasCancelled(cause) && fromConfirmation) line = t("confirm.cancelled");
        else if (wasCancelled(cause)) line = t("passkey.cancelled");
        else if (alreadyExists(cause)) line = t("passkey.exists");
        form.line = line;
    }

    function day(iso) {
        return new Date(iso).toLocaleDateString(locale());
    }
</script>

<!-- The password, or the confirmation with a passkey, for one form. The
     messages stand next to the label, not in it: otherwise they would become
     part of the field's name. -->
{#snippet proof(form, text)}
    {#if asksPassword}
        <div class="field">
            <label>
                {text.label}
                <input
                    type="password"
                    bind:value={form.password}
                    autocomplete="current-password"
                    aria-invalid={form.errors.length > 0}
                    aria-describedby="{text.id}-hint {text.id}-errors"
                />
            </label>
            <p class="small" id="{text.id}-hint">{text.hint}</p>
            <div id="{text.id}-errors" role="alert">
                {#each form.errors as sentence, index (index)}
                    <p class="error">{sentence}</p>
                {/each}
            </div>
        </div>
    {:else if form.confirmed}
        <p class="done" role="status">{text.confirmed}</p>
    {:else}
        <p class="small">{text.confirmHint}</p>
        <button
            class="green"
            disabled={form.step !== ""}
            onclick={() => confirmFor(form)}
            bind:this={form.confirmButton}
        >
            {form.step === "confirm" ? t("passkey.confirming") : t("passkey.confirm")}
        </button>
    {/if}
{/snippet}

<Dialog label={t("passkey.title")} closeText={t("passkey.close")} {onclose}>
    <div class="body">
        <p class="small">{t("passkey.hint")}</p>

        {#if keys === null}
            <p class="small">{t("passkey.loading")}</p>
        {:else if keys.length === 0}
            <p class="small">{t("passkey.none")}</p>
        {:else}
            <ul class="keys">
                {#each keys as key (key.id)}
                    <li>
                        <div class="key">
                            <strong>{key.name}</strong>
                            <span class="small">
                                {t("passkey.created_on", { date: day(key.erstellt_am) })}
                                ·
                                {key.zuletzt_benutzt
                                    ? t("passkey.last_used", { date: day(key.zuletzt_benutzt) })
                                    : t("passkey.never_used")}
                            </span>
                        </div>
                        {#if confirming === key.id}
                            <div class="confirm">
                                <p role="alert">{t("passkey.remove_sure")}</p>
                                {@render proof(removing, {
                                    id: "passkey-remove",
                                    label: t("passkey.remove_password"),
                                    hint: t("passkey.remove_password_hint"),
                                    confirmed: t("passkey.remove_confirmed"),
                                    confirmHint: t("passkey.remove_confirm_hint"),
                                })}
                                {#if removing.line}
                                    <p class="error" role="alert">{removing.line}</p>
                                {/if}
                                <!-- Without a password it waits for the confirmation. -->
                                <button
                                    class="delete"
                                    disabled={removing.step !== "" ||
                                        (!asksPassword && !removing.confirmed)}
                                    onclick={() => remove(key)}
                                    bind:this={removing.goButton}
                                >
                                    {removing.step === "go"
                                        ? t("passkey.removing")
                                        : t("passkey.remove_confirm")}
                                </button>
                                <button onclick={() => (confirming = null)}>
                                    {t("passkey.cancel")}
                                </button>
                            </div>
                        {:else}
                            <button class="flat" onclick={() => ask(key)}>
                                {t("passkey.remove")}
                            </button>
                        {/if}
                    </li>
                {/each}
            </ul>
        {/if}

        {#if created}
            <p class="done" role="status">{t("passkey.created", { name: created })}</p>
        {/if}
        {#if creating.line}<p class="error" role="alert">{creating.line}</p>{/if}

        <label>
            {t("passkey.name")}
            <input bind:value={name} maxlength="100" autocomplete="off" />
        </label>
        {#if asksPassword}
            <!-- Invisible, for the password manager: without the name it does
                 not know whose entry the password belongs to. -->
            <input type="text" autocomplete="username" value={username ?? ""} readonly hidden />
        {/if}
        {@render proof(creating, {
            id: "passkey-password",
            label: t("passkey.password"),
            hint: t("passkey.password_hint"),
            confirmed: t("passkey.confirmed"),
            confirmHint: t("passkey.confirm_hint"),
        })}
        <!-- Without a password it waits for the confirmation. -->
        <button
            class="green"
            disabled={creating.step !== "" || (!asksPassword && !creating.confirmed)}
            onclick={create}
            bind:this={creating.goButton}
        >
            {creating.step === "go" ? t("passkey.creating") : t("passkey.create")}
        </button>
    </div>
</Dialog>

<style>
    .body {
        flex: 1;
        display: flex;
        flex-direction: column;
        gap: 1rem;
        width: 100%;
        max-width: 24rem;
        margin: 0 auto;
        padding: 1rem 1rem calc(1rem + env(safe-area-inset-bottom));
        overflow-y: auto;
    }

    .small {
        margin: 0;
        font-size: 0.8rem;
        color: var(--muted);
    }

    .keys {
        list-style: none;
        margin: 0;
        padding: 0;
        display: flex;
        flex-direction: column;
        gap: 0.5rem;
    }

    .keys li {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 0.5rem;
        padding: 0.6rem 0.8rem;
        border: 1px solid var(--border);
        border-radius: 0.5rem;
    }

    .key {
        display: flex;
        flex-direction: column;
        gap: 0.15rem;
    }

    .confirm {
        display: flex;
        flex: 1 1 100%;
        flex-direction: column;
        gap: 0.5rem;
        padding: 0.6rem 0.75rem;
        border-radius: 0.5rem;
        background: var(--notice);
        font-size: 0.9rem;
    }

    .confirm p {
        margin: 0;
    }

    .delete {
        color: var(--open);
        border-color: var(--open);
    }

    .field,
    label {
        display: flex;
        flex-direction: column;
        gap: 0.25rem;
    }

    label {
        font-size: 0.9rem;
        color: var(--muted);
    }

    .error {
        margin: 0;
        font-size: 0.9rem;
        color: var(--open);
    }

    .done {
        margin: 0;
        padding: 0.6rem 0.8rem;
        border-radius: 0.5rem;
        background: var(--notice);
        font-size: 0.9rem;
    }

    .green {
        min-height: 3rem;
        font-weight: 600;
        color: var(--on-done);
        background: var(--done);
        border-color: var(--done);
    }
</style>
