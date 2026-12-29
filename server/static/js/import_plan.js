/*
 * The import plan in the browser: rows show their state, headings keep count.
 *
 * The plan stands in two levels. Outside the block of one kind of row (new,
 * conflict, ...), inside the product group. A row keeps its place whatever
 * is chosen. Rows that jumped into another block with every click lost the
 * overview. What a row will do shows on the row instead ('data-stand',
 * coloured by 'site.css') and in the count per state of every heading.
 */
(function () {
  const plan = document.querySelector("[data-importplan]");
  if (!plan) return;

  // The conversion to the product exists only where the house counts in a
  // different dimension than the chosen product. The dimension of every
  // product is in the option list ('ware-optionen'), that of the unit on the row.
  // The plan is the answer to a form, and the browser asks for that form
  // again on "Back" or "Reload", mostly with an error page. From here on the
  // entry in its history is the page for choosing the file.
  window.history.replaceState(null, "", window.location.href);

  const VORLAGE = document.currentScript.dataset.wert || "";
  const waren = new Map();
  const quelle = document.getElementById("ware-optionen");
  for (const option of quelle ? JSON.parse(quelle.textContent) : [])
    waren.set(String(option.value), option);

  function umrechnungRichten(zeile) {
    const block = zeile.querySelector("[data-umrechnung]");
    if (!block) return;
    const ware = waren.get(wert(zeile, "ware"));
    // The rule itself stands in 'shared.js'.
    window.umrechnungRichten(
      block,
      ware ? ware.dimension : null,
      block.dataset.dimension,
      () => {
        const text = block.querySelector("[data-umrechnung-text]");
        if (text && VORLAGE)
          text.textContent = VORLAGE.replace("{ware}", ware.einheit).replace(
            "{haus}",
            block.dataset.einheit,
          );
      },
    );
  }

  // With a button row there is one field per choice. Asked for is the
  // ticked one. For menus and text fields it stays with the first.
  function wert(zeile, endung) {
    const gewaehlt = zeile.querySelector(`[name$='-${endung}']:checked`);
    if (gewaehlt) return gewaehlt.value;
    const feld = zeile.querySelector(`[name$='-${endung}']`);
    return feld && feld.type !== "radio" ? feld.value : "";
  }

  // The hint row belongs to the row above and has to migrate along.
  function hinweiszeile(zeile) {
    const naechste = zeile.nextElementSibling;
    return naechste && naechste.hasAttribute("data-hinweis") ? naechste : null;
  }

  // A conflict comes without preselection and is open until decided.
  function stand(zeile) {
    const vorgehen = wert(zeile, "vorgehen");
    return !vorgehen && wert(zeile, "art") === "konflikt" ? "offen" : vorgehen;
  }

  function kennzeichnen(zeile) {
    const vorgehen = wert(zeile, "vorgehen");
    const neu = stand(zeile);
    zeile.dataset.stand = neu;
    const anhang = hinweiszeile(zeile);
    if (anhang) anhang.dataset.stand = neu;
    const vermerk = zeile.querySelector("[data-offen-vermerk]");
    if (vermerk) vermerk.hidden = neu !== "offen";
    // "Leave" touches nothing. The row steps back.
    zeile.classList.toggle("opacity-50", vorgehen === "uebergehen");
    // What the new article arises with is asked only for "Replace".
    const statuswahl = zeile.querySelector("[data-nur-bei-ersetzen]");
    if (statuswahl) statuswahl.hidden = vorgehen !== "ersetzen";
    // What is adopted from the file, likewise only for "Change", and what
    // is not adopted steps back.
    const teilwahl = zeile.querySelector("[data-nur-bei-aendern]");
    if (teilwahl) {
      teilwahl.hidden = vorgehen !== "aktualisieren";
      const gebinde = zeile.querySelector("[name$='-gebinde']");
      const gewaehlt = zeile.querySelector(
        "[name$='-uebernehmen'][value='gebinde']",
      );
      if (gebinde && gewaehlt)
        gebinde.classList.toggle(
          "opacity-50",
          vorgehen === "aktualisieren" && !gewaehlt.checked,
        );
    }
  }

  // A whole product group at once. What the row does not know it leaves
  // be: in a block stand only rows that can have this procedure.
  function alleSetzen(gruppe, vorgehen) {
    for (const zeile of gruppe.querySelectorAll("[data-zeile]")) {
      const knopf = zeile.querySelector(
        `[name$='-vorgehen'][value='${vorgehen}']`,
      );
      if (!knopf || knopf.checked) continue;
      knopf.checked = true;
      kennzeichnen(zeile);
    }
  }

  // Every block and product group counts the rows below it per state.
  function zaehlen() {
    for (const bereich of plan.querySelectorAll("[data-zaehlbereich]")) {
      const anzahl = {};
      for (const zeile of bereich.querySelectorAll("[data-zeile]"))
        anzahl[zeile.dataset.stand] = (anzahl[zeile.dataset.stand] || 0) + 1;
      const kopf = bereich.querySelector(":scope > summary");
      for (const eintrag of kopf.querySelectorAll("[data-stand-anzahl]")) {
        const zahl = anzahl[eintrag.dataset.standAnzahl] || 0;
        eintrag.hidden = zahl === 0;
        eintrag.querySelector("[data-zahl]").textContent = zahl;
      }
    }
    sperren();
  }

  function offeneKonflikte() {
    return plan.querySelectorAll("[data-zeile][data-stand='offen']");
  }

  // Adopting happens only once every conflict is decided. The server has
  // the last word. Here it only shows up earlier.
  function sperren() {
    const offen = offeneKonflikte().length;
    const knopf = plan.querySelector("[data-uebernehmen]");
    if (knopf) knopf.disabled = offen > 0;
    const hinweis = plan.querySelector("[data-offene-konflikte]");
    if (!hinweis) return;
    hinweis.hidden = offen === 0;
    hinweis.querySelector("[data-offen]").textContent = offen;
  }

  // Decided conflicts no longer leave the list, so the open ones can stand
  // anywhere in it. The button goes to the first open one below the last
  // it went to, and from the end back to the start.
  let zuletzt = null;
  function naechsterKonflikt() {
    const offen = [...offeneKonflikte()];
    if (!offen.length) return;
    const danach = zuletzt
      ? offen.find(
          (zeile) =>
            zuletzt.compareDocumentPosition(zeile) &
            Node.DOCUMENT_POSITION_FOLLOWING,
        )
      : null;
    const ziel = danach || offen[0];
    zuletzt = ziel;
    let auf = ziel.closest("details");
    while (auf) {
      auf.open = true;
      auf = auf.parentElement && auf.parentElement.closest("details");
    }
    ziel.scrollIntoView({ block: "center" });
    const erste = ziel.querySelector("[name$='-vorgehen']");
    if (erste) erste.focus({ preventScroll: true });
  }

  // Two rows on the same product stand out at once instead of only on
  // submit. Marked only. Hiding would be too expensive with a thousand
  // rows, and the server has the last word anyway.
  function ware(zeile) {
    const gewaehlt = wert(zeile, "ware");
    if (gewaehlt) return `pk:${gewaehlt}`;
    const text = (wert(zeile, "neuer_ware") || wert(zeile, "name")).trim();
    return text ? `name:${text.toLowerCase()}` : "";
  }

  // Carried is what arises or stays active or inactive, because only that
  // occupies the product in the house. For "Replace" the new status decides.
  function belegtPlatz(zeile) {
    const vorgehen = wert(zeile, "vorgehen");
    if (vorgehen === "ersetzen")
      return ["aktiv", "inaktiv"].includes(wert(zeile, "status_neu"));
    // Whoever is missing from the file keeps their slot until discontinued.
    if (wert(zeile, "art") === "fehlt") return vorgehen !== "einstellen";
    return ["aktiv", "inaktiv", "aktualisieren", "zurueckholen"].includes(
      vorgehen,
    );
  }

  function doppelte_markieren() {
    const gesehen = new Map();
    for (const zeile of document.querySelectorAll("[data-zeile]")) {
      zeile.classList.remove("table-danger");
      if (!belegtPlatz(zeile)) continue;
      const schluessel = ware(zeile);
      if (!schluessel) continue;
      if (gesehen.has(schluessel)) {
        zeile.classList.add("table-danger");
        gesehen.get(schluessel).classList.add("table-danger");
      } else {
        gesehen.set(schluessel, zeile);
      }
    }
  }

  document.addEventListener("change", (ereignis) => {
    const zeile = ereignis.target.closest("[data-zeile]");
    if (zeile && /-(vorgehen|uebernehmen)$/.test(ereignis.target.name))
      kennzeichnen(zeile);
    if (zeile && /-ware$/.test(ereignis.target.name)) umrechnungRichten(zeile);
    doppelte_markieren();
    zaehlen();
  });

  document.addEventListener("click", (ereignis) => {
    if (ereignis.target.closest("[data-naechster-konflikt]")) {
      naechsterKonflikt();
      return;
    }
    const knopf = ereignis.target.closest("[data-alle-setzen]");
    if (!knopf) return;
    // The button is in the summary. Without this the click would stick on
    // the '<summary>' and collapse the product group.
    ereignis.preventDefault();
    const gruppe = knopf.closest("[data-warengruppe-block]");
    if (!gruppe) return;
    alleSetzen(gruppe, knopf.dataset.alleSetzen);
    doppelte_markieren();
    zaehlen();
  });

  for (const zeile of document.querySelectorAll("[data-zeile]")) {
    kennzeichnen(zeile);
    umrechnungRichten(zeile);
  }
  doppelte_markieren();
  zaehlen();
})();
