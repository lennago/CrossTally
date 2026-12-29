/*
 * Filters act at once, and the search already while typing.
 *
 * The same trick as in 'instant_actions.js': submitted is the same form,
 * only via 'fetch', and from the response the list area '[data-liste]' and
 * the places with '[data-ersetzen]' are taken over. So still only the
 * template renders: no second truth about what a row looks like, and
 * without JavaScript "Apply" remains the way.
 *
 * The form itself is never replaced: otherwise the cursor would be out of
 * the search field after every letter.
 */
(function () {
  const formular = document.querySelector("form[data-filter]");
  const bereich = document.querySelector("[data-liste]");
  if (!formular || !bereich || !window.fetch || !window.DOMParser) return;

  // "Apply" now has nothing to do, because the filter is already applied.
  for (const knopf of formular.querySelectorAll("[data-anwenden]"))
    knopf.hidden = true;

  //: This long after the last keystroke is waited. Short enough to feel
  //: "live", long enough that a typed word does not trigger six requests.
  const WARTEN = 250;
  let uhr = null;
  let laufende = null;
  let gesucht = false; // Enter in the search: told once the list is there

  function ziel() {
    // Empty fields do not belong in the address. They only make it long.
    // The page number drops away by itself: it is not in the form, and
    // after a change page seven would be wrong anyway.
    //
    // A multiple selection that matches its default stays out too: without
    // an entry exactly this default applies on the server, and forty-five
    // product groups would make the address unreadable.
    const wieVorgabe = new Set();
    for (const wahl of formular.querySelectorAll("[data-sammelwahl]")) {
      const haken = [
        ...wahl.querySelectorAll("input[type=checkbox][data-vorgabe]"),
      ];
      if (
        haken.length &&
        haken.every((h) => h.checked === (h.dataset.vorgabe === "1"))
      ) {
        wieVorgabe.add(haken[0].name);
      }
    }
    const daten = new URLSearchParams();
    for (const [name, wert] of new FormData(formular)) {
      if (wert && !wieVorgabe.has(name)) daten.append(name, wert);
    }
    const abfrage = daten.toString();
    return window.location.pathname + (abfrage ? `?${abfrage}` : "");
  }

  async function anwenden() {
    // Open input on this page (unsaved notes, a row button on its way) has
    // to go out before the list comes anew and overwrites it ('shared.js').
    // The filter fetches anyway: its address is another than the one their
    // answers bring.
    await window.ersetzenAbwarten();

    const adresse = ziel();
    if (laufende) laufende.abort();
    const diese = new AbortController();
    laufende = diese;
    // An overtaken search takes its veil along ('shared.js'). Until 10/2026
    // its timer went on running, and the list turned grey and stayed so.
    const schleierAus = window.schleier(bereich);
    try {
      const { seite: frisch } = await window.seiteHolen(adresse, {
        signal: diese.signal,
      });
      const neu = frisch.querySelector("[data-liste]");
      if (!neu) throw new Error("Listenbereich fehlt");
      bereich.innerHTML = neu.innerHTML;

      // Carry the address along so reloading, bookmarking and passing on
      // hit the filtered state.
      window.history.replaceState(null, "", adresse);

      // Hit count and the like outside the list, then the news with the
      // whole response for whoever computes with the numbers ('refresh.js').
      window.ersetzen(frisch);
      if (gesucht) document.dispatchEvent(new CustomEvent("liste-gesucht"));
      gesucht = false;
    } catch (fehler) {
      // An aborted run is the normal case while typing. The session has
      // expired ('StaffOnlyMiddleware'): with open notes the page stays, and
      // their state says so ('notes.js'). Otherwise the ordinary way leads
      // to the sign-in, and that page says why ('login_notice.js'). So do
      // other errors.
      if (fehler.name === "AbortError") return;
      if (fehler.status === 401 && !window.abgemeldetGehen()) return;
      formular.submit();
    } finally {
      schleierAus();
    }
  }

  function anstossen(verzoegert) {
    clearTimeout(uhr);
    uhr = setTimeout(anwenden, verzoegert ? WARTEN : 0);
  }

  // Selection lists act at once, typing after a short pause. Tom Select
  // reports its changes as 'change' on the real field as well. Except
  // the multiple selections ('[data-sammelwahl]'): there only "Apply"
  // acts, otherwise every tick would trigger a search of its own.
  formular.addEventListener("change", (ereignis) => {
    if (ereignis.target.closest("[data-sammelwahl]")) return;
    anstossen(
      ereignis.target.type === "search" ||
        ereignis.target.tagName === "TEXTAREA",
    );
  });
  formular.addEventListener("input", (ereignis) => {
    if (ereignis.target.closest("[data-sammelwahl]")) return;
    if (ereignis.target.tagName === "INPUT") anstossen(true);
  });

  // The enter key in the search field should not reload the page, because
  // the result is already there. Where rows are typed in, it leads into the
  // first one found ('row_keys.js').
  formular.addEventListener("submit", (ereignis) => {
    ereignis.preventDefault();
    gesucht = document.activeElement?.type === "search";
    anstossen(false);
  });
})();
