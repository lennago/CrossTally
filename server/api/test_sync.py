"""The sync of the app: what changed since its mark, and rows marked as deleted."""

from datetime import timedelta
from decimal import Decimal
from http import HTTPStatus

from django.utils import timezone

from django_project.testing import (
    ApiGrundlagen,
    adresse,
)
from inventur.models import Wiegung, Zaehlposition


class Abgleich(ApiGrundlagen):
    """The stumbling block when assembling the address, and the clean form."""

    def test_die_liste_gibt_es_nur_mit_filter(self):
        """Without one the answer carried every row of every inventory of the account at once.

        The app never asks so: the rows come with their inventory. A point in
        time without a value is none, so no filter either. An empty number is
        a wrong one, as before.
        """
        self.anmelden()
        ohne = (
            "Erwartet wird „inventur“ oder „geaendert_seit“. Alle Zeilen aller Inventuren "
            "auf einmal gibt es nicht."
        )
        for filter_, feld, meldung in (
            ({}, "detail", ohne),
            ({"geaendert_seit": ""}, "detail", ohne),
            ({"inventur": ""}, "inventur", "Erwartet wird eine Nummer."),
        ):
            with self.subTest(filter_=filter_):
                rsp = self.client.get(adresse("zaehlposition-list"), filter_)
                self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST, rsp.data)
                self.assertEqual(rsp.data, {feld: meldung})

    def test_die_wiegungen_gibt_es_nur_mit_filter(self):
        """Every row brings its weighings along, all of them at once nobody needs."""
        self.anmelden()
        for filter_, feld, meldung in (
            (
                {},
                "detail",
                "Erwartet wird „zaehlposition“. Alle Wiegungen aller Inventuren auf einmal "
                "gibt es nicht.",
            ),
            ({"zaehlposition": ""}, "zaehlposition", "Erwartet wird eine Nummer."),
        ):
            with self.subTest(filter_=filter_):
                rsp = self.client.get(adresse("wiegung-list"), filter_)
                self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST, rsp.data)
                self.assertEqual(rsp.data, {feld: meldung})

    def test_gefiltert_bleiben_die_wiegungen_wie_sie_waren(self):
        """The weighings of one row, each as it is fetched alone."""
        self.anmelden()
        position = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos
        )
        wiegung = Wiegung.objects.create(
            zaehlposition=position, brutto_gramm=Decimal("900"), behaelter=self.schale
        )

        rsp = self.client.get(adresse("wiegung-list"), {"zaehlposition": position.pk})

        self.assertEqual(rsp.status_code, HTTPStatus.OK, rsp.data)
        self.assertEqual(rsp.data, [self.client.get(adresse("wiegung-detail", wiegung.pk)).data])

    def test_gefiltert_bleibt_die_antwort_wie_sie_war(self):
        """One inventory, what changed since a point in time, or both: rows as one by one."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        vorher = timezone.now()
        self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "1"})
        einzeln = self.client.get(adresse("zaehlposition-detail", position.pk)).data

        for filter_ in (
            {"inventur": self.inventur.pk},
            {"geaendert_seit": vorher.isoformat()},
            {"inventur": self.inventur.pk, "geaendert_seit": vorher.isoformat()},
        ):
            with self.subTest(filter_=filter_):
                rsp = self.client.get(adresse("zaehlposition-list"), filter_)
                self.assertEqual(rsp.status_code, HTTPStatus.OK, rsp.data)
                self.assertEqual(rsp.data, [einzeln])

    def test_zeitzone_mit_und_ohne_kodierung(self):
        self.anmelden()
        marke = timezone.now() - timedelta(minutes=1)
        self.client.patch(
            adresse("zaehlposition-detail", self.inventur.zaehlpositionen.get().pk),
            {"eingabemenge": "1"},
        )

        for rohwert in (marke.isoformat(), marke.isoformat().replace("+", " ")):
            with self.subTest(rohwert=rohwert):
                rsp = self.client.get(f"{adresse('zaehlposition-list')}?geaendert_seit={rohwert}")
                self.assertEqual(rsp.status_code, 200)
                self.assertEqual(len(rsp.data), 1)

    def test_unlesbare_filter_werden_abgewiesen(self):
        """An app that assembles its filter wrongly would otherwise silently get too
        little, or everything. It notices neither.
        """
        self.anmelden()
        faelle = (
            (adresse("zaehlposition-list"), {"inventur": "alle"}, "inventur"),
            (adresse("wiegung-list"), {"zaehlposition": "letzte"}, "zaehlposition"),
            (adresse("zaehlposition-list"), {"geaendert_seit": "gestern"}, "geaendert_seit"),
        )
        for ziel, filter_, feld in faelle:
            with self.subTest(feld=feld):
                rsp = self.client.get(ziel, filter_)
                self.assertEqual(rsp.status_code, 400, rsp.data)
                self.assertIn(feld, rsp.data)

    def test_ein_tag_den_es_nicht_gibt_wird_abgewiesen(self):
        """Well-formed, but no day of the calendar. Until 10/2026 that was a server error."""
        self.anmelden()
        for ziel in (adresse("zaehlposition-list"), adresse("inventur-detail", self.inventur.pk)):
            with self.subTest(ziel=ziel):
                rsp = self.client.get(ziel, {"geaendert_seit": "2026-02-30T00:00:00"})

                self.assertEqual(rsp.status_code, 400, rsp.data)
                self.assertIn("geaendert_seit", rsp.data)

    def test_zuletzt_geaendert_wandert_mit_jeder_eingabe(self):
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        vorher = position.zuletzt_geaendert

        self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "1"})
        position.refresh_from_db()
        self.assertGreater(position.zuletzt_geaendert, vorher)


class GeloeschteZaehlpositionen(ApiGrundlagen):
    """Deleting means marking as deleted, or the other counting app would never learn of it."""

    def test_als_geloescht_markierte_fehlen_in_der_liste(self):
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        self.client.delete(adresse("zaehlposition-detail", position.pk))

        daten = self.client.get(adresse("zaehlposition-list"), {"inventur": self.inventur.pk}).data

        self.assertEqual(daten, [])

    def test_beim_abgleich_kommt_die_loeschung_mit(self):
        """Only by that does the app recognise that it has to clear the row."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        vorher = timezone.now()
        self.client.delete(adresse("zaehlposition-detail", position.pk))

        daten = self.client.get(
            adresse("inventur-detail", self.inventur.pk),
            {"geaendert_seit": vorher.isoformat()},
        ).data

        zeilen = daten["zaehlpositionen"]
        self.assertEqual([zeile["id"] for zeile in zeilen], [position.pk])
        self.assertFalse(zeilen[0]["aktiv"])

    def test_ohne_zeitpunkt_bleibt_die_geloeschte_draussen(self):
        """On the first load it would only be ballast, since it is deleted after all."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        self.client.delete(adresse("zaehlposition-detail", position.pk))

        daten = self.client.get(adresse("inventur-detail", self.inventur.pk)).data

        self.assertEqual(daten["zaehlpositionen"], [])

    def test_geloeschte_zaehlen_nicht_mehr_mit(self):
        """Neither in the progress nor in the result. The row is gone."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "2"})
        self.client.delete(adresse("zaehlposition-detail", position.pk))

        kopf = self.client.get(adresse("inventur-list")).data[0]

        self.assertEqual(kopf["anzahl_positionen"], 0)
        self.assertEqual(kopf["anzahl_gezaehlt"], 0)
        self.assertEqual(self.inventur.mengen_je_hausartikel(), {})

    def test_dieselbe_zeile_kommt_mit_neuem_wert_zurueck(self):
        """Whoever creates it again revives it. A second row would not work."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "2"})
        self.client.delete(adresse("zaehlposition-detail", position.pk))

        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": position.ort_id,
                "artikel": position.artikel_id,
                "gebinde": position.gebinde_id,
                "eingabemenge": "5",
            },
        )

        self.assertEqual(rsp.status_code, 201, rsp.data)
        self.assertEqual(rsp.data["id"], position.pk)
        position.refresh_from_db()
        self.assertTrue(position.aktiv)
        self.assertEqual(position.eingabemenge, Decimal("5.000"))
        self.assertEqual(Zaehlposition.objects.filter(inventur=self.inventur).count(), 1)

    def test_eine_aktive_zeile_bleibt_eine_dublette(self):
        """Only the one marked as deleted is revived. Otherwise it stays with the notice."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()

        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": position.ort_id,
                "artikel": position.artikel_id,
                "gebinde": position.gebinde_id,
                "eingabemenge": "5",
            },
        )

        self.assertEqual(rsp.status_code, 400)
        self.assertEqual(rsp.data["vorhanden_id"], [str(position.pk)])

    def test_geloescht_wird_nur_in_der_zaehlung(self):
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        self.inventur.zurueck_in_vorbereitung()

        rsp = self.client.delete(adresse("zaehlposition-detail", position.pk))

        # 409, not 400: the app keeps the job for the count to come ('pruefe_zaehlbar').
        self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT)
        position.refresh_from_db()
        self.assertTrue(position.aktiv)

    def test_wiederbelebte_zeile_bleibt_erwartet(self):
        """A row from the counting list, deleted and recreated, is no unexpected find.

        Otherwise the clarification before closing would overlook it in block 3.
        """
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        self.client.delete(adresse("zaehlposition-detail", position.pk))

        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": position.ort_id,
                "artikel": position.artikel_id,
                "gebinde": position.gebinde_id,
            },
        )

        self.assertEqual(rsp.status_code, 201, rsp.data)
        self.assertFalse(rsp.data["unerwartet"])

    def test_eine_wiegung_belebt_die_geloeschte_zeile_wieder(self):
        """As when creating a row: what was weighed in it before no longer applies."""
        self.anmelden()
        position = self.client.post(
            adresse("zaehlposition-list"),
            {"inventur": self.inventur.pk, "ort": self.theke.pk, "artikel": self.nachos.pk},
        ).data["id"]
        self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": position, "brutto_gramm": "1250", "behaelter": self.schale.pk},
        )
        self.client.delete(adresse("zaehlposition-detail", position))

        rsp = self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": position, "brutto_gramm": "900", "behaelter": self.schale.pk},
        )

        self.assertEqual(rsp.status_code, 201, rsp.data)
        zeile = self.client.get(adresse("zaehlposition-detail", position)).data
        self.assertTrue(zeile["aktiv"])
        self.assertEqual(len(zeile["wiegungen"]), 1)
        self.assertEqual(zeile["menge_basiseinheit"], "650")
