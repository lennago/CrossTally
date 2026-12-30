<script>
    /**
     * The review list: per article what closing would freeze.
     *
     * The same rows as on the website ('pruefliste' of the API), for everyone
     * who counts here, counters too: whoever sees where the count deviates can
     * count again before anyone closes. Built for the phone, so per article
     * only what is looked for: the name, the difference large and in its
     * colour, below it actual and target. The product group stays out.
     *
     * **The note stands below the row**, at most two lines of it, and a tap on
     * it or on the pen opens the field. The bin beside the pen removes it.
     * Until 12/2026 only an × said that there was a note, and nobody could
     * read it without opening it, nor see that the × deletes.
     *
     * **How far off a row is** the server says ('stufe'), as on the website: a
     * yellow edge for every deviation, a yellow ground from a whole pack on.
     *
     * **With the difference by hand** ('differenz_von_hand') the difference is
     * a field and the target goes: there is none. Whoever counts here types
     * it in. Whether it is typed at all, a manager decides, here as on the
     * website.
     *
     * Notes and differences go through the queue like counts: shown at once,
     * sent once there is network. The list itself comes only on request, when
     * the page opens and with the button in the header. As on the website,
     * the numbers do not move while someone reads them. **The remarks do:**
     * every sync brings what other devices typed ('watchRemarks'), except into
     * the row someone types in here. Two people carrying differences over from
     * the inventory management system otherwise ran into each other's entries.
     *
     * **Enter moves on** to the same field of the next row, for the difference
     * as for the note. In a note Shift+Enter breaks the line.
     *
     * **A difference is taken over when its field is left**, and in addition
     * when the app goes to the background or the page is left with the cursor
     * still in a field ('typed'). Until 10/2026 such a value was lost when the
     * phone locked or the system ended the app in the background.
     *
     * **Locked** ('gesperrt'), counting has stopped and the check begins: the
     * inventory then opens here ('App.svelte'). Notes and differences go on.
     * A manager locks and opens it here as on the website.
     *
     * **"Target counts"** ('soll_statt_ist') stands at every row with a target,
     * as a button for managers. At closing the target then becomes the result,
     * the count stays as it is until then. Only managers switch it, as on the
     * website: a counter could hide a shortage with it. Counters see that it
     * is set. Through the queue like a note.
     */
    import { onDestroy, onMount, untrack } from "svelte";

    import {
        counting,
        inReview,
        loadFromStorage,
        refresh,
        reportSignedOut,
        watchRemarks,
    } from "../services/counting.svelte.js";
    import { detailText } from "../services/form_errors.js";
    import {
        enterDifference,
        enterNote,
        enterTargetCounts,
        switchLock,
        switchManualDifference,
    } from "../services/sync.js";
    import { asNumberText, formatQuantity, numberProblem } from "../services/numbers.js";
    import { unitText } from "../services/units.js";
    import { places } from "../services/progress.js";
    import { rememberedView, rememberView } from "../services/review_view.js";
    import { locale, t } from "../services/language.svelte.js";

    import Dialog from "../components/Dialog.svelte";

    let { manager = false, oncount } = $props();

    //: What the list shows: everything, deviations, strong ones, uncounted, with a note.
    const FILTERS = ["all", "deviating", "strong", "uncounted", "notes"];
    const FILTER_TEXT = {
        all: "review.all",
        deviating: "review.deviating",
        strong: "review.strong",
        uncounted: "review.uncounted",
        notes: "review.with_note",
    };

    //: As it was left for the entry form ('review_view.js').
    const left = rememberedView(untrack(() => counting.inventoryId));
    let term = $state(left.term);
    let filter = $state(left.filter);
    //: The article whose locations are shown.
    let showing = $state(left.article);
    //: The article whose note field is open, and what is typed in it.
    let editing = $state(null);
    let draft = $state("");
    //: The row whose difference is no number, until it is.
    let invalid = $state(null);
    let switching = $state(false);
    let locking = $state(false);
    let message = $state("");
    //: The row whose note is to go, while the question about it stands.
    let removing = $state(null);

    //: The article whose difference field holds the cursor. A remark of
    //: another device does not come in there ('watchRemarks').
    let focused = null;

    //: Differences typed but not taken over yet: the article, its field and its row.
    //: Leaving the field takes them over ('change'). Going to the background or
    //: leaving the page does it too ('takeOverTyped').
    const typed = new Map();

    function takeOverTyped() {
        const waiting = [...typed.values()];
        typed.clear();
        for (const { row, field } of waiting) void saveDifference(row, field);
    }

    function intoBackground() {
        if (document.visibilityState === "hidden") takeOverTyped();
    }

    // Rows someone works in here keep what they show.
    const stopWatching = watchRemarks(
        () => new Set([...typed.keys(), editing, focused].filter((id) => id !== null)),
    );

    onMount(() => {
        document.addEventListener("visibilitychange", intoBackground);
        window.addEventListener("pagehide", takeOverTyped);
    });

    // The review list is asked for whenever another inventory opens here, not
    // only on mounting: the page stays mounted from one locked inventory to
    // the next. 'untrack' keeps the sync's own state out of the dependencies,
    // otherwise every finished sync would ask for the next one.
    $effect(() => {
        const id = counting.inventoryId;
        if (id !== null) untrack(() => void refresh({ review: true }));
    });

    // Left through the app, the field is gone before it could be left. Its
    // value is still readable, and saving does not need the page any more.
    onDestroy(() => {
        stopWatching();
        document.removeEventListener("visibilitychange", intoBackground);
        window.removeEventListener("pagehide", takeOverTyped);
        takeOverTyped();
    });

    let review = $derived(counting.review);
    let manual = $derived(
        review?.differenz_von_hand ?? counting.inventory?.differenz_von_hand ?? false,
    );
    let withTarget = $derived(
        review?.hat_sollbestand ?? counting.inventory?.hat_sollbestand ?? false,
    );
    let rows = $derived([...(review?.zeilen ?? [])].sort(byNumber));
    let shown = $derived(rows.filter((row) => matches(row, term) && passes(row, filter)));
    // "Target counts" is explained above the list, where a phone shows it:
    // to managers as soon as a target stands (they can switch it), to
    // counters as soon as a row carries it. Until 10/2026 it was a tooltip.
    let targetHint = $derived(
        !manual && (manager ? withTarget : rows.some((row) => row.soll_statt_ist)),
    );
    let deviating = $derived(rows.filter(deviates).length);
    let strong = $derived(rows.filter((row) => level(row) === "strong").length);
    let uncounted = $derived(rows.filter((row) => !row.gezaehlt).length);
    let asOf = $derived(review?.stand ? asOfText(review.stand) : "");

    /**
     * When the server computed the list, with the day where it is not today.
     * The list lies on the device, and until 10/2026 one from yesterday read
     * "as of 18:30" like one of now.
     */
    function asOfText(stand) {
        const when = new Date(stand);
        /** @type {Intl.DateTimeFormatOptions} */
        const time = { hour: "2-digit", minute: "2-digit" };
        if (when.toDateString() === new Date().toDateString()) {
            return when.toLocaleTimeString(locale(), time);
        }
        return when.toLocaleString(locale(), { day: "2-digit", month: "2-digit", ...time });
    }

    /**
     * By article number, as the website lists them and the merchandise management
     * system: whoever carries the numbers over finds every row in the same place.
     * Numbers of different length compare as numbers. Own articles without a
     * number come last, by name.
     */
    function byNumber(left, right) {
        const first = left.nummer ?? "";
        const second = right.nummer ?? "";
        if (!first !== !second) return first ? -1 : 1;
        return (
            first.localeCompare(second, undefined, { numeric: true }) ||
            left.name.localeCompare(right.name, locale())
        );
    }

    /**
     * The server's verdict, on the difference rounded like the unit, as the
     * website counts it ('auffaellig'). Until 10/2026 the page read the number
     * itself, and a difference by hand of 0.4 pieces deviated here and not
     * there. A difference typed here that has not reached the server has no
     * verdict yet, and an older server sends none: then the number decides.
     * Where nobody counted yet, a computed difference is only the target.
     */
    function deviates(row) {
        if (typeof row.auffaellig === "boolean") return row.auffaellig;
        if (!row.gezaehlt && !manual) return false;
        return row.differenz !== null && row.differenz !== undefined && Number(row.differenz) !== 0;
    }

    /**
     * How far off a row is: "strong" from a whole pack on, "light" below, "" where
     * it fits. The pack is the server's to know. A difference typed here that
     * it has not judged yet is light until its answer comes.
     */
    function level(row) {
        if (!deviates(row)) return "";
        return row.stufe === "stark" ? "strong" : "light";
    }

    function passes(row, chosen) {
        if (chosen === "deviating") return deviates(row);
        if (chosen === "strong") return level(row) === "strong";
        if (chosen === "uncounted") return !row.gezaehlt;
        if (chosen === "notes") return !!row.notiz;
        return true;
    }

    /** By product name, the house's designation and the number, as in the search. */
    function matches(row, text) {
        const wanted = text.trim().toLocaleLowerCase(locale());
        if (!wanted) return true;
        return [row.name, row.name_im_haus, row.nummer].some((part) =>
            String(part ?? "")
                .toLocaleLowerCase(locale())
                .includes(wanted),
        );
    }

    /** Red where something is missing, yellow where there is more, green where it fits. */
    function tone(value) {
        if (value === null || value === undefined || value === "") return "";
        const number = Number(value);
        if (number < 0) return "missing";
        return number > 0 ? "more" : "fits";
    }

    /** A difference with its sign: "+12" and "-12" are two different messages. */
    function signed(value) {
        if (value === null || value === undefined || value === "") return "–";
        const text = formatQuantity(value);
        return Number(value) > 0 ? `+${text}` : text;
    }

    /** Whether the row has a target that could count. Not with the difference by hand. */
    function hasTarget(row) {
        return !manual && row.soll !== null && row.soll !== undefined;
    }

    //: Where the shown article was counted, from the rows on the device: they
    //: also know what still waits to be sent.
    let found = $derived(showing === null ? [] : places(counting.positions, showing));

    /** To the count of an article at a location. The way back leads here again. */
    function count(place) {
        rememberView(counting.inventoryId, { term, filter, article: showing });
        oncount({ area: place.area, locationId: place.id, articleId: showing });
    }

    //: Only once: the rows are built anew with every sync, and the list jumped
    //: back to this article while someone read on further down.
    let cameBack = false;

    /** The article someone went counting from stands in the middle on coming back. */
    function comeBack(element, id) {
        if (cameBack || id !== left.article) return;
        cameBack = true;
        element.scrollIntoView({ block: "center" });
    }

    async function switchTarget(row) {
        const id = counting.inventoryId;
        await inReview(() => enterTargetCounts(id, row.hausartikel, !row.soll_statt_ist));
    }

    function openNote(row) {
        if (editing === row.hausartikel) {
            editing = null;
            return;
        }
        editing = row.hausartikel;
        draft = row.notiz ?? "";
    }

    async function saveNote(row) {
        const text = draft.trim();
        editing = null;
        if (text === (row.notiz ?? "")) return;
        const id = counting.inventoryId;
        await inReview(() => enterNote(id, row.hausartikel, text));
    }

    /**
     * Enter in a note: saved, and the next row's note opens. Shift+Enter is a
     * new line. The last row only saves.
     */
    function noteKey(event, row) {
        if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
        event.preventDefault();
        const next = shown[shown.findIndex((entry) => entry.hausartikel === row.hausartikel) + 1];
        const saving = saveNote(row);
        if (next) openNote(next);
        return saving;
    }

    /**
     * Enter in a difference: on to the next row's field. Leaving this one
     * takes the number over ('change'). The last one only lets go.
     */
    function differenceKey(event) {
        if (event.key !== "Enter" || event.isComposing) return;
        event.preventDefault();
        const field = event.currentTarget;
        const fields = [...(field.closest(".rows")?.querySelectorAll(".difference input") ?? [])];
        const next = fields[fields.indexOf(field) + 1];
        if (!next) {
            field.blur();
            return;
        }
        next.focus();
        next.select();
    }

    /**
     * The bin asks first, in the app's own frame and language. The browser's
     * question came in the browser's language, in the system's style, and
     * held the page while the sync went on behind it.
     */
    function askRemoveNote(row) {
        removing = row;
    }

    async function removeNote(row) {
        removing = null;
        if (editing === row.hausartikel) editing = null;
        const id = counting.inventoryId;
        await inReview(() => enterNote(id, row.hausartikel, ""));
    }

    async function saveDifference(row, field) {
        typed.delete(row.hausartikel);
        const text = asNumberText(field.value);
        // What the server would refuse stays out, as in the entry form.
        const problem = numberProblem(field.value);
        if (problem) {
            invalid = row.hausartikel;
            message = t(problem);
            return;
        }
        if (invalid === row.hausartikel) {
            invalid = null;
            message = "";
        }
        const before = row.differenz ?? null;
        const same =
            text === null ? before === null : before !== null && Number(text) === Number(before);
        if (same) return;
        const id = counting.inventoryId;
        await inReview(() => enterDifference(id, row.hausartikel, text));
    }

    /**
     * Turn the sign of a difference: "12" becomes "-12" and back.
     *
     * A number is taken over at once, like on leaving the field. Only the sign
     * so far waits for its number, and leaving the field or the app takes it.
     */
    function switchSign(row, field) {
        const value = field.value.trim();
        field.value = value.startsWith("-") ? value.slice(1) : `-${value}`;
        field.focus();
        if (!asNumberText(field.value)) {
            typed.set(row.hausartikel, { row, field });
            return;
        }
        void saveDifference(row, field);
    }

    //: Counting stopped for the check. The list goes on, the walk through the house does not.
    let locked = $derived(counting.inventory?.gesperrt === true);

    async function switchLocked() {
        locking = true;
        message = "";
        try {
            await switchLock(counting.inventoryId, !locked);
        } catch (error) {
            failed(error);
        } finally {
            locking = false;
            await loadFromStorage();
        }
    }

    /**
     * What a switch that goes straight to the server met: no network, the
     * server's reason, or a sign-in that no longer applies. That one leads
     * to the login, as in the dialogs, instead of showing the server's words.
     */
    function failed(error) {
        if (error?.isSignedOut) {
            reportSignedOut();
            return;
        }
        message =
            error?.status === 0
                ? t("review.manual_offline")
                : detailText(error) || t("error.failed", { reason: t("error.server") });
    }

    async function switchManual(field) {
        const wanted = field.checked;
        switching = true;
        message = "";
        try {
            await switchManualDifference(counting.inventoryId, wanted);
            await refresh({ review: true });
        } catch (error) {
            // The box says what applies, not what was tapped.
            field.checked = manual;
            failed(error);
        } finally {
            switching = false;
            await loadFromStorage();
        }
    }
