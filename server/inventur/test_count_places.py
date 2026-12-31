"""Where an article was counted: the locations behind the actual of the check list."""

from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import CustomUser
from django_project.testing import InventurSeiten, bestand, gebinde_anlegen, hausartikel
from katalog.models import Behaelter, Hausartikel, Rezepturartikel, Rezepturkomponente

from .models import Inventurstatus, Wiegung, Zaehlposition
from .services import ergebniszeile, fundorte


class WoGezaehltWurde(InventurSeiten):
    def setUp(self):
        super().setUp()
        self.inv = self.inventur(status=Inventurstatus.ZAEHLUNG)
        self.lager = bestand.ort(self.haus, "Getränkelager", "Lager")
        self.flasche = gebinde_anlegen(self.ware, "Flasche", 1)

    def zaehlen(self, menge, ort=None, gebinde=None, artikel=None) -> Zaehlposition:
        zeile, _neu = Zaehlposition.objects.update_or_create(
            inventur=self.inv,
            ort=ort or self.ort,
            artikel=artikel or self.artikel,
            gebinde=gebinde,
            defaults={"eingabemenge": None if menge is None else Decimal(menge)},
        )
        return zeile

    def gefunden(self, artikel=None) -> list[tuple]:
        return [
            (fundort.ort.name, fundort.menge, fundort.teile)
            for fundort in fundorte(self.inv, artikel or self.artikel)
        ]

    def test_je_ort_die_summe_und_woraus_sie_besteht(self):
        self.zaehlen("1", gebinde=self.kasten)
        self.zaehlen("2", gebinde=self.flasche)
        self.zaehlen("24", ort=self.lager, gebinde=self.flasche)

        self.assertEqual(
            self.gefunden(),
            [
                ("Getränkelager", Decimal("24"), ["24 × Flasche"]),
                ("Thekenfront", Decimal("22"), ["1 × Kasten", "2 × Flasche"]),
            ],
        )

    def test_ein_ort_ohne_eingabe_steht_als_offen_dabei(self):
        self.assertEqual(self.gefunden(), [("Thekenfront", None, [])])

    def test_eine_entfernte_zeile_ist_kein_ort(self):
        zeile = self.zaehlen("24", ort=self.lager, gebinde=self.flasche)
        Zaehlposition.objects.filter(pk=zeile.pk).update(aktiv=False)
        self.assertEqual([ort for ort, *_rest in self.gefunden()], ["Thekenfront"])

    def test_gewogenes_steht_mit_seiner_summe(self):
        ware = bestand.ware("Nachos", bestand.einheit("GRAMM"), abwiegbar=True)
        artikel = hausartikel(self.haus, ware, "101009")
        zeile = Zaehlposition.objects.create(inventur=self.inv, ort=self.lager, artikel=artikel)
        for brutto in ("900", "600"):
            Wiegung.objects.create(
                zaehlposition=zeile,
                brutto_gramm=Decimal(brutto),
                behaelter=Behaelter.ohne_behaelter(),
            )
        self.assertEqual(
            self.gefunden(artikel), [("Getränkelager", Decimal("1500"), ["abgewogen"])]
        )

    def test_der_anteil_aus_einem_rezepturartikel_steht_an_dessen_ort(self):
        """Otherwise the sum of the locations would be less than the actual of the row."""
        portion = Rezepturartikel.objects.create(name="Mischung", basiseinheit=self.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=portion, ware=self.ware, menge_in_basiseinheit=Decimal("2")
        )
        self.zaehlen("1", gebinde=self.kasten)
        self.zaehlen("3", ort=self.lager, artikel=portion)

        orte = fundorte(self.inv, self.artikel)
        self.assertEqual(
            [(fundort.ort.name, fundort.menge) for fundort in orte],
            [("Getränkelager", Decimal("6")), ("Thekenfront", Decimal("20"))],
        )
        self.assertIn("Mischung", orte[0].teile[0])
        zeile = ergebniszeile(self.inv, self.artikel.pk)
        assert zeile is not None
        self.assertEqual(
            sum(fundort.menge or 0 for fundort in orte), zeile.gesamtmenge_basiseinheit
        )
        self.assertEqual(zeile.aus_rezepturen, Decimal("6"))

    def test_die_abfragen_wachsen_nicht_mit_den_rezepturartikeln(self):
        """The recipe was read anew for every counted row (until 12/2026)."""

        def portion(name: str, menge: str) -> None:
            artikel = Rezepturartikel.objects.create(name=name, basiseinheit=self.stueck)
            Rezepturkomponente.objects.create(
                rezepturartikel=artikel, ware=self.ware, menge_in_basiseinheit=Decimal(menge)
            )
            for ort in (self.ort, self.lager):
                self.zaehlen("3", ort=ort, artikel=artikel)

        def abfragen() -> int:
            with CaptureQueriesContext(connection) as gezaehlt:
                # Read anew: the article keeps its unit once it was asked.
                fundorte(self.inv, Hausartikel.objects.get(pk=self.artikel.pk))
            return len(gezaehlt)

        portion("Mischung A", "2")
        wenige = abfragen()
        portion("Mischung B", "5")
        portion("Mischung C", "0.5")
        self.assertEqual(abfragen(), wenige)
        # 3 × 2, 3 × 5 and 3 × 0.5 at each of the two locations.
        self.assertEqual(
            [menge for _ort, menge, _teile in self.gefunden()], [Decimal("22.5"), Decimal("22.5")]
        )

    def test_ein_ungezaehlter_rezepturartikel_ist_kein_ort(self):
        portion = Rezepturartikel.objects.create(name="Mischung", basiseinheit=self.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=portion, ware=self.ware, menge_in_basiseinheit=Decimal("2")
        )
        self.zaehlen(None, ort=self.lager, artikel=portion)
        self.assertEqual([ort for ort, *_rest in self.gefunden()], ["Thekenfront"])

    def test_ein_ungezaehlter_rezepturartikel_kostet_keine_abfrage(self):
        """Its recipe is not needed: the row is skipped."""

        def abfragen() -> int:
            with CaptureQueriesContext(connection) as gezaehlt:
                # Read anew: the article keeps its unit once it was asked.
                fundorte(self.inv, Hausartikel.objects.get(pk=self.artikel.pk))
            return len(gezaehlt)

        ohne = abfragen()
        portion = Rezepturartikel.objects.create(name="Mischung", basiseinheit=self.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=portion, ware=self.ware, menge_in_basiseinheit=Decimal("2")
        )
        self.zaehlen(None, ort=self.lager, artikel=portion)
        self.assertEqual(abfragen(), ohne)


