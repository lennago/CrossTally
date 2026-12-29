"""Catalogue writes at the same moment as another: taking in twice, half a place, a split.

"Hinzufügen" looks whether the article stands at the location already and
creates the place if not. Two clicks at the same moment (a double click, a
second tab) both found nothing until 10/2026, and the second ended at the
unique index on the error page. Now the location is locked before the look.

Taking an article out and saving the list looked just as freely until
12/2026. Whoever saved packs at a place while someone else took the article
out wrote onto a place that was gone, and the commit ended on the error page.
Now every one of these ways locks the location before it reads.

A place and its pack defaults arise together or not at all
('Erwartung.anlegen'). Called outside a transaction, a failing default left
the place behind without packs until 10/2026.
"""

from decimal import Decimal
from http import HTTPStatus
from unittest import skipUnless

from django.contrib import messages
from django.db import IntegrityError, connection
from django.test import Client
from django.urls import reverse

from django_project.testing import (
    MitBestand,
    Nebeneinander,
    bestand,
    gebinde_anlegen,
    hausartikel,
)

from . import ware_split
from .models import Erwartung, ErwartungGebinde, Hausartikel, Ware
from .views import zaehlliste
from .views.zaehlliste import AENDERN, AUFNEHMEN, ENTFERNEN
from .ware_split import aufteilen


class ZweiterArtikel(MitBestand):
    """'Artikel D', carried in the house, expected nowhere yet."""

    def zweiter_artikel(self) -> Hausartikel:
        ware = bestand.ware("Artikel D", self.ware.basiseinheit)
        return hausartikel(
            self.haus, ware, "101002", warengruppe=self.artikel.warengruppe, name="Artikel D"
        )


@skipUnless(connection.vendor == "postgresql", "SQLite kennt keine Sperre einzelner Zeilen")
class ZweimalHinzufuegen(ZweiterArtikel, Nebeneinander):
    """Two clicks on "Hinzufügen", the first held after it has looked."""

    def test_der_zweite_klick_findet_den_ersten(self):
        neu = self.zweiter_artikel()
        adresse = reverse("erwartung_umschalten", args=[self.ort.pk])

        def klicken():
            client = Client(raise_request_exception=False)
            client.force_login(self.chef)
            return client.post(adresse, {"artikel": neu.pk, "aktion": AUFNEHMEN})

        ergebnis = self.gleichzeitig(
            klicken, klicken, (zaehlliste, "waehlbare_artikel"), nach_dem_aufruf=True
        )

        self.assertEqual(
            [ergebnis["zuerst"].status_code, ergebnis["danach"].status_code],
            [HTTPStatus.FOUND, HTTPStatus.FOUND],
        )
        self.assertEqual(Erwartung.objects.filter(ort=self.ort, artikel=neu).count(), 1)


