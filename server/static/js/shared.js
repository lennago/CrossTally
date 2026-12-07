/*
 * What the scripts that ask the server in the background share.
 *
 * **The request** ('imHintergrund'): marked as a script's
 * ('X-Requested-With: fetch'). The server then answers with a status where
 * it would otherwise lead to another page ('im_hintergrund' in
 * 'django_project/middleware.py'): 401 without a session, 403 without the
 * role. 'fetch' follows a redirect by itself, and the sign-in page answers
 * 200. Until 10/2026 a save in the background therefore counted as done
 * after the session had expired. What a 401 means stays with each script: a
 * save says so where it stands, and whatever brings the page anew leads to
 * the sign-in ('login_notice.js').
 *
 * **The CSRF token** ('csrfMarke') for a request a script sends, as the
 * browser holds it now. Django renews the token on signing in. A page that
 * was open before keeps the old one in its forms, and after signing in anew
 * in another tab Django refuses it (403). The cookie holds the current one at
 * the time of sending, and it stays readable for scripts
 * ('django_project/test_settings.py'). Without the cookie the page's own
 * token applies ('ersatz').
 *
 * Of two cookies of that name Django takes the last one, and so does this.
 * A second one can come from a site on a parent domain.
 *
 * **A page fetched anew** ('seiteHolen', 'ersetzen'): the filter, a row
 * button, "Refresh", "Refresh values" and the preview fetch the same page in
 * the background and take over parts of it. Until 12/2026 each wrote that
 * itself, and they disagreed: a row button announced 'liste:ersetzt' without
 * the fresh page, the filter with it. Now the places outside the area
 * ('data-ersetzen') and the event come from here, always with the page.
 *
 * **The veil** ('schleier'): an area turns grey while its request runs, but
 * only after a short while, or it would flicker on every click. It goes once
 * no request of that area is on its way any more.
 *
 * **Who holds open input** ('vorDemErsetzen', 'beiAbmeldung'): unsaved
 * notes, an order still being saved, a row button on its way. A fresh list
 * would overwrite them. Each holder registers here, and whoever replaces a
 * list or leaves for the sign-in asks all of them alike. Until 12/2026 every
 * script knew the holders it met by name, and the order of the script tags
 * decided.
 *
 * **The way to the sign-in** ('abgemeldetGehen'): after a 401 the page goes
 * to the sign-in, which says why the inputs are gone ('login_notice.js'),
 * unless a holder keeps the page and says so itself.
 *
 * A classic script and no module, like the others: they read their texts
 * from their own tag ('document.currentScript'), and a module has none. So
 * the helpers hang on 'window'. Every page includes this one before the
 * scripts that use it ('base.html').
 */
