<script>
    /**
     * How far a group is counted: bar, number and colour.
     *
     * The colour is the actual information: on the walk through storage one
     * sees at a glance where nothing stands yet.
     */
    let { total, counted, state } = $props();
</script>

<div class="progress {state}">
    <div class="bar">
        <!-- 'style:' sets via the CSSOM, because a 'style' attribute would be
             blocked by the policy. -->
        <div style:width="{total ? (counted / total) * 100 : 0}%"></div>
    </div>
    <span class="count">{counted}/{total}</span>
    {#if total && counted === total}
        <!-- Drawn, so it sits the same in every font. The numbers say it as well. -->
        <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M3 8.5l3.4 3.4L13 4.5" />
        </svg>
    {/if}
</div>

<style>
    .progress {
        display: flex;
        align-items: center;
        gap: 0.5rem;
        min-width: 6rem;
    }

    .bar {
        flex: 1;
        height: 0.375rem;
        border-radius: 999px;
        background: var(--border);
        overflow: hidden;
    }

    .bar div {
        height: 100%;
        background: currentColor;
    }

    .count {
        font-variant-numeric: tabular-nums;
        font-size: 0.8rem;
        color: var(--muted);
    }

    svg {
        flex: none;
        width: 0.9rem;
        height: 0.9rem;
        fill: none;
        stroke: currentColor;
        stroke-width: 2.2;
        stroke-linecap: round;
        stroke-linejoin: round;
    }

    .empty {
        color: var(--open);
    }

    .partial {
        color: var(--partial);
    }

    .done {
        color: var(--done);
    }
</style>
