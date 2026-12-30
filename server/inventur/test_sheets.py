"""What the printed sheets put first: how much there is to look at, and that it fits.

Checked is mostly the template before WeasyPrint, for the finished PDF holds
no searchable text. Only whether everything stays on the page asks the layout.
"""

from collections.abc import Iterator
from decimal import Decimal

import weasyprint
from django.urls import reverse
from django.utils import translation

from django_project.testing import LaufSeiten, einheit, gesehene_staende
from katalog.models import Ware, Warenfamilie

from .closing import Entscheidungen, abschliessen
from .evaluation import (
    Summe,
    Warengruppenblock,
    Warenzeile,
    blattzahlen,
    familien_eines_laufs,
    warengruppen_einer_inventur,
)
from .models import Inventur, Sollbestand
from .pdf import pdf_html
from .views import Lauf


class Blaetter(LaufSeiten):
    """Ost and Süd, a crate of twenty each. What they counted is given per case."""

    def abgeschlossen(self, *, ost: str | None, sued: str | None, soll: tuple[int, int]) -> None:
        """Crates counted per house, None for nobody, against a target in bottles."""
        for inventur, artikel, kaesten, menge in zip(
            self.lauf(), (self.artikel, self.sued_artikel), (ost, sued), soll, strict=True
        ):
            if kaesten is not None:
                self.zaehlen(inventur, kaesten)
            Sollbestand.objects.create(
                inventur=inventur, hausartikel=artikel, menge_basiseinheit=menge
            )
            abschliessen(inventur, Entscheidungen(), **gesehene_staende(inventur))

    @staticmethod
    def inventuren() -> list[Inventur]:
        return list(Inventur.objects.order_by("haus__name"))

    def blatt_des_laufs(self, inventuren: list[Inventur] | None = None) -> str:
        inventuren = inventuren or self.inventuren()
        bloecke = familien_eines_laufs(inventuren)
        return pdf_html(
            "pdf/run.html",
            {
                "lauf": Lauf(stichtag=inventuren[0].stichtag, inventuren=inventuren),
                "bloecke": bloecke,
                "zahlen": blattzahlen(bloecke),
            },
        )

    def blatt_eines_hauses(self) -> str:
        ost = self.inventuren()[0]
        bloecke = warengruppen_einer_inventur(ost)
        return pdf_html(
            "pdf/inventur.html",
            {"inventur": ost, "bloecke": bloecke, "zahlen": blattzahlen(bloecke)},
        )

    @staticmethod
    def kopf(html: str) -> str:
        """The head as someone reads it, without tags and line breaks."""
        kopf = html.split('<div class="kopf">')[1].split("<h2", maxsplit=1)[0]
        return " ".join(translation.gettext(kopf).replace("<", " <").split())


class WasAuffaellt(Blaetter):
    def test_ab_einem_ganzen_gebinde_ist_die_zeile_hinterlegt(self):
        self.abgeschlossen(ost="2", sued="3", soll=(100, 50))

        blatt = self.blatt_eines_hauses()

        self.assertIn('<tr class="stark">', blatt)
        self.assertInHTML("<strong>1 mit Abweichung</strong>", blatt)
        self.assertIn("(davon 1 stark)", blatt)
        self.assertIn("mindestens ein ganzes Gebinde", blatt)

    def test_eine_kleine_abweichung_ist_nur_fett(self):
        """And the sheet explains no ground that stands nowhere on it."""
        self.abgeschlossen(ost="2", sued="3", soll=(50, 50))

        blatt = self.blatt_eines_hauses()

        self.assertNotIn('<tr class="stark">', blatt)
        self.assertInHTML("<strong>1 mit Abweichung</strong>", blatt)
        self.assertNotIn("mindestens ein ganzes Gebinde", blatt)

    def test_im_lauf_faellt_auch_auf_was_sich_in_der_summe_aufhebt(self):
        """Ost lacks a crate, Süd has one too many. The sum says 0, the houses do not."""
        self.abgeschlossen(ost="2", sued="3", soll=(60, 40))

        blatt = self.blatt_des_laufs()

        self.assertIn('class="zahl leise differenz-fehlt stark">-20 Stk.<', blatt)
        self.assertIn('class="zahl leise differenz-mehr stark">+20 Stk.<', blatt)
        self.assertIn('class="zahl gesamt differenz-passt">0 Stk.<', blatt)
        self.assertInHTML("<strong>1 mit Abweichung</strong>", blatt)
        self.assertIn("(davon 1 stark)", blatt)

    def test_was_niemand_gezaehlt_hat_steht_im_kopf(self):
        self.abgeschlossen(ost=None, sued="3", soll=(50, 60))

        einzeln, lauf = self.blatt_eines_hauses(), self.blatt_des_laufs()

        self.assertIn("1 nicht gezählt", einzeln)
        self.assertInHTML("<strong>0 mit Abweichung</strong>", einzeln)
        self.assertIn("1 nicht überall gezählt", lauf)
        # In the column of the house as well, where "-" means "no target".
        self.assertIn('class="zahl leise  ungezaehlt">nicht gezählt<', lauf)
        # Below the name and not in the number column, which it widened.
        self.assertInHTML('<div class="hinweis">Differenz aus 1 von 2 Inventuren</div>', lauf)

    def test_auch_die_seite_des_laufs_sagt_nicht_gezaehlt(self):
        self.abgeschlossen(ost=None, sued="3", soll=(50, 60))

        antwort = self.client.get(self.adresse())

        self.assertContains(antwort, "nicht gezählt")

    def test_ueber_mehrere_monate_ist_nichts_stark(self):
        """The differences of many counts add up. A pack says nothing about such a sum."""
        self.abgeschlossen(ost="2", sued="3", soll=(100, 50))
        ein_tag = self.client.get(reverse("auswertung")).context
        self.assertEqual((ein_tag["zahlen"].abweichend, ein_tag["zahlen"].stark), (1, 1))

        self.assertEqual(blattzahlen(ein_tag["bloecke"], mit_stufe=False).stark, 0)


