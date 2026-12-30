"""Where a row leads, and how "yes" and "no" look in it.

A row with one target is clickable everywhere. A row with a button of its own
is not: the link would lie above the button and swallow its click.
"""

import re

from django.urls import reverse

from django_project.testing import AngemeldeteSeiten, einheit, haus, hausartikel, ware

from .models import Warenfamilie


class ZeileAlsZiel(AngemeldeteSeiten):
    def zeile(self, familie: Warenfamilie, name: str) -> str:
        html = self.client.get(familie.get_absolute_url()).content.decode()
        zeilen = re.findall(r"<tr.*?</tr>", html, re.DOTALL)
        return next(zeile for zeile in zeilen if name in zeile)

    def test_die_ware_einer_familie_ist_ganz_anklickbar(self):
        familie = Warenfamilie.objects.create(name="Warenfamilie R")
        ware("Artikel R", einheit(), warenfamilie=familie)
        zeile = self.zeile(familie, "Artikel R")
        self.assertIn("zeile-ziel", zeile)
        self.assertIn("stretched-link", zeile)

    def test_unter_nicht_zaehlbar_steht_ein_knopf_in_der_zeile(self):
        """So neither the row nor its link may stretch, or "take back" could not be clicked."""
        familie = Warenfamilie.nicht_zaehlbar()
        ware("Pfand", einheit(), warenfamilie=familie)
        zeile = self.zeile(familie, "Pfand")
        self.assertIn("<button", zeile)
        self.assertNotIn("zeile-ziel", zeile)
        self.assertNotIn("stretched-link", zeile)


class Abwiegen(AngemeldeteSeiten):
    """The sign alone stands in the row. Whoever cannot see it hears the words."""

    def knopf(self, adresse: str, name: str) -> str:
        html = self.client.get(adresse).content.decode()
        treffer = re.search(rf'<button[^>]*aria-label="{name}: .*?</button>', html, re.DOTALL)
        assert treffer is not None
        return treffer.group()

    def test_haken_und_kreuz_tragen_ihre_worte(self):
        nord = haus()
        lose = ware("Artikel L", einheit("KILOGRAMM"), abwiegbar=True)
        stueck = ware("Artikel S", einheit())
        hausartikel(nord, lose, "101001")
        hausartikel(nord, stueck, "101002")
        for adresse in (reverse("ware_list"), reverse("hausartikel_list", args=[nord.pk])):
            with self.subTest(adresse=adresse):
                gewogen = self.knopf(adresse, "Artikel L")
                self.assertIn("Artikel L: wird gewogen", gewogen)
                self.assertIn("ja-nein ja", gewogen)
                gezaehlt = self.knopf(adresse, "Artikel S")
                self.assertIn("Artikel S: wird nur in Gebinden gezählt", gezaehlt)
                self.assertIn("ja-nein nein", gezaehlt)
