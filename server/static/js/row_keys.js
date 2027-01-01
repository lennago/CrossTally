/*
 * Down a column of fields by keyboard: the check list, the target stock and
 * the names and conversions of the import plan.
 *
 *   Enter                    the same field of the next row
 *   Shift+Enter              the one before. In a note it is a new line
 *   Alt+Arrow up / down      before and next, in a note too
 *   Escape                   back to what the field held when it was entered
 *
 * Whoever carries numbers over from the inventory management system types
 * down the list. In the check list leaving the field saves it ('focusout'
 * in 'notes.js'). In the target stock the button saves the page. Until
 * 12/2026 Enter there sent the form after every number and began at the top.
 *
 * Apart from 'notes.js' because it shares nothing with the saving but the
 * field names. Whoever changes the keys need not read the queue.
 */
(function () {
  // Asked of the page and not of the form: saving the target stock brings the
  // form back new ('instant_actions.js').
  const FORMULAR = "form[data-zeilentasten]";

  // Exactly 'notiz_<pk>' and 'differenz_<pk>': the fields with what the
  // row showed start the same way ('notiz_vorher_<pk>').
  const ARTEN = [
    (feld) => /^notiz_\d+$/.test(feld.name || ""),
    (feld) => /^differenz_\d+$/.test(feld.name || ""),
    (feld) => "soll" in feld.dataset,
    (feld) => /-neuer_ware$/.test(feld.name || ""),
    (feld) => /-faktor_zur_ware$/.test(feld.name || ""),
  ];

  // The next field of the same kind that can be seen, or the one before. A
  // group folded shut is skipped: its fields are there but cannot take the
  // cursor. So is a locked target.
  function nachbar(hier, istArt, schritt) {
    const reihe = [...hier.form.elements].filter(
      (feld) =>
        feld === hier ||
        (istArt(feld) && !feld.disabled && feld.getClientRects().length),
    );
    return reihe[reihe.indexOf(hier) + schritt] ?? null;
  }

  // 'focus()' alone leaves a field where it is that lies behind the footer
  // bar: for the browser it is visible there. 'scrollIntoView' keeps the
  // distances the stylesheet names ('scroll-padding-bottom'). At once and not
  // gliding, as Bootstrap has it: the next Enter comes before the glide ends.
  function hinein(feld) {
    feld.focus({ preventScroll: true });
    feld.scrollIntoView({ block: "nearest", behavior: "instant" });
    if (feld instanceof HTMLTextAreaElement) {
      feld.setSelectionRange(feld.value.length, feld.value.length);
    } else {
      feld.select();
    }
  }

  function artVon(feld) {
    if (!feld.form?.matches(FORMULAR)) return undefined;
    return ARTEN.find((istArt) => istArt(feld));
  }

  // What the field held when the cursor came in, for Escape.
  const beimBetreten = new WeakMap();
  document.addEventListener("focusin", (ereignis) => {
    const feld = ereignis.target;
    if (artVon(feld)) beimBetreten.set(feld, feld.value);
  });

  // -1 back, 1 on, 0 for any other key.
  function richtung(ereignis, mehrzeilig) {
    const { key } = ereignis;
    if (ereignis.ctrlKey || ereignis.metaKey) return 0;
    if (ereignis.altKey)
      return key === "ArrowUp" ? -1 : key === "ArrowDown" ? 1 : 0;
    if (key !== "Enter") return 0;
    if (!ereignis.shiftKey) return 1;
    return mehrzeilig ? 0 : -1;
  }

  document.addEventListener("keydown", (ereignis) => {
    const hier = ereignis.target;
    if (ereignis.isComposing) return;
    const istArt = artVon(hier);
    if (!istArt) return;

    if (ereignis.key === "Escape" && beimBetreten.has(hier)) {
      if (hier.value === beimBetreten.get(hier)) return;
      ereignis.preventDefault();
      hier.value = beimBetreten.get(hier);
      // The saving script hears of it like of a keystroke.
      hier.dispatchEvent(new Event("input", { bubbles: true }));
      return;
    }

    const schritt = richtung(ereignis, hier instanceof HTMLTextAreaElement);
    if (!schritt) return;
    ereignis.preventDefault();
    const ziel = nachbar(hier, istArt, schritt);
    if (ziel) hinein(ziel);
    else if (schritt > 0) hier.blur();
  });

  // Enter in the search leads into the first row found. The list is there
  // once the filter has replaced it ('live_filter.js').
  document.addEventListener("liste-gesucht", () => {
    const formular = document.querySelector(FORMULAR);
    const erstes = [...(formular?.elements ?? [])].find(
      (feld) => artVon(feld) && !feld.disabled && feld.getClientRects().length,
    );
    if (erstes) hinein(erstes);
  });
})();