@skipUnless(connection.vendor == "postgresql", "SQLite kennt keine Sperre einzelner Zeilen")
class GebindeSpeichernNebenEinemAnderen(Nebeneinander):
    """Packs of a place are saved, on either page, beside another write to the same list."""

    def setUp(self):
        super().setUp()
        self.platz = Erwartung.objects.get(ort=self.ort, artikel=self.artikel)
        self.karton = gebinde_anlegen(self.ware, "Karton", 6)
        self.beide = [self.kasten.pk, self.karton.pk]

    def schicken(self, adresse: str, daten: dict):
        client = Client(raise_request_exception=False)
        client.force_login(self.chef)
        return client.post(adresse, daten)

    def in_der_artikelansicht(self):
        return self.schicken(
            reverse("erwartung_umschalten", args=[self.ort.pk]),
            {
                "artikel": self.artikel.pk,
                "aktion": AENDERN,
                "gebindewahl": "1",
                "angeboten": self.beide,
                "gebinde": self.beide,
            },
        )

    def in_der_zaehlliste(self):
        return self.schicken(
            reverse("zaehlliste", args=[self.ort.pk]),
            {
                "zeilen-TOTAL_FORMS": "1",
                "zeilen-INITIAL_FORMS": "1",
                "zeilen-0-erwartung": self.platz.pk,
                f"zeilen-0-gebinde_{self.kasten.pk}": "on",
                f"zeilen-0-menge_{self.kasten.pk}": "5",
                f"zeilen-0-gebinde_{self.karton.pk}": "on",
            },
        )

    def entfernen(self):
        return self.schicken(
            reverse("erwartung_umschalten", args=[self.ort.pk]),
            {"artikel": self.artikel.pk, "aktion": ENTFERNEN},
        )

    def pruefe_entfernen_neben(self, speichern) -> None:
        ergebnis = self.gleichzeitig(speichern, self.entfernen, (Erwartung, "vorgaben_abgleichen"))

        self.assertEqual(
            [ergebnis["zuerst"].status_code, ergebnis["danach"].status_code],
            [HTTPStatus.FOUND, HTTPStatus.FOUND],
        )
        self.assertTrue(ergebnis.gewartet)
        self.assertFalse(Erwartung.objects.filter(ort=self.ort).exists())

    def test_das_entfernen_wartet_auf_die_artikelansicht(self):
        self.pruefe_entfernen_neben(self.in_der_artikelansicht)

    def test_das_entfernen_wartet_auf_die_zaehlliste(self):
        self.pruefe_entfernen_neben(self.in_der_zaehlliste)

    def test_die_zaehlliste_liest_erst_nach_dem_entfernen(self):
        """Locking just before the write is too late: the rows would be read already."""
        ergebnis = self.gleichzeitig(
            self.entfernen, self.in_der_zaehlliste, (messages, "success"), nach_dem_aufruf=True
        )

        self.assertTrue(ergebnis.gewartet)
        self.assertContains(ergebnis["danach"], "Eine Zeile wurde inzwischen entfernt")
        self.assertFalse(Erwartung.objects.filter(ort=self.ort).exists())

    def test_eine_neue_standardmenge_bleibt(self):
        """The article page keeps the quantities it read. The list changes one meanwhile."""
        self.gleichzeitig(
            self.in_der_artikelansicht, self.in_der_zaehlliste, (Erwartung, "vorgaben_abgleichen")
        )

        vorgabe = ErwartungGebinde.objects.get(erwartung=self.platz, gebinde=self.kasten)
        self.assertEqual(vorgabe.standard_menge, Decimal("5"))


class GanzOderGarNicht(ZweiterArtikel, Nebeneinander):
    """Outside a transaction, as the counting list's button calls it."""

    def test_eine_vorgabe_die_scheitert_nimmt_den_platz_mit(self):
        neu = self.zweiter_artikel()

        with self.assertRaises(IntegrityError):
            Erwartung.anlegen(self.ort, neu, vorgaben=[(999_999, Decimal("2"))])

        self.assertFalse(Erwartung.objects.filter(artikel=neu).exists())
        self.assertFalse(ErwartungGebinde.objects.filter(gebinde_id=999_999).exists())


class OhneZweitenFaden(ZweiterArtikel, Nebeneinander):
    """The button itself, on both databases."""

    def test_ein_klick_nimmt_auf_und_der_zweite_sagt_es(self):
        neu = self.zweiter_artikel()
        client = Client()
        client.force_login(self.chef)
        adresse = reverse("erwartung_umschalten", args=[self.ort.pk])

        client.post(adresse, {"artikel": neu.pk, "aktion": AUFNEHMEN})
        antwort = client.post(adresse, {"artikel": neu.pk, "aktion": AUFNEHMEN}, follow=True)

        self.assertContains(antwort, "steht schon in der Zählliste")
        self.assertEqual(Erwartung.objects.filter(ort=self.ort, artikel=neu).count(), 1)


@skipUnless(connection.vendor == "postgresql", "SQLite kennt keine Sperre einzelner Zeilen")
class AufteilenWaehrendDerArtikelSeinerWareWechselt(Nebeneinander):
    """A product is split while someone moves one of its articles to another product.

    The split locks the articles before it reads which of them still belong
    to the product ('ware_split.aufteilen'). Until 10/2026 it read first:
    the article moved in between came back onto the new product, and the
    change was gone without a word.
    """

    def test_der_wechsel_bleibt(self):
        def aufteilen_jetzt():
            aufteilen(
                Ware.objects.get(pk=self.ware.pk), "Artikel C", "Artikel C Ost", [self.artikel]
            )

        def wechseln():
            artikel = Hausartikel.objects.get(pk=self.artikel.pk)
            artikel.ware = Ware.objects.get(pk=self.ziel.pk)
            artikel.save()

        self.gleichzeitig(aufteilen_jetzt, wechseln, (ware_split, "zaehlpositionen_sperren"))

        self.assertEqual(Hausartikel.objects.get(pk=self.artikel.pk).ware_id, self.ziel.pk)
