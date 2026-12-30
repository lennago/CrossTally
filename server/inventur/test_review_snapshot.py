"""The snapshot behind the review list carries the same values as the table.

'refresh.js' copies the snapshot's spans into the table after a filter
replaced the list. Until 10/2026 the snapshot was the whole table once more.
Now it is only the values, and this test keeps the two from drifting apart.
"""

import re
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

from django.template.loader import render_to_string
from django.urls import reverse

from django_project.testing import (
    AngemeldeteSeiten,
    bestand,
    einheit,
    gebinde_anlegen,
    hausartikel,
    inventur_anlegen,
    warengruppe,
)
from inventur.models import Sollbestand
from inventur.services import ergebniszeilen
from katalog.models import (
    Erwartung,
    ErwartungGebinde,
)


class _Werte(HTMLParser):
    """The inner HTML of every element with 'data-pruefwert', per key, in document order."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.gefunden: list[tuple[str, str]] = []
        self._offen: list[tuple[str, list[str], int]] = []
        self._tiefe = 0

    def handle_starttag(self, tag, attrs):
        self._tiefe += 1
        attrs = dict(attrs)
        text = self.get_starttag_text() or ""
        for _schluessel, teile, _ebene in self._offen:
            teile.append(text)
        if "data-pruefwert" in attrs:
            self._offen.append((str(attrs["data-pruefwert"] or ""), [], self._tiefe))

    def handle_endtag(self, tag):
        if self._offen and self._offen[-1][2] == self._tiefe:
            schluessel, teile, _ebene = self._offen.pop()
            self.gefunden.append((schluessel, "".join(teile)))
        for _schluessel, teile, _ebene in self._offen:
            teile.append(f"</{tag}>")
        self._tiefe -= 1

    def handle_data(self, data):
        for _schluessel, teile, _ebene in self._offen:
            teile.append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")


def werte(html: str) -> dict[str, str]:
    """Key to inner HTML with whitespace collapsed: indentation differs, content must not."""
    leser = _Werte()
    leser.feed(html)
    return {
        schluessel: re.sub(r"\s+", " ", inhalt).strip() for schluessel, inhalt in leser.gefunden
    }


class SchnappschussGleichtTabelle(AngemeldeteSeiten):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        stueck = einheit()
        haus = bestand.haus("Kino Nord")
        ort = bestand.ort(haus, "Theke", "Theke")
        gruppe = warengruppe("Warengruppe G")
        cls.artikel = []
        for nummer, name in enumerate(("Artikel C", "Artikel F", "Artikel S"), start=1):
            ware = bestand.ware(name, stueck)
            kasten = gebinde_anlegen(ware, "Kasten", 20)
            artikel = hausartikel(haus, ware, f"10100{nummer}", warengruppe=gruppe, name=name)
            erwartung = Erwartung.objects.create(ort=ort, artikel=artikel)
            ErwartungGebinde.objects.create(erwartung=erwartung, gebinde=kasten)
            cls.artikel.append(artikel)
        cls.inventur = inventur_anlegen(haus, stichtag=date(2026, 1, 31))
        cls.inventur.zaehlpositionen_anlegen()
        cls.inventur.zaehlung_starten()
        # One counted with a target, one counted without, one not counted at all.
        erste, zweite, _dritte = cls.artikel
        cls.inventur.zaehlpositionen.filter(artikel=erste).update(eingabemenge=Decimal("2"))
        cls.inventur.zaehlpositionen.filter(artikel=zweite).update(eingabemenge=Decimal("1"))
        Sollbestand.objects.create(
            inventur=cls.inventur, hausartikel=erste, menge_basiseinheit=Decimal("60")
        )

    def seite(self) -> str:
        antwort = self.client.get(reverse("inventur_pruefen", args=[self.inventur.pk]))
        self.assertEqual(antwort.status_code, 200)
        return antwort.content.decode()

    def test_der_schnappschuss_gleicht_der_tabelle(self):
        html = self.seite()
        tabelle, schnappschuss = html.split("<template data-schnappschuss>")
        schnappschuss = schnappschuss.split("</template>")[0]
        in_tabelle = werte(tabelle)
        im_schnappschuss = werte(schnappschuss)
        # The rows' values. The page's own state and the sums per family stay
        # out: the first changes on every fetch, the second hangs on the filter.
        je_zeile = re.compile(r"^(stand|ist|soll|differenz|familie)-\d+$")
        self.assertEqual(
            set(im_schnappschuss),
            {schluessel for schluessel in in_tabelle if je_zeile.match(schluessel)},
        )
        self.assertTrue(im_schnappschuss)
        for schluessel, inhalt in im_schnappschuss.items():
            with self.subTest(wert=schluessel):
                self.assertEqual(inhalt, in_tabelle[schluessel])
        # The row's class comes along too: the script copies it as well.
        auffaellig = self.artikel[0].pk
        marke = f'data-zeile="{auffaellig}" class="zahlenzeile tabellenzeile-auffaellig"'
        self.assertIn(marke, tabelle)
        self.assertIn(marke, schnappschuss)

    def test_eine_leichte_abweichung_traegt_nur_den_rand(self):
        """40 of 41 expected: less than a crate, so no yellow ground, in both places."""
        Sollbestand.objects.filter(hausartikel=self.artikel[0]).update(
            menge_basiseinheit=Decimal("41")
        )
        html = self.seite()
        self.assertIn("differenz-fehlt", html)
        self.assertEqual(html.count("tabellenzeile-abweichend"), 2)
        self.assertNotIn("tabellenzeile-auffaellig", html)

    def test_ungezaehltes_ist_grau_und_nicht_gelb(self):
        """Its whole target is missing only because nobody was there yet."""
        self.inventur.zaehlpositionen.update(eingabemenge=None)
        html = self.seite()
        tabelle, schnappschuss = html.split("<template data-schnappschuss>")
        marke = f'data-zeile="{self.artikel[0].pk}" class="zahlenzeile tabellenzeile-ruhig"'
        self.assertIn(marke, tabelle)
        self.assertIn(marke, schnappschuss)
        self.assertNotIn("tabellenzeile-auffaellig", html)
        # Neither is the number red: nothing was found missing.
        self.assertNotIn('class="differenz-fehlt"', html)

    def test_das_ergebnis_faerbt_dieselben_zeilen_wie_die_pruefliste(self):
        """Until 12/2026 the closed table coloured every deviation, however small."""
        for soll, erwartet in (("41", False), ("80", True)):
            with self.subTest(soll=soll):
                Sollbestand.objects.filter(hausartikel=self.artikel[0]).update(
                    menge_basiseinheit=Decimal(soll)
                )
                zeilen = ergebniszeilen(self.inventur)
                tabelle = render_to_string(
                    "inventur/components/result_table.html", {"zeilen": zeilen}
                )
                self.assertEqual("tabellenzeile-auffaellig" in self.seite(), erwartet)
                self.assertEqual("tabellenzeile-auffaellig" in tabelle, erwartet)

    def test_der_schnappschuss_ist_kein_zweites_formular(self):
        """The whole table once more weighed 5 KB per row. Fields have no business in it."""
        html = self.seite()
        schnappschuss = html.split("<template data-schnappschuss>")[1].split("</template>")[0]
        self.assertNotIn("<textarea", schnappschuss)
        self.assertNotIn("<input", schnappschuss)
        self.assertNotIn("<table", schnappschuss)
