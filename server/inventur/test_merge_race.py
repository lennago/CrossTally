"""Creating and deleting inventories while a product is merged.

Creating the count positions locks the house's locations and articles before
it reads the expectations ('Inventur._orte_und_artikel_sperren'). A merge
that came first is waited for, and the rows name the pack it left. One that
comes later waits for the rows and re-hangs them along. Until 10/2026
nothing was locked there: the new rows named a pack the merge was deleting,
and creating ended in a server error at its commit.

Deleting an inventory or a run locks the inventory without the key, as the
closing does. A merge that touched rows of the inventory twice checks their
keys against it at its commit. With 'FOR UPDATE' it waited there while the
delete waited for its rows, and PostgreSQL broke one of the two off (until
10/2026).

SQLite locks nothing: 'ErstGesperrt' reads the locks off the queries, the
two classes after it force the overlap on PostgreSQL with two connections,
in both orders.
"""

from decimal import Decimal
from http import HTTPStatus
from unittest import skipUnless

from django.db import connection
from django.test import Client, TestCase
from django.urls import reverse

from django_project.testing import (
    STICHTAG,
    ZUSAMMENFUEHREN_HAELT,
    MitBestand,
    Nebeneinander,
    abfragen_waehrend,
    erste_abfrage,
    fuehrungskraft,
    inventur_anlegen,
    monatsinventur,
)
from inventur.models import Inventur, Zaehlposition
from inventur.services import inventuren_anlegen
from katalog.models import (
    Artikel,
    ErwartungGebinde,
    Gebinde,
)
from organisation.models import Haus, Ort


class ErstGesperrt(MitBestand, TestCase):
    """The locks come before what they protect, read off the queries ('abfragen_waehrend')."""

    def setUp(self):
        self.bestand_anlegen()

    def pruefe_ohne_schluessel(self, abfragen, stelle: int) -> None:
        """Without the key, by number, and the locking query itself joins nothing."""
        _modell, _gesperrt, ohne_schluessel, reihenfolge, sql = abfragen[stelle]
        self.assertTrue(ohne_schluessel, f"FOR UPDATE statt FOR NO KEY UPDATE: {sql}")
        self.assertEqual(reihenfolge, ("pk",))
        # A subquery may join. The lock applies to the tables of the query itself.
        self.assertNotIn("JOIN", sql.upper().split(" WHERE ", 1)[0], sql)

    def test_das_anlegen_sperrt_orte_und_artikel_bevor_es_die_gebinde_liest(self):
        abfragen = abfragen_waehrend(
            lambda: inventuren_anlegen([self.haus], [monatsinventur()], STICHTAG)
        )

        ort = erste_abfrage(abfragen, Ort, gesperrt=True)
        artikel = erste_abfrage(abfragen, Artikel, gesperrt=True)
        self.assertLess(ort, artikel, "die Artikel vor den Orten, anders als die App")
        for stelle in (ort, artikel):
            self.pruefe_ohne_schluessel(abfragen, stelle)
        # What a merge changes is read only under the lock: the packs of the
        # counting lists, the packs themselves and the expectations with them.
        for modell in (ErwartungGebinde, Gebinde):
            self.assertLess(artikel, erste_abfrage(abfragen, modell), modell.__name__)
        self.assertEqual(Zaehlposition.objects.get().gebinde, self.kasten)

    def test_jeder_weg_in_die_methode_sperrt_zuerst(self):
        """Creating, a change of the types and the clarification of the target all call it."""
        inventur = inventur_anlegen(self.haus, stichtag=STICHTAG)
        abfragen = abfragen_waehrend(inventur.zaehlpositionen_anlegen)

        self.assertLess(
            erste_abfrage(abfragen, Artikel, gesperrt=True),
            erste_abfrage(abfragen, ErwartungGebinde),
        )

    def loeschen(self, adresse: str) -> list:
        client = Client()
        client.force_login(fuehrungskraft())
        antworten = []
        abfragen = abfragen_waehrend(lambda: antworten.append(client.post(adresse)))
        self.assertEqual(antworten[0].status_code, HTTPStatus.FOUND)
        self.assertFalse(Inventur.objects.exists())
        return abfragen

    def pruefe_erst_gesperrt(self, abfragen) -> None:
        """The inventory without the key, then every row by number, then Django looks.

        A weighing of the app locks only its row. Until 10/2026 one written
        between Django's look and its delete ended the delete at the
        weighing's foreign key ('zeilen_der_inventuren_sperren').
        """
        inventur = erste_abfrage(abfragen, Inventur, gesperrt=True)
        self.assertTrue(abfragen[inventur][2], f"FOR UPDATE statt FOR NO KEY UPDATE: {inventur}")
        zeilen = erste_abfrage(abfragen, Zaehlposition, gesperrt=True)
        _modell, _gesperrt, ohne_schluessel, reihenfolge, sql = abfragen[zeilen]
        self.assertFalse(ohne_schluessel, sql)
        self.assertEqual(reihenfolge, ("pk",), sql)
        self.assertNotIn("JOIN", sql.upper(), sql)
        nachgesehen = next(
            stelle
            for stelle, (art, gesperrt, *_rest) in enumerate(abfragen)
            if art is Zaehlposition and not gesperrt
        )
        self.assertLess(inventur, zeilen)
        self.assertLess(zeilen, nachgesehen)

    def test_das_loeschen_einer_inventur_sperrt_sie_ohne_schluessel(self):
        inventur = inventur_anlegen(self.haus, stichtag=STICHTAG)
        abfragen = self.loeschen(reverse("inventur_delete", args=[inventur.pk]))

        self.pruefe_erst_gesperrt(abfragen)

    def test_das_loeschen_eines_laufs_sperrt_seine_inventuren_ohne_schluessel(self):
        inventur_anlegen(self.haus, stichtag=STICHTAG)
        inventur_anlegen(Haus.objects.create(name="Kino Nord"), stichtag=STICHTAG)
        abfragen = self.loeschen(reverse("inventur_lauf_delete", args=[STICHTAG.isoformat()]))

        self.pruefe_erst_gesperrt(abfragen)
        (zeilen,) = [
            sql for art, gesperrt, *_r, sql in abfragen if art is Zaehlposition and gesperrt
        ]
        self.assertIn(" IN (", zeilen, "die Zeilen aller Inventuren in einer Abfrage")


