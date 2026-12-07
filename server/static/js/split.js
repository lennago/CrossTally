/*
 * Moves the rows between '[data-ortsliste="bleibt"]' and '="geht"'.
 *
 * The box in a row stays the same, the form notices nothing of the move.
 * Inserted is at the old place, not at the end ('einsortieren' in
 * 'shared.js'). That way each side keeps the order of the previous
 * location, and exactly that is saved. The word after the count
 * ("Artikel", "Waren") stands as 'data-wert' on the script tag.
 */
(function () {
  const bleibt = document.querySelector('[data-ortsliste="bleibt"]');
  const geht = document.querySelector('[data-ortsliste="geht"]');
  if (!bleibt || !geht) return;
  const zeilen = [...bleibt.querySelectorAll("[data-reihe]")];
  const EINHEIT = document.currentScript.dataset.wert;
  const einsortieren = window.einsortieren;

  function verteilen() {
    for (const zeile of zeilen) {
      const ziel = zeile.querySelector("input").checked ? geht : bleibt;
      if (zeile.parentElement !== ziel) einsortieren(zeile, ziel);
    }
    document.querySelector('[data-anzahl="bleibt"]').textContent =
      `${bleibt.children.length - bleibt.querySelectorAll("p").length} ${EINHEIT}`;
    document.querySelector('[data-anzahl="geht"]').textContent =
      `${geht.children.length} ${EINHEIT}`;
    document.querySelector('[data-leer="geht"]').hidden =
      geht.children.length > 0;
  }

  document.addEventListener("change", (ereignis) => {
    if (ereignis.target.closest("[data-reihe]")) verteilen();
  });
  verteilen();
})();
