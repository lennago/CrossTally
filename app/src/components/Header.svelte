<script>
    /**
     * The header bar: left where one stands, right the account and the sync.
     *
     * The same on every page. Back and "Cancel" stand in the row below it
     * ('NavBar.svelte'): until 12/2026 "Cancel" took the place of the sync in
     * the entry form, and whoever counted did not see the connection.
     *
     * Big enough for the thumb: it is used standing, with one hand.
     */
    import { counting } from "../services/counting.svelte.js";
    import { t } from "../services/language.svelte.js";

    import RefreshButton from "./RefreshButton.svelte";
    import SyncState from "./SyncState.svelte";

    let {
        title,
        subtitle = "",
        accountName,
        menuOpen = false,
        onmenu,
        onsync,
        onrefresh,
    } = $props();
</script>

<header class="header">
    <span class="middle">
        <strong>{title}</strong>
        {#if subtitle}<span class="small">{subtitle}</span>{/if}
    </span>
    <span class="right">
        <!-- 'data-account-toggle': a press here is no press outside the
             menu, which would close it and open it again at once. -->
        <button class="account" data-account-toggle aria-expanded={menuOpen} onclick={onmenu}>
            {accountName}
        </button>
        <!-- Green means: the state is out. Yellow means: it waits.
             Counting goes on, that is the normal case in storage. -->
        <button
            class="sync-state"
            onclick={onsync}
            title={counting.online
                ? t("sync_state.online")
                : counting.pending
                  ? t("sync_state.offline_pending", { n: counting.pending })
                  : t("sync_state.offline")}
            aria-label={t("header.sync")}
        >
            <SyncState
                online={counting.online}
                pending={counting.pending}
                conflicts={counting.rejected + counting.quantityConflicts}
            />
        </button>
        <RefreshButton onclick={onrefresh} running={counting.loading} />
    </span>
</header>

<style>
    .account {
        padding: 0.3rem 0.5rem;
        border: none;
        border-radius: 999px;
        background: none;
        color: var(--muted);
        font-size: 0.8rem;
    }

    .header {
        position: sticky;
        top: 0;
        z-index: 2;
        display: flex;
        align-items: center;
        gap: 0.5rem;
        min-height: var(--header-height);
        /* As an installed app there is no browser bar any more: the content
           then starts below the clock and the notch ('viewport-fit=cover').
           The insets at the top and the sides keep the bar clear of them.
           In the browser they are zero and change nothing. */
        padding: calc(0.35rem + env(safe-area-inset-top)) calc(0.5rem + env(safe-area-inset-right))
            0.35rem calc(0.5rem + env(safe-area-inset-left));
        background: var(--surface);
        border-bottom: 1px solid var(--border);
    }

    .middle {
        flex: 1;
        min-width: 0;
        padding-left: 0.25rem;
    }

    .middle strong,
    .middle .small {
        display: block;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }

    .small {
        font-size: 0.78rem;
        color: var(--muted);
    }

    .right {
        display: flex;
        align-items: center;
        gap: 0.4rem;
    }

    .sync-state {
        display: flex;
        align-items: center;
        gap: 0.25rem;
        min-height: 2.25rem;
        padding: 0.3rem 0.5rem;
        border: 1px solid transparent;
        border-radius: 999px;
        background: none;
        line-height: 1;
    }
</style>