class AllesAufDemBlatt(Blaetter):
    """Four houses are eight columns on a portrait page, five need it turned."""

    #: As long as names of houses get. None of them may push a number aside.
    NAMEN = (
        "Lichtspieltheater",
        "Filmpalast Nord",
        "Kulturzentrum",
        "Kinocenter",
        "Freilichtbühne",
        "Programmkino Ost",
    )

    def setUp(self):
        super().setUp()
        self.ware.warenfamilie = Warenfamilie.objects.create(
            name="Warenfamilie R", leiteinheit=einheit()
        )
        self.ware.save()
        self.abgeschlossen(ost=None, sued="3", soll=(50, 1000060))

    def lauf_mit(self, anzahl: int) -> list[Inventur]:
        """A run over this many houses: the two of the stock, repeated under other names."""
        inventuren = [inventur for _ in range(anzahl // 2 + 1) for inventur in self.inventuren()]
        inventuren = inventuren[:anzahl]
        for inventur, name in zip(inventuren, self.NAMEN, strict=False):
            inventur.haus.name = name
        return inventuren

    def raender(self, html: str) -> Iterator[tuple[float, float]]:
        """The right edge of every piece of text, and that of the page's content."""
        for seite in weasyprint.HTML(string=html).render().pages:
            kasten = seite._page_box
            ende = kasten.content_box_x() + kasten.width
            for teil in kasten.descendants():
                if type(teil).__name__ == "TextBox":
                    yield teil.position_x + teil.width, ende

    def test_vier_haeuser_mit_langen_namen_und_grossen_zahlen(self):
        """Until 12/2026 "aus 2 von 4 Inventuren" pushed "Differenz" off the page."""
        html = self.blatt_des_laufs(self.lauf_mit(4))

        self.assertIn("Differenz aus 2 von 4 Inventuren", html)
        raender = list(self.raender(html))
        self.assertTrue(raender)
        for rechts, ende in raender:
            self.assertLessEqual(rechts, ende + 0.5)

    def test_ab_dem_fuenften_haus_liegt_das_blatt_quer(self):
        """Upright, the columns of five houses left nothing for the name of a product.

        It then ran into "Ist", inside the page, where no edge is crossed.
        """
        for anzahl, quer in ((4, False), (5, True), (6, True)):
            with self.subTest(haeuser=anzahl):
                html = self.blatt_des_laufs(self.lauf_mit(anzahl))
                seiten = weasyprint.HTML(string=html).render().pages
                self.assertEqual([seite.width > seite.height for seite in seiten], [quer] * 2)
                self.assertGreater(self.breite_der_namen(seiten[1]), 100)
                for rechts, ende in self.raender(html):
                    self.assertLessEqual(rechts, ende + 0.5)

    @staticmethod
    def breite_der_namen(seite) -> float:
        """How wide the first column is, in CSS pixels."""
        return next(
            kasten.width
            for kasten in seite._page_box.descendants()
            if type(kasten).__name__ == "TableCellBox"
        )


class EineEinheitJeSumme(LaufSeiten):
    """Until 12/2026 a sum named the same number in every unit: "2500 g = 2,5 kg"."""

    def test_die_groesste_in_die_etwas_ganzes_passt(self):
        gramm, kilo = einheit("GRAMM"), einheit("KILOGRAMM")
        for menge, text in (
            ("2500", "2,5 kg"),
            ("-2500", "-2,5 kg"),
            ("999", "999 g"),
            ("0", "0 g"),
        ):
            with self.subTest(menge=menge):
                summe = Summe("MASSE", Decimal(menge), [kilo, gramm])
                self.assertEqual(summe.als_text(), text)


class NichtsGezaehlt(LaufSeiten):
    def test_eine_differenz_von_hand_zaehlt_nicht_als_ungezaehlt(self):
        """It says something even without a count, as in the check list."""
        zeile = Warenzeile(ware=Ware(name="Ware M", basiseinheit=einheit()), ungezaehlt=1)
        self.assertTrue(zeile.zaehlung_fehlt)
        zeile.differenz = Decimal("-3")
        self.assertFalse(zeile.zaehlung_fehlt)

    def test_ein_leeres_blatt(self):
        zahlen = blattzahlen([Warengruppenblock("Warengruppe G")])
        self.assertEqual((zahlen.waren, zahlen.abweichend, zahlen.ungezaehlt), (0, 0, 0))
