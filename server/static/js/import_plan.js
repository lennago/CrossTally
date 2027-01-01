/*
 * The import plan in the browser: rows show their state, headings keep count.
 *
 * The plan stands in two levels. Outside the block of one kind of row (new,
 * conflict, ...), inside the product group. A row keeps its place whatever
 * is chosen. Rows that jumped into another block with every click lost the
 * overview. What a row will do shows on the row instead ('data-stand',
 * coloured by 'site.css') and in the count per state of every heading.
 *
 * A row that holds the plan up is open, whatever the reason: a conflict
 * nobody decided, a problem the page sees itself ('import_checks.js'), or an
 * error of the server nobody touched yet. What is wrong stands below the
 * row at once, and adopting waits until nothing is open.
 *
 * A product chosen in a row brings its packs along at once
 * ('gebindeHolen'), and a product the page offers is taken with one click
 * ('data-ware-nehmen').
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

  const TEXT = document.currentScript.dataset;
  function gelesen(kennung, sonst) {
    const quelle = document.getElementById(kennung);
    return quelle ? JSON.parse(quelle.textContent) : sonst;
  }
  const waren = new Map(
    gelesen("ware-optionen", []).map((ware) => [String(ware.value), ware]),
  );
  const belegung = gelesen("ware-belegung", {});
  const zeilen = [...plan.querySelectorAll("[data-zeile]")];

  // The fields of a row by the end of their name. Looked up once: every
  // change goes over all rows, and some hundred of them ask for ten fields each.
  const felderJeZeile = new WeakMap();
  function felder(zeile, endung) {
    let felder = felderJeZeile.get(zeile);
    if (!felder) {
      felder = new Map();
      for (const feld of zeile.querySelectorAll("[name]")) {
        const teile = /-\d+-(\w+)$/.exec(feld.name);
        if (!teile) continue;
        if (!felder.has(teile[1])) felder.set(teile[1], []);
        felder.get(teile[1]).push(feld);
      }
      felderJeZeile.set(zeile, felder);
    }
    return felder.get(endung) ?? [];
  }

  // With a button row there is one field per choice. Asked for is the
  // ticked one. For menus and text fields it stays with the first.
  function wert(zeile, endung) {
    const alle = felder(zeile, endung);
    if (!alle.length) return "";
    if (alle[0].type !== "radio") return alle[0].value;
    return alle.find((feld) => feld.checked)?.value ?? "";
  }

  function gewaehlt(zeile, endung, eintrag) {
    return felder(zeile, endung).some(
      (feld) => feld.value === eintrag && feld.checked,
    );
  }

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
        if (text)
          text.textContent = TEXT.umrechnungFrage
            .replace("{ware}", ware.einheit)
            .replace("{haus}", block.dataset.einheit);
      },
    );
  }

  // A hidden field of the row. The page leaves the empty ones out
  // ('ImportZeileForm.feste_felder'), so it may have to arise.
  function verstecktSetzen(zeile, endung, neu) {
    let feld = zeile.querySelector(`[name$='-${endung}']`);
    if (!feld) {
      feld = document.createElement("input");
      feld.type = "hidden";
      feld.name = zeile
        .querySelector("[name$='-artikelnummer']")
        .name.replace(/artikelnummer$/, endung);
      zeile.querySelector("td").append(feld);
      felderJeZeile.delete(zeile);
    }
    feld.value = neu;
  }

  // The pack field belongs to a product ('gebinde_von'). For another one the
  // server would send the whole plan back with its packs, to be checked. Asked
  // here, they stand in the field right away and are checked there. If the
  // answer fails or comes too late, the way over the server remains. Only the
  // newest question of a row counts.
  const fragen = new WeakMap();
  async function gebindeHolen(zeile) {
    const feld = zeile.querySelector("[name$='-gebinde']");
    if (!feld || feld.type === "hidden") return;
    const nummer = (fragen.get(zeile) ?? 0) + 1;
    fragen.set(zeile, nummer);
    let antwort = {
      gebinde: wert(zeile, "gebinde_datei"),
      gebinde_von: "",
      gebinde_faktor: "",
      hinweise: [],
    };
    if (wert(zeile, "ware")) {
      const daten = new FormData();
      for (const name of [
        "ware",
        "einheit",
        "faktor_zur_ware",
        "gebinde_datei",
      ])
        daten.set(name, wert(zeile, name));
      daten.set("csrfmiddlewaretoken", window.csrfMarke(""));
      try {
        const geholt = await window.imHintergrund(plan.dataset.gebindeAdresse, {
          method: "POST",
          body: daten,
        });
        if (!geholt.ok) return;
        antwort = await geholt.json();
      } catch (fehler) {
        return;
      }
      if (fragen.get(zeile) !== nummer) return;
    }
    feld.value = antwort.gebinde;
    verstecktSetzen(zeile, "gebinde_von", antwort.gebinde_von);
    verstecktSetzen(zeile, "gebinde_faktor", antwort.gebinde_faktor);
    const hinweis = fach(zeile, "gebinde");
    hinweis.textContent = antwort.hinweise.join(" ");
    hinweis.hidden = !antwort.hinweise.length;
    hinweiszeileRichten(zeile);
    // All packs in sight, without scrolling inside the field.
    feld.rows = Math.max(2, antwort.gebinde.split("\n").length);
    // Filled by a script, a field reports nothing by itself.
    plan.dispatchEvent(new CustomEvent("importplan:geaendert"));
  }

  // The offered product, and discontinued where the house carries it already.
  function wareNehmen(knopf) {
    const zeile = knopf.closest("[data-hinweis]").previousElementSibling;
    const vorgehen = knopf.dataset.wareVorgehen;
    const taste =
      vorgehen &&
      zeile.querySelector(`[name$='-vorgehen'][value='${vorgehen}']`);
    if (taste && !taste.checked) {
      taste.checked = true;
      taste.dispatchEvent(new Event("change", { bubbles: true }));
    }
    zeile.querySelector("[name$='-ware']").dispatchEvent(
      new CustomEvent("auswahl:setzen", {
        bubbles: true,
        detail: knopf.dataset.wareNehmen,
      }),
    );
  }

  // The hint row belongs to the row above. In it stands everything that is to
  // say about the row, in full width.
  function hinweiszeile(zeile) {
    const naechste = zeile.nextElementSibling;
    return naechste && naechste.hasAttribute("data-hinweis") ? naechste : null;
  }

  // A place of its own in the hint row for what the script says: the
  // problems first, the packs of a chosen product at the end.
  function fach(zeile, art) {
    let anhang = hinweiszeile(zeile);
    if (!anhang) {
      zeile.after(
        plan.ownerDocument.importNode(
          document.querySelector("template[data-hinweis-vorlage]").content,
          true,
        ),
      );
      anhang = hinweiszeile(zeile);
    }
    const zelle = anhang.querySelector("td");
    let gefunden = zelle.querySelector(`[data-fach='${art}']`);
    if (!gefunden) {
      gefunden = document.createElement("div");
      gefunden.dataset.fach = art;
      gefunden.setAttribute("role", "status");
      if (art === "probleme") zelle.prepend(gefunden);
      else zelle.append(gefunden);
    }
    return gefunden;
  }

  // Yellow while there is something to do. Once nothing in it is left to say,
  // it goes.
  function hinweiszeileRichten(zeile) {
    const anhang = hinweiszeile(zeile);
    if (!anhang) return;
    if (zeile.dataset.zuerst !== undefined)
      anhang.classList.toggle(
        "tabellenzeile-auffaellig",
        zeile.dataset.stand === "offen",
      );
    const sichtbar = (teil) => !teil.hidden && teil.textContent.trim() !== "";
    anhang.hidden = ![...anhang.querySelector("td").children].some((teil) =>
      teil.matches("ul") ? [...teil.children].some(sichtbar) : sichtbar(teil),
    );
  }

  // The problems as the page came, per row. What the server or the plan
  // already says about them is not said a second time.
  let anfangs = null;
  const merkmal = (problem) =>
    `${problem.art} ${JSON.stringify(problem.werte)}`;

  // Errors of the server the page cannot judge. They stand until someone
  // touches the row, and then only the server knows.
  const beruehrt = new WeakSet();
  const NUR_PRUEFEN = "nur_pruefen";
  function serverfehlerOffen(zeile) {
    if (beruehrt.has(zeile)) return false;
    const bekannt = anfangs.get(zeile);
    return serverfehler(zeile).some(
      (eintrag) =>
        eintrag.dataset.art !== NUR_PRUEFEN &&
        !bekannt.some((problem) => problem.art === eintrag.dataset.art),
    );
  }
  function serverfehler(zeile) {
    const anhang = hinweiszeile(zeile);
    return anhang
      ? [...anhang.querySelectorAll("[data-fehlertexte] > li")]
      : [];
  }

  function satz(problem, vorlage = TEXT[problem.art]) {
    let text = vorlage;
    for (const [name, inhalt] of Object.entries(problem.werte))
      text = text.replaceAll(`{${name}}`, inhalt);
    return text;
  }

  const gezeigt = new WeakMap();
  function problemeZeigen(zeile, probleme) {
    const jetzt = probleme.map(merkmal).join("\n");
    if ((gezeigt.get(zeile) ?? "") === jetzt) return;
    gezeigt.set(zeile, jetzt);
    const damals = new Set(anfangs.get(zeile).map(merkmal));
    const noch = probleme.filter((problem) => damals.has(merkmal(problem)));

    // What was said at the start counts as long as exactly that is wrong.
    const gesagt = serverfehler(zeile);
    for (const eintrag of gesagt)
      if (anfangs.get(zeile).some((p) => p.art === eintrag.dataset.art))
        eintrag.hidden = !noch.some((p) => p.art === eintrag.dataset.art);
    // What the plan said goes with the problem. One the page does not see
    // itself stays, for it cannot tell whether that is settled.
    for (const teil of hinweiszeile(zeile)?.querySelectorAll(
      "[data-angebot], [data-klaerung]",
    ) ?? [])
      teil.hidden = damals.size > 0 && !noch.length;

    const geplant = zeile.dataset.zuerst !== undefined && !gesagt.length;
    const neu = probleme.filter(
      (problem) =>
        !noch.includes(problem) ||
        !(geplant || gesagt.some((e) => e.dataset.art === problem.art)),
    );
    if (!neu.length && !hinweiszeile(zeile)?.querySelector("[data-fach]"))
      return;
    fach(zeile, "probleme").replaceChildren(
      ...neu.flatMap((problem) => {
        const text = document.createElement("div");
        text.className = "text-danger-emphasis fw-semibold";
        text.textContent = satz(problem);
        return [text, ...angebotFuer(zeile, problem)];
      }),
    );
  }

  // The product with the taken name, one click away, as the server offers it.
  function angebotFuer(zeile, problem) {
    if (!problem.ware) return [];
    const ueberholt = problem.art === "name_gefuehrt";
    if (ueberholt && wert(zeile, "art") !== "neu") return [];
    const knopf = document.createElement("button");
    knopf.type = "button";
    knopf.className = "btn btn-sm btn-outline-secondary mt-1";
    knopf.dataset.wareNehmen = problem.ware;
    knopf.dataset.wareVorgehen = ueberholt ? "einstellen" : "";
    knopf.textContent = satz(
      problem,
      ueberholt ? TEXT.nehmenEingestellt : TEXT.nehmen,
    );
    return [knopf];
  }

  // The stock changed under the row, so it is skipped. It stands as the server
  // drew it, there is nothing to choose in it.
  const istUeberholt = (zeile) => zeile.dataset.stand === "ueberholt";

  function kennzeichnen(zeile, probleme) {
    if (istUeberholt(zeile)) return;
    const vorgehen = wert(zeile, "vorgehen");
    // A conflict comes without preselection and is open until decided.
    const offen =
      (!vorgehen && wert(zeile, "art") === "konflikt") ||
      probleme.length > 0 ||
      serverfehlerOffen(zeile);
    const neu = offen ? "offen" : vorgehen;
    if (zeile.dataset.stand !== neu) zeile.dataset.stand = neu;
    problemeZeigen(zeile, probleme);
    const anhang = hinweiszeile(zeile);
    if (anhang && anhang.dataset.stand !== neu) anhang.dataset.stand = neu;
    hinweiszeileRichten(zeile);

    let vermerk = zeile.querySelector("[data-offen-vermerk]");
    if (!vermerk && offen) {
      zeile.lastElementChild.prepend(
        document
          .querySelector("template[data-vermerk-vorlage]")
          .content.cloneNode(true),
      );
      vermerk = zeile.querySelector("[data-offen-vermerk]");
    }
    if (vermerk) vermerk.hidden = !offen;
    const geklaert = zeile.querySelector("[data-geklaert-vermerk]");
    if (geklaert) geklaert.hidden = offen;
    // "Leave" touches nothing. The row steps back.
    zeile.classList.toggle("opacity-50", neu === "uebergehen");
    // The pair of rows on one product stands out, wherever the two are.
    zeile.classList.toggle(
      "table-danger",
      probleme.some((problem) => problem.art === "doppelt"),
    );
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

  // Every row anew: a choice in one can settle or break another.
  function auffrischen() {
    const probleme = window.importpruefung({
      zeilen,
      wert,
      gewaehlt,
      waren,
      belegung,
    });
    anfangs ??= probleme;
    for (const zeile of zeilen) kennzeichnen(zeile, probleme.get(zeile));
    zaehlen();
  }

  // A whole product group at once. What the row does not know it leaves
  // be: in a block stand only rows that can have this procedure.
  function alleSetzen(gruppe, vorgehen) {
    for (const zeile of gruppe.querySelectorAll("[data-zeile]")) {
      if (istUeberholt(zeile)) continue;
      const knopf = zeile.querySelector(
        `[name$='-vorgehen'][value='${vorgehen}']`,
      );
      if (!knopf || knopf.checked) continue;
      knopf.checked = true;
      beruehrt.add(zeile);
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

  function offeneZeilen() {
    return plan.querySelectorAll("[data-zeile][data-stand='offen']");
  }

  // Adopting happens only once nothing is open. The server has the last
  // word. Here it only shows up earlier.
  function sperren() {
    const offen = offeneZeilen().length;
    const knopf = plan.querySelector("[data-uebernehmen]");
    if (knopf) knopf.disabled = offen > 0;
    const hinweis = plan.querySelector("[data-offene-zeilen]");
    if (!hinweis) return;
    hinweis.hidden = offen === 0;
    hinweis.querySelector("[data-offen]").textContent = offen;
  }

  // A settled row does not leave the list, so the open ones can stand
  // anywhere in it. The button goes to the first open one below the last
  // it went to, and from the end back to the start.
  let zuletzt = null;
  function naechsteOffene() {
    const offen = [...offeneZeilen()];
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
    // Into the field that settles it, if it can be seen.
    const probleme = (gezeigt.get(ziel) ?? "").split("\n");
    const gemeint = probleme.some((art) => art.startsWith("umrechnung "))
      ? "faktor_zur_ware"
      : probleme.some((art) => art.startsWith("name"))
        ? "neuer_ware"
        : "vorgehen";
    const feld = [...felder(ziel, gemeint), ...felder(ziel, "vorgehen")].find(
      (eines) => eines.type === "radio" || eines.getClientRects().length,
    );
    feld?.focus({ preventScroll: true });
  }

  // Touched, an error only the server can judge no longer shouts: it may be
  // settled. It stays readable.
  function beruehren(zeile) {
    beruehrt.add(zeile);
    for (const eintrag of serverfehler(zeile))
      eintrag.classList.add("text-body-secondary", "fw-normal");
  }

  plan.addEventListener("change", (ereignis) => {
    const zeile = ereignis.target.closest("[data-zeile]");
    if (!zeile) return;
    const { name } = ereignis.target;
    beruehren(zeile);
    if (/-ware$/.test(name)) umrechnungRichten(zeile);
    if (/-(ware|faktor_zur_ware)$/.test(name)) gebindeHolen(zeile);
    auffrischen();
  });

  // While typing, once it pauses: a taken name says so before leaving the field.
  let tippuhr = 0;
  plan.addEventListener("input", (ereignis) => {
    const zeile = ereignis.target.closest("[data-zeile]");
    if (
      !zeile ||
      !/-(neuer_ware|faktor_zur_ware|gebinde)$/.test(ereignis.target.name)
    )
      return;
    beruehren(zeile);
    clearTimeout(tippuhr);
    tippuhr = setTimeout(auffrischen, 250);
  });

  // Enter in any field presses the button of the form, and that would adopt
  // the whole plan without a question (until 01/2027). In a name it goes on to
  // the next one ('row_keys.js'), elsewhere it does nothing. Adopted is with
  // the button itself.
  plan.addEventListener("keydown", (ereignis) => {
    if (ereignis.key === "Enter" && ereignis.target instanceof HTMLInputElement)
      ereignis.preventDefault();
  });

  document.addEventListener("click", (ereignis) => {
    if (ereignis.target.closest("[data-naechste-offene]")) {
      naechsteOffene();
      return;
    }
    const angebot = ereignis.target.closest("[data-ware-nehmen]");
    if (angebot) {
      wareNehmen(angebot);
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
    auffrischen();
  });

  for (const zeile of zeilen) umrechnungRichten(zeile);
  auffrischen();
})();
