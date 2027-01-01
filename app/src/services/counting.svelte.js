/**
 * The working state of an inventory, as all views see it.
 *
 * Loaded once, everywhere the same source: the views compute their grouping
 * from it themselves ('progress.js'). Displayed is always the state from
 * the storage: the network only refreshes it.
 */

import { SignedOutMeanwhile, guarded } from "./api.js";
import { containerGroups } from "./containers.js";
import { savedDrafts } from "./draft_backup.js";
import { inventoryProgress } from "./progress.js";
import { currentMark, db, remember, remembered } from "./storage.js";
import {
    fetchInventories as fetchInventoryList,
    fetchRemarks,
    fetchReview,
    hasPendingJobs,
    fetchMasterData,
    inUse,
    fetchPositions,
    quantityConflicts,
    rejectedJobs,
    removeInventory,
    sending,
    submit,
} from "./sync.js";
import { t } from "./language.svelte.js";

/** The state before anything is loaded, at the start and after 'close'. */
function initial() {
    return {
        inventoryId: null,
        inventory: null,
        //: What is pending: the list of the own inventories. It stands here and not
        //: in the page so the background sync takes it along: whoever has the app
        //: open while someone creates an inventory would otherwise never see it.
        inventories: [],
        //: How far each of them is, per number, for the start page.
        progress: {},
        positions: [],
        masterData: null,
        //: The review list of the open inventory as last fetched, or null.
        review: null,
        pending: 0,
        //: Whether the last sync got through. That stands as an icon in the bar.
        //: A notice banner would shift the content, and in storage offline is the
        //: normal case, not worth a message.
        online: true,
        //: What the server rejected. That does not vanish by itself. It belongs
        //: told to someone, otherwise a counted value is missing in the end.
        rejected: 0,
        //: Rows in which someone else had already counted. Here someone has to
        //: decide what happens with the own number.
        quantityConflicts: 0,
        //: Typed but never adopted because the app died before. At the top stands
        //: a notice that leads back to the form.
        drafts: [],
        //: When was last really synced, the information in the sync window.
        lastSynced: null,
        message: "",
        //: The open inventory left the count while its entry form was open. The
        //: form stays with a notice, so nothing typed is lost ('App.svelte').
        //: Leaving it leads to the list.
        outOfCount: false,
        //: Why the list came up: the open inventory left the count ('markGone').
        //: The key of its text and the inventory. Unlike 'message' it outlives
        //: the next sync (until 10/2026 nobody ever read it). It goes once another
        //: inventory opens or this one is counted again.
        notice: null,
        loading: false,
        //: Whether a sync has run through since the start, however it ended. The
        //: list says "nothing pending" only after that, not before the first answer.
        synced: false,
        //: Whether the state from the storage is there yet. The entry form builds
        //: its draft from it. Before loading an empty one would arise, and on
        //: confirming it would create new rows instead of changing the existing ones.
        loaded: false,
    };
}

export const counting = $state(initial());

/**
 * Forget everything that belongs to the running inventory, on switch or sign-out.
 *
 * The counts of the account too: what waits, what was refused, the questions
 * and the last sync. A run on its way during a sign-out does not count anew
 * ('refresh'). Until 10/2026 they stayed, and the login form said an entry of
 * the previous account still waited, after its storage had been cleared.
 */
export function close() {
    // Every field, so none added later is forgotten here. Except a run on
    // its way ('loading'): it ends by itself and does not count anew.
    Object.assign(counting, { ...initial(), loading: counting.loading });
}

//: Who hears of the two events of a sync: the frame ('App.svelte'). They are
//: no state: each happens once and is answered once. Kept as a field that an
//: effect read and reset, two of them before its run became one, and a page
//: mounted without the frame never saw the field reset.
const listeners = { signedOut: new Set(), gone: new Set() };

function listen(kind, callback) {
    listeners[kind].add(callback);
    return () => listeners[kind].delete(callback);
}

function tell(kind) {
    for (const callback of [...listeners[kind]]) callback();
}

/**
 * The server no longer knows the sign-in: token expired or blocked. The
 * queue waits. The app leads to the login, and nothing that was counted is
 * lost in the process. Returned is the way to stop listening.
 */
export function onSignedOut(callback) {
    return listen("signedOut", callback);
}

/** Says that the sign-in no longer applies, to whoever listens ('onSignedOut'). */
export function reportSignedOut() {
    tell("signedOut");
}

/**
 * The open inventory left the count on the way (closed, deleted or taken
 * back into preparation): there is nothing more to do here, and the app
 * goes back to the list. An open entry form stays first ('outOfCount').
 */
export function onGone(callback) {
    return listen("gone", callback);
}

