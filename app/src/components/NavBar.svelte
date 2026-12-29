<script>
    /**
     * The row below the header bar: left back, right "Cancel" where something
     * is being filled in.
     *
     * The header bar above always looks the same: where one stands, the
     * account and the state of the sync. Until 12/2026 back sat in it on the
     * left, and in the entry form "Cancel" took the place of the sync, so
     * whoever counted lost sight of the connection exactly while counting.
     *
     * It sticks below the header and the demo banner. Whatever attaches
     * below it reckons with its height ('--nav-height' on the root node),
     * measured like the banner's. Without a way back and nothing to cancel
     * it is not there, on the list of inventories.
     */
    import { t } from "../services/language.svelte.js";

    let { canGoBack = false, cancellable = false, onback, oncancel } = $props();

    let visible = $derived(canGoBack || cancellable);
    let height = $state(0);

    $effect(() => {
        const root = document.documentElement;
        if (!visible) {
            root.style.removeProperty("--nav-height");
            return;
        }
        root.style.setProperty("--nav-height", `${height}px`);
        return () => root.style.removeProperty("--nav-height");
    });
</script>

{#if visible}
    <nav class="nav" bind:clientHeight={height}>
        {#if canGoBack}
            <button class="back" onclick={onback}>
                <span aria-hidden="true">‹</span>
                {t("header.back")}
            </button>
        {/if}
        {#if cancellable}
            <button class="cancel" onclick={oncancel}>{t("header.cancel")}</button>
        {/if}
    </nav>
{/if}

<style>
    .nav {
        position: sticky;
        top: calc(var(--header-height) + var(--banner-height) + env(safe-area-inset-top));
        z-index: 2;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.5rem;
        padding: 0.3rem calc(0.5rem + env(safe-area-inset-right)) 0.3rem
            calc(0.5rem + env(safe-area-inset-left));
        background: var(--surface);
        border-bottom: 1px solid var(--border);
    }

    /* Held sideways, a phone keeps only the header: with the keyboard open
       the count field had no room left. The height below follows in 'style.css'. */
    @media (max-height: 30rem) {
        .nav {
            position: static;
        }
    }

    /* Big enough for the thumb and clearly recognisable as the way back. */
    .back {
        display: flex;
        align-items: center;
        gap: 0.2rem;
        min-height: 2.75rem;
        padding: 0.4rem 0.8rem 0.4rem 0.6rem;
        border: 1px solid var(--border);
        border-radius: 999px;
        background: var(--selected);
        color: var(--accent);
        font-weight: 600;
    }

    .back span[aria-hidden] {
        font-size: 1.35rem;
        line-height: 1;
    }

    /* On the right also without a way back. */
    .cancel {
        min-height: 2.75rem;
        margin-left: auto;
        padding: 0.4rem 0.9rem;
        border-radius: 999px;
    }
</style>
