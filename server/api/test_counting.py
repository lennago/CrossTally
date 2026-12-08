"""Counting through the API.

Checked above all is what does **not** work: foreign inventories,
deactivated accounts, writing outside the count and changing everything
that is not one's own input. The counters are the first user group that
reaches the data from outside. The access rule hangs here.
"""

import warnings
from datetime import date, timedelta
from decimal import Decimal
from http import HTTPStatus
from unittest import mock

from django.db.models.sql.compiler import SQLCompiler
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import CustomUser
from api import locks as api_locks
from api import serializers as api_serializers
from api.checks import NichtInDerZaehlung
from api.serializers import counting as counting_serializers
from django_project.testing import (
    STICHTAG,
    ApiGrundlagen,
    adresse,
    inventur_anlegen,
)
from inventur.models import Inventur, Inventurstatus, Wiegung, Zaehlposition
from katalog.models import (
    Behaelter,
    Gebinde,
    Hausartikel,
    Ware,
)
from organisation.models import Bereich, Ort


class Zaehlen(ApiGrundlagen):
    def setUp(self):
        super().setUp()
        self.anmelden()

    def position(self) -> Zaehlposition:
        return self.inventur.zaehlpositionen.get()

    def gewogene_position(self, ort) -> int:
        """A row for the nachos that go on the scale at this location."""
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {"inventur": self.inventur.pk, "ort": ort.pk, "artikel": self.nachos.pk},
        )
        self.assertEqual(rsp.status_code, 201, rsp.data)
        return rsp.data["id"]

    def test_menge_eintragen(self):
        position = self.position()
        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"})
        self.assertEqual(rsp.status_code, 200)

        position.refresh_from_db()
        self.assertEqual(position.eingabemenge, Decimal("3"))
        self.assertIsNotNone(position.gezaehlt_am)
        # 3 crates of 20. Computed on the server.
        self.assertEqual(rsp.data["menge_basiseinheit"], "60")

    def test_zuruecknehmen_loescht_den_zeitpunkt(self):
        position = self.position()
        self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"})
        self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": None})

        position.refresh_from_db()
        self.assertIsNone(position.eingabemenge)
        self.assertIsNone(position.gezaehlt_am)

    def test_abgleich_ueber_zuletzt_geaendert(self):
        """The core of offline operation: the PWA fetches only what has changed."""
        vorher = timezone.now()
        self.client.patch(
            adresse("zaehlposition-detail", self.position().pk), {"eingabemenge": "1"}
        )

        rsp = self.client.get(adresse("zaehlposition-list"), {"geaendert_seit": vorher.isoformat()})
        self.assertEqual(len(rsp.data), 1)

        spaeter = timezone.now() + timedelta(seconds=1)
        leer = self.client.get(
            adresse("zaehlposition-list"), {"geaendert_seit": spaeter.isoformat()}
        )
        self.assertEqual(leer.data, [])

    def test_unlesbarer_zeitpunkt_wird_abgewiesen(self):
        rsp = self.client.get(adresse("zaehlposition-list"), {"geaendert_seit": "gestern"})
        self.assertEqual(rsp.status_code, 400)

    def test_neue_position_ist_immer_unerwartet(self):
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.lager.pk,
                "artikel": self.cola.pk,
                "gebinde": self.einzeln.pk,
                "eingabemenge": "7",
            },
        )
        self.assertEqual(rsp.status_code, 201, rsp.data)
        self.assertTrue(rsp.data["unerwartet"])
        self.assertEqual(rsp.data["menge_basiseinheit"], "7")
        self.assertEqual(self.inventur.zaehlpositionen.count(), 2)

    def test_gewogene_position_anlegen_und_wiegen(self):
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {"inventur": self.inventur.pk, "ort": self.theke.pk, "artikel": self.nachos.pk},
        )
        self.assertEqual(rsp.status_code, 201, rsp.data)
        self.assertTrue(rsp.data["wird_gewogen"])
        # Nothing on the scale yet.
        self.assertIsNone(rsp.data["menge_basiseinheit"])

        position = rsp.data["id"]
        gewogen = self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": position, "brutto_gramm": "1250", "behaelter": self.schale.pk},
        )
        self.assertEqual(gewogen.status_code, 201, gewogen.data)
        # 1250 g gross minus 250 g tare.
        self.assertEqual(gewogen.data["netto"], "1000")

    def test_mehrere_schalen_ziehen_mehrfach_tara_ab(self):
        """The case the weighings exist for."""
        position = self.gewogene_position(self.theke)
        for brutto in ("1250", "900", "1100"):
            rsp = self.client.post(
                adresse("wiegung-list"),
                {"zaehlposition": position, "brutto_gramm": brutto, "behaelter": self.schale.pk},
            )
            self.assertEqual(rsp.status_code, 201, rsp.data)

        zeile = self.client.get(adresse("zaehlposition-detail", position)).data
        self.assertEqual(len(zeile["wiegungen"]), 3)
        # 1000 + 650 + 850 - three times 250 g tare, not once.
        self.assertEqual(zeile["menge_basiseinheit"], "2500")

    def test_wiegung_loeschen_macht_die_position_wieder_offen(self):
        position = self.gewogene_position(self.theke)
        wiegung = self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": position, "brutto_gramm": "1250", "behaelter": self.schale.pk},
        ).data["id"]

        self.assertEqual(self.client.delete(adresse("wiegung-detail", wiegung)).status_code, 204)
        zeile = self.client.get(adresse("zaehlposition-detail", position)).data
        self.assertEqual(zeile["wiegungen"], [])
        self.assertIsNone(zeile["menge_basiseinheit"])

    def test_eine_berichtigung_liest_keine_mitgeschickte_zeile(self):
        """Whether a row exists stays unsaid: a correction does not even read a row sent along.

        Until 10/2026 a number that does not exist got 400 and any other was
        dropped. Over a weighing of one's own every row number could be tried.
        """
        erste = self.gewogene_position(self.theke)
        wiegung = self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": erste, "brutto_gramm": "1250", "behaelter": self.schale.pk},
        ).data["id"]
        vorhanden = self.inventur.zaehlpositionen.get(artikel=self.cola).pk
        unbekannt = Zaehlposition.objects.latest("pk").pk + 1

        antworten = [
            self.client.patch(
                adresse("wiegung-detail", wiegung),
                {"zaehlposition": nummer, "brutto_gramm": "1300"},
            )
            for nummer in (unbekannt, vorhanden)
        ]

        self.assertEqual([rsp.status_code for rsp in antworten], [200, 200], antworten[0].data)
        self.assertEqual([rsp.data["zaehlposition"] for rsp in antworten], [erste, erste])

    def test_wiegung_laesst_sich_nicht_auf_eine_andere_zeile_schieben(self):
        """Otherwise the old row would stay untouched, and full for every other device.

        Its 'zuletzt_geaendert' would not move, the quantity would be gone there,
        and the sync would notice nothing of it.
        """
        erste, zweite = (self.gewogene_position(ort) for ort in (self.theke, self.lager))
        wiegung = self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": erste, "brutto_gramm": "1250", "behaelter": self.schale.pk},
        ).data["id"]

        rsp = self.client.patch(
            adresse("wiegung-detail", wiegung),
            {"zaehlposition": zweite, "brutto_gramm": "1300"},
        )

        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.assertEqual(rsp.data["zaehlposition"], erste)
        # The weight itself stays correctable.
        self.assertEqual(rsp.data["netto"], "1050")
        self.assertEqual(
            self.client.get(adresse("zaehlposition-detail", zweite)).data["wiegungen"], []
        )

    def test_gewogenes_nimmt_keine_anzahl(self):
        """Otherwise the tare would be lost, and nobody would see it."""
        position = self.gewogene_position(self.theke)
        rsp = self.client.patch(adresse("zaehlposition-detail", position), {"eingabemenge": "1250"})
        self.assertEqual(rsp.status_code, 400)
        self.assertIn("gewogen", str(rsp.data))

    def neue_gewogene_zeile_mit_anzahl(self):
        return self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.theke.pk,
                "artikel": self.nachos.pk,
                "eingabemenge": "5",
            },
        )

    def test_eine_neue_gewogene_zeile_nimmt_keine_anzahl(self):
        """Otherwise it counted as counted without adding a gram, and nobody saw why."""
        rsp = self.neue_gewogene_zeile_mit_anzahl()

        self.assertEqual(rsp.status_code, 400, rsp.data)
        self.assertIn("Die Menge kommt über die Wiegungen", str(rsp.data["eingabemenge"]))
        self.assertFalse(self.inventur.zaehlpositionen.filter(artikel=self.nachos).exists())

    def test_eine_wiederbelebte_gewogene_zeile_nimmt_keine_anzahl(self):
        position = self.gewogene_position(self.theke)
        self.client.delete(adresse("zaehlposition-detail", position))

        rsp = self.neue_gewogene_zeile_mit_anzahl()

        self.assertEqual(rsp.status_code, 400, rsp.data)
        self.assertIn("Die Menge kommt über die Wiegungen", str(rsp.data["eingabemenge"]))
        zeile = Zaehlposition.objects.get(pk=position)
        self.assertEqual((zeile.aktiv, zeile.eingabemenge), (False, None))

    def test_wiegung_nur_wo_gewogen_wird(self):
        rsp = self.client.post(
            adresse("wiegung-list"),
            {
                "zaehlposition": self.inventur.zaehlpositionen.get().pk,
                "brutto_gramm": "500",
                "behaelter": self.schale.pk,
            },
        )
        self.assertEqual(rsp.status_code, 400)

    def test_dieselbe_kennung_zaehlt_nur_einmal(self):
        """After a dead spot the app sends the weighing again. It must not count twice."""
        position = self.gewogene_position(self.theke)
        nutzlast = {
            "zaehlposition": position,
            "brutto_gramm": "1250",
            "behaelter": self.schale.pk,
            "kennung": "6f1b2e1c-7a3d-4c8e-9f0a-1b2c3d4e5f60",
        }
        erste = self.client.post(adresse("wiegung-list"), nutzlast)
        zweite = self.client.post(adresse("wiegung-list"), nutzlast)
        self.assertEqual((erste.status_code, zweite.status_code), (201, 201))
        self.assertEqual(erste.data["id"], zweite.data["id"])
        self.assertEqual(Wiegung.objects.filter(zaehlposition_id=position).count(), 1)

    def test_dieselbe_kennung_mit_neuem_gewicht_nimmt_das_neue(self):
        """Corrected in a dead spot: the job goes out again with the new weight.

        The server kept the first weight until 10/2026, and the app took that
        answer as the truth without a word.
        """
        position = self.gewogene_position(self.theke)
        nutzlast = {
            "zaehlposition": position,
            "brutto_gramm": "900",
            "behaelter": self.schale.pk,
            "kennung": "6f1b2e1c-7a3d-4c8e-9f0a-1b2c3d4e5f60",
        }
        erste = self.client.post(adresse("wiegung-list"), nutzlast)
        zweite = self.client.post(adresse("wiegung-list"), nutzlast | {"brutto_gramm": "950"})
        self.assertEqual((erste.status_code, zweite.status_code), (201, 201))
        self.assertEqual(erste.data["id"], zweite.data["id"])
        wiegung = Wiegung.objects.get(zaehlposition_id=position)
        self.assertEqual(wiegung.brutto_gramm, Decimal("950"))
        self.assertEqual(zweite.data["netto"], "700")

    def test_eine_fremde_zeile_im_patch_umgeht_die_sperre_nicht(self):
        """When correcting, the weighing's own row is checked, not a row sent along.

        Until 10/2026 lock and preparation were checked against the sent row:
        with a row of a second inventory the weight of a locked one changed.
        """
        gesperrt = self.gewogene_position(self.theke)
        wiegung = self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": gesperrt, "brutto_gramm": "900", "behaelter": self.schale.pk},
        ).data["id"]
        zweite = inventur_anlegen(self.haus, stichtag=STICHTAG + timedelta(days=1))
        zweite.zaehlende.add(self.zaehler)
        zweite.zaehlung_starten()
        offen = Zaehlposition.objects.create(
            inventur=zweite, ort=self.lager, artikel=self.nachos, unerwartet=True
        )
        self.inventur.sperre_setzen(True)

        rsp = self.client.patch(
            adresse("wiegung-detail", wiegung),
            {"zaehlposition": offen.pk, "brutto_gramm": "950"},
        )

        self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT, rsp.data)
        self.assertEqual(Wiegung.objects.get(pk=wiegung).brutto_gramm, Decimal("900"))

    def test_dieselbe_kennung_an_einer_anderen_zeile_wird_abgewiesen(self):
        """A repetition belongs to its row. Otherwise a foreign weighing would come back."""
        erste = self.gewogene_position(self.theke)
        zweite = self.gewogene_position(self.lager)
        kennung = "6f1b2e1c-7a3d-4c8e-9f0a-1b2c3d4e5f60"
        self.client.post(
            adresse("wiegung-list"),
            {
                "zaehlposition": erste,
                "brutto_gramm": "1250",
                "behaelter": self.schale.pk,
                "kennung": kennung,
            },
        )
        rsp = self.client.post(
            adresse("wiegung-list"),
            {
                "zaehlposition": zweite,
                "brutto_gramm": "900",
                "behaelter": self.schale.pk,
                "kennung": kennung,
            },
        )
        self.assertEqual(rsp.status_code, 400, rsp.data)
        self.assertIn("kennung", rsp.data)
        self.assertEqual(Wiegung.objects.filter(kennung=kennung).count(), 1)

    def test_die_kennung_laesst_sich_nicht_umschreiben(self):
        position = self.gewogene_position(self.theke)
        wiegung = self.client.post(
            adresse("wiegung-list"),
            {
                "zaehlposition": position,
                "brutto_gramm": "1250",
                "behaelter": self.schale.pk,
                "kennung": "6f1b2e1c-7a3d-4c8e-9f0a-1b2c3d4e5f60",
            },
        ).data
        rsp = self.client.patch(
            adresse("wiegung-detail", wiegung["id"]),
            {"kennung": "00000000-0000-0000-0000-000000000000", "brutto_gramm": "1300"},
        )
        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.assertEqual(rsp.data["kennung"], wiegung["kennung"])

    def test_doppelte_zeile_nennt_die_vorhandene(self):
        """The normal case when resubmitting from the offline storage. The PWA can switch."""
        vorhanden = self.position()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": vorhanden.ort_id,
                "artikel": vorhanden.artikel_id,
                "gebinde": vorhanden.gebinde_id,
                "eingabemenge": "2",
            },
        )
        self.assertEqual(rsp.status_code, 400)
        # DRF wraps error values as a list of texts.
        self.assertEqual(int(rsp.data["vorhanden_id"][0]), vorhanden.pk)

    def test_ort_eines_fremden_hauses_wird_abgewiesen(self):
        woanders = Ort.objects.create(
            name="Fremde Theke",
            bereich=Bereich.objects.create(name="Theke", haus=self.fremdes_haus),
        )
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": woanders.pk,
                "artikel": self.cola.pk,
                "gebinde": self.einzeln.pk,
            },
        )
        self.assertEqual(rsp.status_code, 400)

    def test_fremdes_gebinde_wird_abgewiesen(self):
        andere_ware = Ware.objects.create(name="Artikel F", basiseinheit=self.stueck)
        fremdes = Gebinde.objects.create(
            ware=andere_ware, name="Kiste", faktor_in_basiseinheit=Decimal("12")
        )
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.lager.pk,
                "artikel": self.cola.pk,
                "gebinde": fremdes.pk,
            },
        )
        self.assertEqual(rsp.status_code, 400)


