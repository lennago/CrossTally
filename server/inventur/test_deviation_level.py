"""How far off a row is: light, strong, or made up for by its family.

A piece is there or it is not, so every missing one is marked. What is weighed
or poured never comes out exactly and is marked from a whole pack on. Where an
article of the same family has too much of what this one lacks, someone took
one for the other, and nothing is missing.
"""

from decimal import Decimal

from django.test import SimpleTestCase
from django.urls import reverse

from django_project.testing import (
    AngemeldeteSeiten,
    einheit,
    haus,
    hausartikel,
    laufende_inventur,
    ort,
    ware,
)
from katalog.models import Basiseinheit, Dimension, Einheitenkennung, Erwartung, Warenfamilie

from .models import Inventurnotiz, Sollbestand, Zaehlposition
from .services import LEICHT, STARK, abweichungsstufe, ergebniszeile, ergebniszeilen

STUECK = Basiseinheit(
    kennung=Einheitenkennung.STUECK, dimension=Dimension.STUECK, nachkommastellen=0
)


class DieRegel(SimpleTestCase):
    def test_je_stufe(self):
        faelle = (
            # difference, smallest pack, weighed or poured, level
            (None, "24", False, ""),
            ("0", "24", False, ""),
            # Rounds to nothing and stands as "0".
            ("0.4", "24", False, ""),
            ("-1", "24", False, LEICHT),
            ("23", "24", False, LEICHT),
            ("-24", "24", False, STARK),
            ("24", "24", False, STARK),
            # Without a pack nothing says how much is much.
            ("-500", None, False, LEICHT),
            ("-23", "24", True, ""),
            ("-24", "24", True, STARK),
            ("-1", None, True, LEICHT),
        )
        for differenz, gebinde, lose, stufe in faelle:
            with self.subTest(differenz=differenz, gebinde=gebinde, lose=lose):
                self.assertEqual(
                    abweichungsstufe(
                        None if differenz is None else Decimal(differenz),
                        STUECK,
                        gebinde=None if gebinde is None else Decimal(gebinde),
                        lose=lose,
                    ),
                    stufe,
                )