export async function open(inventoryId) {
    if (counting.inventoryId === inventoryId) return;
    counting.notice = null;
    // Another inventory: its form is not the one left out of the count, and
    // the empty master data below must not lead to the list ('App.svelte').
    counting.outOfCount = false;
    counting.loaded = false;
    counting.inventoryId = inventoryId;
    counting.positions = [];
    counting.masterData = null;
    counting.review = null;
    await loadFromStorage();
    await refresh();
}

/**
 * What is in the storage works without reception too.
 *
 * Everything at once: every inventory with all its rows, for the progress
 * of the start page. Right after a sync and a saved form. A change of the
 * review list reloads only its part ('inReview'), or every note would read
 * a thousand rows to show one.
 */
export async function loadFromStorage() {
    await loadCounts();
    counting.inventories = await db.inventories.toArray();
    const progress = {};
    for (const inventory of counting.inventories) {
        const rows = await db.positions.where("inventur_id").equals(inventory.id).toArray();
        progress[inventory.id] = inventoryProgress(inventory, rows);
    }
    counting.progress = progress;

    const id = counting.inventoryId;
    if (id === null) return;
    counting.inventory = (await db.inventories.get(id)) ?? null;
    counting.positions = await db.positions.where("inventur_id").equals(id).toArray();
    counting.masterData = (await db.masterData.get(id)) ?? null;
    counting.review = (await db.reviews.get(id)) ?? null;
    counting.loaded = true;
}

/** What waits, what was refused, the questions, the drafts and the last sync. */
async function loadCounts() {
    counting.pending = await db.queue.count();
    counting.rejected = (await rejectedJobs()).length;
    counting.quantityConflicts = (await quantityConflicts()).length;
    counting.drafts = await savedDrafts();
    counting.lastSynced = await remembered("last_synced");
}

/**
 * An entry in the review list: stored and queued by 'change', sent at once,
 * and its list shown anew with the counts of what waits.
 *
 * In one place, so no entry of the list forgets to show itself. Until
 * 12/2026 the page reloaded the whole storage after every note.
 */
export async function inReview(change) {
    await change();
    await submit();
    await loadCounts();
    const id = counting.inventoryId;
    if (id === null) return;
    counting.review = (await db.reviews.get(id)) ?? null;
}

//: What a run leaves the next one ('refresh'), in one place.
//:
//: 'review': whose review list was asked for and has not come yet, an
//: inventory's number, or 'NEXT_OPEN' when it was asked before any was open.
//: A locked inventory opens on its review list, and the list may ask first.
//: That wish waits for the inventory that opens. Bound to the number, a wish
//: fetches no other inventory's list, and it goes once another is open.
//:
//: 'again': a sync was asked for while one was running, so once more right
//: after it. Otherwise a language switch or a newly opened inventory would
//: wait for the next round, up to twenty seconds, with a list in two
//: languages. Not for the clock and the app coming back into view
//: ('background'): the next round comes anyway, and on a slow connection
//: one sync would follow the other without a pause.
//:
//: 'online': the network came back while a run was on its way, so one more
//: after it, whether it got through or not ('connectionBack').
//:
//: 'sending': the same for a saved entry on its way without a run. The
//: sending whose end is waited for, or null.
const NEXT_OPEN = "next";
const wishes = { review: null, again: false, online: false, sending: null };

/** Whether the waiting wish for a review list is for this inventory. */
function reviewWantedHere(id) {
    return id !== null && (wishes.review === id || wishes.review === NEXT_OPEN);
}

//: While the review list is open: which of its rows someone is working in
//: right now. Each run then takes over the remarks of others into the rest
//: ('watchRemarks'). Null while the list is closed.
let remarksKeep = null;

/**
 * The review list is open: every sync brings the remarks of other devices.
 *
 * Notes, differences by hand and "target counts" come in, the numbers do
 * not. Two people typing differences into the same list otherwise each saw
 * an old state, and every entry the other had made meanwhile ended in a
 * conflict. 'keep' names the rows nobody may write into now, because
 * someone types there. Returned is the way to stop.
 */
export function watchRemarks(keep) {
    remarksKeep = keep;
    return () => {
        if (remarksKeep === keep) remarksKeep = null;
    };
}

/**
 * Submit what lies here and fetch what changed, for **all** running
 * inventories, not only the open one.
 *
 * Whoever did not tap a house before the walk into storage should still be
 * able to count there, without network. That is why count positions and
 * master data of every inventory one is assigned to lie here. Normally that
 * is one house, at worst all. That is a few hundred kilobytes the first
 * time, afterwards only what changed. The open one comes first, so its view
 * does not wait for the others. On the side the start page thus has the
 * progress of every house, including what is not sent yet here.
 *
 * A run is four steps: send, fetch the inventories ('fetchInventories'),
 * the review list or its remarks ('fetchReviewPart'), and what the next run
 * owes ('settleWishes'). It belongs to the storage it started on ('taken').
 * Signed out meanwhile, it writes nothing more and leaves the state of the
 * next sign-in alone.
 *
 * **The review list comes only on request** ('review'): when its page opens
 * and with the button in the header. The server computes it over every
 * device, which is too much for every twenty seconds, and as on the website
 * the numbers should not move while someone reads them. It does not decide
 * whether the sync got through: when the counts went out and the rows came,
 * the sync stands, and the list waits for the next round.
 */
