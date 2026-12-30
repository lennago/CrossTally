"""How far off a row is: light, strong, or made up for by its family.

Every deviation is marked, from a whole pack on strongly. Where an article of
the same family has too much of what this one lacks, someone took one for the
other. The row says so and stays marked, for in the inventory system both are
wrong.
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
            # difference, smallest pack, level
            (None, "24", ""),
            ("0", "24", ""),
            # Rounds to nothing and stands as "0".
            ("0.4", "24", ""),
            ("-1", "24", LEICHT),
            ("23", "24", LEICHT),
            ("-24", "24", STARK),
            ("24", "24", STARK),
            # Without a pack nothing says how much is much.
            ("-500", None, LEICHT),
        )
        for differenz, gebinde, stufe in faelle:
            with self.subTest(differenz=differenz, gebinde=gebinde):
                self.assertEqual(
                    abweichungsstufe(
                        None if differenz is None else Decimal(differenz),
                        STUECK,
                        gebinde=None if gebinde is None else Decimal(gebinde),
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

    def test_eingeschenktes_und_gewogenes_ist_markiert_wie_alles_andere(self):
        """Until 12/2026 it stayed calm below a pack, and half a canister went unseen."""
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
        self.assertEqual(zeilen[eingeschenkt.pk].stufe, LEICHT)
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
        self.assertEqual(zeile.stufe, LEICHT)

    def test_ungezaehltes_ist_kein_befund_eine_differenz_von_hand_schon(self):
        """Typed by hand, someone looked, even where nothing was counted."""
        artikel = self.weicht_ab(ware("Artikel C", gebinde={"Kasten": 24}), "-1")
        Zaehlposition.objects.update(eingabemenge=None)
        zeile = self.zeilen()[artikel.pk]
        self.assertEqual(zeile.zeilenklasse, "tabellenzeile-ruhig")
        # Nor does it count as one: the list and the page before the closing name one number.
        self.assertFalse(zeile.auffaellig)
        seite = self.client.get(
            reverse("inventur_pruefen", args=[self.inventur.pk]), {"abweichung": "abweichung"}
        )
        self.assertEqual((seite.context["anzahl_auffaellig"], seite.context["zeilen"]), (0, []))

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

    def test_gleicht_sie_sich_aus_sagt_es_die_zeile(self):
        paar = [self.in_familie("Artikel C", "-24"), self.in_familie("Artikel F", "24")]
        zeilen = self.zeilen()
        for artikel in paar:
            zeile = zeilen[artikel.pk]
            self.assertEqual(zeile.stufe, STARK)
            self.assertEqual(zeile.familie_text, "gleicht sich in der Familie aus")
            self.assertTrue(zeile.auffaellig)

    def test_bleibt_etwas_uebrig_steht_nichts_dabei(self):
        """Until 12/2026 the remainder stood there, and nobody understood which number counted."""
        fehlt = self.in_familie("Artikel C", "-5")
        zuviel = self.in_familie("Artikel F", "2")
        zeilen = self.zeilen()
        self.assertEqual([zeilen[artikel.pk].familie_text for artikel in (fehlt, zuviel)], ["", ""])

    def test_was_in_der_leiteinheit_verschwindet_gleicht_nichts_aus(self):
        """4 g of a powder at 100 g a piece round to no piece, but nobody made up for them."""
        pulver = ware(
            "Pulver", "GRAMM", {Dimension.STUECK: Decimal("0.01")}, warenfamilie=self.familie
        )
        winzig = self.weicht_ab(pulver, "-4")
        zeile = self.zeilen()[winzig.pk]
        self.assertEqual((zeile.differenz_text, zeile.familie_text), ("-4", ""))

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
        fast_ein_beutel = self.weicht_ab(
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
            [
                artikel.name
                for artikel in (zwei_kaesten, ein_kasten, fast_ein_beutel, leicht, ohne, passt)
            ],
        )
        self.assertEqual(seite.context["anzahl_stark"], 2)
        # The order is the view's, so no header offers another one.
        self.assertNotContains(seite, "sortierung=-nummer")
        self.assertContains(seite, "Filter zurücksetzen")

        nur_starke = self.client.get(
            reverse("inventur_pruefen", args=[self.inventur.pk]), {"abweichung": "stark"}
        )
        self.assertEqual(
            {zeile.hausartikel for zeile in nur_starke.context["zeilen"]},
            {ein_kasten, zwei_kaesten},
        )

    def test_die_zahl_der_starken_hat_immer_ihren_platz(self):
        """The button "Refresh values" only fills places the page already has ('refresh.js')."""
        adresse = reverse("inventur_pruefen", args=[self.inventur.pk])
        leicht = self.weicht_ab(ware("Leicht", gebinde={"Kasten": 24}), "3")
        self.assertContains(
            self.client.get(adresse), '<span data-pruefwert="anzahl-stark"></span>', html=True
        )

        Sollbestand.objects.filter(hausartikel=leicht).update(menge_basiseinheit=Decimal("500"))
        self.assertContains(
            self.client.get(adresse),
            '<span data-pruefwert="anzahl-stark">(davon 1 stark)</span>',
            html=True,
        )
