"""Deletion goes through the confirmation, not through the HTTP verb DELETE.

Django's 'DeleteView' answers DELETE bypassing 'form_valid', and that is
where the rules live. Checked through the URL resolver instead of a list of
names: a delete view added tomorrow is included by itself.
"""

from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from django.views.generic import DeleteView

from django_project.testing import (
    bestand,
    inventur_anlegen,
)
from inventur.models import Inventur, Inventurstatus, Zaehlposition
from katalog.models import Behaelter, Rezepturartikel, Warenfamilie
from organisation.models import Haus

from .testing import AngemeldeteSeiten, fuehrungskraft, meldungen


def loeschansichten(resolver: URLResolver | None = None):
    """Every 'DeleteView' of the project along with its URL name."""
    for muster in (resolver or get_resolver()).url_patterns:
        if isinstance(muster, URLResolver):
            yield from loeschansichten(muster)
        elif isinstance(muster, URLPattern):
            klasse = getattr(muster.callback, "view_class", None)
            if klasse is not None and issubclass(klasse, DeleteView):
                yield muster.name, klasse


class KeinDeleteVerb(SimpleTestCase):
    def test_keine_loeschansicht_beantwortet_delete(self):
        ansichten = dict(loeschansichten())
        self.assertGreaterEqual(len(ansichten), 11, "Der Resolver findet die Löschansichten nicht.")
        for name, klasse in ansichten.items():
            with self.subTest(ansicht=name):
                self.assertNotIn(
                    "delete",
                    klasse.http_method_names,
                    f"{klasse.__name__} erbt nicht von 'NurMitRueckfrage'.",
                )


class DeleteAnDenRegelnVorbei(AngemeldeteSeiten):
    """The three cases that got through on 2026-09-18."""

    def test_fuehrungskraft_loescht_keine_abgeschlossene_inventur(self):
        inventur = inventur_anlegen(bestand.haus("Kino Ost"), stichtag=date(2026, 1, 31))
        inventur.zaehlung_starten()
        inventur.abschliessen()
        self.client.force_login(fuehrungskraft(email="leitung@example.org"))

        antwort = self.client.delete(reverse("inventur_delete", args=[inventur.pk]))

        self.assertEqual(antwort.status_code, 405)
        self.assertEqual(Inventur.objects.get().status, Inventurstatus.ABGESCHLOSSEN)

    def test_ohne_behaelter_bleibt(self):
        ohne = Behaelter.ohne_behaelter()
        antwort = self.client.delete(reverse("behaelter_delete", args=[ohne.pk]))
        self.assertEqual(antwort.status_code, 405)
        self.assertTrue(Behaelter.objects.filter(pk=ohne.pk).exists())

    def test_geschuetztes_haus_wird_nicht_zum_serverfehler(self):
        haus = bestand.haus("Kino Süd")
        antwort = self.client.delete(reverse("haus_delete", args=[haus.pk]))
        self.assertEqual(antwort.status_code, 405)
        self.assertTrue(Haus.objects.filter(pk=haus.pk).exists())


class DieSeiteSagtEsVorher(AngemeldeteSeiten):
    """What cannot go says so on its page: until 12/2026 the red button refused after the click."""

    def setUp(self):
        super().setUp()
        self.haus = bestand.haus("Kino Ost")
        self.ort = bestand.ort(self.haus, "Vitrine", "Theke")
        self.ware = bestand.ware("Ware N", bestand.einheit())
        self.artikel = bestand.hausartikel(self.haus, self.ware, "101002")
        self.portion = Rezepturartikel.objects.create(
            name="Portion", basiseinheit=bestand.einheit()
        )
        self.schale = Behaelter.objects.create(name="Schale", tara=Decimal("100"))

    def seite(self, name, satz):
        return self.client.get(reverse(name, args=[satz.pk]))

    def test_was_nicht_geht_ist_gesperrt_und_sagt_warum(self):
        inventur = inventur_anlegen(self.haus)
        for artikel in (self.artikel, self.portion):
            Zaehlposition.objects.create(
                inventur=inventur, ort=self.ort, artikel=artikel, unerwartet=True
            )
        self.schale.rezepturartikel.add(self.portion)
        for name, satz, grund in (
            ("haus_delete", self.haus, "Artikelhistorie und Inventuren"),
            ("bereich_delete", self.ort.bereich, "laufenden Inventur"),
            ("ort_delete", self.ort, "laufenden Inventur"),
            ("hausartikel_delete", self.artikel, "1 Zählposition"),
            ("rezepturartikel_delete", self.portion, "1 Zählposition"),
            ("ware_delete", self.ware, "1 Hausartikel"),
            ("warengruppe_delete", self.artikel.warengruppe, "1 Hausartikel"),
            ("behaelter_delete", self.schale, "noch zugeordnet"),
            ("inventurart_delete", self.artikel.inventurart, "Es gibt Inventuren dieser Art"),
        ):
            with self.subTest(seite=name):
                antwort = self.seite(name, satz)

                self.assertContains(antwort, grund)
                self.assertNotContains(antwort, "wirklich gelöscht werden?")
                self.assertContains(
                    antwort,
                    '<button class="btn btn-danger" type="submit" disabled>'
                    "Endgültig löschen</button>",
                    html=True,
                )

    def test_was_geht_ist_frei_und_meldet_sich_danach(self):
        familie = Warenfamilie.objects.create(name="Warenfamilie R")
        gruppe = bestand.warengruppe("Warengruppe L")
        leer = bestand.ware("Ware L", bestand.einheit())
        for name, satz, heisst in (
            ("hausartikel_delete", self.artikel, None),
            ("rezepturartikel_delete", self.portion, "Portion"),
            ("ware_delete", leer, "Ware L"),
            ("warengruppe_delete", gruppe, None),
            ("warenfamilie_delete", familie, "Warenfamilie R"),
            ("behaelter_delete", self.schale, "Schale"),
            ("bereich_delete", self.ort.bereich, "Theke"),
        ):
            with self.subTest(seite=name):
                self.assertNotContains(self.seite(name, satz), "disabled>")
                antwort = self.client.post(reverse(name, args=[satz.pk]))

                (meldung,) = meldungen(antwort)
                self.assertIn("wurde gelöscht.", meldung)
                self.assertIn(heisst or "", meldung)