export async function refresh({ masterData = false, review = false, background = false } = {}) {
    // Asked for while a sync runs: it comes right after, not with the next button.
    if (review) wishes.review = counting.inventoryId ?? NEXT_OPEN;
    if (counting.loading) {
        if (!background) wishes.again = true;
        return;
    }
    counting.loading = true;
    const taken = currentMark();
    const id = counting.inventoryId;
    // Only for the inventory that is open now: a run that started on the
    // previous one does not take the wish with it. The page asks again as
    // soon as another inventory opens ('Review.svelte').
    const withReview = reviewWantedHere(id);
    //: Whether the run failed. Then nothing is repeated at once.
    let failed = false;
    try {
        await submit(taken);
        if (!(await fetchInventories(id, masterData, taken))) {
            wishes.review = null;
            await markGone(id, taken);
            return;
        }
        failed = !(await fetchReviewPart(id, withReview, taken));
        counting.online = true;
        counting.message = "";
        await guarded(taken, () => remember("last_synced", new Date().toISOString()));
    } catch (error) {
        failed = true;
        noteFailure(error);
    } finally {
        counting.loading = false;
        await settleWishes(taken, failed);
    }
}

/**
 * The list of inventories, and per inventory its master data and rows, the
 * open one first. 'false' where the open one ('id') is no longer listed.
 *
 * The list comes along every time: an inventory created while the app lies
 * open would otherwise never appear.
 *
 * **The master data comes once per inventory**, and anew only where someone
 * asks for it ('masterData', the button in the header bar) or the server
 * rejected a new row built from it ('outdated', 'sync/inventories.js'). It
 * changes rarely, and fetching it every twenty seconds would cost more than
 * it brings. A fetch that fails leaves what lies here.
 */
async function fetchInventories(id, masterData, taken) {
    const ids = (await fetchInventoryList(taken)).map((inventory) => inventory.id);
    // Counted again: what the notice says no longer holds.
    if (ids.includes(counting.notice?.inventoryId)) counting.notice = null;
    if (id !== null && !ids.includes(id)) return false;
    ids.sort((left, right) => Number(right === id) - Number(left === id));
    for (const inventoryId of ids) {
        try {
            // Anew also where the master data does not name the inventory
            // types yet: stored by an older version.
            const stored = await db.masterData.get(inventoryId);
            if (masterData || stored?.outdated || !stored?.inventurarten) {
                await fetchMasterData(inventoryId, taken);
            }
            await fetchPositions(inventoryId, taken);
        } catch (error) {
            // Closed between list and fetch: then away with it, unless
            // numbers or a draft still wait for it ('inUse').
            if (error.status !== 404) throw error;
            if (inventoryId === id) return false;
            if (!(await inUse(inventoryId))) await removeInventory(inventoryId, taken);
        }
    }
    return true;
}

/**
 * The review list where it was asked for, otherwise the remarks of others
 * while the list is open ('watchRemarks'). 'false' where the list failed:
 * the wish stays for the next round, and none follows at once.
 *
 * Neither decides whether the sync got through. A sign-in that no longer
 * holds does: whoever reads the list signs in first.
 */
async function fetchReviewPart(id, withReview, taken) {
    if (id === null || counting.inventoryId !== id) return true;
    if (withReview) {
        try {
            await fetchReview(id, taken);
            if (reviewWantedHere(id)) wishes.review = null;
        } catch (error) {
            if (error instanceof SignedOutMeanwhile || error.isSignedOut) throw error;
            return false;
        }
    } else if (remarksKeep) {
        try {
            // Switched elsewhere: the columns differ, the whole list comes.
            if ((await fetchRemarks(id, remarksKeep(), taken)) === "switched") {
                wishes.review = id;
            }
        } catch (error) {
            if (error instanceof SignedOutMeanwhile || error.isSignedOut) throw error;
            // Like the list: the remarks wait for the next round.
        }
    }
    return true;
}

/** The device lost its network and says so itself: the icon need not wait for a failed sync. */
export function connectionLost() {
    counting.online = false;
    // The round held for it would only fail. The next "online" brings one.
    wishes.online = false;
    wishes.sending = null;
}

