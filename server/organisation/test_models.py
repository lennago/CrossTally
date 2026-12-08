"""Houses, areas and locations: what the model itself promises."""

from django.db import IntegrityError, transaction
from django.test import TestCase

from django_project.testing import (
    bereich,
    bestand,
)

from .models import Bereich, Haus, Ort


class HausModelTests(TestCase):
    def test_str_ist_der_name(self):
        haus = bestand.haus("Kino Nord")
        self.assertEqual(str(haus), "Kino Nord")

    def test_get_absolute_url(self):
        haus = bestand.haus("Kino Nord")
        self.assertEqual(haus.get_absolute_url(), f"/haeuser/{haus.pk}/")

    def test_ordering_nach_name(self):
        bestand.haus("Kino West")
        bestand.haus("Kino Nord")
        self.assertEqual([h.name for h in Haus.objects.all()], ["Kino Nord", "Kino West"])


class OrtModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.haus = bestand.haus("Kino Nord")

    def test_str_nennt_haus_und_bereich(self):
        ort = bestand.ort(self.haus, "Theke A", "Theke")
        self.assertEqual(str(ort), "Kino Nord - Theke - Theke A")

    def test_haus_kommt_ueber_den_bereich(self):
        """'Ort.haus' is a property, not a second field, otherwise they would drift apart."""
        ort = bestand.ort(self.haus, "Theke A")
        self.assertEqual(ort.haus, self.haus)
        self.assertFalse(any(feld.name == "haus" for feld in Ort._meta.get_fields()))

    def test_get_absolute_url(self):
        ort = bestand.ort(self.haus, "Theke A")
        self.assertEqual(ort.get_absolute_url(), f"/haeuser/orte/{ort.pk}/")

    def test_ortsname_je_bereich_eindeutig(self):
        bestand.ort(self.haus, "Lager")
        with self.assertRaises(IntegrityError), transaction.atomic():
            bestand.ort(self.haus, "Lager")

    def test_gleicher_ortsname_in_anderem_bereich_erlaubt(self):
        """A "Freezer" may exist at the counter and in storage."""
        bestand.ort(self.haus, "Gefrierfach", "Theke")
        bestand.ort(self.haus, "Gefrierfach", "Lager")
        self.assertEqual(Ort.objects.filter(name="Gefrierfach").count(), 2)

    def test_gleicher_ortsname_in_anderem_haus_erlaubt(self):
        anderes_haus = bestand.haus("Kino Süd")
        bestand.ort(self.haus, "Lager")
        bestand.ort(anderes_haus, "Lager")
        self.assertEqual(Ort.objects.filter(name="Lager").count(), 2)

    def test_haus_loeschen_nimmt_bereiche_und_orte_mit(self):
        bestand.ort(self.haus, "Lager")
        self.haus.delete()
        self.assertEqual(Ort.objects.count(), 0)
        self.assertEqual(Bereich.objects.count(), 0)

    def test_bereich_loeschen_nimmt_seine_orte_mit(self):
        theke = bereich(self.haus, "Theke")
        Ort.objects.create(name="Thekenfront", bereich=theke)
        Ort.objects.create(name="Gefrierfach", bereich=theke)
        theke.delete()
        self.assertEqual(Ort.objects.count(), 0)


class BereichModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.haus = bestand.haus("Kino Nord")

    def test_str_nennt_das_haus(self):
        self.assertEqual(str(bereich(self.haus, "Theke")), "Kino Nord - Theke")

    def test_name_je_haus_eindeutig(self):
        Bereich.objects.create(name="Theke", haus=self.haus)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bereich.objects.create(name="Theke", haus=self.haus)

    def test_gleicher_name_in_anderem_haus_erlaubt(self):
        Bereich.objects.create(name="Theke", haus=self.haus)
        Bereich.objects.create(name="Theke", haus=bestand.haus("Kino Süd"))
        self.assertEqual(Bereich.objects.filter(name="Theke").count(), 2)

    def test_alle_orte_des_hauses_ueber_die_bereiche(self):
        bestand.ort(self.haus, "Thekenfront", "Theke")
        bestand.ort(self.haus, "Trockenlager", "Lager")
        self.assertEqual(
            sorted(self.haus.alle_orte().values_list("name", flat=True)),
            ["Thekenfront", "Trockenlager"],
        )
