/*
 * Asks before a changed form is left.
 *
 * On the pages with a "Save" button nothing goes out by itself. A click on
 * the menu or "Back" threw away what had been typed, without a word. The
 * browser asks in its own words, a page cannot choose them.
 *
 * Compared is what the form would send, before the first touch and now. The
 * searchable selects write into their fields while the page is being built,
 * so the state is taken at the first touch and not at loading. A form that
 * came back with errors counts as changed: nothing of it is stored.
 *
 * "Cancel" says itself that the entries may go, and is not asked about.
 * Forms are marked with 'data-ungespeichert'.
 */
(function () {
  // Asked for anew every time: a form that saves on the spot comes back as
  // a new element ('instant_actions.js').
  const formulare = () => [
    ...document.querySelectorAll("form[data-ungespeichert]"),
  ];
  if (!formulare().length) return;

  const vorher = new WeakMap();
  let gewollt = false;

  function stand(formular) {
    const teile = [];
    for (const [name, wert] of new FormData(formular)) {
      if (name === "csrfmiddlewaretoken") continue;
      const text = wert instanceof File ? `${wert.name}:${wert.size}` : wert;
      teile.push(`${name}=${text}`);
    }
    return teile.join("\n");
  }

  function merken() {
    for (const formular of formulare()) {
      if (!vorher.has(formular)) vorher.set(formular, stand(formular));
    }
  }

  // Before the touch arrives at the field, hence while capturing.
  for (const art of ["pointerdown", "keydown", "focusin"]) {
    document.addEventListener(art, merken, { capture: true });
  }

  // The list was stored on the side, the whole form with it ('sortable.js').
  document.addEventListener("formular:gesichert", (ereignis) => {
    vorher.set(ereignis.target, stand(ereignis.target));
  });

  // A form stored in the background leads on by itself ('instant_actions.js').
  window.ohneRueckfrage = () => {
    gewollt = true;
  };

  document.addEventListener("submit", (ereignis) => {
    // A question before sending may have stopped it ('confirm.js').
    // Only the form itself takes its entries along. The choice of the
    // language and signing out are forms too, and until 12/2026 they threw
    // away what had been typed without asking.
    if (!ereignis.defaultPrevented && formulare().includes(ereignis.target))
      gewollt = true;
  });
  document.addEventListener("click", (ereignis) => {
    if (ereignis.target.closest?.("[data-abbrechen]")) gewollt = true;
  });
  // Back from the browser's memory, the page asks again.
  window.addEventListener("pageshow", () => {
    gewollt = false;
  });

  window.addEventListener("beforeunload", (ereignis) => {
    if (gewollt) return;
    const offen = formulare().some(
      (formular) =>
        formular.querySelector(".is-invalid") ||
        (vorher.has(formular) && vorher.get(formular) !== stand(formular)),
    );
    if (offen) ereignis.preventDefault();
  });
})();