/**
 * The device has network again: what waits goes out now.
 *
 * During a run the wish waits for its end. The run may have broken off its
 * sending while the network was still missing and then fetched the list
 * through the network that came back. It counts as good, and the quantity
 * still waits. Until 01/2027 it went out with the clock, up to twenty
 * seconds later. One round per return: it does not ask for another, so a
 * network that only seems to be back causes no loop.
 *
 * A saved entry goes out by itself, without a run ('submit' in 'draft.js').
 * If that one still hangs in the dead spot, the round now fetches the lists
 * but sends nothing, for only one sends at a time. So one more follows once it
 * is through, if something still waits then.
 */
export function connectionBack() {
    if (counting.loading) {
        wishes.online = true;
        return;
    }
    void onceSent(sending());
    void refresh({ background: true });
}

/** One more round after a sending that was on its way when the network came back. */
async function onceSent(onItsWay) {
    if (!onItsWay || wishes.sending === onItsWay) return;
    wishes.sending = onItsWay;
    const taken = currentMark();
    // How it ended does not matter, only whether something is left.
    await onItsWay.catch(() => {});
    // The network gone again, the sign-in expired, or another "online" since.
    if (wishes.sending !== onItsWay) return;
    wishes.sending = null;
    if (taken !== currentMark() || !(await db.queue.count())) return;
    if (counting.loading) wishes.online = true;
    else void refresh({ background: true });
}

/** What a failed run says: nothing for a sign-out here, the login for an expired one. */
function noteFailure(error) {
    // Signed out during the run: nothing of it is this window's business
    // any more. Another window's sign-out reloads this one ('api.js').
    if (error instanceof SignedOutMeanwhile) return;
    if (error.isSignedOut) {
        // Do not show as a fault: only the sign-in is missing, and whoever
        // reads the message fetches it.
        counting.message = "";
        // The round after "online" would only meet the same refusal.
        wishes.online = false;
        wishes.sending = null;
        reportSignedOut();
        return;
    }
    counting.online = false;
    // Only real errors are worth a message. No network shows the icon.
    counting.message = error.status === 0 ? "" : t("error.sync");
}

/**
 * After a run: the state from the storage, and the next run if one is owed.
 *
 * Only once the list from the storage stands is the run "synced": "nothing
 * pending" would otherwise show for a moment before it. The wish of an
 * inventory that is no longer open goes. A wish made during this run, after
 * it had decided, brings one more run, but only after a run that got
 * through. After a failure it waits for the next sync (the clock, "online",
 * coming back): a review list that failed would otherwise be asked for again
 * as fast as the network refused, on every page of the inventory. Only a
 * network that came back during the run brings one after a failure too: the
 * failure may be from before ('connectionBack').
 *
 * This window signed out during the run: what stands here now belongs to
 * the next sign-in, and the run has nothing to say.
 */
async function settleWishes(taken, failed) {
    if (taken !== currentMark()) {
        wishes.again = false;
        wishes.online = false;
        return;
    }
    await loadFromStorage();
    counting.synced = true;
    if (wishes.review !== NEXT_OPEN && wishes.review !== counting.inventoryId) {
        wishes.review = null;
    }
    const again = !failed && (wishes.again || reviewWantedHere(counting.inventoryId));
    const networkBack = wishes.online;
    wishes.again = false;
    wishes.online = false;
    if (again) void refresh();
    else if (networkBack) connectionBack();
}

/**
 * The open inventory is no longer listed: closed, deleted, or taken back
 * into preparation. No way leads on in it, so to the list. Why, the list
 * says on top ('notice'), also after the next sync.
 *
 * With numbers still waiting for it, everything stays in the storage: they
 * go out once the count runs again ('submit' holds them until then). Until
 * 10/2026 the storage was cleared regardless, and the numbers with it. A
 * draft keeps it too, until its person saves or discards it ('inUse').
 */
async function markGone(id, taken) {
    const waiting = await hasPendingJobs(id);
    if (!(await inUse(id))) await removeInventory(id, taken);
    counting.online = true;
    counting.notice = { key: waiting ? "error.on_hold" : "error.gone", inventoryId: id };
    tell("gone");
}

/** The rows of an article at a location. */
export function rowsOf(locationId, articleId) {
    return counting.positions.filter(
        (position) => position.location_id === locationId && position.artikel_id === articleId,
    );
}

export function articleFromMasterData(articleId) {
    return (counting.masterData?.artikel ?? []).find((article) => article.id === articleId) ?? null;
}

export function locationFromMasterData(locationId) {
    return (counting.masterData?.orte ?? []).find((location) => location.id === locationId) ?? null;
}

/** What this article can be weighed in, grouped, see 'containers.js'. */
export function containerGroupsOf(article) {
    return containerGroups(article, counting.masterData?.behaelter);
}
