"""The page of a prepared item answers per house the way the count list does.

An inactive ingredient makes the item an inactive one there: it can be put
into the count list and added in the app. Until 10/2026 the page said
"component missing" for that house and offered no button, while the
selection tab of the count list offered the item.
"""

from decimal import Decimal

from django.urls import reverse

from django_project.testing import (
    AngemeldeteSeiten,
    bestand,
    einheit,
    haus,
    hausartikel,
    ort,
)
from katalog.models import (
    Behaelter,
    Rezepturartikel,
    Rezepturkomponente,
)

# The badges, not the words: the help text names every case too.
#: Without a tag: the page names the reason after the cross.
FEHLT = "Komponente fehlt</span>"
INAKTIV = "Zutat inaktiv</span>"
#: The box that puts the item on a location's list.
HAKEN = 'aria-label="Kommt vor an Theke"'


class ZutatInaktiv(AngemeldeteSeiten):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = haus("Kino Nord")
        cls.ort = ort(cls.haus, "Theke", "Foyer")
        stueck = einheit()
        ware = bestand.ware("Ware N", stueck)
        cls.zutat = hausartikel(cls.haus, ware, "101001", name="Ware N")
        cls.portion = Rezepturartikel.objects.create(name="Portion P", basiseinheit=stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=cls.portion, ware=ware, menge_in_basiseinheit=1
        )

    def seite(self):
        return self.client.get(reverse("rezepturartikel_detail", args=[self.portion.pk]))

    def test_mit_aktiver_zutat_steht_der_haken_zum_aufnehmen_da(self):
        antwort = self.seite()
        self.assertContains(antwort, HAKEN)
        self.assertNotContains(antwort, FEHLT)
        self.assertNotContains(antwort, INAKTIV)

    def test_mit_inaktiver_zutat_bleibt_der_knopf_und_die_seite_sagt_warum(self):
        self.zutat.deaktivieren()

        antwort = self.seite()

        self.assertContains(antwort, INAKTIV)
        self.assertContains(antwort, HAKEN)
        self.assertNotContains(antwort, FEHLT)

    def test_mit_eingestellter_zutat_fehlt_die_komponente(self):
        self.zutat.einstellen()

        antwort = self.seite()

        self.assertContains(antwort, FEHLT)
        self.assertNotContains(antwort, HAKEN)


class Mengen(AngemeldeteSeiten):
    """Until 12/2026 a small share stood there with every place of its column: "0,005000"."""

    def test_eine_kleine_menge_steht_ohne_ueberfluessige_nullen(self):
        ware = bestand.ware("Ware N", einheit("KILOGRAMM"))
        portion = Rezepturartikel.objects.create(name="Portion P", basiseinheit=einheit())
        Rezepturkomponente.objects.create(
            rezepturartikel=portion, ware=ware, menge_in_basiseinheit=Decimal("0.005")
        )

        for name, satz in (("rezepturartikel_detail", portion), ("ware_detail", ware)):
            with self.subTest(seite=name):
                antwort = self.client.get(reverse(name, args=[satz.pk]))
                self.assertContains(antwort, "0,005")
                self.assertNotContains(antwort, "0,0050")


class BehaelterWieInDerApp(AngemeldeteSeiten):
    """The card "Behälter" lists what the app offers when weighing.

    Until 12/2026 it listed only the assigned containers, and a bowl of a
    house that the app offers was missing.
    """

    def test_die_schuessel_eines_hauses_steht_dabei(self):
        gramm = einheit("GRAMM")
        portion = Rezepturartikel.objects.create(name="Portion P", basiseinheit=gramm)
        eimer = Behaelter.objects.create(name="Eimer E", tara=Decimal("400"))
        portion.behaelter.set([eimer])
        schuessel = Behaelter.objects.create(name="Schüssel S", tara=Decimal("250"))
        schuessel.haeuser.set([haus("Kino Nord")])

        antwort = self.client.get(reverse("rezepturartikel_detail", args=[portion.pk]))

        self.assertContains(antwort, "Eimer E")
        self.assertContains(antwort, "Schüssel S")
