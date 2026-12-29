/*
 * The counted number of a check list row opens the locations it comes from.
 *
 * Fetched only when someone asks ('InventurFundorteView'), and anew every
 * time: during the count it may have changed since. The row below is thrown
 * away on closing. "Refresh values" and the filter leave nothing to clean
 * up, the filter replaces the list and with it the open row.
 *
 * Delegated on the document, because the filter brings new rows.
 */
(function () {
  // The sentence for when it does not work comes from the page, there the
  // translation applies.
  const FEHLER = document.currentScript.dataset.wert;

  function schliessen(knopf) {
    knopf.setAttribute("aria-expanded", "false");
    const darunter = knopf.closest("tr").nextElementSibling;
    if (darunter?.matches("[data-fundortzeile]")) darunter.remove();
  }

  document.addEventListener("click", async (ereignis) => {
    const knopf = ereignis.target.closest?.("[data-fundorte]");
    if (!knopf) return;
    if (knopf.getAttribute("aria-expanded") === "true") {
      schliessen(knopf);
      return;
    }
    const zeile = knopf.closest("tr");
    const darunter = document.createElement("tr");
    darunter.dataset.fundortzeile = "";
    const zelle = darunter.insertCell();
    zelle.colSpan = zeile.cells.length;
    zelle.textContent = "…";
    zeile.after(darunter);
    knopf.setAttribute("aria-expanded", "true");
    try {
      const antwort = await window.imHintergrund(knopf.dataset.fundorte);
      // The session has expired: to the sign-in, unless open notes keep the page.
      if (antwort.status === 401 && window.abgemeldetGehen()) {
        window.location.reload();
        return;
      }
      if (!antwort.ok) throw new Error(antwort.status);
      zelle.innerHTML = await antwort.text();
    } catch (fehler) {
      zelle.textContent = FEHLER;
    }
  });
})();
