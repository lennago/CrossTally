"""The pages of a product group."""

from decimal import Decimal

from django.urls import reverse

from django_project.testing import KatalogBestand
from organisation.models import Haus

from .models import (
    Artikelstatus,
    Hausartikel,
    Rezepturkomponente,
    Ware,
    Warenfamilie,
    Warengruppe,
)


class WarengruppeImBestand(KatalogBestand):
    """A product group switches its articles together: status and counting scope."""

    def test_warengruppe_inaktiv_eingestellt_und_zurueck(self):
        adresse = reverse("warengruppe_status", args=[self.gruppe.pk])
        antwort = self.client.post(adresse, {"status": "INAKTIV"})
        self.assertRedirects(antwort, self.gruppe.get_absolute_url())
        self.grund.refresh_from_db()
        self.assertEqual(self.grund.status, Artikelstatus.INAKTIV)
        self.assertEqual(Warengruppe.objects.get(pk=self.gruppe.pk).sammelstatus, "INAKTIV")

        self.client.post(adresse, {"status": "EINGESTELLT"})
        self.grund.refresh_from_db()
        self.assertEqual(self.grund.status, Artikelstatus.EINGESTELLT)
        self.assertEqual(Warengruppe.objects.get(pk=self.gruppe.pk).sammelstatus, "EINGESTELLT")

        self.client.post(adresse, {"status": "AKTIV"})
        self.grund.refresh_from_db()
        self.assertEqual(self.grund.status, Artikelstatus.AKTIV)

    def pfandgruppe(self):
        """Two deposit products. Kino Süd carries them under another product group."""
        gruppe = Warengruppe.objects.create(name="Warengruppe P")
        kino_sued = Haus.objects.create(name="Kino Süd")
        leergut = Warengruppe.objects.create(name="Warengruppe K")
        artikel = []
        for nummer, name in (("901001", "Artikel P 0,25"), ("901002", "Artikel P 0,5")):
            ware = Ware.objects.create(name=name, basiseinheit=self.stueck)
            for haus, warengruppe in ((self.haus, gruppe), (kino_sued, leergut)):
                artikel.append(
                    Hausartikel.objects.create(
                        haus=haus,
                        ware=ware,
                        warengruppe=warengruppe,
                        artikelnummer=nummer,
                        name=name,
                    )
                )
        return gruppe, artikel

    def test_ganze_warengruppe_nicht_zaehlbar(self):
        """On all products of the group, even where another house sorts them differently."""
        gruppe, artikel = self.pfandgruppe()
        antwort = self.client.post(
            reverse("warengruppe_status", args=[gruppe.pk]), {"status": "IGNORIERT"}
        )
        self.assertRedirects(antwort, gruppe.get_absolute_url())
        for satz in artikel:
            satz.refresh_from_db()
            self.assertEqual(satz.status, Artikelstatus.IGNORIERT)
            self.assertEqual(satz.ware.warenfamilie, Warenfamilie.nicht_zaehlbar())

    def test_warengruppe_nicht_zaehlbar_ganz_oder_gar_nicht(self):
        """If a product is in a recipe, the whole group stays as it was."""
        self.client.post(
            reverse("warengruppe_status", args=[self.gruppe.pk]), {"status": "IGNORIERT"}
        )
        gruppe, artikel = self.pfandgruppe()
        Rezepturkomponente.objects.create(
            rezepturartikel=self.zaehl,
            ware=artikel[-1].ware,
            menge_in_basiseinheit=Decimal("1"),
        )
        antwort = self.client.post(
            reverse("warengruppe_status", args=[gruppe.pk]), {"status": "IGNORIERT"}, follow=True
        )
        self.assertContains(antwort, "steckt in der Rezeptur")
        for satz in artikel:
            satz.refresh_from_db()
            self.assertEqual(satz.status, Artikelstatus.AKTIV)
        # The group "Warengruppe G" refused it likewise: Artikel C is in the portion N.
        self.grund.refresh_from_db()
        self.assertEqual(self.grund.status, Artikelstatus.AKTIV)

    def test_warengruppenliste_zeigt_die_statusknoepfe(self):
        antwort = self.client.get(reverse("warengruppe_list"))
        self.assertContains(antwort, reverse("warengruppe_status", args=[self.gruppe.pk]))
        self.assertNotContains(antwort, "Stilllegen")
        self.assertContains(antwort, 'value="IGNORIERT"')