class WasNichtGeht(ApiGrundlagen):
    """The limits of the API. It is there for counting, for nothing else."""

    def test_in_der_vorbereitung_wird_nicht_gezaehlt(self):
        """409 and not 400: the app takes a 400 as the verdict on the job and drops
        it. Taken back into preparation, the inventory is counted again later,
        and the numbers from a dead spot wait for that ('vorlaeufig').
        """
        self.inventur.zurueck_in_vorbereitung()
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"})
        self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT, rsp.data)
        self.assertEqual(
            (rsp.data["konflikt"], rsp.data["status"], rsp.data["vorlaeufig"]),
            ("status", "VORBEREITUNG", True),
        )
        self.assertIn("Vorbereitung", rsp.data["detail"])
        position.refresh_from_db()
        self.assertIsNone(position.eingabemenge)

    def test_mehr_als_ein_ergebnis_fasst(self):
        """99,999,999 crates of 20 are two billion bottles: a typo, said while counting.

        The app notes the job as rejected, with this reason. Until 10/2026 the
        number went in, and the closing failed on it.
        """
        meldung = ["Das wären 1999999980 Stk., mehr als ein Ergebnis fasst. Bitte die Zahl prüfen."]
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        rsp = self.client.patch(
            adresse("zaehlposition-detail", position.pk), {"eingabemenge": "99999999"}
        )
        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST, rsp.data)
        self.assertEqual(rsp.data["eingabemenge"], meldung)
        position.refresh_from_db()
        self.assertIsNone(position.eingabemenge)

        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.lager.pk,
                "artikel": self.cola.pk,
                "gebinde": self.kasten.pk,
                "eingabemenge": "99999999",
            },
        )
        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST, rsp.data)
        self.assertEqual(rsp.data["eingabemenge"], meldung)
        self.assertEqual(self.inventur.zaehlpositionen.count(), 1)

    def test_jeder_schreibweg_haelt_in_der_vorbereitung_an(self):
        gewogen = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos
        )
        wiegung = Wiegung.objects.create(
            zaehlposition=gewogen, brutto_gramm=Decimal("900"), behaelter=self.schale
        )
        position = self.inventur.zaehlpositionen.get(artikel=self.cola)
        self.inventur.zurueck_in_vorbereitung()
        self.anmelden()
        faelle = {
            "Zeile anlegen": lambda: self.client.post(
                adresse("zaehlposition-list"),
                {"inventur": self.inventur.pk, "ort": self.lager.pk, "artikel": self.cola.pk},
            ),
            "Zeile löschen": lambda: self.client.delete(
                adresse("zaehlposition-detail", position.pk)
            ),
            "Wiegung anlegen": lambda: self.client.post(
                adresse("wiegung-list"),
                {"zaehlposition": gewogen.pk, "brutto_gramm": "700", "behaelter": self.schale.pk},
            ),
            "Wiegung berichtigen": lambda: self.client.patch(
                adresse("wiegung-detail", wiegung.pk), {"brutto_gramm": "950"}
            ),
            "Wiegung löschen": lambda: self.client.delete(adresse("wiegung-detail", wiegung.pk)),
        }
        for name, aufruf in faelle.items():
            with self.subTest(name):
                rsp = aufruf()
                self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT, rsp.data)
                self.assertEqual((rsp.data["konflikt"], rsp.data["vorlaeufig"]), ("status", True))
        self.assertEqual(self.inventur.zaehlpositionen.count(), 2)
        self.assertEqual(gewogen.wiegungen.get().brutto_gramm, Decimal("900"))

    def test_abgeschlossen_ist_endgueltig(self):
        """Closed is frozen. The app learns that waiting makes no sense and shows the number.

        Closing clears the rows away, so a quantity for one of them meets a 404.
        A new row still reaches the check of the state.
        """
        self.inventur.abschliessen()
        self.anmelden()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {"inventur": self.inventur.pk, "ort": self.lager.pk, "artikel": self.cola.pk},
        )
        self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT, rsp.data)
        self.assertEqual(
            (rsp.data["konflikt"], rsp.data["status"], rsp.data["vorlaeufig"]),
            ("status", "ABGESCHLOSSEN", False),
        )
        self.assertIn("Abgeschlossen", rsp.data["detail"])

    def test_eine_verschwundene_zeile_sagt_es_in_worten(self):
        """Closing clears the rows. A quantity held for one meets a sentence, not Django's."""
        position = self.inventur.zaehlpositionen.get()
        self.inventur.abschliessen()
        self.anmelden()
        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"})
        self.assertEqual(rsp.status_code, 404)
        self.assertEqual(rsp.data["detail"], "Diese Zählposition ist hier nicht (mehr) bekannt.")
        rsp = self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": position.pk, "brutto_gramm": "500", "behaelter": self.schale.pk},
        )
        self.assertEqual(rsp.status_code, 400)
        self.assertEqual(
            rsp.data["zaehlposition"], ["Diese Zählposition ist hier nicht (mehr) bekannt."]
        )

    def test_fremde_position_ist_nicht_erreichbar(self):
        self.anmelden(self.fremder)
        rsp = self.client.patch(
            adresse("zaehlposition-detail", self.inventur.zaehlpositionen.get().pk),
            {"eingabemenge": "3"},
        )
        self.assertEqual(rsp.status_code, 404)

    def test_fremde_wiegungen_und_stammdaten_bleiben_verborgen(self):
        """The same wall for the scale and the master data as for the rows."""
        gewogen = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos
        )
        wiegung = Wiegung.objects.create(
            zaehlposition=gewogen, brutto_gramm=Decimal("900"), behaelter=self.schale
        )
        self.anmelden(self.fremder)

        anlegen = self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": gewogen.pk, "brutto_gramm": "700", "behaelter": self.schale.pk},
        )
        self.assertEqual(anlegen.status_code, 400, anlegen.data)
        self.assertIn("zaehlposition", anlegen.data)
        aendern = self.client.patch(adresse("wiegung-detail", wiegung.pk), {"brutto_gramm": "950"})
        self.assertEqual(aendern.status_code, 404)
        loeschen = self.client.delete(adresse("wiegung-detail", wiegung.pk))
        self.assertEqual(loeschen.status_code, 404)
        stammdaten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk))
        self.assertEqual(stammdaten.status_code, 404)
        wiegung.refresh_from_db()
        self.assertEqual((wiegung.brutto_gramm, gewogen.wiegungen.count()), (Decimal("900"), 1))

    def test_token_pruefen_sagt_ob_er_noch_gilt(self):
        """Not used by the app, but open: whoever asks gets a plain yes or no."""
        token = self.anmelden()
        self.assertEqual(
            self.client.post(adresse("token_pruefen"), {"token": token}).status_code, 200
        )
        rsp = self.client.post(adresse("token_pruefen"), {"token": "kein-token"})
        self.assertEqual(rsp.status_code, 401)

    def test_position_einer_fremden_inventur_anlegen_geht_nicht(self):
        andere = inventur_anlegen(self.fremdes_haus, stichtag=STICHTAG)
        andere.zaehlung_starten()
        self.anmelden()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {"inventur": andere.pk, "ort": self.theke.pk, "artikel": self.cola.pk},
        )
        self.assertEqual(rsp.status_code, 400)


