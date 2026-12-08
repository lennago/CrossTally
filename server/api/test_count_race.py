"""Two writes of the app at the same moment, and a new row against the closing.

The overlap is forced, not hoped for: the first side holds its lock until the
second one waits for it ('django_project.testing.gleichzeitig'). Until 10/2026
a fixed sleep did that, and a slow runner could miss. Runs in the CI, which
tests against PostgreSQL.
"""

from decimal import Decimal
from http import HTTPStatus
from unittest import skipUnless

from django.db import connection
from rest_framework.test import APIClient, APITransactionTestCase

from accounts.models import CustomUser
from api.serializers import counting as counting_serializers
from api.tests import STICHTAG, adresse
from django_project.testing import gleichzeitig, inventur_anlegen
from inventur.models import Inventur, Inventurstatus, Zaehlposition
from katalog.models import (
    Basiseinheit,
    Erwartung,
    ErwartungGebinde,
    Gebinde,
    Hausartikel,
    Ware,
    Warengruppe,
)
from organisation.models import Bereich, Haus, Ort


@skipUnless(connection.vendor == "postgresql", "SQLite kennt keine Sperre einzelner Zeilen")
class GleichzeitigGeschrieben(APITransactionTestCase):
    """Two devices write into the same empty row at the same moment.

    Without the lock of the row both read "empty", and both got through:
    whoever wrote last won silently. With it the second waits until the first
    is done, then sees its value and gets the question back.
    """

    serialized_rollback = True

    def setUp(self):
        haus = Haus.objects.create(name="Kino Ost")
        ort = Ort.objects.create(
            name="Thekenfront", bereich=Bereich.objects.create(name="Theke", haus=haus)
        )
        ware = Ware.objects.create(
            name="Artikel C", basiseinheit=Basiseinheit.objects.get(name="Stück(e)")
        )
        kasten = Gebinde.objects.create(
            ware=ware, name="Kasten", faktor_in_basiseinheit=Decimal("20")
        )
        artikel = Hausartikel.objects.create(
            haus=haus,
            ware=ware,
            warengruppe=Warengruppe.objects.create(name="Warengruppe G"),
            artikelnummer="101001",
            name="Artikel C",
        )
        ErwartungGebinde.objects.create(
            erwartung=Erwartung.objects.create(ort=ort, artikel=artikel), gebinde=kasten
        )
        self.inventur = inventur_anlegen(haus, stichtag=STICHTAG)
        self.inventur.zaehlpositionen_anlegen()
        self.konten = []
        for name in ("erste", "zweite"):
            konto = CustomUser.objects.create_user(
                username=name, password="geheim", email=f"{name}@example.org"
            )
            konto.haeuser.add(haus)
            self.inventur.zaehlende.add(konto)
            self.konten.append(konto)
        self.inventur.zaehlung_starten()
        self.position = self.inventur.zaehlpositionen.get()

    def schreiben(self, konto: CustomUser, menge: str):
        def senden():
            client = APIClient()
            client.force_authenticate(konto)
            return client.patch(
                adresse("zaehlposition-detail", self.position.pk),
                {"eingabemenge": menge, "eingabemenge_vorher": None},
                format="json",
            ).status_code

        return senden

    def test_der_zweite_bekommt_die_rueckfrage(self):
        """The first one is held at the comparison, inside the locked row."""
        erste, zweite = self.konten
        ergebnis = gleichzeitig(
            self.schreiben(erste, "3"),
            self.schreiben(zweite, "5"),
            (counting_serializers, "gleiche_menge"),
        )

        self.assertTrue(ergebnis.gewartet)
        self.assertEqual(
            (ergebnis["zuerst"], ergebnis["danach"]), (HTTPStatus.OK, HTTPStatus.CONFLICT)
        )
        self.position.refresh_from_db()
        self.assertEqual(self.position.eingabemenge, Decimal("3"))


@skipUnless(connection.vendor == "postgresql", "SQLite kennt keine Sperre einzelner Zeilen")
class AbschlussUndAnlegenGleichzeitig(APITransactionTestCase):
    """The closing holds the inventory while a counter creates an unexpected row.

    The closing locks the inventory's row and holds it until the result is
    frozen. The new row waits for the same lock ('zaehlbar_unter_sperre') and
    then meets the closed state: 409, and the row stays out. Until 10/2026 it
    got a 201, landed in the closed inventory and was missing from the result.
    """

    serialized_rollback = True

    def setUp(self):
        haus = Haus.objects.create(name="Kino Ost")
        bereich = Bereich.objects.create(name="Lager", haus=haus)
        theke = Ort.objects.create(name="Thekenfront", bereich=bereich)
        self.lager = Ort.objects.create(name="Trockenlager", bereich=bereich)
        ware = Ware.objects.create(
            name="Artikel C", basiseinheit=Basiseinheit.objects.get(name="Stück(e)")
        )
        self.kasten = Gebinde.objects.create(
            ware=ware, name="Kasten", faktor_in_basiseinheit=Decimal("20")
        )
        self.artikel = Hausartikel.objects.create(
            haus=haus,
            ware=ware,
            warengruppe=Warengruppe.objects.create(name="Warengruppe G"),
            artikelnummer="101001",
            name="Artikel C",
        )
        ErwartungGebinde.objects.create(
            erwartung=Erwartung.objects.create(ort=theke, artikel=self.artikel), gebinde=self.kasten
        )
        self.inventur = inventur_anlegen(haus, stichtag=STICHTAG)
        self.inventur.zaehlpositionen_anlegen()
        self.konto = CustomUser.objects.create_user(
            username="erste", password="geheim", email="erste@example.org"
        )
        self.konto.haeuser.add(haus)
        self.inventur.zaehlende.add(self.konto)
        self.inventur.zaehlung_starten()
        self.inventur.zaehlpositionen.update(eingabemenge=Decimal("2"))

    def schliessen(self):
        Inventur.objects.get(pk=self.inventur.pk).abschliessen()

    def anlegen(self):
        client = APIClient()
        client.force_authenticate(self.konto)
        return client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.lager.pk,
                "artikel": self.artikel.pk,
                "gebinde": self.kasten.pk,
                "eingabemenge": "4",
            },
            format="json",
        )

    def test_die_neue_zeile_wartet_und_bleibt_draussen(self):
        """Held inside the closing transaction, after the lock, before the rows vanish."""
        ergebnis = gleichzeitig(self.schliessen, self.anlegen, (Inventur, "_ergebnisse"))

        self.assertTrue(ergebnis.gewartet)
        self.inventur.refresh_from_db()
        self.assertEqual(self.inventur.status, Inventurstatus.ABGESCHLOSSEN)
        antwort = ergebnis["danach"]
        self.assertEqual(antwort.status_code, HTTPStatus.CONFLICT)
        self.assertEqual(antwort.data["konflikt"], "status")
        self.assertFalse(Zaehlposition.objects.filter(inventur=self.inventur).exists())
        self.assertEqual(
            list(
                self.inventur.ergebnisse.values_list(
                    "hausartikel__artikelnummer", "gesamtmenge_basiseinheit"
                )
            ),
            [("101001", Decimal("40.000"))],
        )
