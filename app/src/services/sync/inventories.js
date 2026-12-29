/**
 * The inventories on the device: the list, their master data, and clearing away.
 *
 * Part of the sync ('sync.js'). What the server no longer names goes here,
 * unless numbers or a draft still wait for it.
 */

import { get, guarded } from "../api.js";
import { forgetDrafts, savedDrafts } from "../draft_backup.js";
import { SYNC_MARK, currentMark, db, forget } from "../storage.js";

//: What was switched in this window: inventory → field → its value and when.
//: Counted, not timed: only the order of requests and switches matters.
const switched = new Map();
let moment = 0;

/** The moment a request leaves. To be taken right before it, see 'asSwitched'. */
export function nextMoment() {
    return ++moment;
}

/** The server confirmed a switch ('switchLock', 'switchManualDifference'). */
export function noteSwitch(inventoryId, field, value) {
    const fields = switched.get(inventoryId) ?? {};
    switched.set(inventoryId, { ...fields, [field]: { value, at: nextMoment() } });
}

/**
 * An answer of the server, with what was switched here since it was asked for.
 *
 * A switch goes straight to the server, past the sync. An answer asked for
 * before the switch and stored after it still carried the old value: until
 * 12/2026 an inventory just opened stood there as locked again, until the
 * next sync. An answer asked for later knows the switch, and what it says
 * applies, also where someone else switched back.
 */
export function asSwitched(inventoryId, data, asked) {
    const later = Object.entries(switched.get(inventoryId) ?? {})
        .filter(([, entry]) => entry.at > asked)
        .map(([field, entry]) => [field, entry.value]);
    return later.length ? { ...data, ...Object.fromEntries(later) } : data;
}

export async function fetchInventories(taken = currentMark()) {
    const asked = nextMoment();
    const inventories = await get("/inventuren/", taken);
    await guarded(taken, async () => {
        for (const inventory of inventories) await storeInventory(inventory, asked);
        await cleanUp(inventories.map((inventory) => inventory.id));
    });
    return inventories;
}

/**
 * An inventory as the server sends it, in the list or with its rows
 * ('fetchPositions'). Inside a guarded step.
 *
 * Both answers go through here: every field the server names, without the
 * rows, normalised in one place. Written out field by field in one of them,
 * a field the server adds would stand there after the list and be gone
 * after the rows, until the next round.
 *
 * 'asked' is the moment its request left ('nextMoment').
 */
export async function storeInventory(row, asked) {
    const { zaehlpositionen: _rows, ...inventory } = asSwitched(row.id, row, asked);
    await db.inventories.put({ ...inventory, gesperrt: inventory.gesperrt === true });
}

/**
 * The server refused a count because the inventory is locked.
 *
 * The list says so too, but only with the next sync. Until 12/2026 the app
 * took numbers for up to twenty seconds more, with nothing but a small "1"
 * beside the arrows. Inside a guarded step.
 */
export async function markLocked(inventoryId) {
    const inventory = await db.inventories.get(inventoryId);
    if (inventory) await db.inventories.put({ ...inventory, gesperrt: true });
}

/**
 * What the server no longer names is settled here.
 *
 * Closed and deleted inventories would otherwise stay in the storage
 * forever and reappear as a choice in the next dead spot, with numbers
 * nobody can change any more. Cleared away only **after a successful
 * response**: without network nobody here knows what still applies.
 *
 * An inventory for which jobs still lie in the queue stays: first what was
 * counted has to go out. It is marked as waiting for the count ('held'),
 * because its stored state still says "counting" (until 10/2026 the list
 * showed it so). Listed again, it comes from the server without the mark.
 *
 * One that only a draft keeps ('inUse') stays for its form, but the list of
 * inventories no longer offers it ('draftOnly'): nothing says it will be
 * counted again, it may be closed for good. The notice of the draft leads
 * to it. Its review list goes. Until 10/2026 such an inventory stood in the
 * list as waiting for the count, with its review list, closed or not.
 *
 * Its lock goes too. The app holds back the draft of a locked inventory
 * until the lock opens ('App.svelte'), and the lock of one no longer listed
 * never opens. Until 10/2026 nothing then led to the draft, and the
 * inventory stayed with its rows until someone signed out. Listed again, it
 * comes from the server with its own.
 */