class FundorteAufDerPrueflisteseite(InventurSeiten):
    def setUp(self):
        super().setUp()
        self.inv = self.inventur(status=Inventurstatus.ZAEHLUNG)
        self.inv.zaehlpositionen.update(eingabemenge=Decimal("2"))
        self.adresse = reverse("inventur_fundorte", args=[self.inv.pk, self.artikel.pk])

    def test_die_zahl_der_pruefliste_fuehrt_dorthin(self):
        seite = self.client.get(reverse("inventur_pruefen", args=[self.inv.pk]))
        self.assertContains(seite, f'data-fundorte="{self.adresse}"')

    def test_ort_menge_und_herkunft_stehen_da(self):
        antwort = self.client.get(self.adresse)
        self.assertContains(antwort, "Thekenfront")
        self.assertContains(antwort, "2 × Kasten")
        self.assertContains(antwort, "40 ")

    def test_in_die_app_fuehrt_nur_wer_dort_jetzt_zaehlen_kann(self):
        ziel = f"#/inventory/{self.inv.pk}/area/Theke/location/{self.ort.pk}"
        CustomUser.objects.filter(pk=self.user.pk).update(is_superuser=False)
        self.assertNotContains(self.client.get(self.adresse), ziel)

        self.inv.zaehlende.add(self.user)
        self.assertContains(self.client.get(self.adresse), f"{ziel}/article/{self.artikel.pk}")

        self.inv.sperre_setzen(True)
        self.assertNotContains(self.client.get(self.adresse), ziel)

    def test_aus_einem_rezepturartikel_fuehrt_der_weg_zu_diesem(self):
        """The article itself has no row there: entered there, it came on top of the portion."""
        lager = bestand.ort(self.haus, "Getränkelager", "Lager")
        portion = Rezepturartikel.objects.create(name="Mischung", basiseinheit=self.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=portion, ware=self.ware, menge_in_basiseinheit=Decimal("2")
        )
        for ort in (lager, self.ort):
            Zaehlposition.objects.create(
                inventur=self.inv, ort=ort, artikel=portion, eingabemenge=Decimal("3")
            )
        self.inv.zaehlende.add(self.user)

        antwort = self.client.get(self.adresse)

        self.assertContains(antwort, "„Mischung“ in der App zählen", count=2)
        self.assertContains(antwort, f"/location/{lager.pk}/article/{portion.pk}")
        self.assertNotContains(antwort, f"/location/{lager.pk}/article/{self.artikel.pk}")
        # At the counter both were counted, each on its own.
        self.assertContains(antwort, f"/location/{self.ort.pk}/article/{portion.pk}")
        self.assertContains(antwort, f"/location/{self.ort.pk}/article/{self.artikel.pk}")

    def test_ein_artikel_eines_anderen_hauses_ist_keiner_dieser_liste(self):
        fremd = hausartikel(self.zweites, self.ware, "101002", warengruppe=self.artikel.warengruppe)
        adresse = reverse("inventur_fundorte", args=[self.inv.pk, fremd.pk])
        self.assertEqual(self.client.get(adresse).status_code, 404)