(function () {
  const NAME = "csrftoken=";

  window.csrfMarke = (ersatz) => {
    const eintraege = document.cookie
      .split("; ")
      .filter((teil) => teil.startsWith(NAME));
    const eintrag = eintraege[eintraege.length - 1];
    return eintrag ? decodeURIComponent(eintrag.slice(NAME.length)) : ersatz;
  };

  // What the caller passes (method, body, a signal to abort with, headers
  // of its own as a plain object) goes along unchanged.
  window.imHintergrund = (adresse, optionen = {}) =>
    fetch(adresse, {
      ...optionen,
      headers: { ...optionen.headers, "X-Requested-With": "fetch" },
      credentials: "same-origin",
    });

  const zerleger = window.DOMParser ? new DOMParser() : null;

  // The page at this address, parsed, and the answer it came with. Any
  // other status than success throws, with the status on the error: 401 is
  // the expired session ('abgemeldetGehen').
  window.seiteHolen = async (adresse, optionen) => {
    const antwort = await window.imHintergrund(adresse, optionen);
    if (!antwort.ok) {
      const fehler = new Error(antwort.status);
      fehler.status = antwort.status;
      throw fehler;
    }
    const seite = zerleger.parseFromString(await antwort.text(), "text/html");
    return { antwort, seite };
  };

  // After an area was taken over: the places outside it that follow along
  // (the hit count above the filter, say), then the news with the fresh page.
  // Whoever set something up on the rows sets it up again, and whoever
  // computes with the numbers learns what the server sent ('refresh.js').
  window.ersetzen = (frisch) => {
    for (const stelle of document.querySelectorAll("[data-ersetzen]")) {
      const dort = frisch.querySelector(
        `[data-ersetzen="${CSS.escape(stelle.dataset.ersetzen)}"]`,
      );
      if (dort) stelle.innerHTML = dort.innerHTML;
    }
    document.dispatchEvent(
      new CustomEvent("liste:ersetzt", { detail: frisch }),
    );
  };

  // Returns the function that takes the veil away again. Every request has a
  // timer of its own: until 10/2026 one served them all, and a second request
  // took it over. The area counts its requests: until 10/2026 the first
  // answer took the veil away while a second one was still waiting.
  const unterwegsJeBereich = new WeakMap();
  window.schleier = (bereich) => {
    unterwegsJeBereich.set(bereich, (unterwegsJeBereich.get(bereich) ?? 0) + 1);
    const uhr = setTimeout(() => bereich.classList.add("opacity-50"), 150);
    let fort = false;
    return () => {
      if (fort) return;
      fort = true;
      clearTimeout(uhr);
      const offen = unterwegsJeBereich.get(bereich) - 1;
      if (offen) {
        unterwegsJeBereich.set(bereich, offen);
        return;
      }
      unterwegsJeBereich.delete(bereich);
      bereich.classList.remove("opacity-50");
    };
  };

  // A holder answers true once nothing of its own stands in the way any
  // more, false if a request of its own brings the list anew anyway. Asked
  // one after the other, in the order they registered.
  const vorher = [];
  window.vorDemErsetzen = (halter) => vorher.push(halter);
  window.ersetzenAbwarten = async () => {
    for (const halter of vorher) if (!(await halter())) return false;
    return true;
  };

  // A holder answers true if it keeps the page after a 401: it has open
  // input and says so where it stands. Signed in anew in another tab, it
  // can still send. Until 10/2026 the notes were lost on the sign-in.
  const MARKE = "abgemeldet";
  const bleibende = [];
  window.beiAbmeldung = (halter) => bleibende.push(halter);
  window.abgemeldetGehen = () => {
    // Every holder hears it, so each one can say so at its place.
    const bleiben = bleibende.map((halter) => halter()).some(Boolean);
    if (bleiben) return false;
    try {
      window.sessionStorage.setItem(MARKE, "1");
    } catch (fehler) {
      // Blocked storage: then the sign-in does not say why.
    }
    return true;
  };

  // A conversion between two products, or between the house's unit and its
  // product, exists only where the two lie in different dimensions: pieces
  // against litres, not g against kg. One rule for the house unit, the import
  // plan and merging ('house_unit.js', 'import_plan.js', 'ware_merge.js'),
  // which only say where their dimensions come from. 'null' means nothing is
  // chosen yet. Hidden does not mean disabled: the browser sends the value
  // along anyway, so a remainder from an earlier choice is cleared.
  window.umrechnungRichten = (block, eigene, fremde, beschriften) => {
    const braucht = eigene != null && fremde != null && eigene !== fremde;
    block.hidden = !braucht;
    const feld = block.querySelector("input");
    if (!braucht && feld) feld.value = "";
    if (braucht) beschriften();
    return braucht;
  };

  // Where a page remembers its view (open groups, scroll height, query):
  // per tab, except on the check list. There work goes on over days, and it
  // says so with 'data-ansicht-dauerhaft' ('InventurPruefenView._ansicht').
  // 'null' if the browser blocks the storage. One place for 'expand.js' and
  // 'view_state.js', so a list never remembers its groups in one storage
  // and its scroll height in the other.
  window.ansichtsablage = () => {
    try {
      return document.querySelector("[data-ansicht-dauerhaft]")
        ? window.localStorage
        : window.sessionStorage;
    } catch (fehler) {
      return null;
    }
  };

  // A row that migrates between two columns goes back to its old place
  // ('data-reihe'), not to the end: the list is sorted, and whoever takes
  // a row out again looks for it where it stood. Moved is the element
  // itself, so the box in it stays the same and the form notices nothing.
  window.einsortieren = (zeile, ziel) => {
    const reihe = Number(zeile.dataset.reihe);
    const nachbar = [...ziel.children].find(
      (kind) => Number(kind.dataset.reihe) > reihe,
    );
    ziel.insertBefore(zeile, nachbar ?? null);
  };

  // For the sign-in page: whether a script came here because the session
  // had expired. Asked once, the mark is gone.
  window.abmeldungAbholen = () => {
    try {
      const gemerkt = window.sessionStorage.getItem(MARKE) === "1";
      window.sessionStorage.removeItem(MARKE);
      return gemerkt;
    } catch (fehler) {
      return false;
    }
  };

  // A message from a script looks like one from the server: the markup
  // comes from 'base.html' ('data-meldungsvorlage'), with a button to close
  // it. Success and info go by themselves, warnings and errors stay until
  // clicked away ('messages.js'). Until 12/2026 a script built its own, and
  // the warning about lost inputs vanished after five seconds.
  window.meldungZeigen = (text, stufe = "warning") => {
    const bereich = document.querySelector("[data-meldungen]");
    const vorlage = document.querySelector("template[data-meldungsvorlage]");
    if (!bereich || !vorlage) return;
    const huelle = vorlage.content.cloneNode(true);
    const meldung = huelle.querySelector(".alert");
    meldung.classList.add(`alert-${stufe}`);
    if (stufe === "success" || stufe === "info")
      meldung.dataset.vergaenglich = "";
    huelle.querySelector("[data-meldungstext]").textContent = text;
    bereich.replaceChildren(huelle);
  };
})();
