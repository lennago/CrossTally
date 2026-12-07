"""The collected status in Python and in SQL say the same for every combination.

'AusHausartikeln.sammelstatus' shows a row in the lists, and
'AusHausartikeln.sammelstatus_bedingung' filters them. If one changed
without the other, a list would show a product as inactive that its own
filter for inactive ones leaves out.
"""

from itertools import count, product

from django.test import TestCase

from organisation.models import Haus

from .models import (
    SICHTBAR,
    Artikelstatus,
    Basiseinheit,
    Hausartikel,
    Ware,
    Warengruppe,
)

STATUS = (Artikelstatus.AKTIV, Artikelstatus.INAKTIV, Artikelstatus.EINGESTELLT)


class SammelstatusInPythonUndSql(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.haeuser = [
            Haus.objects.create(name=name) for name in ("Kino Nord", "Kino Ost", "Kino Süd")
        ]
        cls.stueck = Basiseinheit.objects.get(name="Stück(e)")
        cls.nummern = count(101001)
        cls.waren: list[Ware] = []
        cls.gruppen: list[Warengruppe] = []
        gruppe = Warengruppe.objects.create(name="Warengruppe G")
        # Per product one house article per status, each in a house of its own:
        # a house carries a product only once.
        for auswahl in product((False, True), repeat=len(STATUS)):
            ware = cls.ware(f"Ware {len(cls.waren)}")
            for haus, status, dabei in zip(cls.haeuser, STATUS, auswahl, strict=True):
                if dabei:
                    cls.hausartikel(haus, ware, gruppe, status)
            cls.waren.append(ware)
        # Per group also an ignored one: it must not count.
        for auswahl in product((False, True), repeat=len(STATUS) + 1):
            gruppe = Warengruppe.objects.create(name=f"Warengruppe {len(cls.gruppen)}")
            for status, dabei in zip(STATUS, auswahl, strict=False):
                if dabei:
                    ware = cls.ware(f"Ware G{gruppe.pk} {status}")
                    cls.hausartikel(cls.haeuser[0], ware, gruppe, status)
            if auswahl[-1]:
                ware = cls.ware(f"Ware G{gruppe.pk} ignoriert")
                cls.hausartikel(cls.haeuser[0], ware, gruppe, Artikelstatus.AKTIV)
                ware.ignorieren()
            cls.gruppen.append(gruppe)

    @classmethod
    def ware(cls, name: str) -> Ware:
        return Ware.objects.create(name=name, basiseinheit=cls.stueck)

    @classmethod
    def hausartikel(cls, haus: Haus, ware: Ware, gruppe: Warengruppe, status: str) -> None:
        artikel = Hausartikel.objects.create(
            haus=haus,
            ware=ware,
            warengruppe=gruppe,
            artikelnummer=str(next(cls.nummern)),
            name=ware.name,
        )
        if status != Artikelstatus.AKTIV:
            artikel.status_setzen(status)

    def vergleichen(self, modell: type[Ware] | type[Warengruppe], zeilen) -> None:
        for wahl in [(status,) for status in STATUS] + [STATUS[:2]]:
            bedingung = modell.sammelstatus_bedingung(wahl)
            assert bedingung is not None
            gefiltert = set(
                modell.objects.filter(bedingung, pk__in=[z.pk for z in zeilen]).values_list(
                    "pk", flat=True
                )
            )
            for zeile in zeilen:
                with self.subTest(wahl=wahl, zeile=str(zeile)):
                    self.assertEqual(zeile.pk in gefiltert, zeile.sammelstatus in wahl)

    def test_ware(self):
        self.vergleichen(Ware, self.waren)

    def test_warengruppe_auch_mit_ignorierten(self):
        self.vergleichen(Warengruppe, self.gruppen)

    def test_jeder_status_heisst_keine_einschraenkung(self):
        self.assertIsNone(Ware.sammelstatus_bedingung(SICHTBAR))
