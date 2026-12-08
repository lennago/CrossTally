"""What changed between 'validate' and the lock is seen under the lock, on SQLite too.

The races under PostgreSQL force the overlap with two connections
('test_deletion_race', 'katalog.test_container_race'). Locally they are
skipped, and the checks under the lock stayed red in the coverage. Here the
other side acts inside the lock function itself, right before it locks: the
same order the race forces, in one connection.
"""

from decimal import Decimal
from http import HTTPStatus
from unittest import mock

from api import locks
from api.checks import ARTIKEL_WEG, BEHAELTER_WEG, GEBINDE_WEG
from api.serializers import counting as counting_serializers
from django_project.testing import ApiGrundlagen, adresse
from inventur.models import Zaehlposition
from katalog.models import Behaelter, Gebinde, Hausartikel, Ware


def vorher(tun, echt):
    """A stand-in for the lock function 'echt' that runs 'tun' first."""

    def dazwischen(*args, **kwargs):
        tun()
        return echt(*args, **kwargs)

    return dazwischen


class ErstUnterDerSperreGesehen(ApiGrundlagen):
    def setUp(self):
        super().setUp()
        self.anmelden()

    def neue_zeile(self, **daten):
        return self.client.post(
            adresse("zaehlposition-list"), {"inventur": self.inventur.pk, **daten}
        )

    def entfernte_zeile(self) -> Zaehlposition:
        """The expected crate at the counter, counted and then removed by a device."""
        position = self.inventur.zaehlpositionen.get(gebinde=self.kasten)
        self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "2"})
        self.client.delete(adresse("zaehlposition-detail", position.pk))
        return position

    def wieder_anlegen(self, position: Zaehlposition):
        return self.neue_zeile(
            ort=position.ort_id,
            artikel=position.artikel_id,
            gebinde=position.gebinde_id,
            eingabemenge="5",
        )

    def test_ein_eben_geloeschter_artikel(self):
        ware = Ware.objects.create(name="Ware N", basiseinheit=self.stueck)
        artikel = Hausartikel.objects.create(
            haus=self.haus, ware=ware, warengruppe=self.gruppe, artikelnummer="101009", name="N"
        )
        weg = vorher(
            lambda: Hausartikel.objects.filter(pk=artikel.pk).delete(), locks.artikel_sperren
        )

        with mock.patch.object(locks, "artikel_sperren", side_effect=weg):
            rsp = self.neue_zeile(ort=self.lager.pk, artikel=artikel.pk, eingabemenge="1")

        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual([str(text) for text in rsp.data["artikel"]], [str(ARTIKEL_WEG)])
        self.assertFalse(Zaehlposition.objects.filter(ort=self.lager).exists())

    def test_ein_eben_geloeschter_behaelter(self):
        position = self.neue_zeile(ort=self.theke.pk, artikel=self.nachos.pk).data["id"]
        weg = vorher(
            lambda: Behaelter.objects.filter(pk=self.schale.pk).delete(), locks.behaelter_sperren
        )

        with mock.patch.object(counting_serializers, "behaelter_sperren", side_effect=weg):
            rsp = self.client.post(
                adresse("wiegung-list"),
                {"zaehlposition": position, "brutto_gramm": "900", "behaelter": self.schale.pk},
            )

        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual([str(text) for text in rsp.data["behaelter"]], [str(BEHAELTER_WEG)])
        self.assertFalse(Zaehlposition.objects.get(pk=position).wiegungen.exists())

    def test_eine_eben_von_anderswo_belebte_zeile_bleibt_eine_dublette(self):
        position = self.entfernte_zeile()
        belebt = vorher(
            lambda: Zaehlposition.objects.filter(pk=position.pk).update(aktiv=True),
            locks.gesperrte_zeile,
        )

        with mock.patch.object(counting_serializers, "gesperrte_zeile", side_effect=belebt):
            rsp = self.wieder_anlegen(position)

        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(rsp.data["vorhanden_id"], [str(position.pk)])
        position.refresh_from_db()
        self.assertEqual(position.eingabemenge, Decimal("2"))

    def test_ein_eben_abgeschaltetes_gebinde_belebt_nichts(self):
        position = self.entfernte_zeile()
        aus = vorher(
            lambda: Gebinde.objects.filter(pk=self.kasten.pk).update(aktiv=False),
            locks.gesperrte_zeile,
        )

        with mock.patch.object(counting_serializers, "gesperrte_zeile", side_effect=aus):
            rsp = self.wieder_anlegen(position)

        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual([str(text) for text in rsp.data["gebinde"]], [str(GEBINDE_WEG)])
        position.refresh_from_db()
        self.assertFalse(position.aktiv)