export async function cleanUp(current) {
    const keep = new Set(current);
    const waiting = await inventoriesWithJobs();
    const drafted = new Set((await savedDrafts()).map((draft) => draft.inventoryId));
    const gone = [];
    for (const inventory of await db.inventories.toArray()) {
        if (keep.has(inventory.id)) continue;
        if (waiting.has(inventory.id)) {
            if (!inventory.held || inventory.draftOnly) {
                await db.inventories.update(inventory.id, { held: true, draftOnly: false });
            }
        } else if (drafted.has(inventory.id)) {
            // Also one set aside before its lock went along with it.
            if (!inventory.draftOnly || inventory.gesperrt) {
                const unlisted = { held: false, draftOnly: true, gesperrt: false };
                await db.inventories.update(inventory.id, unlisted);
                await db.reviews.delete(inventory.id);
            }
        } else {
            gone.push(inventory.id);
        }
    }
    for (const id of gone) await dropInventory(id);
    return gone;
}

/** Take an inventory including everything hanging on it out of the storage of 'taken'. */
export async function removeInventory(inventoryId, taken = currentMark()) {
    await guarded(taken, () => dropInventory(inventoryId));
}

async function dropInventory(inventoryId) {
    await forgetDrafts(inventoryId);
    await db.positions.where("inventur_id").equals(inventoryId).delete();
    await db.masterData.delete(inventoryId);
    await db.reviews.delete(inventoryId);
    await db.inventories.delete(inventoryId);
    await forget(SYNC_MARK(inventoryId));
}

/** For which inventories something is still pending. Those are not touched. */
async function inventoriesWithJobs() {
    const ids = new Set();
    for (const job of await db.queue.toArray()) {
        const id = await inventoryOf(job);
        if (id != null) ids.add(id);
    }
    return ids;
}

/** Whether numbers still wait to go out for this inventory. */
export async function hasPendingJobs(inventoryId) {
    return (await inventoriesWithJobs()).has(inventoryId);
}

/**
 * The inventories the storage keeps although the server no longer names
 * them: numbers wait to go out, or a draft waits for its person. A draft
 * goes only when someone saves or discards it. Until 10/2026 an inventory
 * that left the count took the draft of the open form with it.
 */
async function inventoriesInUse() {
    const ids = await inventoriesWithJobs();
    for (const draft of await savedDrafts()) ids.add(draft.inventoryId);
    return ids;
}

/** Whether the storage has to keep this inventory ('inventoriesInUse'). */
export async function inUse(inventoryId) {
    return (await inventoriesInUse()).has(inventoryId);
}

/** Which inventory a job belongs to, by its payload or its row. Null once the row is gone. */
export async function inventoryOf(job) {
    if (job.inventory != null) return job.inventory;
    if (job.payload?.inventur) return job.payload.inventur;
    const row = job.position == null ? null : await db.positions.get(job.position);
    return row?.inventur_id ?? null;
}

export async function fetchMasterData(inventoryId, taken = currentMark()) {
    const data = await get(`/inventuren/${inventoryId}/stammdaten/`, taken);
    await guarded(taken, () => db.masterData.put({ inventory_id: inventoryId, ...data }));
    return data;
}

/**
 * The master data of this inventory come anew with the next sync ('refresh').
 *
 * A new row is built from them: location, article and pack. When the server
 * rejects one, they are usually out of date. A product was merged and its
 * pack is gone, or an article was set inactive, and the search would offer
 * the same once more. Until 10/2026 that went on until someone tapped
 * "Refresh". What lies here stays until the new ones arrive: without network
 * the article can still be counted on another pack.
 */
export async function markMasterDataOutdated(inventoryId) {
    if (inventoryId != null) await db.masterData.update(inventoryId, { outdated: true });
}
