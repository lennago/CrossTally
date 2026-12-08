"""Deleting an area while the app creates a row at one of its locations.

The area takes its locations along. A new row of the app locks its location
('api.locks.ort_sperren'), so the area's page locks its locations
before PROTECT looks ('BereichDeleteView.form_valid'). A row created first is
seen and becomes the page's message, one that comes later finds its location
gone and hears 400. Until 10/2026 nothing was locked: a row created in the
same moment landed on a location the area took along, and one of the two
commits ended in a server error. SQLite locks nothing: 'ErstGesperrt' reads
the lock off the queries, 'Gleichzeitig' forces the overlap on PostgreSQL.
"""

from http import HTTPStatus
from unittest import skipUnless

from django.db import connection
from django.test import Client, TestCase
from django.urls import reverse
from rest_framework.test import APIClient, APITransactionTestCase

from accounts.models import CustomUser
from api.serializers import ORT_WEG
from django_project.testing import (
    STICHTAG,
    Lauf,
    MitLager,
    abfragen_waehrend,
    adresse,
    fuehrungskraft,
    gleichzeitig,
    inventur_anlegen,
)
from inventur.models import Zaehlposition
from organisation.models import Bereich, Ort


class ErstGesperrt(MitLager, TestCase):
    def setUp(self):
        self.lager_anlegen()

    def test_das_loeschen_sperrt_die_orte_des_bereichs_zuerst(self):
        client = Client()
        client.force_login(fuehrungskraft())
        antworten = []
        abfragen = abfragen_waehrend(
            lambda: antworten.append(client.post(reverse("bereich_delete", args=[self.lager.pk])))
        )

        self.assertEqual(antworten[0].status_code, HTTPStatus.FOUND)
        self.assertFalse(Bereich.objects.filter(pk=self.lager.pk).exists())
        gesperrt = next(
            stelle
            for stelle, (modell, sperre, *_rest) in enumerate(abfragen)
            if modell is Ort and sperre
        )
        _modell, _sperre, ohne_schluessel, reihenfolge, _sql = abfragen[gesperrt]
        self.assertFalse(ohne_schluessel, "ohne Schlüssel, aber die Orte werden gelöscht")
        self.assertEqual(reihenfolge, ("pk",))
        # PROTECT looks at the count positions of the locations: only after the lock.
        geschaut = next(
            stelle for stelle, (modell, *_rest) in enumerate(abfragen) if modell is Zaehlposition
        )
        self.assertLess(gesperrt, geschaut)


@skipUnless(connection.vendor == "postgresql", "SQLite kennt keine Sperre einzelner Zeilen")
class Gleichzeitig(MitLager, APITransactionTestCase):
    """Both orders, the first side held while it holds its lock ('gleichzeitig')."""

    serialized_rollback = True

    def setUp(self):
        self.lager_anlegen()
        self.inventur = inventur_anlegen(self.haus, stichtag=STICHTAG)
        self.inventur.zaehlpositionen_anlegen()
        self.konto = CustomUser.objects.create_user(
            username="erste", password="geheim", email="erste@example.org"
        )
        self.konto.haeuser.add(self.haus)
        self.inventur.zaehlende.add(self.konto)
        self.inventur.zaehlung_starten()
        self.chef = fuehrungskraft()

    def anlegen(self):
        """Two crates in the cold room, where nobody expected the article."""
        client = APIClient(raise_request_exception=False)
        client.force_authenticate(self.konto)
        return client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.kuehlraum.pk,
                "artikel": self.artikel.pk,
                "gebinde": self.kasten.pk,
                "eingabemenge": "2",
            },
            format="json",
        )

    def loeschen(self):
        client = Client(raise_request_exception=False)
        client.force_login(self.chef)
        return client.post(reverse("bereich_delete", args=[self.lager.pk]))

    def gleichzeitig(self, *, app_zuerst: bool) -> Lauf:
        """The new row is held right before it is written, the area right before it is deleted."""
        if app_zuerst:
            return gleichzeitig(
                self.anlegen, self.loeschen, (Zaehlposition, "save"), namen=("app", "website")
            )
        return gleichzeitig(
            self.loeschen, self.anlegen, (Bereich, "delete"), namen=("website", "app")
        )

    def test_das_loeschen_wartet_auf_die_neue_zeile(self):
        """The row came first: the area stays, and the page says what holds it."""
        ergebnis = self.gleichzeitig(app_zuerst=True)

        self.assertEqual(ergebnis["app"].status_code, HTTPStatus.CREATED, ergebnis["app"].data)
        self.assertEqual(ergebnis["website"].status_code, HTTPStatus.FOUND)
        self.assertTrue(Bereich.objects.filter(pk=self.lager.pk).exists())
        self.assertTrue(Zaehlposition.objects.filter(ort=self.kuehlraum).exists())

    def test_die_neue_zeile_wartet_aufs_loeschen(self):
        ergebnis = self.gleichzeitig(app_zuerst=False)

        self.assertEqual(ergebnis["website"].status_code, HTTPStatus.FOUND)
        self.assertFalse(Bereich.objects.filter(pk=self.lager.pk).exists())
        self.assertEqual(ergebnis["app"].status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual([str(text) for text in ergebnis["app"].data["ort"]], [str(ORT_WEG)])
