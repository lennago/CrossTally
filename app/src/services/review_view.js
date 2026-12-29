/**
 * How someone left the review list: search, filter and the opened article.
 *
 * From a deviation the way leads into the entry form, and back to the list.
 * The page is torn down on that way. Without this, whoever corrects the
 * third deviation started at the top of all articles again. Only the last
 * inventory is remembered, and only until the app is closed.
 */

const EMPTY = { term: "", filter: "all", article: null };

let last = { inventoryId: null, ...EMPTY };

export function rememberView(inventoryId, view) {
    last = { ...EMPTY, ...view, inventoryId };
}

export function rememberedView(inventoryId) {
    const { term, filter, article } = last.inventoryId === inventoryId ? last : EMPTY;
    return { term, filter, article };
}
