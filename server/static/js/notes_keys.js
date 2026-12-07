/*
 * Enter goes on to the same field of the next row of the check list:
 * whoever carries the differences over from the inventory management system
 * types down the list. Leaving the field saves it ('focusout' in
 * 'notes.js'). Shift+Enter in a note is a new line. Without this, Enter in
 * the difference sent the whole form, and in a note it only broke the line.
 *
 * Apart from 'notes.js' because it shares nothing with the saving but the
 * field names. Whoever changes the keys need not read the queue.
 */
(function () {
  const formular = document.querySelector("form[data-pruefliste]");
  if (!formular) return;

  // Exactly 'notiz_<pk>' and 'differenz_<pk>': the fields with what the
  // row showed start the same way ('notiz_vorher_<pk>').
  const NOTIZ = /^notiz_(\d+)$/;
  const DIFFERENZ = /^differenz_(\d+)$/;

  // The next field of the same kind that can be seen. A group folded shut
  // is skipped: its fields are there but cannot take the cursor.
  function naechstesFeld(feldHier) {
    const muster = NOTIZ.test(feldHier.name) ? NOTIZ : DIFFERENZ;
    const reihe = [...formular.elements].filter(
      (element) =>
        element === feldHier ||
        (muster.test(element.name || "") && element.getClientRects().length),
    );
    return reihe[reihe.indexOf(feldHier) + 1] ?? null;
  }

  formular.addEventListener("keydown", (ereignis) => {
    const feldHier = ereignis.target;
    if (ereignis.key !== "Enter" || ereignis.isComposing) return;
    if (ereignis.ctrlKey || ereignis.metaKey || ereignis.altKey) return;
    const name = feldHier.name || "";
    if (!NOTIZ.test(name) && !DIFFERENZ.test(name)) return;
    if (ereignis.shiftKey && NOTIZ.test(name)) return;
    ereignis.preventDefault();
    const weiter = naechstesFeld(feldHier);
    if (!weiter) {
      feldHier.blur();
      return;
    }
    weiter.focus();
    if (weiter instanceof HTMLTextAreaElement) {
      weiter.setSelectionRange(weiter.value.length, weiter.value.length);
    } else {
      weiter.select();
    }
  });
})();
