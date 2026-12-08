"""The API of the counting app: its addresses and the stock most of its tests start from."""

from decimal import Decimal

from django.urls import reverse
from rest_framework.test import APITestCase

from accounts.models import CustomUser
from katalog.models import (
    Behaelter,
    Erwartung,
    ErwartungGebinde,
    Rezepturartikel,
    Rezepturkomponente,
)

from .bestand import (
    einheit,
    gebinde_anlegen,
    haus,
    hausartikel,
    laufende_inventur,
    ort,
    ware,
    warengruppe,
)
from .pages import fuehrungskraft


def adresse(name: str, *args) -> str:
    return reverse(name, args=["v1", *args])


class ApiGrundlagen(APITestCase):
    """A house with two locations, a few products, an assigned counter."""

    @classmethod
    def setUpTestData(cls):
        cls.haus = haus("Kino Ost")
        cls.fremdes_haus = haus("Kino Süd")
        cls.theke = ort(cls.haus, "Thekenfront", "Theke")
        cls.lager = ort(cls.haus, "Trockenlager", "Lager")
        cls.gruppe = warengruppe()
        cls.stueck = einheit()
        cls.gramm = einheit("GRAMM")

        cls.ware = ware("Artikel C 0,33")
        cls.kasten = gebinde_anlegen(cls.ware, "Kasten", 20)
        cls.einzeln = gebinde_anlegen(cls.ware, "Flasche", 1)
        cls.cola = hausartikel(cls.haus, cls.ware, "101001", name="Artikel C 0,33 Flasche")

        cls.nachos_ware = ware("Artikel N", "GRAMM", abwiegbar=True)
        cls.nachos = hausartikel(cls.haus, cls.nachos_ware, "101002", name="Artikel N lose")
        cls.schale = Behaelter.objects.create(name="Schale", tara=Decimal("250"))
        cls.nachos_ware.behaelter.add(cls.schale)

        cls.portion = Rezepturartikel.objects.create(name="Anteil N", basiseinheit=cls.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=cls.portion,
            ware=cls.nachos_ware,
            menge_in_basiseinheit=Decimal("140"),
        )

        erwartung = Erwartung.objects.create(ort=cls.theke, artikel=cls.cola)
        ErwartungGebinde.objects.create(erwartung=erwartung, gebinde=cls.kasten)

        cls.zaehler = CustomUser.objects.create_user(
            username="zaehler",
            password="geheim",
            email="zaehler@example.org",
            first_name="Zoe",
            last_name="Zähler",
        )
        cls.zaehler.haeuser.add(cls.haus)
        cls.fremder = CustomUser.objects.create_user(
            username="fremd",
            password="geheim",
            email="fremd@example.org",
            first_name="Fred",
            last_name="Fremd",
        )

        # The running inventory, with its rows. A test that changes it works
        # on a copy per test and in a transaction that is rolled back.
        cls.inventur = laufende_inventur(cls.haus, zaehlende=[cls.zaehler])

    def anmelden(self, benutzer=None) -> str:
        """Fetches an access token like the PWA and attaches it to the client."""
        benutzer = benutzer or self.zaehler
        rsp = self.client.post(
            adresse("token_holen"), {"username": benutzer.username, "password": "geheim"}
        )
        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {rsp.data['access']}")
        return rsp.data["refresh"]


class PruefGrundlagen(ApiGrundlagen):
    def zeilen(self) -> dict[int, dict]:
        rsp = self.client.get(adresse("inventur-pruefliste", self.inventur.pk))
        self.assertEqual(rsp.status_code, 200, rsp.data)
        return {zeile["hausartikel"]: zeile for zeile in rsp.data["zeilen"]}

    def aendern(self, hausartikel, **daten):
        return self.client.patch(
            adresse("pruefliste_zeile", self.inventur.pk, hausartikel.pk), daten, format="json"
        )

    def umschalten(self, an: bool):
        return self.client.post(
            adresse("differenz_von_hand_api", self.inventur.pk), {"an": an}, format="json"
        )

    def leitung(self):
        """A manager who counts here too. Only assigned ones see the inventory in the app."""
        leitung = fuehrungskraft()
        self.inventur.zaehlende.add(leitung)
        return leitung
