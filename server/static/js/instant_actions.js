/*
 * Forms that stay on their page act without reloading it.
 *
 * Without that one jumps back to the top of the page with every click. With
 * two hundred rows that is the difference between usable and not.
 *
 * The trick: submitted is the same form as otherwise, only via 'fetch'. The
 * view then redirects back to the page, 'fetch' follows the redirect by
 * itself, and back comes the freshly rendered page. From it the area around
 * the form and the messages are taken over. That way there is no second truth
 * about what a row looks like: still only the template renders, and without
 * JavaScript the buttons work unchanged.
 *
 * Which form goes this way it says itself with 'data-sofort'. What is taken
 * over is the list the form stands in ('data-liste'). A form outside every
 * list means the page as a whole: a status button in the header changes the
 * header too. Then the content ('data-seite') is taken over.
 *
 * A form may also enclose the whole list (counting list, packs of a
 * product). Then the row buttons go this way, and the button that leaves the
 * page afterwards says so with 'data-seitenwechsel'. Whoever has set something
 * up on the rows hears 'liste:ersetzt' and sets it up again.
 *
 * If the response is another page after all (the last open row is
 * answered), the browser goes there. The messages were already used up by
 * the response and travel along in the 'sessionStorage'. A session that has
 * expired answers 401 ('StaffOnlyMiddleware'): then the page reloads into
 * the sign-in, which says why ('login_notice.js').
 *
 * "Refresh" ('soft_reload.js') brings the lists anew as well. Both on their
 * way at once, the later answer replaced the list, even the older one
 * (until 10/2026). So "Refresh" asks how many requests went out here
 * ('sofortGesendet'), and whoever replaces a list waits for those on their
 * way ('vorDemErsetzen' in 'shared.js').
 */
