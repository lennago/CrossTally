"""Typed pack rows of the house article's page, without a request ('gebinde_ergaenzen')."""

from decimal import Decimal

from django.test import TestCase

from .forms import INAKTIV_LASSEN, WIEDER_AKTIVIEREN
from .models import Basiseinheit, Gebinde, Ware
from .pack_additions import (
    BLEIBT_INAKTIV,
    MENGE_BELEGT,
    NAME_BELEGT,
    REAKTIVIERT,
    gebinde_ergaenzen,
)


class GebindeErgaenzen(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ware = Ware.objects.create(
            name="Ware N", basiseinheit=Basiseinheit.objects.get(name="Stück(e)")
        )
        cls.kasten = Gebinde.objects.create(
            ware=cls.ware, name="Kasten", faktor_in_basiseinheit=Decimal("20")
        )
        cls.karton = Gebinde.objects.create(
            ware=cls.ware, name="Karton", faktor_in_basiseinheit=Decimal("12"), aktiv=False
        )

    def arten(self, ergebnis) -> list[tuple[str, str]]:
        return [(ereignis.art, ereignis.gebinde.name) for ereignis in ergebnis.ereignisse]

    def test_eine_neue_menge_wird_angelegt(self):
        ergebnis = gebinde_ergaenzen(self.ware, [("Tray", Decimal("6"))])

        self.assertEqual(ergebnis.angelegt, 1)
        self.assertEqual(ergebnis.gebinde["Tray"].faktor_in_basiseinheit, Decimal("6"))
        self.assertEqual(ergebnis.ereignisse, [])

    def test_belegte_menge_und_belegter_name_legen_nichts_an(self):
        ergebnis = gebinde_ergaenzen(
            self.ware, [("Kiste", Decimal("20")), ("Kasten", Decimal("24"))]
        )

        self.assertEqual(ergebnis.angelegt, 0)
        self.assertEqual(ergebnis.gebinde["Kiste"], self.kasten)
        self.assertEqual(self.arten(ergebnis), [(MENGE_BELEGT, "Kasten"), (NAME_BELEGT, "Kasten")])

    def test_ein_inaktives_wird_wie_beantwortet_behandelt_und_einmal_gemeldet(self):
        for antwort, art, aktiv in (
            (WIEDER_AKTIVIEREN, REAKTIVIERT, True),
            (INAKTIV_LASSEN, BLEIBT_INAKTIV, False),
            (None, BLEIBT_INAKTIV, False),
        ):
            with self.subTest(antwort=antwort):
                Gebinde.objects.filter(pk=self.karton.pk).update(aktiv=False)
                entscheidungen = {} if antwort is None else {self.karton.pk: antwort}

                ergebnis = gebinde_ergaenzen(
                    self.ware,
                    [("Karton", Decimal("12")), ("Schachtel", Decimal("12"))],
                    entscheidungen,
                )

                self.karton.refresh_from_db()
                self.assertEqual(self.karton.aktiv, aktiv)
                self.assertEqual(self.arten(ergebnis), [(art, "Karton"), (MENGE_BELEGT, "Karton")])