</script>

<div class="header">
    <div class="search">
        <input
            type="search"
            bind:value={term}
            placeholder={t("search.title")}
            autocapitalize="none"
        />
    </div>
    <div class="filters" role="group" aria-label={t("review.filters")}>
        {#each FILTERS as choice (choice)}
            <button
                class={{ chosen: filter === choice }}
                aria-pressed={filter === choice}
                onclick={() => (filter = choice)}
            >
                {t(FILTER_TEXT[choice])}
            </button>
        {/each}
    </div>
    {#if review}
        <p class="summary">
            {t(strong ? "review.summary_strong" : "review.summary", {
                n: rows.length,
                deviating,
                strong,
                open: uncounted,
            })}
            <span class="as-of">
                · {counting.online
                    ? t("review.as_of", { time: asOf })
                    : t("review.as_of_offline", { time: asOf })}
            </span>
        </p>
    {/if}
</div>

<!-- Everyone sees the lock, a manager switches it. The icon shows the
     state, the word what the button does, as on the website. -->
{#if locked || manager}
    <div class={["lock", { locked }]}>
        {#if locked}
            <p>{t("review.locked")}</p>
        {/if}
        {#if manager}
            <button type="button" disabled={locking} onclick={switchLocked}>
                <!-- Drawn: a character sits differently in every font. -->
                <svg viewBox="0 0 16 16" width="18" height="18" aria-hidden="true">
                    <rect x="3" y="7" width="10" height="8" rx="1.5" fill="currentColor" />
                    <path
                        d={locked ? "M5 7V5a3 3 0 0 1 6 0v2" : "M11 4.5a3 3 0 0 0-6 0V7"}
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.6"
                    />
                </svg>
                {locked ? t("review.unlock") : t("review.lock")}
            </button>
        {/if}
    </div>
{/if}

<!-- Only where it can be switched: with a target stock the difference
     computes itself, as on the website. -->
{#if manager && (manual || !withTarget)}
    <div class="manual">
        <label>
            <input
                type="checkbox"
                checked={manual}
                disabled={switching}
                onchange={(event) => switchManual(event.currentTarget)}
            />
            {t("review.manual")}
        </label>
        <p class="small">{t("review.manual_hint")}</p>
    </div>
{:else if manual}
    <p class="manual small">{t("review.manual_counter")}</p>
{/if}

{#if message}
    <p class="message" role="alert">{message}</p>
{/if}

{#if !review}
    <p class="hint">{counting.loading ? t("app.loading") : t("review.not_loaded")}</p>
{:else}
    {#if targetHint}
        <p class="hint small">{t("review.target_counts_hint")}</p>
    {/if}
    <ul class="rows">
        {#each shown as row (row.hausartikel)}
            <li
                class={[
                    "row",
                    level(row),
                    { open: editing === row.hausartikel, showing: showing === row.hausartikel },
                ]}
                {@attach (element) => comeBack(element, row.hausartikel)}
            >
                <button
                    class="name"
                    aria-expanded={showing === row.hausartikel}
                    onclick={() => (showing = showing === row.hausartikel ? null : row.hausartikel)}
                >
                    <strong>{row.name}</strong>
                    {#if !row.aktiv}<span class="badge">{t("search.inactive")}</span>{/if}
                </button>
                <span class="difference">
                    {#if manual}
                        <!-- The number pad of a phone has no minus, and a difference
                             is mostly one. The button keeps the field and its keyboard
                             ('mousedown' does not take the focus). -->
                        <button
                            class="sign"
                            type="button"
                            aria-label={t("review.sign_of", { name: row.name })}
                            onmousedown={(event) => event.preventDefault()}
                            onclick={(event) =>
                                switchSign(
                                    row,
                                    event.currentTarget
                                        .closest(".difference")
                                        .querySelector("input"),
                                )}
                        >
                            ±
                        </button>
                        <input
                            class={[tone(row.differenz), { wrong: invalid === row.hausartikel }]}
                            type="text"
                            inputmode="decimal"
                            autocomplete="off"
                            value={formatQuantity(row.differenz)}
                            placeholder="–"
                            aria-label={t("review.difference_of", { name: row.name })}
                            aria-invalid={invalid === row.hausartikel}
                            oninput={(event) =>
                                typed.set(row.hausartikel, { row, field: event.currentTarget })}
                            onchange={(event) => saveDifference(row, event.currentTarget)}
                            onfocus={() => (focused = row.hausartikel)}
                            onblur={() => {
                                if (focused === row.hausartikel) focused = null;
                            }}
                            enterkeyhint="next"
                            onkeydown={differenceKey}
                        />
                    {:else}
                        <strong class={tone(row.differenz)}>{signed(row.differenz)}</strong>
                    {/if}
                </span>
                <!-- Each part stays whole: next to "Soll zählt" the line wraps
                     between number, actual and target, not inside "Soll 120". -->
                <span class="meta">
                    {#if row.nummer}<span class="part">
                            {t("review.number", { number: row.nummer })}
                        </span> ·{/if}
                    <!-- Nobody counted is no 0, so there is no number either. -->
                    {#if row.gezaehlt}
                        <span class="part">
                            {t("review.actual")}
                            <span class="value">{formatQuantity(row.ist)}</span>
                            {unitText(row.einheit)}
                        </span>
                    {:else}
                        <span class="badge">{t("review.not_counted")}</span>
                    {/if}
                    {#if !manual}
                        ·
                        <span class="part">
                            {t("review.target")}
                            <span class="value">
                                {row.soll === null ? "–" : formatQuantity(row.soll)}
                            </span>
                            {#if !row.gezaehlt}{unitText(row.einheit)}{/if}
                        </span>
                    {/if}
                    {#if !manager && hasTarget(row) && row.soll_statt_ist}
                        · <span class="badge">{t("review.target_counts")}</span>
                    {/if}
                </span>
                <span class="actions">
                    {#if manager && hasTarget(row)}
                        <button
                            class={["target", { on: row.soll_statt_ist }]}
                            aria-pressed={row.soll_statt_ist === true}
                            aria-label={t("review.target_counts_of", { name: row.name })}
                            onclick={() => switchTarget(row)}
                        >
                            {t("review.target_counts")}
                        </button>
                    {/if}
                    <button
                        class="icon"
                        aria-label={t("review.note_of", { name: row.name })}
                        aria-expanded={editing === row.hausartikel}
                        onclick={() => openNote(row)}
                    >
                        <!-- A pen, drawn: a character sits differently in every font. -->
                        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
                            <path
                                d="M4 20h4L19 9l-4-4L4 16v4zM14 6l4 4"
                                fill="none"
                                stroke="currentColor"
                                stroke-width="2"
                                stroke-linejoin="round"
                            />
                        </svg>
                    </button>
                    {#if row.notiz}
                        <button
                            class="icon remove"
                            aria-label={t("review.note_remove", { name: row.name })}
                            onclick={() => askRemoveNote(row)}
                        >
                            <!-- A bin: an × would close something. -->
                            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
                                <path
                                    d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5"
                                    fill="none"
                                    stroke="currentColor"
                                    stroke-width="2"
                                    stroke-linecap="round"
                                    stroke-linejoin="round"
                                />
                            </svg>
                        </button>
                    {/if}
                </span>
                {#if row.notiz && editing !== row.hausartikel}
                    <!-- The pen beside it does the same and carries the name for the
                         screen reader, so this one is only for finger and eye. -->
                    <!-- svelte-ignore a11y_click_events_have_key_events -->
                    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                    <p class="noted" onclick={() => openNote(row)}>{row.notiz}</p>
                {/if}
                {#if showing === row.hausartikel}
                    <ul class="places">
                        {#each found as place (place.id)}
                            <li>
                                <!-- Locked, nobody counts: then the row only informs. -->
                                <button disabled={locked} onclick={() => count(place)}>
                                    <span class="place">
                                        <span class="area">{place.area} ·</span>
                                        {place.name}
                                    </span>
                                    <span class="value">
                                        {#if place.quantity !== null}
                                            {formatQuantity(place.quantity)}
                                            {unitText(row.einheit)}
                                        {:else if place.counted}
                                            {t("review.not_sent")}
                                        {:else}
                                            {t("review.not_counted")}
                                        {/if}
                                    </span>
                                    {#if !locked}<span class="arrow" aria-hidden="true">
                                            ›
                                        </span>{/if}
                                </button>
                            </li>
                        {/each}
                        {#if row.aus_rezepturen}
                            <li class="from-recipes">
                                {t("review.from_recipes", {
                                    quantity: formatQuantity(row.aus_rezepturen),
                                    unit: unitText(row.einheit),
                                })}
                            </li>
                        {:else if !found.length}
                            <li class="from-recipes">{t("review.no_place")}</li>
                        {/if}
                    </ul>
                {/if}
                {#if editing === row.hausartikel}
                    <div class="note">
                        <!-- The field opens because someone tapped the pencil to type.
                             'autofocus' would not do: Svelte sets it only while nothing
                             has the focus, and here the pencil has it (until 12/2026 a
                             second tap was needed). -->
                        <!-- The server keeps at most 2000 characters and refuses more. -->
                        <textarea
                            bind:value={draft}
                            rows="3"
                            maxlength="2000"
                            {@attach (field) => field.focus()}
                            enterkeyhint="next"
                            onkeydown={(event) => noteKey(event, row)}
                            aria-label={t("review.note_of", { name: row.name })}></textarea>
                        <div class="buttons">
                            <button class="flat" onclick={() => (editing = null)}>
                                {t("header.cancel")}
                            </button>
                            <button class="save" onclick={() => saveNote(row)}>
                                {t("review.note_save")}
                            </button>
                        </div>
                    </div>
                {/if}
            </li>
        {:else}
            <li class="hint">{rows.length ? t("search.no_match") : t("review.empty")}</li>
        {/each}
    </ul>
{/if}

{#if removing}
    <Dialog
        label={t("review.note_remove_sure", { name: removing.name })}
        closeText={t("header.cancel")}
        onclose={() => (removing = null)}
    >
        <div class="removal">
            <p class="quoted">{removing.notiz}</p>
            <button class="delete" onclick={() => removeNote(removing)}>
                {t("review.note_remove_confirm")}
            </button>
        </div>
    </Dialog>
{/if}

<style>
    .header {
        position: sticky;
        top: calc(var(--header-height) + var(--banner-height) + var(--nav-height));
        z-index: 1;
        background: var(--background);
        border-bottom: 1px solid var(--border);
    }

    /* While someone types in a row, search and filters scroll away with the
       list: above the open keyboard they took half of what is left. */
    .header:has(~ .rows input:focus, ~ .rows textarea:focus) {
        position: static;
    }

    .search {
        padding: 0.75rem 1rem 0.5rem;
    }

    .search input {
        width: 100%;
    }

    /* One row of buttons, as wide as the screen: whoever looks for the
       deviations should reach them with the thumb. */
    .filters {
        display: flex;
        flex-wrap: wrap;
        gap: 0.25rem;
        padding: 0 1rem 0.5rem;
    }

    .filters button {
        flex: 1 1 auto;
        min-height: 2.5rem;
        padding: 0.3rem 0.25rem;
        font-size: 0.85rem;
        color: var(--muted);
    }

    .filters button.chosen {
        border-color: var(--accent);
        color: var(--text);
        font-weight: 600;
        background: var(--selected);
    }

    .summary {
        margin: 0;
        padding: 0 1rem 0.6rem;
        font-size: 0.8rem;
        color: var(--muted);
    }

    .lock {
        display: flex;
        align-items: center;
        gap: 0.75rem;
        padding: 0.6rem 1rem;
        border-bottom: 1px solid var(--border);
        background: var(--surface);
    }

    .lock.locked {
        background: var(--notice);
    }

    .lock p {
        flex: 1;
        margin: 0;
        font-size: 0.85rem;
    }

    .lock button {
        display: inline-flex;
        align-items: center;
        gap: 0.4rem;
        min-height: 2.5rem;
        margin-left: auto;
        padding: 0.3rem 0.9rem;
    }

    .manual {
        margin: 0;
        padding: 0.6rem 1rem;
        border-bottom: 1px solid var(--border);
        background: var(--surface);
    }

    .manual label {
        display: flex;
        align-items: center;
        gap: 0.6rem;
        font-weight: 600;
    }

    .manual input {
        width: 1.25rem;
        height: 1.25rem;
    }

    .manual p {
        margin: 0.25rem 0 0;
    }

    .small {
        font-size: 0.8rem;
        color: var(--muted);
    }

    .message {
        margin: 0;
        padding: 0.5rem 1rem;
        background: var(--notice);
        font-size: 0.85rem;
    }

    .rows {
        list-style: none;
        margin: 0;
        padding: 0;
    }

    /* Two lines per article: name and difference on top, below what it
       comes from and the pen. The difference stands where the eye runs
       down the list. */
    .row {
        display: grid;
        grid-template-columns: minmax(0, 1fr) auto;
        grid-template-areas:
            "name difference"
            "meta actions";
        align-items: center;
        column-gap: 0.75rem;
        padding: 0.6rem 1rem 0.4rem 0.75rem;
        border-bottom: 1px solid var(--border);
        border-left: 0.25rem solid transparent;
        background: var(--surface);
    }

    /* As on the website: every deviation has the edge, from a whole pack on
       the ground as well. */
    .row.light,
    .row.strong {
        border-left-color: var(--partial);
    }

    .row.strong {
        background: var(--notice);
    }

    /* The name opens the locations. It stays text, the small triangle says
       that there is more. */
    .name {
        grid-area: name;
        min-width: 0;
        min-height: 2.5rem;
        padding: 0;
        border: 0;
        border-radius: 0;
        background: none;
        text-align: left;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }

    .name::before {
        content: "";
        display: inline-block;
        margin-right: 0.4rem;
        border-block: 0.28rem solid transparent;
        border-left: 0.38rem solid var(--muted);
        transition: transform 0.15s;
    }

    .name[aria-expanded="true"]::before {
        transform: rotate(90deg);
    }

    .places {
        grid-column: 1 / -1;
        list-style: none;
        margin: 0.25rem 0 0.4rem;
        padding: 0;
        border: 1px solid var(--border);
        border-radius: 0.5rem;
        overflow: hidden;
    }

    .places li + li {
        border-top: 1px solid var(--border);
    }

    .places button {
        display: flex;
        align-items: center;
        gap: 0.75rem;
        width: 100%;
        min-height: 2.75rem;
        padding: 0.4rem 0.75rem;
        border: 0;
        border-radius: 0;
        background: var(--background);
        text-align: left;
    }

    .places button:disabled {
        color: inherit;
        opacity: 1;
    }

    .place {
        flex: 1;
        min-width: 0;
        overflow-wrap: anywhere;
    }

    .area,
    .arrow {
        color: var(--muted);
    }

    .places .value {
        white-space: nowrap;
    }

    .from-recipes {
        padding: 0.5rem 0.75rem;
        font-size: 0.85rem;
        color: var(--muted);
    }

    .difference {
        grid-area: difference;
        display: flex;
        align-items: center;
        justify-content: flex-end;
        gap: 0.25rem;
        font-size: 1.15rem;
        font-variant-numeric: tabular-nums;
    }

    .difference .sign {
        min-height: 2.5rem;
        padding: 0 0.6rem;
        font-weight: 600;
        color: var(--accent);
    }

    .difference input {
        width: 6rem;
        padding: 0.35rem 0.5rem;
        text-align: right;
        font-weight: 600;
    }

    .difference input.wrong {
        border-color: var(--open);
        outline: 2px solid var(--open);
    }

    .meta {
        grid-area: meta;
        min-width: 0;
        font-size: 0.8rem;
        color: var(--muted);
    }

    .value {
        color: var(--text);
        font-variant-numeric: tabular-nums;
    }

    .part {
        white-space: nowrap;
    }

    .badge {
        display: inline-block;
        margin-left: 0.3rem;
        padding: 0 0.35rem;
        border: 1px solid var(--border);
        border-radius: 0.3rem;
        font-size: 0.75rem;
        font-weight: 400;
        color: var(--muted);
    }

    .actions {
        grid-area: actions;
        display: flex;
        justify-content: flex-end;
        gap: 0.25rem;
    }

    /* Like a filter button: muted while off, in the accent colour once the
       target counts. The state is the information, not the action. */
    .target {
        align-self: center;
        min-height: 2.5rem;
        padding: 0.15rem 0.5rem;
        font-size: 0.75rem;
        white-space: nowrap;
        color: var(--muted);
    }

    .target.on {
        border-color: var(--accent);
        color: var(--text);
        font-weight: 600;
        background: var(--selected);
    }

    .icon {
        display: grid;
        place-items: center;
        width: 2.75rem;
        min-height: 2.5rem;
        padding: 0;
        border-color: transparent;
        background: none;
        color: var(--accent);
    }

    .icon.remove {
        color: var(--muted);
    }

    /* Two lines are enough to recognise a note, the field shows all of it. */
    .noted {
        display: -webkit-box;
        grid-column: 1 / -1;
        margin: 0 0 0.35rem;
        overflow: hidden;
        font-size: 0.85rem;
        line-clamp: 2;
        overflow-wrap: anywhere;
        -webkit-box-orient: vertical;
        -webkit-line-clamp: 2;
    }

    .note {
        grid-column: 1 / -1;
        padding: 0.25rem 0 0.5rem;
    }

    .note textarea {
        display: block;
        width: 100%;
        padding: 0.5rem 0.75rem;
        border: 1px solid var(--border);
        border-radius: 0.5rem;
        background: var(--background);
        color: inherit;
        font: inherit;
        font-size: max(1em, 16px);
    }

    .note .buttons {
        display: flex;
        justify-content: flex-end;
        gap: 0.5rem;
        margin-top: 0.4rem;
    }

    .note .save {
        font-weight: 600;
        color: var(--on-done);
        background: var(--done);
        border-color: var(--done);
    }

    /* The same colours as on the website: red is missing, yellow is more,
       green fits. */
    .missing {
        color: var(--open);
    }

    .more {
        color: var(--partial);
    }

    .fits {
        color: var(--done);
    }

    /* How much colour the account wants ('services/colors.svelte.js'), as on
       the website: without the green zero, or without any. Then the marks of
       the rows stay, in grey. They say something colour alone does not. */
    :global([data-colors="abweichungen"]) .fits,
    :global([data-colors="aus"]) :is(.fits, .more, .missing) {
        color: inherit;
    }

    :global([data-colors="aus"]) .row:is(.light, .strong) {
        border-left-color: var(--muted);
    }

    :global([data-colors="aus"]) .row.strong {
        background: var(--selected);
    }

    .hint {
        padding: 1rem;
        color: var(--muted);
    }

    .removal {
        display: flex;
        flex-direction: column;
        gap: 1rem;
        padding: 1rem;
    }

    /* The note as it stands, so nobody deletes the wrong one. */
    .quoted {
        margin: 0;
        padding: 0.5rem 0.75rem;
        border-left: 3px solid var(--border);
        white-space: pre-wrap;
        overflow-wrap: anywhere;
    }

    .removal .delete {
        min-height: 2.75rem;
        color: var(--open);
        border-color: var(--open);
    }
</style>
