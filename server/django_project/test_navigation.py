"""The breadcrumb bar from 'von': every origin leads back to its page, a gone one nowhere."""

import re

from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from django_project.testing import (
    einheit,
    haus,
    hausartikel,
    ort,
    ware,
    warengruppe,
)
from katalog.models import Rezepturartikel
from katalog.models.base import OHNE_WARENGRUPPE

from .navigation import HERKUENFTE, MENUEPUNKTE, menuepunkt, stationen
from .testing import AngemeldeteSeiten, bereich


class JedeHerkunft(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.haus = haus("Kino Nord")
        cls.bereich = bereich(cls.haus)
        cls.ort = ort(cls.bereich, "Theke")
        stueck = einheit()
        cls.gruppe = warengruppe("Warengruppe R")
        cls.ware = ware("Ware N", stueck)
        cls.rezeptur = Rezepturartikel.objects.create(name="Portion N", basiseinheit=stueck)
        cls.artikel = hausartikel(
            cls.haus, cls.ware, "101001", warengruppe=cls.gruppe, name="Artikel C"
        )

    def ziele(self) -> dict[str, tuple[int, str]]:
        """Key in 'von' -> (primary key, address of the last station)."""
        return {
            "haus": (self.haus.pk, self.haus.get_absolute_url()),
            "haus_artikel": (self.haus.pk, reverse("hausartikel_list", args=[self.haus.pk])),
            "bereich": (self.bereich.pk, self.bereich.get_absolute_url()),
            "ort": (self.ort.pk, self.ort.get_absolute_url()),
            "warengruppe": (self.gruppe.pk, self.gruppe.get_absolute_url()),
            "ware": (self.ware.pk, self.ware.get_absolute_url()),
            "rezepturartikel": (self.rezeptur.pk, self.rezeptur.get_absolute_url()),
            "hausartikel": (self.artikel.pk, self.artikel.get_absolute_url()),
        }

    def test_jede_herkunft_ist_hier_geprueft(self):
        self.assertEqual(set(self.ziele()), set(HERKUENFTE))

    def test_jede_fuehrt_zurueck_zu_ihrer_seite(self):
        for schluessel, (pk, adresse) in self.ziele().items():
            with self.subTest(schluessel=schluessel):
                self.assertEqual(str(stationen(f"{schluessel}:{pk}")[-1].url), adresse)

    def test_ohne_warengruppe_heisst_wie_auf_ihrer_seite(self):
        """Its stored name is an id of the import, its shown one comes from the language."""
        sammel = warengruppe(OHNE_WARENGRUPPE)
        self.enterContext(translation.override("en"))
        self.assertEqual(str(stationen(f"warengruppe:{sammel.pk}")[-1].titel), "No article group")

    def test_eine_geloeschte_fuehrt_nirgends_hin(self):
        """A link from an old tab: the page falls back to its own path."""
        for schluessel in HERKUENFTE:
            with self.subTest(schluessel=schluessel):
                self.assertEqual(stationen(f"{schluessel}:999999"), [])


class Menue(AngemeldeteSeiten):
    """The bar says where one is. Until 12/2026 every entry looked the same on every page."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = haus("Kino Nord")
        cls.ware = ware("Ware N", einheit())
        cls.artikel = hausartikel(cls.haus, cls.ware, "101001", name="Artikel C")

    def markiert(self, adresse: str) -> list[str]:
        """The addresses of the entries marked as current, in their order."""
        html = self.client.get(adresse).content.decode()
        eintrag = r'(?:nav-link|dropdown-item) active" aria-current="true"\s+href="([^"]+)"'
        return re.findall(eintrag, html)

    def test_die_seite_markiert_ihren_eintrag(self):
        faelle = {
            reverse("inventur_list"): "inventur_list",
            reverse("inventurart_list"): "inventurart_list",
            reverse("auswertung"): "auswertung",
            reverse("user_list"): "user_list",
            self.ware.get_absolute_url(): "ware_list",
            reverse("warenfamilie_list"): "warenfamilie_list",
            # An article belongs to its house, whichever way one came.
            f"{self.artikel.get_absolute_url()}?von=ware:{self.ware.pk}": "haus_list",
        }
        for adresse, eintrag in faelle.items():
            with self.subTest(adresse=adresse):
                self.assertEqual(self.markiert(adresse), [reverse(eintrag)])

    def test_stammdaten_ist_nur_mit_einem_eintrag_darunter_markiert(self):
        offen = "dropdown-toggle active"
        self.assertContains(self.client.get(reverse("ware_list")), offen)
        self.assertNotContains(self.client.get(reverse("inventur_list")), offen)

    def test_was_nicht_im_menue_steht_markiert_nichts(self):
        self.assertEqual(self.markiert(reverse("passkey_list")), [])

    def test_jeder_punkt_ist_ueber_seine_eigene_liste_erreichbar(self):
        """Also guards the order: "inventurart" must not end up at the inventories."""
        for _anfang, punkt in MENUEPUNKTE:
            with self.subTest(punkt=punkt):
                self.assertEqual(menuepunkt(punkt), punkt)
