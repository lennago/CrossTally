/*
 * The import plan as a draft in the browser.
 *
 * The plan is the answer to a form, and until "Adopt now" the server knows
 * nothing of it. A closed tab, "Reload" or a session that had expired threw
 * away every choice (until 01/2027). Now the page puts the whole plan aside
 * after every change, in the 'localStorage' of this browser, per account and
 * house. The page for choosing the file offers it again, and the server
 * shows it after checking it anew against the stock ('schritt' = 'entwurf').
 * Nothing is written by that.
 *
 * One script for three pages:
 *
 *   the plan          'form[data-importplan]': puts aside, and says when
 *   choosing a file   '[data-entwurf-angebot]': offers, or throws away
 *   the house         'data-fertig' on the script tag: adopted, the draft goes
 *
 * The plan carries 'data-fertig' too once nothing in it is left to adopt
 * ('BaseImportFormSet.erledigt'). Offered again, the draft could only bring that
 * page back. As long as one row may change something, it stays: the server skips
 * the overtaken ones.
 *
 * In the browser and not on the server: a save costs the server nothing,
 * two people on one house do not overwrite each other, and no half-finished
 * plan grows old in the database. In return it is only there on this device.
 * After two weeks it goes: the stock has moved on by then.
 */
(function () {
  const TEXT = document.currentScript.dataset;
  const SCHLUESSEL = TEXT.kennung;
  const HOECHSTENS = 14 * 24 * 60 * 60 * 1000;

  function verwerfen() {
    try {
      window.localStorage.removeItem(SCHLUESSEL);
    } catch (fehler) {
      // Blocked storage holds no draft either.
    }
  }

  function lesen() {
    try {
      const entwurf = JSON.parse(window.localStorage.getItem(SCHLUESSEL));
      if (!entwurf) return null;
      if (Date.now() - entwurf.zeit < HOECHSTENS) return entwurf;
    } catch (fehler) {
      // Unreadable: as good as none.
    }
    verwerfen();
    return null;
  }

  function zeitpunkt(zeit, form) {
    return new Intl.DateTimeFormat(document.documentElement.lang, form).format(
      new Date(zeit),
    );
  }

  if (TEXT.fertig !== undefined) {
    verwerfen();
    return;
  }

  const plan = document.querySelector("form[data-importplan]");
  if (plan) sichern();
  const angebot = document.querySelector("[data-entwurf-angebot]");
  if (angebot) anbieten();

  function sichern() {
    const anzeige = plan.querySelector("[data-entwurf-stand]");
    let uhr = 0;

    function ablegen() {
      clearTimeout(uhr);
      uhr = 0;
      const daten = new URLSearchParams();
      for (const [name, wert] of new FormData(plan))
        if (name !== "csrfmiddlewaretoken" && name !== "schritt")
          daten.append(name, wert);
      const zeit = Date.now();
      let text = TEXT.gesichert.replace(
        "{zeit}",
        zeitpunkt(zeit, { timeStyle: "short" }),
      );
      try {
        window.localStorage.setItem(
          SCHLUESSEL,
          JSON.stringify({
            zeit,
            zeilen: plan.querySelectorAll("[data-zeile]").length,
            daten: daten.toString(),
          }),
        );
      } catch (fehler) {
        // Full or blocked. Said, because nobody should rely on it then.
        text = TEXT.fehler;
      }
      if (anzeige) anzeige.textContent = text;
    }

    // Not on every keystroke: the whole plan is read for it.
    function vormerken() {
      clearTimeout(uhr);
      uhr = setTimeout(ablegen, 800);
    }
    for (const art of ["change", "input", "importplan:geaendert"])
      plan.addEventListener(art, vormerken);
    plan.addEventListener("click", (ereignis) => {
      if (ereignis.target.closest("[data-alle-setzen]")) vormerken();
    });
    // What was still waiting goes along when the page does.
    window.addEventListener("pagehide", () => {
      if (uhr) ablegen();
    });
    // Before sending: the answer may be the sign-in page.
    plan.addEventListener("submit", ablegen);
    // Came back with errors, or from a draft: everything in it is someone's work.
    if (plan.dataset.entwurfSofort !== undefined) ablegen();
  }

  function anbieten() {
    const entwurf = lesen();
    if (!entwurf) return;
    angebot.querySelector("[data-entwurf-text]").textContent = TEXT.angebot
      .replace(
        "{zeit}",
        zeitpunkt(entwurf.zeit, { dateStyle: "medium", timeStyle: "short" }),
      )
      .replace("{zeilen}", entwurf.zeilen);
    angebot.hidden = false;
    const formular = angebot.querySelector("form");
    formular.addEventListener("submit", () => {
      const felder = document.createDocumentFragment();
      for (const [name, wert] of new URLSearchParams(entwurf.daten)) {
        const feld = document.createElement("input");
        feld.type = "hidden";
        feld.name = name;
        feld.value = wert;
        felder.append(feld);
      }
      formular.append(felder);
    });
    angebot
      .querySelector("[data-entwurf-verwerfen]")
      .addEventListener("click", () => {
        verwerfen();
        angebot.hidden = true;
      });
  }
})();