(function () {
  if (!window.fetch || !window.DOMParser) return;

  const MITGENOMMEN = "meldungen:mitgenommen";

  function meldungenSetzen(html) {
    const hier = document.querySelector("[data-meldungen]");
    if (hier) hier.innerHTML = html;
  }

  function meldungenZeigen(dokument) {
    const neu = dokument.querySelector("[data-meldungen]");
    if (neu) meldungenSetzen(neu.innerHTML);
  }

  // What a response left behind before the browser came here.
  try {
    const mitgenommen = window.sessionStorage.getItem(MITGENOMMEN);
    if (mitgenommen) {
      window.sessionStorage.removeItem(MITGENOMMEN);
      meldungenSetzen(mitgenommen);
    }
  } catch (fehler) {
    // Blocked storage: then without the message.
  }

  function woandershin(antwort, dokument) {
    const neu = dokument.querySelector("[data-meldungen]");
    try {
      if (neu && neu.children.length)
        window.sessionStorage.setItem(MITGENOMMEN, neu.innerHTML);
    } catch (fehler) {
      /* see above */
    }
    // No flag for the sign-in page here: this is a page of its own. Until
    // 10/2026 it was set for every one, and the next sign-in in this tab,
    // say after signing out, said the session had expired.
    window.ohneRueckfrage?.();
    window.location.assign(antwort.url);
  }

  // During the request the buttons are disabled: a second click on
  // "Inactive" would otherwise run against a state the server has
  // already changed.
  function knoepfeSperren(formular, gesperrt) {
    for (const knopf of formular.querySelectorAll("button"))
      knopf.disabled = gesperrt;
  }

  // Requests sent so far, and those not answered yet. Whoever waits for
  // them before replacing a list hears 'false' once none is on its way:
  // their answers brought the list anew.
  let gesendet = 0;
  let unterwegs = 0;
  const wartende = [];
  window.sofortGesendet = () => gesendet;
  window.vorDemErsetzen(() =>
    unterwegs ? new Promise((fertig) => wartende.push(fertig)) : true,
  );

  // The same area in the fresh page: the list by its position among the
  // lists, the page by its mark. If the lists no longer match, the page.
  function gegenstueck(bereich, frisch) {
    if (bereich.hasAttribute("data-liste")) {
      const hier = [...document.querySelectorAll("[data-liste]")];
      const dort = [...frisch.querySelectorAll("[data-liste]")];
      if (hier.length === dort.length)
        return [bereich, dort[hier.indexOf(bereich)]];
    }
    return [
      document.querySelector("[data-seite]"),
      frisch.querySelector("[data-seite]"),
    ];
  }

  // Ticks set at other rows and not sent yet: the fresh list would show them
  // as stored, and the next button there would send something else than what
  // was seen. Only rows that name themselves ('data-kennung') and send a form
  // of their own. What the pressed form sent comes fresh from the server.
  function offeneHaken(bereich, formular) {
    const offen = [];
    for (const haken of bereich.querySelectorAll(
      "[data-kennung] form input[type=checkbox]",
    )) {
      if (haken.form === formular || haken.checked === haken.defaultChecked)
        continue;
      const zeile = haken.closest("[data-kennung]").dataset.kennung;
      offen.push([zeile, haken.name, haken.value, haken.checked]);
    }
    return offen;
  }

  function hakenZurueck(bereich, offen) {
    for (const [zeile, name, wert, an] of offen) {
      const haken = bereich.querySelector(
        `[data-kennung="${CSS.escape(zeile)}"] input[type=checkbox]` +
          `[name="${CSS.escape(name)}"][value="${CSS.escape(wert)}"]`,
      );
      if (haken) haken.checked = an;
    }
  }

  // Whoever works by keyboard presses the same button again. It is a new
  // element now and would otherwise have lost the focus. Found by its own
  // mark ('data-fokus', unique per row), else by name and value. If it is
  // gone or disabled (the pressed status, a removed row), the next usable
  // element of its row takes the focus, else the list itself: better its
  // start than the top of the page (until 10/2026 Tab began there again).
  //
  // A value chosen in a menu ('components/value_button.html') is hidden
  // again once the menu closed. The focus goes to the button of that menu,
  // found by its number: name and value stand in every row, and until 12/2026
  // the first row of the list answered.
  function fokusZurueck(bereich, knopf, menue) {
    if (!knopf) return;
    let ziel = menue ? document.getElementById(menue) : null;
    if (!ziel && knopf.dataset.fokus)
      ziel = bereich.querySelector(
        `[data-fokus="${CSS.escape(knopf.dataset.fokus)}"]`,
      );
    if (!ziel && !menue && knopf.name)
      ziel = bereich.querySelector(
        `button[name="${CSS.escape(knopf.name)}"][value="${CSS.escape(knopf.value)}"]`,
      );
    if (ziel?.disabled) {
      const zeile = ziel.closest("tr, li, form");
      ziel =
        zeile?.querySelector(
          "button:not([disabled]), a[href], input:not([type=hidden]):not([disabled])",
        ) ?? null;
    }
    if (!ziel) {
      bereich.tabIndex = -1;
      ziel = bereich;
    }
    ziel.focus({ preventScroll: true });
  }

  document.addEventListener("submit", async (ereignis) => {
    const formular = ereignis.target.closest("form[data-sofort]");
    if (!formular || ereignis.defaultPrevented) return;
    const knopf = ereignis.submitter;
    const menue = knopf
      ?.closest(".dropdown")
      ?.querySelector('[data-bs-toggle="dropdown"]')?.id;
    if (knopf?.hasAttribute("data-seitenwechsel")) return;
    // The ordinary way after a failure, see below.
    if ("ohneSkript" in formular.dataset) return;
    const bereich =
      formular.closest("[data-liste]") ||
      document.querySelector("[data-seite]");
    if (!bereich) return;
    ereignis.preventDefault();

    // The CSRF token as the browser holds it now ('shared.js'), also for the
    // ordinary way after a failure. The form's own is the page's, and after
    // signing in anew in another tab Django refused it (until 10/2026).
    const feldMarke = formular.querySelector("[name=csrfmiddlewaretoken]");
    if (feldMarke) feldMarke.value = window.csrfMarke(feldMarke.value);
    // Which button was pressed is not in the form. With two buttons of
    // the same name only the event knows.
    const daten = new FormData(formular, knopf);
    // A button may name an address of its own ('formaction').
    const adresse = knopf?.getAttribute("formaction") || formular.action;
    knoepfeSperren(formular, true);
    // The grey veil shows that something is running ('shared.js').
    const schleierAus = window.schleier(bereich);
    gesendet += 1;
    unterwegs += 1;
    try {
      const { antwort, seite: frisch } = await window.seiteHolen(adresse, {
        method: "POST",
        body: daten,
      });
      if (new URL(antwort.url).pathname !== window.location.pathname) {
        woandershin(antwort, frisch);
        return;
      }
      const [alt, neu] = gegenstueck(bereich, frisch);
      if (!alt || !neu) throw new Error("Bereich fehlt");
      const offen = offeneHaken(alt, formular);
      alt.innerHTML = neu.innerHTML;
      hakenZurueck(alt, offen);
      meldungenZeigen(frisch);
      // The places outside the area that follow along, say the hit count
      // above the filter form. The form itself stays untouched, otherwise
      // the input would be gone on the next click.
      window.ersetzen(frisch);

      fokusZurueck(alt, knopf, menue);
    } catch (fehler) {
      // The session has expired ('StaffOnlyMiddleware'). Reloaded, this
      // page leads to the sign-in, which says why ('login_notice.js') and
      // comes back here afterwards. The ordinary way below would come back
      // to the form's address instead.
      if (fehler.status === 401) {
        knoepfeSperren(formular, false);
        if (window.abgemeldetGehen()) window.location.reload();
        return;
      }
      // If in doubt the ordinary way: better a jump to the top than a
      // button that does nothing. With the pressed button, because on it
      // hangs what the form means.
      knoepfeSperren(formular, false);
      formular.dataset.ohneSkript = "";
      if (knopf?.isConnected) formular.requestSubmit(knopf);
      else formular.submit();
    } finally {
      // Has to run after success too: the area was refilled, but the
      // class sits on the area itself and would otherwise remain as a
      // grey veil over the page.
      schleierAus();
      unterwegs -= 1;
      if (!unterwegs) for (const fertig of wartende.splice(0)) fertig(false);
    }
  });
})();
