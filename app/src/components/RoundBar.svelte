<script>
    /**
     * The bar below the articles of a location: how the round goes on.
     *
     * One button with what comes next. As long as something is open here, it
     * names how much and opens the first of it: an empty article is passed
     * with "Next ›" without a word, and until 12/2026 nobody noticed at the
     * end of the shelf. Once everything stands, it leads to the next location
     * with open articles, and after the last one to the review list.
     *
     * Beside it the "+" for what nobody expected here. It stood on its own
     * over the list until 12/2026 and covered the numbers of the last row.
     */
    import { t } from "../services/language.svelte.js";

    let { open, place, onopen, onplace, onreview, onadd } = $props();
</script>

<div class="round-bar">
    {#if open}
        <button class="onward" onclick={onopen}>{t("round.open", { n: open })}</button>
    {:else if place}
        <button class="onward" onclick={onplace}>{t("round.place", { name: place.name })}</button>
    {:else}
        <button class="onward" onclick={onreview}>{t("round.review")}</button>
    {/if}
    <button class="add" onclick={onadd} aria-label={t("search.add")}>
        <!-- Drawn instead of as a character: a "+" sits above or below the
             centre depending on the font, because ascender and descender differ. -->
        <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
            <path
                d="M12 4v16M4 12h16"
                stroke="currentColor"
                stroke-width="2.5"
                stroke-linecap="round"
            />
        </svg>
    </button>
</div>

<style>
    .round-bar {
        display: flex;
        gap: 0.5rem;
        position: fixed;
        left: 0;
        right: 0;
        bottom: 0;
        z-index: 4;
        padding: 0.75rem calc(1rem + env(safe-area-inset-right))
            calc(0.75rem + env(safe-area-inset-bottom)) calc(1rem + env(safe-area-inset-left));
        background: var(--surface);
        border-top: 1px solid var(--border);
    }

    .onward {
        flex: 1;
        min-width: 0;
        min-height: 3.25rem;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        font-size: 1.05rem;
        font-weight: 600;
        color: var(--on-done);
        background: var(--done);
        border-color: var(--done);
    }

    .add {
        display: grid;
        place-items: center;
        width: 3.5rem;
        min-height: 3.25rem;
        padding: 0;
        color: var(--accent);
    }
</style>
