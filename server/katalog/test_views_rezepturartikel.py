"""The pages of a recipe article."""

from decimal import Decimal

from django.urls import reverse

from django_project.testing import KatalogBestand

from .models import (
    Basiseinheit,
    Behaelter,
    Dimension,
    Rezepturartikel,
    Ware,
)


class RezepturartikelImBestand(KatalogBestand):
    """Creating a recipe article: its recipe, weighed or in shares."""

    def test_rezepturartikel_mit_rezeptur_anlegen(self):
        daten = (
            {"name": "Menü klein", "basiseinheit": self.stueck.pk}
            | self.leeres_formset("komponenten")
            | {
                "komponenten-0-ware": self.sammel.pk,
                "komponenten-0-menge_in_basiseinheit": "2",
            }
        )
        self.client.post(reverse("rezepturartikel_add"), daten)
        neu = Rezepturartikel.objects.get(name="Menü klein")
        self.assertEqual(neu.komponenten.get().menge_in_basiseinheit, Decimal("2"))

    def test_gewogenen_rezepturartikel_anlegen(self):
        """A mix that is weighed once and booked onto two products."""
        gramm = Basiseinheit.objects.get(name="g")
        eimer = Behaelter.objects.create(name="Eimer", tara=Decimal("300"))
        daten = (
            {
                "name": "Mischung N lose",
                "basiseinheit": gramm.pk,
                "behaelter": [eimer.pk],
            }
            | self.leeres_formset("komponenten", extra=2)
            | {
                "komponenten-0-ware": self.sammel.pk,
                "komponenten-0-menge_in_basiseinheit": "0,6",
                "komponenten-1-ware": self.sammel2.pk,
                "komponenten-1-menge_in_basiseinheit": "0,4",
            }
        )
        antwort = self.client.post(reverse("rezepturartikel_add"), daten)
        self.assertEqual(antwort.status_code, 302)

        mischung = Rezepturartikel.objects.get(name="Mischung N lose")
        self.assertTrue(mischung.wird_gewogen)
        self.assertEqual(list(mischung.behaelter.all()), [eimer])
        verteilt = mischung.mengen_je_ware(Decimal("1300"), eimer)
        self.assertEqual(verteilt[self.sammel], Decimal("600.0"))
        self.assertEqual(verteilt[self.sammel2], Decimal("400.0"))

    def _anteilige_mischung(self, name, anteile, gewicht_b=None, **abweichend):
        """Post a weighed mix with shares in percent from two litre syrups.

        Syrup A always knows its grams per litre, syrup B only with 'gewicht_b'.
        """
        gramm = Basiseinheit.objects.get(name="g")
        liter = Basiseinheit.objects.get(name="Liter")
        sirupe = []
        for kennung, gewicht in (("A", Decimal("1250")), ("B", gewicht_b)):
            sirup = Ware.objects.create(name=f"Sirup {kennung} {name}", basiseinheit=liter)
            if gewicht is not None:
                sirup.umrechnungen_setzen({Dimension.MASSE: gewicht})
            sirupe.append(sirup)
        daten = (
            {"name": name, "basiseinheit": gramm.pk, "anteilig": "on"}
            | self.leeres_formset("komponenten", extra=2)
            | {
                "komponenten-0-ware": sirupe[0].pk,
                "komponenten-0-menge_in_basiseinheit": anteile[0],
                "komponenten-1-ware": sirupe[1].pk,
                "komponenten-1-menge_in_basiseinheit": anteile[1],
            }
            | abweichend
        )
        return self.client.post(reverse("rezepturartikel_add"), daten), sirupe

    def test_anteilige_mischung_verlangt_das_gewicht_der_ware(self):
        """Syrup B knows no grams per litre. The row says what is missing."""
        antwort, _sirupe = self._anteilige_mischung("Mischung L", ("60", "40"))
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "wie viel Gramm eine Einheit wiegt")
        self.assertFalse(Rezepturartikel.objects.filter(name="Mischung L").exists())

    def test_anteile_muessen_hundert_ergeben(self):
        antwort, _sirupe = self._anteilige_mischung("Mischung M", ("60", "30"), Decimal("1000"))
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "90 %, nicht 100 %")
        self.assertFalse(Rezepturartikel.objects.filter(name="Mischung M").exists())

    def test_anteilige_mischung_anlegen(self):
        """60 % and 40 % of 1000 g, through 1250 and 1000 g per litre: 0.48 l and 0.4 l."""
        antwort, sirupe = self._anteilige_mischung("Mischung N", ("60", "40"), Decimal("1000"))
        self.assertEqual(antwort.status_code, 302)
        mischung = Rezepturartikel.objects.get(name="Mischung N")
        self.assertTrue(mischung.anteilig)
        verteilt = mischung.verteilen(Decimal("1000"))
        self.assertEqual(verteilt[sirupe[0]], Decimal("0.48"))
        self.assertEqual(verteilt[sirupe[1]], Decimal("0.4"))
        # The detail page shows the percent, not litres.
        seite = self.client.get(mischung.get_absolute_url())
        self.assertRegex(seite.content.decode(), r"60\s*%")
        self.assertNotContains(seite, "60\n                            l")

    def test_anteile_gibt_es_nur_beim_wiegen(self):
        daten = (
            {"name": "Portion A", "basiseinheit": self.stueck.pk, "anteilig": "on"}
            | self.leeres_formset("komponenten")
            | {
                "komponenten-0-ware": self.sammel.pk,
                "komponenten-0-menge_in_basiseinheit": "100",
            }
        )
        antwort = self.client.post(reverse("rezepturartikel_add"), daten)
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "Anteile in Prozent gibt es nur beim Wiegen")

    def test_behaelter_ohne_waage_werden_abgewiesen(self):
        eimer = Behaelter.objects.create(name="Eimer", tara=Decimal("300"))
        daten = (
            {
                "name": "Portion mit Eimer",
                "basiseinheit": self.stueck.pk,
                "behaelter": [eimer.pk],
            }
            | self.leeres_formset("komponenten")
            | {
                "komponenten-0-ware": self.sammel.pk,
                "komponenten-0-menge_in_basiseinheit": "1",
            }
        )
        antwort = self.client.post(reverse("rezepturartikel_add"), daten)
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "nicht gewogen")
        self.assertFalse(Rezepturartikel.objects.filter(name="Portion mit Eimer").exists())
