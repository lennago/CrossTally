/**
 * The selectors and ways through the app and the website that the end-to-end
 * tests and 'bin/screenshots.mjs' share.
 *
 * Without 'expect': '@playwright/test' runs only under its own runner, and the
 * screenshots are a plain script. If the header bar or the login changes, it
 * changes here once, and both follow.
 */

// A row of the app's lists, and the title in its header bar that changes with every level.
export const ROW = "button.row";
export const HEADING = "header.header strong";

/** The row with exactly this title, as the app's list shows it. */
export function rowTitled(page, title) {
    return page.locator(ROW).filter({ has: page.getByText(title, { exact: true }) });
}

/** The headers for the API, with a token of this account. Throws where it is refused. */
export async function apiHeaders(request, account) {
    const answer = await request.post("/api/v1/token/", { data: account });
    if (!answer.ok()) throw new Error(`Anmeldung an der API gescheitert: ${answer.status()}`);
    return { Authorization: `Bearer ${(await answer.json()).access}` };
}

/** The inventories this account sees, as the app lists them. */
export async function inventories(request, account) {
    const headers = await apiHeaders(request, account);
    return await (await request.get("/api/v1/inventuren/", { headers })).json();
}

/** The website's login form, filled in. Sending it is the caller's. */
export async function fillWebsiteLogin(page, account) {
    await page.goto("/accounts/login/");
    await page.locator("input[name=username]").fill(account.username);
    await page.locator("input[name=password]").fill(account.password);
}
