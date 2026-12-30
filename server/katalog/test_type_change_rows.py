"""A new inventory type reaches the counting app: the rows that stand in its tab are touched.

The app reads the tab from the row ('ZaehlpositionSerializer.get_inventurart')
and fetches only rows that changed since its last sync. The type hangs on the
house article, so a change touched no row, and the article stayed in the old
tab until the app loaded the inventory anew.
"""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from django_project.testing import (
    bestand,
    einheit,
    hausartikel,
    jahresinventur,
    laufende_inventur,
    monatsinventur,
    warengruppe,
)

from .models import Inventurart, Rezepturartikel, Rezepturkomponente
from .ware_merge import zusammenfuehren


class ZeilenBeimArtwechsel(TestCase):
    """Kino Nord counts C, D and the portion, made of D. Kino Ost counts C. All monthly."""

    @classmethod
    def setUpTestData(cls):
        cls.monat = monatsinventur()
        cls.jahr = jahresinventur()
        cls.stueck = einheit()
        cls.gruppe = warengruppe("Warengruppe G")
        cls.nord, cls.ost = bestand.haus("Kino Nord"), bestand.haus("Kino Ost")
        cls.ware_c = bestand.ware("Artikel C", cls.stueck)
        cls.ware_d = bestand.ware("Ware D", cls.stueck)
        cls.c_nord = hausartikel(cls.nord, cls.ware_c, "101001", warengruppe=cls.gruppe)
        cls.c_ost = hausartikel(cls.ost, cls.ware_c, "101001", warengruppe=warengruppe("Gruppe O"))
        cls.d = hausartikel(cls.nord, cls.ware_d, "101002", warengruppe=cls.gruppe)
        cls.portion = Rezepturartikel.objects.create(name="Portion N", basiseinheit=cls.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=cls.portion, ware=cls.ware_d, menge_in_basiseinheit=Decimal("1")
        )
        # Counted unexpectedly: no counting list names any of them.
        cls.zeilen = {}
        for haus, artikel in (
            (cls.nord, (cls.c_nord, cls.d, cls.portion)),
            (cls.ost, (cls.c_ost,)),
        ):
            inventur = laufende_inventur(haus, cls.monat, cls.jahr)
            ort = bestand.ort(haus, "Theke")
            for einer in artikel:
                cls.zeilen[einer.pk] = inventur.zaehlpositionen.create(
                    ort=ort, artikel_id=einer.pk, eingabemenge=Decimal("1")
                )
        cls.frueher = timezone.now() - timedelta(hours=1)
        for zeile in cls.zeilen.values():
            type(zeile).objects.filter(pk=zeile.pk).update(zuletzt_geaendert=cls.frueher)

    def beruehrt(self, aendern) -> set[str]:
        """The names of the articles whose rows the app fetches after 'aendern'."""
        with self.captureOnCommitCallbacks(execute=True):
            aendern()
        namen = set()
        for zeile in self.zeilen.values():
            zeile.refresh_from_db()
            if zeile.zuletzt_geaendert > self.frueher:
                namen.add(f"{zeile.artikel.name} {zeile.inventur.haus.name}")
        return namen

    def test_die_ganze_ware_in_jedem_haus(self):
        self.assertEqual(
            self.beruehrt(lambda: self.ware_c.inventurart_setzen(self.jahr)),
            {f"{self.c_nord.name} Kino Nord", f"{self.c_ost.name} Kino Ost"},
        )

    def test_nur_der_eine_artikel(self):
        self.assertEqual(
            self.beruehrt(lambda: self.c_nord.inventurart_setzen(self.jahr)),
            {f"{self.c_nord.name} Kino Nord"},
        )

    def test_der_rezepturartikel_folgt_seiner_zutat(self):
        self.assertEqual(
            self.beruehrt(lambda: self.d.inventurart_setzen(self.jahr)),
            {f"{self.d.name} Kino Nord", "Portion N Kino Nord"},
        )

    def test_die_warengruppe(self):
        self.assertEqual(
            self.beruehrt(lambda: self.gruppe.inventurart_setzen(self.jahr)),
            {f"{self.c_nord.name} Kino Nord", f"{self.d.name} Kino Nord", "Portion N Kino Nord"},
        )

    def test_eine_geloeschte_art(self):
        """An inventory never counted it, but the app names the type of what came on top."""
        dritte = Inventurart.objects.create(name="Becherinventur", reihenfolge=9)
        self.c_ost.inventurart_setzen(dritte)
        self.assertEqual(
            self.beruehrt(lambda: dritte.loeschen(self.monat)), {f"{self.c_ost.name} Kino Ost"}
        )

    def test_beim_zusammenfuehren_zieht_der_rezepturartikel_mit(self):
        """D goes into a product of the annual inventory, and the portion made of it follows."""
        ziel = bestand.ware("Ware E", self.stueck)
        hausartikel(self.ost, ziel, "101005", warengruppe=self.gruppe, inventurart=self.jahr)
        self.assertIn(
            "Portion N Kino Nord", self.beruehrt(lambda: zusammenfuehren(self.ware_d, ziel))
        )

    def test_ohne_wechsel_bleibt_alles(self):
        self.assertEqual(self.beruehrt(lambda: self.ware_c.inventurart_setzen(self.monat)), set())