@skipUnless(connection.vendor == "postgresql", "SQLite kennt keine Sperre einzelner Zeilen")
class AnlegenWaehrendDesZusammenfuehrens(Nebeneinander):
    """Creating an inventory with its rows while the product of an expected article merges."""

    def anlegen(self):
        return inventuren_anlegen([Haus.objects.get(pk=self.haus.pk)], [monatsinventur()], STICHTAG)

    def pruefe_angelegt(self) -> None:
        """The row stands on the crate that stays, whoever came first."""
        position = Zaehlposition.objects.get(inventur__haus=self.haus)
        self.assertEqual(position.gebinde_id, self.bleibt.pk)
        self.assertEqual(position.artikel_id, self.artikel.pk)

    def test_das_anlegen_wartet_aufs_zusammenfuehren(self):
        self.gleichzeitig(self.zusammenfuehren, self.anlegen, ZUSAMMENFUEHREN_HAELT)

        self.pruefe_zusammengefuehrt()
        self.pruefe_angelegt()

    def test_das_zusammenfuehren_wartet_aufs_anlegen(self):
        """Held after the expectations are read: what the rows will name is fixed by then."""
        self.gleichzeitig(
            self.anlegen,
            self.zusammenfuehren,
            (Inventur, "_erwartungen_im_umfang"),
            nach_dem_aufruf=True,
        )

        self.pruefe_zusammengefuehrt()
        self.pruefe_angelegt()


@skipUnless(connection.vendor == "postgresql", "SQLite kennt keine Sperre einzelner Zeilen")
class LoeschenWaehrendDesZusammenfuehrens(Nebeneinander):
    """Deleting a running inventory, or its run, while a product with counted rows merges."""

    def setUp(self):
        super().setUp()
        self.inventur = inventur_anlegen(self.haus, stichtag=STICHTAG)
        self.inventur.zaehlpositionen_anlegen()
        self.inventur.zaehlung_starten()
        # Two crates at the counter: the row the merge touches twice.
        self.inventur.zaehlpositionen.update(eingabemenge=Decimal("2"))

    def loeschen(self):
        return self.auf_der_website(reverse("inventur_delete", args=[self.inventur.pk]))()

    def lauf_loeschen(self):
        adresse = reverse("inventur_lauf_delete", args=[STICHTAG.isoformat()])
        return self.auf_der_website(adresse)()

    def pruefe_geloescht(self, antwort) -> None:
        self.assertEqual(antwort.status_code, HTTPStatus.FOUND)
        self.assertFalse(Inventur.objects.filter(pk=self.inventur.pk).exists())
        self.assertFalse(Zaehlposition.objects.exists())

    def test_das_loeschen_wartet_aufs_zusammenfuehren(self):
        ergebnis = self.gleichzeitig(self.zusammenfuehren, self.loeschen, ZUSAMMENFUEHREN_HAELT)

        self.pruefe_zusammengefuehrt()
        self.pruefe_geloescht(ergebnis["danach"])

    def test_das_zusammenfuehren_wartet_aufs_loeschen(self):
        """Held after the inventory is locked, right before the delete collects its rows."""
        ergebnis = self.gleichzeitig(self.loeschen, self.zusammenfuehren, (Inventur, "delete"))

        self.pruefe_zusammengefuehrt()
        self.pruefe_geloescht(ergebnis["zuerst"])

    def test_der_lauf_wartet_aufs_zusammenfuehren(self):
        ergebnis = self.gleichzeitig(
            self.zusammenfuehren, self.lauf_loeschen, ZUSAMMENFUEHREN_HAELT
        )

        self.pruefe_zusammengefuehrt()
        self.pruefe_geloescht(ergebnis["danach"])