class FremdeInventurenBeimAnlegen(ApiGrundlagen):
    """Creating a row or a weighing names no inventory the account does not count in.

    Both checked the state before the assignment, and the answer about the
    state names the inventory. Over the numbers an account assigned to nothing
    learned house, day and types of every inventory in preparation or locked
    (until 10/2026). The paths of the check list were closed before.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.regal = regal = Ort.objects.create(
            name="Regal R", bereich=Bereich.objects.create(name="Lager", haus=cls.fremdes_haus)
        )
        cls.lose = lose = Hausartikel.objects.create(
            haus=cls.fremdes_haus,
            ware=cls.nachos_ware,
            warengruppe=cls.gruppe,
            artikelnummer="101902",
            name="Artikel N lose",
        )
        cls.vorbereitung = inventur_anlegen(cls.fremdes_haus, stichtag=date(2026, 2, 28))
        cls.gesperrt = inventur_anlegen(cls.fremdes_haus, stichtag=date(2026, 3, 31))
        cls.gesperrt.zaehlung_starten()
        cls.gesperrt.sperre_setzen(True)
        cls.abgeschlossen = inventur_anlegen(cls.fremdes_haus, stichtag=date(2026, 4, 30))
        cls.abgeschlossen.zaehlung_starten()
        cls.abgeschlossen.abschliessen()
        cls.zeilen = [
            Zaehlposition.objects.create(inventur=inventur, ort=regal, artikel=lose)
            for inventur in (cls.vorbereitung, cls.gesperrt)
        ]

    def zeile_anlegen(self, inventur_pk: int, **daten):
        return self.client.post(
            adresse("zaehlposition-list"),
            {"inventur": inventur_pk, "ort": self.lager.pk, "artikel": self.cola.pk} | daten,
        )

    def wiegen(self, zeile_pk: int):
        return self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": zeile_pk, "brutto_gramm": "700", "behaelter": self.schale.pk},
        )

    def assertVerraetNichts(self, rsp, inventur: Inventur):
        """Neither house nor day nor type, in any spelling the name has."""
        text = str(rsp.json())
        for merkmal in (
            self.fremdes_haus.name,
            inventur.stichtag.strftime("%d.%m.%Y"),
            inventur.stichtag.isoformat(),
            inventur.arten_anzeige,
        ):
            self.assertNotIn(merkmal, text)

    def test_eine_neue_zeile_hoert_was_eine_unbekannte_nummer_hoert(self):
        self.anmelden(self.fremder)
        unbekannt = self.zeile_anlegen(Inventur.objects.latest("pk").pk + 1)
        self.assertEqual(unbekannt.status_code, 400)

        for inventur in (self.vorbereitung, self.gesperrt):
            with self.subTest(inventur.get_status_display()):
                rsp = self.zeile_anlegen(inventur.pk)
                self.assertEqual((rsp.status_code, rsp.json()), (400, unbekannt.json()))
                self.assertVerraetNichts(rsp, inventur)

    def test_eine_abgeschlossene_sagt_nur_dass_sie_abgeschlossen_ist(self):
        """Closing clears who counted, so a device still holding a number learns it this way."""
        self.anmelden(self.fremder)

        rsp = self.zeile_anlegen(self.abgeschlossen.pk)

        self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT, rsp.data)
        self.assertEqual((rsp.data["status"], rsp.data["vorlaeufig"]), ("ABGESCHLOSSEN", False))
        self.assertVerraetNichts(rsp, self.abgeschlossen)

    def test_eine_wiegung_hoert_was_eine_unbekannte_zeile_hoert(self):
        self.anmelden(self.fremder)
        unbekannt = self.wiegen(Zaehlposition.objects.latest("pk").pk + 1)
        self.assertEqual(unbekannt.status_code, 400)

        for zeile in self.zeilen:
            with self.subTest(zeile.inventur.get_status_display()):
                rsp = self.wiegen(zeile.pk)
                self.assertEqual((rsp.status_code, rsp.json()), (400, unbekannt.json()))
                self.assertVerraetNichts(rsp, zeile.inventur)

    def test_nichts_wird_geschrieben(self):
        vorher = (Zaehlposition.objects.count(), Wiegung.objects.count())
        self.anmelden(self.fremder)

        for inventur in (self.vorbereitung, self.gesperrt, self.abgeschlossen):
            self.zeile_anlegen(inventur.pk)
        for zeile in self.zeilen:
            self.wiegen(zeile.pk)

        self.assertEqual((Zaehlposition.objects.count(), Wiegung.objects.count()), vorher)

    def test_wer_hier_zaehlt_hoert_weiter_den_namen(self):
        """The assigned counter keeps the answer about the state, name included."""
        self.vorbereitung.zaehlende.add(self.fremder)
        self.anmelden(self.fremder)

        zeile = self.zeile_anlegen(self.vorbereitung.pk, ort=self.regal.pk, artikel=self.lose.pk)
        wiegung = self.wiegen(self.zeilen[0].pk)

        for rsp in (zeile, wiegung):
            self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT, rsp.data)
            self.assertTrue(rsp.data["vorlaeufig"])
            self.assertIn(self.fremdes_haus.name, rsp.data["detail"])

    def test_artikel_eines_fremden_hauses_anlegen_geht_nicht(self):
        """Otherwise closing would freeze a quantity onto a foreign house article.

        The PWA offers only articles of the house, the number is passed in
        nonetheless. The rule is on the model and thus applies on every path.
        """
        fremder_artikel = Hausartikel.objects.create(
            haus=self.fremdes_haus,
            ware=self.ware,
            warengruppe=self.gruppe,
            artikelnummer="901001",
            name="Artikel C im anderen Haus",
        )
        self.anmelden()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.theke.pk,
                "artikel": fremder_artikel.pk,
                "gebinde": self.kasten.pk,
                "eingabemenge": "3",
            },
        )
        self.assertEqual(rsp.status_code, 400, rsp.data)
        self.assertIn("artikel", rsp.data)
        self.assertFalse(Zaehlposition.objects.filter(artikel_id=fremder_artikel.pk).exists())

    def test_an_der_inventur_selbst_laesst_sich_nichts_aendern(self):
        self.anmelden()
        ziel = adresse("inventur-detail", self.inventur.pk)
        for methode in (self.client.patch, self.client.put, self.client.delete):
            with self.subTest(methode=methode.__name__):
                self.assertEqual(methode(ziel, {"status": "ABGESCHLOSSEN"}).status_code, 405)
        self.inventur.refresh_from_db()
        self.assertEqual(self.inventur.status, Inventurstatus.ZAEHLUNG)

    def test_loeschen_legt_still_statt_zu_entfernen(self):
        """A row that simply goes missing would never arrive at the second counting app."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        vorher = position.zuletzt_geaendert

        rsp = self.client.delete(adresse("zaehlposition-detail", position.pk))

        self.assertEqual(rsp.status_code, 204)
        position.refresh_from_db()
        self.assertFalse(position.aktiv)
        self.assertGreater(position.zuletzt_geaendert, vorher)

    def test_ort_und_artikel_lassen_sich_nicht_nachtraeglich_drehen(self):
        """What is counted is fixed. Whoever counts something else creates a row."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        self.client.patch(
            adresse("zaehlposition-detail", position.pk),
            {"eingabemenge": "1", "ort": self.lager.pk, "artikel": self.nachos.pk},
        )
        position.refresh_from_db()
        self.assertEqual(position.ort, self.theke)
        self.assertEqual(position.artikel_id, self.cola.pk)


class FremdeHaeuserBeimAnlegen(ApiGrundlagen):
    """A new row names nothing of another house, and an inventory one does not count in stops first.

    Location and article of another house were refused only by the model's
    rule, under the lock of the foreign rows and with their names, and a
    discontinued article even gave the number and the name of its successor.
    Over the numbers a counter of one house read every house. With a second
    wrong field, a number that does not exist got another answer than an
    inventory the account does not count in. Both until 10/2026. So did a
    location or an article of another house, against one that does not
    exist: a sentence of its own, and beside a second wrong field none.
    """

    #: A number no location and no article carries.
    UNBEKANNT = 99999999

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.kuehlraum = Ort.objects.create(
            name="Kühlraum Süd",
            bereich=Bereich.objects.create(name="Lager Süd", haus=cls.fremdes_haus),
        )
        cls.fremd = Hausartikel.objects.create(
            haus=cls.fremdes_haus,
            ware=cls.ware,
            warengruppe=cls.gruppe,
            artikelnummer="101501",
            name="Artikel C Süd",
        )
        ware_r = Ware.objects.create(name="Ware R", basiseinheit=cls.stueck)
        cls.karton = Gebinde.objects.create(
            ware=ware_r, name="Karton", faktor_in_basiseinheit=Decimal("6")
        )
        cls.alt = Hausartikel.objects.create(
            haus=cls.fremdes_haus,
            ware=ware_r,
            warengruppe=cls.gruppe,
            artikelnummer="101777",
            name="Ware R alt",
        )
        cls.alt.einstellen()
        cls.nachfolger = Hausartikel.objects.create(
            haus=cls.fremdes_haus,
            ware=ware_r,
            warengruppe=cls.gruppe,
            artikelnummer="101778",
            name="Ware R neu",
        )

    def anlegen(self, **daten):
        return self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.theke.pk,
                "artikel": self.cola.pk,
                "gebinde": self.kasten.pk,
                **daten,
            },
        )

    def assertNenntNichts(self, rsp):
        text = str(rsp.json())
        for merkmal in (
            self.fremdes_haus.name,
            "Lager Süd",
            self.kuehlraum.name,
            self.fremd.name,
            self.alt.name,
            self.nachfolger.name,
            self.nachfolger.artikelnummer,
        ):
            self.assertNotIn(merkmal, text)

    def test_ein_ort_eines_anderen_hauses_bleibt_ungenannt(self):
        self.anmelden()

        rsp = self.anlegen(ort=self.kuehlraum.pk)

        self.assertEqual(rsp.status_code, 400)
        self.assertNenntNichts(rsp)
        self.assertEqual(rsp.json(), {"ort": [str(api_serializers.ORT_WEG)]})

    def test_ein_artikel_eines_anderen_hauses_bleibt_ungenannt(self):
        self.anmelden()
        for artikel, gebinde in ((self.fremd, self.kasten), (self.alt, self.karton)):
            with self.subTest(artikel.name):
                rsp = self.anlegen(artikel=artikel.pk, gebinde=gebinde.pk)

                self.assertEqual(rsp.status_code, 400)
                self.assertNenntNichts(rsp)
                self.assertEqual(rsp.json(), {"artikel": [str(api_serializers.ARTIKEL_WEG)]})

    def test_ein_fremder_ort_oder_artikel_hoert_was_eine_unbekannte_nummer_hoert(self):
        """Beside every other wrong field too: whether the number exists elsewhere stays unsaid."""
        self.anmelden()
        fremde = (
            ("ort", self.kuehlraum.pk),
            ("artikel", self.fremd.pk),
            ("artikel", self.alt.pk),
        )
        daneben = (
            {},
            {"eingabemenge": "viel"},
            {"gebinde": self.UNBEKANNT},
            {"ort": self.UNBEKANNT},
            {"artikel": self.UNBEKANNT},
        )
        for feld, fremd in fremde:
            for weiter in daneben:
                if feld in weiter:
                    continue
                with self.subTest(feld=feld, fremd=fremd, daneben=weiter):
                    weg = self.anlegen(**{feld: self.UNBEKANNT}, **weiter)
                    da = self.anlegen(**{feld: fremd}, **weiter)

                    self.assertEqual(weg.status_code, 400)
                    self.assertEqual((da.status_code, da.json()), (400, weg.json()))

    def test_nichts_eines_anderen_hauses_wird_gesperrt(self):
        """Refused before any lock: the rows of another house wait for no one."""
        self.anmelden()
        with (
            mock.patch.object(
                counting_serializers, "ort_sperren", wraps=api_locks.ort_sperren
            ) as ort,
            mock.patch.object(
                counting_serializers,
                "gesperrter_artikel",
                wraps=api_locks.gesperrter_artikel,
            ) as artikel,
        ):
            self.anlegen(ort=self.kuehlraum.pk)
            self.anlegen(artikel=self.fremd.pk)

        self.assertEqual((ort.call_count, artikel.call_count), (0, 0))
        self.assertFalse(Zaehlposition.objects.filter(unerwartet=True).exists())

    def test_das_eigene_haus_nennt_weiter_was_hilft(self):
        """A discontinued article of the own house says which row carries its number now."""
        ware = Ware.objects.create(name="Ware X", basiseinheit=self.stueck)
        kiste = Gebinde.objects.create(ware=ware, name="Kiste", faktor_in_basiseinheit=Decimal("6"))
        alt = Hausartikel.objects.create(
            haus=self.haus,
            ware=ware,
            warengruppe=self.gruppe,
            artikelnummer="101601",
            name="Ware X alt",
        )
        alt.einstellen()
        Hausartikel.objects.create(
            haus=self.haus,
            ware=ware,
            warengruppe=self.gruppe,
            artikelnummer="101602",
            name="Ware X neu",
        )
        self.anmelden()

        rsp = self.anlegen(artikel=alt.pk, gebinde=kiste.pk)

        self.assertEqual(rsp.status_code, 400)
        self.assertIn("101602", rsp.data["artikel"][0])
        self.assertIn("Ware X neu", rsp.data["artikel"][0])

    def test_eine_fremde_inventur_antwortet_gleich_was_sonst_auch_falsch_ist(self):
        self.anmelden(self.fremder)
        unbekannt = Inventur.objects.latest("pk").pk + 1
        falsch = (
            {"ort": 99999999},
            {"ort": self.kuehlraum.pk},
            {"artikel": 99999999},
            {"gebinde": 99999999},
            {"eingabemenge": "viel"},
        )
        for feld in falsch:
            with self.subTest(feld=feld):
                weg = self.anlegen(inventur=unbekannt, **feld)
                da = self.anlegen(**feld)

                self.assertEqual(
                    (weg.status_code, weg.json()),
                    (400, {"inventur": [str(api_serializers.NICHT_ZUGEORDNET)]}),
                )
                self.assertEqual((da.status_code, da.json()), (400, weg.json()))

    def test_beim_wiegen_ebenso(self):
        zeile = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.theke, artikel=self.nachos, unerwartet=True
        )
        unbekannt = Zaehlposition.objects.latest("pk").pk + 1
        self.anmelden(self.fremder)
        for feld in ({"brutto_gramm": "schwer"}, {"behaelter": 99999999}):
            with self.subTest(feld=feld):
                antworten = [
                    self.client.post(
                        adresse("wiegung-list"),
                        {
                            "zaehlposition": nummer,
                            "brutto_gramm": "900",
                            "behaelter": self.schale.pk,
                            **feld,
                        },
                    )
                    for nummer in (unbekannt, zeile.pk)
                ]

                self.assertEqual(
                    [(rsp.status_code, rsp.json()) for rsp in antworten],
                    [(400, {"zaehlposition": [str(api_serializers.UNBEKANNTE_ZEILE)]})] * 2,
                )


class SchreibweiseDerZahlen(ApiGrundlagen):
    """Every number the app writes in, in the notation it writes: a sign, digits, a point or comma.

    DRF read what Python's 'Decimal' reads, "1e5" and "1_000" too, and
    refused the comma. The app refuses the one and sends the other as a
    point. Until 10/2026 any other client wrote what no form shows. The
    refusal is DRF's own sentence for a number that is none.
    """

    UNGUELTIG = ("1e5", "1E5", "1e-5", "1_000", "0x10", "inf", "nan", "1.000,5", "1 000", "--3")

    def setUp(self):
        super().setUp()
        self.anmelden()
        self.zeile = self.inventur.zaehlpositionen.get(artikel=self.cola)
        self.waage = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos, unerwartet=True
        )
        self.meldung = [str(api_serializers.Dezimalzahl.default_error_messages["invalid"])]

    def schreiben(self, feld, wert):
        """The four ways the app writes a number, each with 'wert' in 'feld'."""
        wege = {
            "eingabemenge": lambda: self.client.patch(
                adresse("zaehlposition-detail", self.zeile.pk), {feld: wert}, format="json"
            ),
            "eingabemenge_vorher": lambda: self.client.patch(
                adresse("zaehlposition-detail", self.zeile.pk),
                {"eingabemenge": "2", feld: wert},
                format="json",
            ),
            "brutto_gramm": lambda: self.client.post(
                adresse("wiegung-list"),
                {"zaehlposition": self.waage.pk, "behaelter": self.schale.pk, feld: wert},
                format="json",
            ),
            "differenz": lambda: self.client.patch(
                adresse("pruefliste_zeile", self.inventur.pk, self.cola.pk),
                {feld: wert},
                format="json",
            ),
            "differenz_vorher": lambda: self.client.patch(
                adresse("pruefliste_zeile", self.inventur.pk, self.cola.pk),
                {"differenz": "1", feld: wert},
                format="json",
            ),
        }
        return wege[feld]()

    def test_nur_die_einfache_schreibweise(self):
        self.inventur.differenz_von_hand_setzen(True)
        felder = ("eingabemenge", "eingabemenge_vorher", "brutto_gramm", "differenz")
        for feld in (*felder, "differenz_vorher"):
            for wert in self.UNGUELTIG:
                with self.subTest(feld=feld, wert=wert):
                    rsp = self.schreiben(feld, wert)

                    self.assertEqual(rsp.status_code, 400, rsp.data)
                    self.assertEqual(rsp.json(), {feld: self.meldung})
        self.zeile.refresh_from_db()
        self.assertIsNone(self.zeile.eingabemenge)
        self.assertFalse(self.waage.wiegungen.exists())

    def test_das_komma_gilt_wie_der_punkt(self):
        self.inventur.differenz_von_hand_setzen(True)
        faelle = (
            ("eingabemenge", "1,5", 200),
            ("brutto_gramm", "900,5", 201),
            ("differenz", "-2,5", 200),
            ("eingabemenge", "+2", 200),
        )
        for feld, wert, status in faelle:
            with self.subTest(feld=feld, wert=wert):
                self.assertEqual(self.schreiben(feld, wert).status_code, status)

        self.zeile.refresh_from_db()
        self.assertEqual(self.zeile.eingabemenge, Decimal("2"))
        self.assertEqual(self.waage.wiegungen.get().brutto_gramm, Decimal("900.5"))
        self.assertEqual(self.inventur.notizen.get().differenz, Decimal("-2.5"))

    def test_eine_zahl_aus_json_zaehlt_mit_ihrem_text(self):
        rsp = self.client.patch(
            adresse("zaehlposition-detail", self.zeile.pk), {"eingabemenge": 3}, format="json"
        )

        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.assertEqual(rsp.data["eingabemenge"], "3.000")


class SpracheDerAntworten(ApiGrundlagen):
    """With a token the call is anonymous for Django. The app says its language in a header.

    Until 10/2026 every message came in the server's language, and English
    counters read German refusals in the app.
    """

    def test_der_kopf_bestimmt_die_sprache_der_meldung(self):
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        rsp = self.client.patch(
            adresse("zaehlposition-detail", position.pk), {"eingabemenge": "x"}, HTTP_X_SPRACHE="en"
        )
        self.assertEqual(rsp.status_code, 400)
        self.assertIn("valid number", str(rsp.data["eingabemenge"]))
        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "x"})
        self.assertIn("Zahl", str(rsp.data["eingabemenge"]))

    def test_ein_unbekannter_kopf_zaehlt_nicht(self):
        self.anmelden()
        rsp = self.client.get(adresse("inventur-list"), HTTP_X_SPRACHE="xx")
        self.assertEqual(rsp.status_code, 200)
        self.assertEqual(rsp.headers["Content-Language"], "de")


class Randfaelle(ApiGrundlagen):
    """What a device may send and the suite did not pin down until 10/2026."""

    def test_eine_menge_an_einer_geloeschten_zeile_ist_404(self):
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        position.delete()
        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"})
        self.assertEqual(rsp.status_code, 404)

    def test_eine_als_geloescht_markierte_zeile_sagt_es(self):
        """Another device removed the row. Until 10/2026 the answer was a bare "Nicht gefunden."."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        position.aktiv = False
        position.save()
        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"})
        self.assertEqual(rsp.status_code, 404)
        self.assertEqual(rsp.data["detail"], "Die Zeile wurde inzwischen entfernt.")

    def test_eine_berichtigte_wiegung_an_einer_entfernten_zeile_ist_404(self):
        """As for a quantity. Until 10/2026 it got 200, and the bowl stayed on the removed row."""
        position = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos, unerwartet=True
        )
        wiegung = Wiegung.objects.create(
            zaehlposition=position, brutto_gramm=Decimal("900"), behaelter=self.schale
        )
        position.aktiv = False
        position.save()
        self.anmelden()

        rsp = self.client.patch(adresse("wiegung-detail", wiegung.pk), {"brutto_gramm": "950"})

        self.assertEqual(rsp.status_code, 404, rsp.data)
        self.assertEqual(rsp.data["detail"], "Die Zeile wurde inzwischen entfernt.")
        wiegung.refresh_from_db()
        position.refresh_from_db()
        self.assertEqual((wiegung.brutto_gramm, position.aktiv), (Decimal("900"), False))

    def test_dieselbe_schale_an_einer_entfernten_zeile_ist_404(self):
        """Sent once more after a dead spot, the row removed in between: as for a correction.

        Until 10/2026 the answer was 201, and the bowl stayed with its new
        weight on the removed row.
        """
        position = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos, unerwartet=True
        )
        self.anmelden()
        schale = {
            "zaehlposition": position.pk,
            "behaelter": self.schale.pk,
            "kennung": "6f1b2e1c-7a3d-4c8e-9f0a-1b2c3d4e5f60",
        }
        erste = self.client.post(adresse("wiegung-list"), {**schale, "brutto_gramm": "900"})
        self.assertEqual(erste.status_code, 201, erste.data)
        position.aktiv = False
        position.save()

        rsp = self.client.post(adresse("wiegung-list"), {**schale, "brutto_gramm": "950"})

        self.assertEqual(rsp.status_code, 404, rsp.data)
        self.assertEqual(rsp.data["detail"], "Die Zeile wurde inzwischen entfernt.")
        position.refresh_from_db()
        wiegung = Wiegung.objects.get(pk=erste.data["id"])
        self.assertEqual((wiegung.brutto_gramm, position.aktiv), (Decimal("900"), False))

    def test_ein_put_schiebt_eine_wiegung_nicht_auf_eine_andere_zeile(self):
        """On which row weighing happened is fixed, also with a whole PUT."""
        gewogen = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos
        )
        andere = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.theke, artikel=self.nachos
        )
        wiegung = Wiegung.objects.create(
            zaehlposition=gewogen, brutto_gramm=Decimal("900"), behaelter=self.schale
        )
        self.anmelden()
        rsp = self.client.put(
            adresse("wiegung-detail", wiegung.pk),
            {"zaehlposition": andere.pk, "brutto_gramm": "950", "behaelter": self.schale.pk},
        )
        self.assertEqual(rsp.status_code, 200, rsp.data)
        wiegung.refresh_from_db()
        self.assertEqual(
            (wiegung.zaehlposition_id, wiegung.brutto_gramm), (gewogen.pk, Decimal("950"))
        )

    def test_ein_zeitpunkt_ohne_zone_gilt_als_serverzeit(self):
        """Accepted, and without Django's warning about a naive value in the filter."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        with warnings.catch_warnings():
            # Only that warning. Any other (the short key of CI makes PyJWT warn) says
            # nothing about this case.
            warnings.filterwarnings(
                "error", message=".*received a naive datetime", category=RuntimeWarning
            )
            rsp = self.client.get(
                adresse("inventur-detail", self.inventur.pk) + "?geaendert_seit=2000-01-01T00:00:00"
            )
        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.assertEqual([zeile["id"] for zeile in rsp.data["zaehlpositionen"]], [position.pk])


class SchreibenWaehrendDesAbschlusses(ApiGrundlagen):
    """The check passes while the count still runs, then the closing commits in between.

    The closing clears the rows away. Until 10/2026 the write then ended in a
    server error ('DoesNotExist'), and a weighing could even create the row anew.
    """

    def anfrage(self):
        anfrage = RequestFactory().patch("/api/v1/")
        anfrage.user = self.zaehler
        return anfrage

    def test_die_menge_bekommt_die_antwort_der_pruefung(self):
        position = self.inventur.zaehlpositionen.get()
        serializer = api_serializers.ZaehlpositionEingabeSerializer(
            instance=position, data={"eingabemenge": "3"}, context={"request": self.anfrage()}
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.inventur.abschliessen()

        with self.assertRaises(NichtInDerZaehlung) as ausnahme:
            serializer.save()
        self.assertEqual(ausnahme.exception.daten["status"], "ABGESCHLOSSEN")

    def test_die_wiegung_legt_keine_zeile_neu_an(self):
        position = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos
        )
        serializer = api_serializers.WiegungSerializer(
            data={"zaehlposition": position.pk, "brutto_gramm": "900", "behaelter": self.schale.pk},
            context={"request": self.anfrage()},
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.inventur.abschliessen()

        with self.assertRaises(NichtInDerZaehlung):
            serializer.save()
        self.assertFalse(Zaehlposition.objects.filter(pk=position.pk).exists())
        self.assertFalse(Wiegung.objects.exists())


class SperreOhneAeusserenJoin(ApiGrundlagen):
    """PostgreSQL refuses to lock the nullable side of an outer join.

    'Zaehlposition.Meta.ordering' sorts by the pack, and the pack may be empty.
    Whoever locks a row and lets that ordering in gets an outer join, and every
    write fails with a server error. Until 10/2026 every weighing did, in a
    running count. SQLite locks nothing, so the lock query itself is checked
    here: the CI on PostgreSQL only sees it once the commit is pushed.
    """

    def setUp(self):
        super().setUp()
        self.anmelden()

    def gesperrte_abfragen(self, schreiben) -> list[str]:
        """The SQL of every query that locks rows while 'schreiben' runs."""
        gesehen = []
        echt = SQLCompiler.as_sql

        def aufzeichnen(compiler, *args, **kwargs):
            sql, params = echt(compiler, *args, **kwargs)
            if compiler.query.select_for_update:
                gesehen.append(sql)
            return sql, params

        with mock.patch.object(SQLCompiler, "as_sql", aufzeichnen):
            schreiben()
        return gesehen

    def assertOhneAeusserenJoin(self, abfragen: list[str]):
        self.assertTrue(abfragen, "ohne gesperrte Abfrage prüft der Test nichts")
        for sql in abfragen:
            self.assertNotIn("OUTER JOIN", sql.upper())

    def gewogene_position(self) -> int:
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {"inventur": self.inventur.pk, "ort": self.lager.pk, "artikel": self.nachos.pk},
        )
        self.assertEqual(rsp.status_code, 201, rsp.data)
        return rsp.data["id"]

    def test_neue_wiegung(self):
        position = self.gewogene_position()
        antworten = []
        abfragen = self.gesperrte_abfragen(
            lambda: antworten.append(
                self.client.post(
                    adresse("wiegung-list"),
                    {"zaehlposition": position, "brutto_gramm": "900", "behaelter": self.schale.pk},
                )
            )
        )
        self.assertEqual(antworten[0].status_code, 201, antworten[0].data)
        self.assertOhneAeusserenJoin(abfragen)

    def test_geaenderte_wiegung(self):
        wiegung = self.client.post(
            adresse("wiegung-list"),
            {
                "zaehlposition": self.gewogene_position(),
                "brutto_gramm": "900",
                "behaelter": self.schale.pk,
            },
        ).data["id"]
        antworten = []
        abfragen = self.gesperrte_abfragen(
            lambda: antworten.append(
                self.client.patch(adresse("wiegung-detail", wiegung), {"brutto_gramm": "950"})
            )
        )
        self.assertEqual(antworten[0].status_code, 200, antworten[0].data)
        self.assertOhneAeusserenJoin(abfragen)

    def test_menge(self):
        position = self.inventur.zaehlpositionen.get()
        antworten = []
        abfragen = self.gesperrte_abfragen(
            lambda: antworten.append(
                self.client.patch(
                    adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"}
                )
            )
        )
        self.assertEqual(antworten[0].status_code, 200, antworten[0].data)
        self.assertOhneAeusserenJoin(abfragen)


class WiegungAnEinerEntferntenZeile(ApiGrundlagen):
    """A bowl brings a removed row back only where creating the row would work.

    Loose goods of their own: the product of 'nachos' is in a recipe and
    cannot be ignored.
    """

    def setUp(self):
        super().setUp()
        self.lose = Ware.objects.create(name="Ware L", basiseinheit=self.gramm, abwiegbar=True)
        self.lose.behaelter.add(self.schale)
        self.lose_artikel = Hausartikel.objects.create(
            haus=self.haus,
            ware=self.lose,
            warengruppe=self.gruppe,
            artikelnummer="101003",
            name="Ware L lose",
        )
        self.waage = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.lose_artikel
        )
        self.anmelden()

    def wiegen(self):
        return self.client.post(
            adresse("wiegung-list"),
            {"zaehlposition": self.waage.pk, "brutto_gramm": "1250", "behaelter": self.schale.pk},
        )

    def pruefe_abgelehnt(self, rsp, *teile: str) -> None:
        """400 on the article, in the words the new row would hear, and nothing counts."""
        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST, rsp.data)
        meldung = " ".join(str(text) for text in rsp.data["artikel"])
        for teil in teile:
            self.assertIn(teil, meldung)
        self.waage.refresh_from_db()
        self.assertFalse(self.waage.aktiv)
        self.assertFalse(self.waage.wiegungen.exists())
        self.assertNotIn(self.lose_artikel.pk, self.inventur.mengen_je_hausartikel())

    def test_nicht_bei_einem_nicht_zaehlbaren_artikel(self):
        """Ignoring took the uncounted row out. The bowl must not bring it into the result."""
        self.lose.ignorieren()
        self.waage.refresh_from_db()
        self.assertFalse(self.waage.aktiv)

        self.pruefe_abgelehnt(self.wiegen(), "nicht zählbar")

    def test_nicht_bei_einem_eingestellten_dessen_platz_ein_nachfolger_hat(self):
        """The count belongs to the successor, as when the row is created anew."""
        Hausartikel.objects.get(pk=self.lose_artikel.pk).einstellen()
        Hausartikel.objects.create(
            haus=self.haus,
            ware=self.lose,
            warengruppe=self.gruppe,
            artikelnummer="101004",
            name="Ware L neu",
        )
        geloescht = self.client.delete(adresse("zaehlposition-detail", self.waage.pk))
        self.assertEqual(geloescht.status_code, HTTPStatus.NO_CONTENT)

        self.pruefe_abgelehnt(self.wiegen(), "eingestellt", "101004")

    def test_bei_einem_aktiven_kommt_sie_wie_bisher_zurueck(self):
        self.client.delete(adresse("zaehlposition-detail", self.waage.pk))

        rsp = self.wiegen()

        self.assertEqual(rsp.status_code, HTTPStatus.CREATED, rsp.data)
        self.waage.refresh_from_db()
        self.assertTrue(self.waage.aktiv)
        self.assertEqual(self.waage.wiegungen.count(), 1)


class BerichtigteWiegungUnterDerSperre(ApiGrundlagen):
    """A correction writes onto the weighing as it stands once its row is locked.

    What another device does between loading and locking is done here by
    hand. The overlap itself is forced in 'test_weighing_race'.
    """

    def setUp(self):
        super().setUp()
        self.becher = Behaelter.objects.create(name="Becher", tara=Decimal("50"))
        self.nachos_ware.behaelter.add(self.becher)
        self.waage = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.lager, artikel=self.nachos
        )
        self.wiegung = Wiegung.objects.create(
            zaehlposition=self.waage, brutto_gramm=Decimal("900"), behaelter=self.schale
        )
        self.anmelden()

    def vor_der_sperre(self, tun):
        """'tun' happens after the weighing was loaded and checked, before its row is locked.

        Outside the transaction of the save: another device commits on its own.
        """
        echt = counting_serializers.WiegungSerializer.validate

        def pruefen_und_tun(serializer, daten):
            daten = echt(serializer, daten)
            tun()
            return daten

        return mock.patch.object(
            counting_serializers.WiegungSerializer,
            "validate",
            autospec=True,
            side_effect=pruefen_und_tun,
        )

    def berichtigen(self):
        return self.client.patch(
            adresse("wiegung-detail", self.wiegung.pk), {"brutto_gramm": "950"}
        )

    def test_eine_inzwischen_geloeschte_wiegung_kommt_nicht_wieder(self):
        """404, as for a weighing deleted before. Until 10/2026 it was inserted again."""
        with self.vor_der_sperre(lambda: Wiegung.objects.filter(pk=self.wiegung.pk).delete()):
            rsp = self.berichtigen()

        self.assertEqual(rsp.status_code, HTTPStatus.NOT_FOUND, rsp.data)
        self.assertFalse(Wiegung.objects.filter(pk=self.wiegung.pk).exists())

    def test_nur_das_gewicht_wird_geschrieben(self):
        """Another device took the cup meanwhile. The weight changes here, the cup stays."""
        with self.vor_der_sperre(
            lambda: Wiegung.objects.filter(pk=self.wiegung.pk).update(behaelter=self.becher)
        ):
            rsp = self.berichtigen()

        self.assertEqual(rsp.status_code, HTTPStatus.OK, rsp.data)
        self.wiegung.refresh_from_db()
        self.assertEqual(
            (self.wiegung.brutto_gramm, self.wiegung.behaelter_id), (Decimal("950"), self.becher.pk)
        )
        self.assertEqual(rsp.data["netto"], "900")


class Mengenkonflikte(ApiGrundlagen):
    """Two count the same row. Normally that does not happen, and precisely
    therefore it must not happen silently.

    The app sends along which quantity it saw when opening the form
    ('eingabemenge_vorher'). If the server deviates from that, someone else
    counted without the second person knowing.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.zweite = CustomUser.objects.create_user(
            username="zweite",
            password="geheim",
            email="zweite@example.org",
            first_name="Zara",
            last_name="Zweit",
        )
        cls.zweite.haeuser.add(cls.haus)

    def setUp(self):
        super().setUp()
        self.inventur.zaehlende.add(self.zweite)
        self.position = self.inventur.zaehlpositionen.get()
        self.ziel = adresse("zaehlposition-detail", self.position.pk)
        self.erste = self.geraet(self.zaehler)
        self.andere = self.geraet(self.zweite)

    @staticmethod
    def geraet(benutzer) -> APIClient:
        """A device of its own per person, with its own sign-in."""
        client = APIClient()
        client.force_authenticate(benutzer)
        return client

    def eintragen(self, geraet, menge, **vorher):
        daten = {"eingabemenge": menge}
        if vorher:
            daten["eingabemenge_vorher"] = vorher["vorher"]
        return geraet.patch(self.ziel, daten, format="json")

    def menge(self):
        self.position.refresh_from_db()
        return self.position.eingabemenge

    def test_kein_konflikt_wo_niemand_uebergangen_wird(self):
        """The seen empty row, the own send after the dead spot (the response was
        lost), and a differently written, equal number.
        """
        faelle = (
            ("gesehene leere Zeile", None, "3", None),
            ("doppelt angekommenes eigenes Senden", "3", "3", None),
            ("Schreibweise der Zahl", "2.5", "4", "2.500"),
        )
        for fall, vorbelegt, menge, vorher in faelle:
            with self.subTest(fall):
                Zaehlposition.objects.filter(pk=self.position.pk).update(eingabemenge=None)
                if vorbelegt is not None:
                    self.eintragen(self.andere, vorbelegt, vorher=None)
                rsp = self.eintragen(self.erste, menge, vorher=vorher)
                self.assertEqual(rsp.status_code, HTTPStatus.OK, rsp.data)
                self.assertEqual(self.menge(), Decimal(menge))

    def test_ungesehener_fremder_wert_wird_zur_rueckfrage(self):
        self.eintragen(self.andere, "5", vorher=None)
        stand = Zaehlposition.objects.get(pk=self.position.pk).zuletzt_geaendert

        rsp = self.eintragen(self.erste, "3", vorher=None)

        self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT)
        self.assertEqual(rsp.data["konflikt"], "eingabemenge")
        # The row as it stands now, so the app can store it.
        self.assertEqual(rsp.data["aktuell"]["id"], self.position.pk)
        self.assertEqual(Decimal(rsp.data["aktuell"]["eingabemenge"]), Decimal("5"))
        # Nothing was written, not even the timestamp.
        self.assertEqual(self.menge(), Decimal("5"))
        self.assertEqual(self.position.zuletzt_geaendert, stand)

    def test_gesehener_fremder_wert_wird_absichtlich_ueberschrieben(self):
        """The app had fetched the 5 already, and the person had it in front of them."""
        self.eintragen(self.andere, "5", vorher=None)
        rsp = self.eintragen(self.erste, "3", vorher="5")
        self.assertEqual(rsp.status_code, HTTPStatus.OK, rsp.data)
        self.assertEqual(self.menge(), Decimal("3"))

    def test_geleerte_zeile_ist_auch_ein_fremder_wert(self):
        self.eintragen(self.erste, "3", vorher=None)
        self.eintragen(self.andere, None, vorher="3")

        rsp = self.eintragen(self.erste, "4", vorher="3")

        self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT)
        self.assertIsNone(rsp.data["aktuell"]["eingabemenge"])
        self.assertIsNone(self.menge())

    def test_die_entscheidung_nach_der_rueckfrage_geht_durch(self):
        """Choosing "Add": 5 there, 3 from me. The app now names the 5 as seen."""
        self.eintragen(self.andere, "5", vorher=None)
        self.assertEqual(self.eintragen(self.erste, "3", vorher=None).status_code, 409)

        rsp = self.eintragen(self.erste, "8", vorher="5")

        self.assertEqual(rsp.status_code, HTTPStatus.OK, rsp.data)
        self.assertEqual(self.menge(), Decimal("8"))

    def test_ohne_das_feld_wird_wie_frueher_ueberschrieben(self):
        """An app from before the change. It should be able to keep counting."""
        self.eintragen(self.andere, "5", vorher=None)
        rsp = self.eintragen(self.erste, "3")
        self.assertEqual(rsp.status_code, HTTPStatus.OK, rsp.data)
        self.assertEqual(self.menge(), Decimal("3"))

    def test_beide_legen_offline_dieselbe_unerwartete_zeile_an(self):
        """The app's path after the dead spot: create, on "already exists" take the
        number, then the quantity. The second person never saw the row filled.
        """
        neu = {"inventur": self.inventur.pk, "ort": self.theke.pk, "artikel": self.cola.pk}
        neu["gebinde"] = self.einzeln.pk
        angelegt = self.erste.post(adresse("zaehlposition-list"), neu, format="json")
        self.assertEqual(angelegt.status_code, HTTPStatus.CREATED, angelegt.data)
        zeile = adresse("zaehlposition-detail", angelegt.data["id"])
        self.erste.patch(zeile, {"eingabemenge": "3", "eingabemenge_vorher": None}, format="json")

        doppelt = self.andere.post(adresse("zaehlposition-list"), neu, format="json")
        self.assertEqual(doppelt.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(doppelt.data["vorhanden_id"], [str(angelegt.data["id"])])
        rsp = self.andere.patch(
            zeile, {"eingabemenge": "5", "eingabemenge_vorher": None}, format="json"
        )

        self.assertEqual(rsp.status_code, HTTPStatus.CONFLICT)
        self.assertEqual(Decimal(rsp.data["aktuell"]["eingabemenge"]), Decimal("3"))


class GleichzeitigAngelegt(ApiGrundlagen):
    """Two devices create the same row at the same moment.

    Simulated by the search in 'validate' not finding the row yet: the other
    request was faster. The response must still be "already exists" with the
    number. As a mere rejection the app would discard the quantity.
    """

    def setUp(self):
        super().setUp()
        self.neu = {
            "inventur": self.inventur.pk,
            "ort": self.theke.pk,
            "artikel": self.cola.pk,
            "gebinde": self.einzeln.pk,
        }
        self.vorhanden = Zaehlposition.objects.create(
            inventur=self.inventur,
            ort=self.theke,
            artikel=self.cola,
            gebinde=self.einzeln,
            unerwartet=True,
        )
        self.anmelden()

    def anlegen(self):
        echt = api_serializers.vorhandene_zeile
        # On the first look in 'validate' it is still missing, afterwards it is there.
        erst_nicht = mock.patch.object(
            counting_serializers, "vorhandene_zeile", side_effect=[None, echt(self.neu_daten())]
        )
        with erst_nicht:
            return self.client.post(adresse("zaehlposition-list"), self.neu, format="json")

    def neu_daten(self):
        return {
            "inventur": self.inventur,
            "ort": self.theke,
            "artikel": self.cola,
            "gebinde": self.einzeln,
        }

    def test_die_modellpruefung_findet_sie(self):
        rsp = self.anlegen()
        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(rsp.data["vorhanden_id"], [str(self.vorhanden.pk)])

    def test_erst_der_index_findet_sie(self):
        """Even later: 'full_clean' was already through, only saving fails."""
        with mock.patch.object(counting_serializers, "pruefen"):
            rsp = self.anlegen()
        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(rsp.data["vorhanden_id"], [str(self.vorhanden.pk)])
        self.assertEqual(Zaehlposition.objects.filter(gebinde=self.einzeln).count(), 1)

    def test_andere_fehler_bleiben_was_sie_sind(self):
        """A location from a foreign house is no duplicate, even if one exists."""
        fremder_ort = Ort.objects.create(
            name="Fremde Theke",
            bereich=Bereich.objects.create(name="Theke", haus=self.fremdes_haus),
        )
        rsp = self.client.post(
            adresse("zaehlposition-list"), {**self.neu, "ort": fremder_ort.pk}, format="json"
        )
        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST)
        self.assertNotIn("vorhanden_id", rsp.data)