class ZeilenEinerInventur(AngemeldeteSeiten):
    """Articles with a target and a difference, given per case ('weicht_ab')."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = haus("Kino Nord")
        cls.ort = ort(cls.haus, "Theke", "Theke")
        cls.familie = Warenfamilie.objects.create(name="Warenfamilie R", leiteinheit=einheit())
        cls.inventur = laufende_inventur(cls.haus)
        cls.nummer = 101000

    def weicht_ab(self, eine_ware, differenz: str, **felder):
        """A house article counted with 1000 of its unit, and a target that far away."""
        type(self).nummer += 1
        artikel = hausartikel(self.haus, eine_ware, str(self.nummer), **felder)
        Erwartung.objects.create(ort=self.ort, artikel=artikel)
        packung, _neu = eine_ware.gebinde.get_or_create(
            faktor_in_basiseinheit=1000, defaults={"name": "Zählmaß"}
        )
        Zaehlposition.objects.create(
            inventur=self.inventur,
            ort=self.ort,
            artikel=artikel,
            gebinde=packung,
            eingabemenge=Decimal("1"),
        )
        ist = artikel.in_hauseinheit(Decimal("1000"))
        Sollbestand.objects.create(
            inventur=self.inventur, hausartikel=artikel, menge_basiseinheit=ist - Decimal(differenz)
        )
        return artikel

    def zeilen(self) -> dict:
        return {zeile.hausartikel.pk: zeile for zeile in ergebniszeilen(self.inventur)}


class StufeDerZeile(ZeilenEinerInventur):
    def test_gemessen_wird_am_kleinsten_aktiven_gebinde(self):
        """Not at a pack the product no longer has, and not at the loose single piece."""
        c = ware("Artikel C", gebinde={"Karton": 48, "Kasten": 24, "Tray": 6})
        c.gebinde.filter(name="Tray").update(aktiv=False)
        c.gebinde.create(name="Einzeln", ist_einzeln=True, faktor_in_basiseinheit=1)
        artikel = self.weicht_ab(c, "-23")
        zeile = self.zeilen()[artikel.pk]
        self.assertEqual(zeile.kleinstes_gebinde, Decimal("24"))
        self.assertEqual((zeile.stufe, zeile.zeilenklasse), (LEICHT, "tabellenzeile-abweichend"))

        Sollbestand.objects.update(menge_basiseinheit=Decimal("1024"))
        zeile = self.zeilen()[artikel.pk]
        self.assertEqual((zeile.stufe, zeile.zeilenklasse), (STARK, "tabellenzeile-auffaellig"))

    def test_ein_gebinde_aus_einem_stueck_ist_kein_massstab(self):
        artikel = self.weicht_ab(ware("Artikel C", gebinde={"Dose": 1, "Tray": 24}), "-1")
        self.assertEqual(self.zeilen()[artikel.pk].stufe, LEICHT)

    def test_eingeschenktes_und_gewogenes_faellt_erst_ab_einem_gebinde_auf(self):
        eingeschenkt = self.weicht_ab(ware("Sirup", "LITER", gebinde={"Kanister": 10}), "-9.5")
        gewogen = self.weicht_ab(
            ware(
                "Nachos",
                "KILOGRAMM",
                gebinde={"Beutel": 2},
                abwiegbar=True,
            ),
            "2",
        )
        zeilen = self.zeilen()
        self.assertEqual(zeilen[eingeschenkt.pk].stufe, "")
        # It still counts as deviating: the filter and the number show it.
        self.assertTrue(zeilen[eingeschenkt.pk].auffaellig)
        self.assertEqual(zeilen[gewogen.pk].stufe, STARK)

    def test_das_gebinde_rechnet_sich_in_die_einheit_des_hauses(self):
        """The packs are in the product's unit, the row in the house's: 10 l are 10000 ml."""
        artikel = self.weicht_ab(
            ware("Sirup", "LITER", gebinde={"Kanister": 10}),
            "-9500",
            basiseinheit=einheit("MILLILITER"),
        )
        zeile = self.zeilen()[artikel.pk]
        self.assertEqual(zeile.kleinstes_gebinde, Decimal("10000"))
        self.assertEqual(zeile.stufe, "")

    def test_ungezaehltes_ist_kein_befund_eine_differenz_von_hand_schon(self):
        """Typed by hand, someone looked, even where nothing was counted."""
        artikel = self.weicht_ab(ware("Artikel C", gebinde={"Kasten": 24}), "-1")
        Zaehlposition.objects.update(eingabemenge=None)
        self.assertEqual(self.zeilen()[artikel.pk].zeilenklasse, "tabellenzeile-ruhig")

        Sollbestand.objects.all().delete()
        self.inventur.differenz_von_hand_setzen(True)
        Inventurnotiz.objects.create(
            inventur=self.inventur, hausartikel=artikel, differenz=Decimal("-24")
        )
        zeile = self.zeilen()[artikel.pk]
        self.assertFalse(zeile.gezaehlt)
        self.assertEqual(zeile.zeilenklasse, "tabellenzeile-auffaellig")


class AusgleichInDerFamilie(ZeilenEinerInventur):
    def in_familie(self, name: str, differenz: str, familie=None, **felder):
        return self.weicht_ab(
            ware(name, gebinde={"Kasten": 24}, warenfamilie=familie or self.familie, **felder),
            differenz,
        )

    def test_gleicht_sie_sich_aus_bleiben_beide_ruhig(self):
        paar = [self.in_familie("Artikel C", "-24"), self.in_familie("Artikel F", "24")]
        zeilen = self.zeilen()
        for artikel in paar:
            zeile = zeilen[artikel.pk]
            self.assertEqual((zeile.stufe, zeile.zeilenklasse), ("", ""))
            self.assertEqual(zeile.familie_text, "gleicht sich in der Familie aus")
            self.assertTrue(zeile.auffaellig)

    def test_sonst_nennt_die_zeile_den_rest(self):
        fehlt = self.in_familie("Artikel C", "-5")
        self.in_familie("Artikel F", "2")
        zeile = self.zeilen()[fehlt.pk]
        self.assertEqual(
            (zeile.stufe, zeile.familie_text), (LEICHT, "Familie: -3\N{NO-BREAK SPACE}Stk.")
        )

    def test_fehlt_nur_etwas_steht_kein_rest(self):
        """Two shortages do not cancel out, and their sum stands at the family anyway."""
        fehlt = self.in_familie("Artikel C", "-5")
        self.in_familie("Artikel F", "-2")
        self.assertEqual(self.zeilen()[fehlt.pk].familie_text, "")

    def test_nur_wen_die_anderen_entlasten_der_traegt_den_rest(self):
        """The remainder tells the one with the little surplus nothing it did not know."""
        fehlt = self.in_familie("Artikel C", "-5")
        fehlt_auch = self.in_familie("Artikel F", "-20")
        zuviel = self.in_familie("Artikel S", "8")
        zeilen = self.zeilen()
        self.assertEqual(zeilen[fehlt.pk].familie_text, "")
        self.assertEqual(zeilen[fehlt_auch.pk].familie_text, "Familie: -17\N{NO-BREAK SPACE}Stk.")
        self.assertEqual(zeilen[zuviel.pk].familie_text, "Familie: -17\N{NO-BREAK SPACE}Stk.")

    def test_eine_andere_familie_gleicht_nichts_aus(self):
        """Not even the one above: a crate of juice does not make up for a missing beer."""
        unter = Warenfamilie.objects.create(
            name="Warenfamilie S", leiteinheit=einheit(), uebergeordnet=self.familie
        )
        fehlt = self.in_familie("Artikel C", "-24")
        self.in_familie("Artikel F", "24", familie=unter)
        self.assertEqual(self.zeilen()[fehlt.pk].stufe, STARK)

    def test_ungezaehltes_gleicht_nichts_aus(self):
        zuviel = self.in_familie("Artikel C", "24")
        offen = self.in_familie("Artikel F", "-24")
        Zaehlposition.objects.filter(artikel=offen).update(eingabemenge=None)
        Sollbestand.objects.filter(hausartikel=offen).update(menge_basiseinheit=Decimal("24"))
        self.assertEqual(self.zeilen()[zuviel.pk].stufe, STARK)

    def test_eine_zeile_fuer_sich_kennt_ihre_familie_nicht(self):
        """The app fetches a single row back after a remark. It has no neighbours to ask."""
        fehlt = self.in_familie("Artikel C", "-24")
        self.in_familie("Artikel F", "24")
        zeile = ergebniszeile(self.inventur, fehlt.pk)
        assert zeile is not None
        self.assertEqual(zeile.familie_text, "")


class GroessteAbweichungZuerst(ZeilenEinerInventur):
    def test_gemessen_in_gebinden(self):
        """A missing crate comes before 900 missing grams, whatever the bare numbers say."""
        passt = self.weicht_ab(ware("Passt", gebinde={"Kasten": 24}), "0")
        ohne = self.weicht_ab(ware("Ohne Gebinde"), "-1")
        # The pack the count uses would be the only measure of this product.
        ohne.ware.gebinde.update(aktiv=False)
        ruhig = self.weicht_ab(
            ware("Pulver", "GRAMM", gebinde={"Beutel": 1000}, abwiegbar=True), "-900"
        )
        leicht = self.weicht_ab(ware("Leicht", gebinde={"Kasten": 24}), "3")
        ein_kasten = self.weicht_ab(ware("Ein Kasten", gebinde={"Kasten": 24}), "24")
        zwei_kaesten = self.weicht_ab(ware("Zwei Kästen", gebinde={"Kasten": 12}), "-30")

        seite = self.client.get(
            reverse("inventur_pruefen", args=[self.inventur.pk]), {"gliederung": "groesse"}
        )

        self.assertEqual(
            [zeile.hausartikel.name for zeile in seite.context["zeilen"]],
            [artikel.name for artikel in (zwei_kaesten, ein_kasten, leicht, ohne, ruhig, passt)],
        )
        self.assertEqual(seite.context["anzahl_stark"], 2)
        # The order is the view's, so no header offers another one.
        self.assertNotContains(seite, "sortierung=-nummer")
        self.assertContains(seite, "Filter zurücksetzen")
