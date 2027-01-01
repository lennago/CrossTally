/*
 * What is wrong with the rows of the import plan, worked out on the page.
 *
 * The rules are the server's ('BaseImportFormSet' in 'forms/imports.py'), and
 * the server has the last word. Here they only speak up earlier: whoever
 * chose a product the house already carries learned it after "Adopt now",
 * one round over the server later. Everything needed is on the page (the
 * names of all products, which article of the house carries which one), so
 * a choice asks nobody and a pass over some hundred rows takes milliseconds.
 *
 * Only rules that need nothing else are here. What depends on more (the
 * packs as typed, a product in a recipe, an inventory holding the unit) the
 * server says on submit.
 *
 * 'window.importpruefung' returns per row its problems: 'art' as the code of
 * the error on the server, 'werte' for the sentence, 'ware' where a product
 * is meant that could be taken.
 */
(function () {
  const ZAEHLEND = ["aktiv", "inaktiv"];

  window.importpruefung = ({ zeilen, wert, gewaehlt, waren, belegung }) => {
    const namen = new Map();
    for (const [pk, ware] of waren) namen.set(ware.name.toLowerCase(), pk);

    // A row the stock has overtaken is skipped. It vacates no slot and takes
    // none ('BaseImportFormSet.geltende').
    const geltende = zeilen.filter(
      (zeile) => zeile.dataset.stand !== "ueberholt",
    );
    const stand = geltende.map((zeile) => {
      const vorgehen = wert(zeile, "vorgehen");
      const art = wert(zeile, "art");
      const fehlt = art === "fehlt";
      const name = wert(zeile, "neuer_ware").trim() || wert(zeile, "name");
      return {
        zeile,
        vorgehen,
        art,
        fehlt,
        name,
        ware: wert(zeile, "ware"),
        nummer: wert(zeile, "artikelnummer"),
        vorhanden: wert(zeile, "vorhanden_pk"),
        // Writes a house article ('services.schreibt_hausartikel').
        schreibt:
          !["", "uebergehen", "zurueckholen"].includes(vorgehen) && !fehlt,
        // Carried in the end, with its product ('services.belegt_platz'). Whoever
        // is missing from the file keeps the slot until discontinued.
        belegt: fehlt
          ? vorgehen !== "einstellen"
          : vorgehen === "ersetzen"
            ? ZAEHLEND.includes(wert(zeile, "status_neu"))
            : [...ZAEHLEND, "aktualisieren", "zurueckholen"].includes(vorgehen),
      };
    });

    // Who vacates the slot in this plan no longer holds it ('_belegte_waren').
    const weg = new Set();
    const zurueck = new Set();
    for (const z of stand) {
      if (z.vorgehen === "ersetzen" || (z.fehlt && z.vorgehen === "einstellen"))
        weg.add(z.vorhanden);
      else if (z.vorgehen === "zurueckholen") zurueck.add(z.nummer);
    }
    function inhaber(ware, z) {
      const satz = belegung[ware];
      if (!satz || weg.has(String(satz.pk)) || zurueck.has(satz.nummer))
        return null;
      return String(satz.pk) === z.vorhanden ? null : satz;
    }

    const imPlan = new Map();
    for (const z of stand) if (z.ware && z.belegt) imPlan.set(z.ware, z.nummer);

    const probleme = new Map(zeilen.map((zeile) => [zeile, []]));
    const je_ware = new Map();
    for (const z of stand) {
      const liste = probleme.get(z.zeile);
      const ware = waren.get(z.ware);

      if (!z.ware && z.schreibt) {
        const pk = namen.get(z.name.toLowerCase());
        if (pk !== undefined) {
          const satz = inhaber(pk, z);
          const nummer = satz ? satz.nummer || satz.name : imPlan.get(pk);
          const gefuehrt = nummer !== undefined && z.belegt;
          liste.push({
            art: gefuehrt ? "name_gefuehrt" : "name",
            werte: { name: waren.get(pk).name, nummer: nummer ?? "" },
            ware: pk,
          });
          continue;
        }
      }
      if (ware && z.schreibt) {
        if (fehltUmrechnung(z, ware))
          liste.push({
            art: "umrechnung",
            werte: {
              name: ware.name,
              ware: ware.einheit,
              haus: z.zeile.querySelector("[data-umrechnung]").dataset.einheit,
            },
          });
        if (ware.ignoriert && z.belegt) {
          liste.push({ art: "nicht_zaehlbar", werte: { name: ware.name } });
          continue;
        }
      }
      if (!z.belegt) continue;
      // Held by a row outside the choices here: this one has to give way, and
      // is no pair with another.
      const satz = z.ware ? inhaber(z.ware, z) : null;
      if (satz) {
        liste.push({
          art: "gefuehrt",
          werte: {
            artikel: [satz.nummer, satz.name].filter(Boolean).join(" "),
          },
        });
        continue;
      }
      const schluessel = z.ware
        ? `pk:${z.ware}`
        : `name:${z.name.toLowerCase()}`;
      if (!je_ware.has(schluessel)) je_ware.set(schluessel, []);
      je_ware.get(schluessel).push(z);
    }

    // The server names the second row of a pair, and which one that is hangs
    // on the order of the file. Here both say so: either can give way.
    for (const gruppe of je_ware.values())
      for (const z of gruppe) {
        const andere = gruppe.find((anderer) => anderer !== z);
        if (andere)
          probleme
            .get(z.zeile)
            .push({ art: "doppelt", werte: { erste: andere.nummer } });
      }
    return probleme;

    // Read as the server reads it ('dezimal_normalisieren'): of point and
    // comma the last one separates the decimals. "abc" and "0" convert nothing.
    function istFaktor(text) {
      let zahl = text.replace(/\s/g, "");
      if (zahl.includes(".") && zahl.includes(","))
        zahl = zahl.replaceAll(
          zahl.lastIndexOf(".") > zahl.lastIndexOf(",") ? "," : ".",
          "",
        );
      zahl = Number(zahl.replaceAll(",", "."));
      return Number.isFinite(zahl) && zahl > 0;
    }

    // A conflict that keeps its unit keeps its own factor as well.
    function fehltUmrechnung(z, ware) {
      const block = z.zeile.querySelector("[data-umrechnung]");
      if (!block?.dataset.dimension) return false;
      if (block.dataset.dimension === ware.dimension) return false;
      if (istFaktor(wert(z.zeile, "faktor_zur_ware"))) return false;
      const abweichungen = wert(z.zeile, "abweichungen").split(",");
      return !(
        z.art === "konflikt" &&
        abweichungen.length > 1 &&
        abweichungen.includes("einheit") &&
        !gewaehlt(z.zeile, "uebernehmen", "einheit")
      );
    }
  };
})();
