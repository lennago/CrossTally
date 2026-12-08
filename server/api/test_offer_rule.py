"""What the app offers and what the server lets in follow one rule, case by case.

The master data build the offer from sets, one query for all articles
('api.master_data.artikel_des_hauses'). A write checks one article at a time
('api.checks.pruefe_nicht_aktiv'). Here every combination of status, type and
recipe goes through both, and the server stays silent for exactly what the app
offers. Until 12/2026 the two were mirrored by hand, test by test, and they
differed for two discontinued rows of the same product: the app offered the
younger, the server let both in.
"""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers

from django_project.testing import (
    STICHTAG,
    ApiGrundlagen,
    inventur_anlegen,
    jahresinventur,
    monatsinventur,
)
from katalog.models import (
    Artikel,
    Artikelstatus,
    Hausartikel,
    Rezepturartikel,
    Rezepturkomponente,
    Ware,
    Warenfamilie,
)

from .checks import pruefe_nicht_aktiv
from .master_data import artikel_des_hauses


class AngebotUndPruefung(ApiGrundlagen):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.nummer = 101100
        for status in Artikelstatus:
            for art in (monatsinventur(), jahresinventur()):
                ware = cls.neue_ware(f"Ware {status.label} {art.name}", status)
                artikel = cls.hausartikel(ware, status, art)
                # A recipe article on this ingredient alone, and one beside an active one.
                cls.rezeptur(f"Rezeptur {artikel.name}", ware)
                cls.rezeptur(f"Rezeptur {artikel.name} und Artikel C", ware, cls.ware)
        cls.rezeptur("Rezeptur ohne Zutaten")
        cls.rezeptur("Rezeptur mit fremder Zutat", cls.neue_ware("Ware F"))

        # Discontinued, and number or product held by a carried row.
        cls.hausartikel(cls.ware, Artikelstatus.EINGESTELLT, monatsinventur(), name="Alte Ware C")
        cls.hausartikel(
            cls.neue_ware("Ware R", Artikelstatus.EINGESTELLT),
            Artikelstatus.EINGESTELLT,
            monatsinventur(),
            nummer=cls.cola.artikelnummer,
        )
        # Two discontinued rows of one product, and two of one number.
        doppelt = cls.neue_ware("Ware D", Artikelstatus.EINGESTELLT)
        cls.eingestellt_vor(cls.hausartikel(doppelt, name="Ware D älter"), tagen=30)
        cls.eingestellt_vor(cls.hausartikel(doppelt, name="Ware D jünger"), tagen=3)
        cls.eingestellt_vor(cls.hausartikel(cls.neue_ware("Ware E 1"), nummer="101999"), tagen=30)
        cls.eingestellt_vor(cls.hausartikel(cls.neue_ware("Ware E 2"), nummer="101999"), tagen=3)

    @classmethod
    def neue_ware(cls, name, status=Artikelstatus.AKTIV):
        familie = Warenfamilie.nicht_zaehlbar() if status == Artikelstatus.IGNORIERT else None
        return Ware.objects.create(name=name, basiseinheit=cls.stueck, warenfamilie=familie)

    @classmethod
    def hausartikel(cls, ware, status=Artikelstatus.EINGESTELLT, art=None, *, name="", nummer=""):
        cls.nummer += 1
        return Hausartikel.objects.create(
            haus=cls.haus,
            ware=ware,
            warengruppe=cls.gruppe,
            artikelnummer=nummer or str(cls.nummer),
            name=name or ware.name,
            status=status,
            inventurart=art or monatsinventur(),
        )

    @classmethod
    def rezeptur(cls, name, *waren):
        rezeptur = Rezepturartikel.objects.create(name=name, basiseinheit=cls.stueck)
        for ware in waren:
            Rezepturkomponente.objects.create(
                rezepturartikel=rezeptur, ware=ware, menge_in_basiseinheit=Decimal("1")
            )

    @staticmethod
    def eingestellt_vor(artikel, *, tagen):
        bis = timezone.now() - timedelta(days=tagen)
        Hausartikel.objects.filter(pk=artikel.pk).update(gueltig_bis=bis)

    def schweigt(self, inventur) -> set[str]:
        """The names of every article of the house, and every recipe article, the check lets in."""
        durch = set()
        kandidaten = Artikel.objects.filter(
            Q(hausartikel__haus=self.haus) | Q(rezepturartikel__isnull=False)
        )
        for artikel in kandidaten:
            try:
                pruefe_nicht_aktiv(artikel, inventur)
            except serializers.ValidationError:
                continue
            durch.add(artikel.konkret().name)
        return durch

    def angeboten(self, inventur) -> set[str]:
        """The same names for what the master data offer, which name the product instead."""
        nummern = {eintrag["id"] for eintrag in artikel_des_hauses(self.haus, inventur.zaehlumfang)}
        return {artikel.konkret().name for artikel in Artikel.objects.filter(pk__in=nummern)}

    def test_der_server_laesst_genau_herein_was_die_app_anbietet(self):
        faelle = ((monatsinventur(),), (jahresinventur(),), (monatsinventur(), jahresinventur()))
        for stelle, arten in enumerate(faelle, start=1):
            with self.subTest(", ".join(art.name for art in arten)):
                inventur = inventur_anlegen(
                    self.haus, *arten, stichtag=STICHTAG + timedelta(days=stelle * 40)
                )

                self.assertEqual(self.schweigt(inventur), self.angeboten(inventur))

    def test_von_zwei_eingestellten_kommt_nur_die_juengere_herein(self):
        """The case that differed: the app offers the row discontinued last, the server too."""
        durch = self.schweigt(self.inventur)

        self.assertIn("Ware D jünger", durch)
        self.assertNotIn("Ware D älter", durch)
        self.assertIn("Ware E 2", durch)
        self.assertNotIn("Ware E 1", durch)
