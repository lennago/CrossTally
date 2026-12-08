"""Open every page of the catalog once, and what all lists share.

'SeitenRendern' catches typos in templates and missing context names that
would otherwise only show up in the browser. Plus paging, breadcrumbs,
instant filters, the column headers and the buttons in the rows.
"""

import re

from django.urls import reverse

from django_project.testing import (
    AngemeldeteSeiten,
    KatalogBestand,
    bereich,
    jahresinventur,
    monatsinventur,
)
from organisation.models import Haus, Ort

from .models import (
    QUELLE_EIGEN,
    Artikelstatus,
    Basiseinheit,
    Dimension,
    Hausartikel,
    Ware,
    Warenfamilie,
    Warengruppe,
)


class SeitenRendern(KatalogBestand):
    """Every page of the catalog renders, and what all of them share."""

    def test_die_hilfe_erklaert_nur_was_die_seite_hat(self):
        """A help section for a button or box the page lacks is left out (until 10/2026)."""
        kein = Warenfamilie.nicht_zaehlbar()
        familie = Warenfamilie.objects.create(name="Warenfamilie R")
        abschnitt = "<h3>Neue Unterfamilie</h3>"
        self.assertNotContains(self.client.get(kein.get_absolute_url()), abschnitt, html=True)
        self.assertContains(self.client.get(familie.get_absolute_url()), abschnitt, html=True)
        # Counted in pieces, not weighed: neither scale nor containers.
        seite = self.client.get(self.zaehl.get_absolute_url())
        self.assertNotContains(seite, "<h3>Wiegen</h3>", html=True)
        seite = self.client.get(self.grund.get_absolute_url())
        self.assertNotContains(seite, "<h3>Behälter beim Wiegen</h3>", html=True)
        # Deleting a type asks for a successor, and its help says what follows.
        art = monatsinventur()
        seite = self.client.get(reverse("inventurart_delete", args=[art.pk]))
        self.assertContains(seite, "<h3>Eine Inventurart löschen</h3>", html=True)

    def test_die_ean_verspricht_kein_scannen(self):
        """There is no scanning in the app, and it does not get the EAN (until 10/2026).

        The text stands on the model, so the administration says the same.
        """
        for adresse in (
            reverse("hausartikel_edit", args=[self.grund.pk]),
            reverse("admin:katalog_hausartikel_change", args=[self.grund.pk]),
        ):
            with self.subTest(adresse=adresse):
                seite = self.client.get(adresse)
                self.assertContains(
                    seite, "Die Suche in den Listen findet den Artikel auch darüber."
                )
                self.assertNotContains(seite, "Scannen")

    def anzahl_im_kopf(self, adresse) -> str:
        """The count next to the heading of a list."""
        html = self.client.get(adresse).content.decode()
        treffer = re.search(r'data-ersetzen="anzahl">\s*([^<]*?)\s*</span>', html)
        assert treffer is not None
        return re.sub(r"\s+", " ", treffer.group(1))

    def test_die_koepfe_zaehlen_was_die_liste_zeigt(self):
        """Products as products, prepared items as prepared items, in both languages.

        Until 10/2026 the product list counted "Artikel", and English read "73
        article(s)", "1 Article" and "7 item(s)".
        """
        waren = reverse("ware_list")
        artikel = reverse("hausartikel_list", args=[self.haus.pk])
        rezepturartikel = reverse("rezepturartikel_list")
        self.assertRegex(self.anzahl_im_kopf(waren), r"^\d+ Waren$")
        self.assertEqual(self.anzahl_im_kopf(artikel), "1 Artikel")
        self.assertEqual(self.anzahl_im_kopf(rezepturartikel), "1 Artikel")
        self.user.sprache = "en"
        self.user.save(update_fields=["sprache"])
        self.assertRegex(self.anzahl_im_kopf(waren), r"^\d+ products$")
        self.assertEqual(self.anzahl_im_kopf(artikel), "1 article")
        self.assertEqual(self.anzahl_im_kopf(rezepturartikel), "1 prepared item")

    def test_alle_seiten(self):
        adressen = [
            reverse("haus_list"),
            reverse("haus_add"),
            reverse("haus_detail", args=[self.haus.pk]),
            reverse("haus_edit", args=[self.haus.pk]),
            reverse("haus_delete", args=[self.haus.pk]),
            reverse("ort_detail", args=[self.ort.pk]),
            reverse("ort_edit", args=[self.ort.pk]),
            reverse("ort_delete", args=[self.ort.pk]),
            reverse("ware_list"),
            reverse("ware_list") + f"?q=artikel+c&haus={self.haus.pk}&sortierung=einheit",
            reverse("ware_add"),
            reverse("ware_detail", args=[self.sammel.pk]),
            reverse("ware_edit", args=[self.sammel.pk]),
            reverse("ware_delete", args=[self.sammel.pk]),
            reverse("ware_merge", args=[self.sammel.pk]),
            reverse("hausartikel_list", args=[self.haus.pk]),
            reverse("hausartikel_list", args=[self.haus.pk]) + "?q=artikel+c&sortierung=geaendert",
            reverse("hausartikel_add", args=[self.haus.pk]),
            reverse("hausartikel_detail", args=[self.grund.pk]),
            reverse("hausartikel_edit", args=[self.grund.pk]),
            reverse("hausartikel_delete", args=[self.grund.pk]),
            reverse("hausartikel_import", args=[self.haus.pk]),
            reverse("warengruppe_list"),
            reverse("warengruppe_add"),
            reverse("warengruppe_detail", args=[self.gruppe.pk]),
            reverse("warengruppe_edit", args=[self.gruppe.pk]),
            reverse("warengruppe_delete", args=[self.gruppe.pk]),
            reverse("rezepturartikel_list"),
            reverse("rezepturartikel_add"),
            reverse("rezepturartikel_detail", args=[self.zaehl.pk]),
            reverse("rezepturartikel_edit", args=[self.zaehl.pk]),
            reverse("rezepturartikel_delete", args=[self.zaehl.pk]),
            reverse("zaehlliste", args=[self.ort.pk]),
        ]
        for adresse in adressen:
            with self.subTest(adresse=adresse):
                self.assertEqual(self.client.get(adresse).status_code, 200)

    def test_langer_warengruppenname_wird_im_kopf_gekuerzt(self):
        """A long name pushed the button row below the title.

        Only the display is shortened. The full name stays readable in the tooltip.
        """
        gruppe = Warengruppe.objects.create(
            name="Beispielwarengruppe mit einem sehr langen Namen samt Zusatz"
        )
        antwort = self.client.get(reverse("warengruppe_detail", args=[gruppe.pk]))
        self.assertContains(antwort, '<div class="kopf-titel">')
        self.assertContains(
            antwort,
            f'<span class="text-truncate" title="{gruppe.name}">{gruppe.name}</span>',
            html=True,
        )


class Blaettern(AngemeldeteSeiten):
    """Page navigation above and below the list, with direct jump."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        einheit = Basiseinheit.objects.get(dimension=Dimension.STUECK)
        for nummer in range(60):
            Ware.objects.create(name=f"Ware {nummer:03d}", basiseinheit=einheit)

    def test_navigation_steht_zweimal_auf_der_seite(self):
        antwort = self.client.get(reverse("ware_list"))
        self.assertContains(antwort, 'id="seite-oben"')
        self.assertContains(antwort, 'id="seite-unten"')

    def test_sprung_auf_eine_seite(self):
        antwort = self.client.get(reverse("ware_list"), {"page": "2"})
        self.assertEqual(antwort.context["page_obj"].number, 2)

    def test_sprung_behaelt_die_filter(self):
        """The active filters ride along as hidden fields in the jump form."""
        antwort = self.client.get(reverse("ware_list"), {"q": "Ware", "page": "2"})
        self.assertContains(antwort, '<input type="hidden" name="q" value="Ware">', html=True)
        self.assertNotContains(antwort, '<input type="hidden" name="page"', html=False)

    def test_ohne_zweite_seite_keine_navigation(self):
        Ware.objects.all().delete()
        antwort = self.client.get(reverse("ware_list"))
        self.assertNotContains(antwort, 'id="seite-oben"')


class Herkunftspfad(AngemeldeteSeiten):
    """The breadcrumb bar knows the way one came by."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = Haus.objects.create(name="Kino Ost")
        cls.ort = Ort.objects.create(name="Theke Nord", bereich=bereich(cls.haus))
        cls.gruppe = Warengruppe.objects.create(name="Warengruppe B")
        cls.stueck = Basiseinheit.objects.get(dimension=Dimension.STUECK)
        cls.sammel = Ware.objects.create(name="Posten B", basiseinheit=cls.stueck)
        cls.artikel = Hausartikel.objects.create(
            haus=cls.haus,
            ware=cls.sammel,
            warengruppe=cls.gruppe,
            artikelnummer="901001",
            name="Posten B groß",
        )

    def pfad(self, adresse, **parameter):
        antwort = self.client.get(adresse, parameter)
        return [(station.titel, str(station.url)) for station in antwort.context["pfad"]]

    def test_ohne_herkunft_der_standardweg(self):
        self.assertEqual(
            self.pfad(self.artikel.get_absolute_url()),
            [("Häuser", reverse("haus_list")), ("Kino Ost", self.haus.get_absolute_url())],
        )

    def test_ueber_die_warengruppe_gekommen(self):
        self.assertEqual(
            self.pfad(self.artikel.get_absolute_url(), von=f"warengruppe:{self.gruppe.pk}"),
            [
                ("Warengruppen", reverse("warengruppe_list")),
                ("Warengruppe B", self.gruppe.get_absolute_url()),
            ],
        )

    def test_ueber_den_ware_gekommen(self):
        self.assertEqual(
            self.pfad(self.artikel.get_absolute_url(), von=f"ware:{self.sammel.pk}"),
            [
                ("Waren", reverse("ware_list")),
                ("Posten B", self.sammel.get_absolute_url()),
            ],
        )

    def test_ueber_einen_ort_gekommen(self):
        self.assertEqual(
            self.pfad(self.artikel.get_absolute_url(), von=f"ort:{self.ort.pk}"),
            [
                ("Häuser", reverse("haus_list")),
                ("Kino Ost", self.haus.get_absolute_url()),
                (self.ort.bereich.name, self.ort.bereich.get_absolute_url()),
                ("Theke Nord", self.ort.get_absolute_url()),
            ],
        )

    def test_ortsseite_und_zaehlliste_zeigen_ihren_weg(self):
        """Both built their bar by hand and dropped the way one came by (until 10/2026)."""
        bereich = self.ort.bereich
        zum_ort = [
            ("Häuser", reverse("haus_list")),
            ("Kino Ost", self.haus.get_absolute_url()),
            (bereich.name, bereich.get_absolute_url()),
        ]
        zaehlliste = reverse("zaehlliste", args=[self.ort.pk])
        self.assertEqual(self.pfad(self.ort.get_absolute_url()), zum_ort)
        self.assertEqual(
            self.pfad(zaehlliste), [*zum_ort, ("Theke Nord", self.ort.get_absolute_url())]
        )
        for adresse in (self.ort.get_absolute_url(), zaehlliste):
            with self.subTest(adresse=adresse):
                antwort = self.client.get(adresse, {"von": f"hausartikel:{self.artikel.pk}"})
                self.assertTemplateUsed(antwort, "components/breadcrumbs.html")
                self.assertContains(
                    antwort,
                    f'<a href="{self.artikel.get_absolute_url()}">Posten B groß</a>',
                    html=True,
                )

    def test_ueber_die_hausartikelliste_gekommen(self):
        self.assertEqual(
            self.pfad(self.artikel.get_absolute_url(), von=f"haus_artikel:{self.haus.pk}")[-1],
            ("Hausartikel", reverse("hausartikel_list", args=[self.haus.pk])),
        )

    def test_ware_kennt_die_herkunft_auch(self):
        self.assertEqual(
            self.pfad(self.sammel.get_absolute_url(), von=f"warengruppe:{self.gruppe.pk}")[-1],
            ("Warengruppe B", self.gruppe.get_absolute_url()),
        )

    def test_unsinnige_herkunft_faellt_auf_den_standardweg_zurueck(self):
        standard = self.pfad(self.artikel.get_absolute_url())
        for unsinn in ("kaputt", "warengruppe:99999", "warengruppe:abc", "../../etc"):
            with self.subTest(von=unsinn):
                self.assertEqual(self.pfad(self.artikel.get_absolute_url(), von=unsinn), standard)

    def test_ganze_kette_wird_aufgeloest(self):
        """Only the first link brings its list, the following ones only themselves."""
        self.assertEqual(
            self.pfad(
                self.sammel.get_absolute_url(),
                von=f"warengruppe:{self.gruppe.pk},hausartikel:{self.artikel.pk}",
            ),
            [
                ("Warengruppen", reverse("warengruppe_list")),
                ("Warengruppe B", self.gruppe.get_absolute_url()),
                ("Posten B groß", self.artikel.get_absolute_url()),
            ],
        )

    def test_seite_reicht_ihre_eigene_station_weiter(self):
        antwort = self.client.get(
            self.artikel.get_absolute_url(), {"von": f"warengruppe:{self.gruppe.pk}"}
        )
        self.assertEqual(
            antwort.context["herkunft"],
            f"warengruppe:{self.gruppe.pk},hausartikel:{self.artikel.pk}",
        )

    def test_hin_und_zurueck_verlaengert_die_kette_nicht(self):
        """Whoever jumps between two pages should find their way back to the starting point."""
        antwort = self.client.get(
            self.gruppe.get_absolute_url(),
            {"von": f"warengruppe:{self.gruppe.pk},hausartikel:{self.artikel.pk}"},
        )
        self.assertEqual(antwort.context["herkunft"], f"warengruppe:{self.gruppe.pk}")

    def test_kette_ist_in_der_laenge_begrenzt(self):
        lang = ",".join(f"warengruppe:{self.gruppe.pk}" for _ in range(20))
        antwort = self.client.get(self.artikel.get_absolute_url(), {"von": lang})
        self.assertLessEqual(len(antwort.context["herkunft"].split(",")), 6)

    def test_kaputte_glieder_fallen_aus_der_kette(self):
        antwort = self.client.get(
            self.artikel.get_absolute_url(),
            {"von": f"kaputt:1,warengruppe:{self.gruppe.pk},haus:abc"},
        )
        self.assertEqual(
            [station.titel for station in antwort.context["pfad"]],
            ["Warengruppen", "Warengruppe B"],
        )

    def test_bearbeiten_und_loeschen_bekommen_den_weg_von_der_view(self):
        """The skeletons put the record and the step behind what the view hands in."""
        haus = [("Häuser", reverse("haus_list")), ("Kino Ost", self.haus.get_absolute_url())]
        liste = ("Hausartikel", reverse("hausartikel_list", args=[self.haus.pk]))
        for adresse, erwartet in (
            (reverse("hausartikel_edit", args=[self.artikel.pk]), [*haus, liste]),
            (reverse("hausartikel_add", args=[self.haus.pk]), [*haus, liste]),
            (reverse("hausartikel_delete", args=[self.artikel.pk]), haus),
            (reverse("ware_edit", args=[self.sammel.pk]), [("Waren", reverse("ware_list"))]),
        ):
            with self.subTest(adresse=adresse):
                self.assertEqual(self.pfad(adresse), erwartet)

    def test_zusammenfuehren_vom_hausartikel_beginnt_bei_den_haeusern(self):
        """Like every other way below a house. Until 12/2026 'Häuser' was missing here."""
        self.assertEqual(
            self.pfad(reverse("hausartikel_zusammenfuehren", args=[self.artikel.pk])),
            [
                ("Häuser", reverse("haus_list")),
                ("Kino Ost", self.haus.get_absolute_url()),
                ("Posten B groß", self.artikel.get_absolute_url()),
            ],
        )

    def test_neue_unterfamilie_zeigt_den_weg_zur_oberfamilie(self):
        oben = Warenfamilie.objects.create(name="Warenfamilie R")
        unten = Warenfamilie.objects.create(name="Warenfamilie S", uebergeordnet=oben)
        self.assertEqual(
            self.pfad(reverse("warenfamilie_add"), unter=unten.pk),
            [
                ("Warenfamilien", reverse("warenfamilie_list")),
                (str(oben.anzeigename), oben.get_absolute_url()),
                (str(unten.anzeigename), unten.get_absolute_url()),
            ],
        )

    def test_die_leiste_wird_auch_gerendert(self):
        antwort = self.client.get(
            self.artikel.get_absolute_url(), {"von": f"warengruppe:{self.gruppe.pk}"}
        )
        self.assertContains(antwort, reverse("warengruppe_list"))
        self.assertContains(antwort, "Warengruppe B")


class KnoepfeInDenListen(AngemeldeteSeiten):
    """Switch scope and active state directly from the row.

    The button sends the address of its list along as 'weiter', including
    filters and page number. Without that a pass through two hundred articles
    would be impossible, because every click would throw one back to page one.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = Haus.objects.create(name="Kino Süd2")
        cls.stueck = Basiseinheit.objects.get(dimension=Dimension.STUECK)
        cls.gruppe = Warengruppe.objects.create(name="Warengruppe I")
        cls.cola = Ware.objects.create(name="Artikel C 0,33", basiseinheit=cls.stueck)
        cls.artikel = Hausartikel.objects.create(
            haus=cls.haus,
            ware=cls.cola,
            warengruppe=cls.gruppe,
            artikelnummer="910001",
            name="Artikel C 0,33",
        )

    # -- What the list delivers ---------------------------------------------

    def test_liste_zeigt_die_knoepfe_mit_ruecksprung(self):
        adresse = reverse("ware_list") + "?q=artikel+c"
        antwort = self.client.get(adresse)
        self.assertContains(antwort, reverse("ware_inventurart", args=[self.cola.pk]))
        self.assertContains(antwort, reverse("ware_status", args=[self.cola.pk]))
        self.assertContains(antwort, f'name="weiter" value="{adresse}"'.replace("&", "&amp;"))

    def test_die_gesetzte_art_ist_abgeschaltet(self):
        """A click on the already set type would be a submit without effect."""
        jahr = jahresinventur()
        html = self.client.get(reverse("ware_list")).content.decode()
        knoepfe = {
            treffer.group(1): "disabled" in treffer.group(0)
            for treffer in re.finditer(
                r"<button[^>]*?name=\"inventurart\" value=\"(\d+)\"[^>]*>", html
            )
        }
        self.assertTrue(knoepfe[str(monatsinventur().pk)], "gesetzte Art muss abgeschaltet sein")
        self.assertFalse(knoepfe[str(jahr.pk)], "die andere Art muss anklickbar bleiben")

    def test_hausartikelliste_filtert_nach_status(self):
        """To reactivate one first has to show the inactive and discontinued ones."""
        liste = reverse("hausartikel_list", args=[self.haus.pk])
        ziel = reverse("hausartikel_status", args=[self.artikel.pk])
        self.assertContains(self.client.get(liste), ziel)
        self.artikel.deaktivieren()
        # "Carried" is the default: inactive belongs to it, active does not.
        self.assertContains(self.client.get(liste), ziel)
        self.assertNotContains(self.client.get(liste, {"status": "aktiv"}), ziel)
        self.assertContains(self.client.get(liste, {"status": "inaktiv"}), ziel)
        self.artikel.einstellen()
        self.assertNotContains(self.client.get(liste, {"status": "inaktiv"}), ziel)
        self.assertNotContains(self.client.get(liste), ziel)
        self.assertContains(self.client.get(liste, {"status": "eingestellt"}), ziel)
        self.assertContains(self.client.get(liste, {"status": "alle"}), ziel)

    def test_ignorierte_stehen_in_keiner_liste(self):
        self.artikel.ignorieren()
        ziel = reverse("hausartikel_detail", args=[self.artikel.pk])
        for adresse, daten in (
            (reverse("hausartikel_list", args=[self.haus.pk]), {"status": "alle"}),
            (reverse("warengruppe_detail", args=[self.gruppe.pk]), {}),
            (reverse("haus_detail", args=[self.haus.pk]), {}),
        ):
            with self.subTest(adresse=adresse):
                self.assertNotContains(self.client.get(adresse, daten), ziel)
        # The group has only ignored ones left. It does not even stand there.
        self.assertNotContains(
            self.client.get(reverse("warengruppe_list")), self.gruppe.get_absolute_url()
        )
        # The product is in the product list only if "Not countable" is chosen.
        liste = reverse("ware_list")
        kein = Warenfamilie.nicht_zaehlbar()
        self.assertNotIn(self.cola, self.client.get(liste).context["ware"])
        self.assertIn(self.cola, self.client.get(liste, {"familie": [kein.pk]}).context["ware"])
        # And on the family's page including the product.
        self.assertContains(self.client.get(kein.get_absolute_url()), self.cola.get_absolute_url())
        self.assertContains(self.client.get(self.cola.get_absolute_url()), ziel)

    # -- What the buttons cause ---------------------------------------------

    def test_art_je_ware_umstellen(self):
        liste = reverse("ware_list") + "?q=artikel+c&seite=1"
        antwort = self.client.post(
            reverse("ware_inventurart", args=[self.cola.pk]),
            {"inventurart": jahresinventur().pk, "weiter": liste},
        )
        self.assertRedirects(antwort, liste)
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.inventurart, jahresinventur())

    def test_unbekannte_art_aendert_nichts(self):
        antwort = self.client.post(
            reverse("ware_inventurart", args=[self.cola.pk]), {"inventurart": "0"}
        )
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.inventurart, monatsinventur())
        self.assertRedirects(antwort, self.cola.get_absolute_url())

    def test_ware_aus_der_liste_inaktiv_und_eingestellt(self):
        liste = reverse("ware_list") + "?q=artikel+c"
        ziel = reverse("ware_status", args=[self.cola.pk])
        for status in (Artikelstatus.INAKTIV, Artikelstatus.EINGESTELLT, Artikelstatus.AKTIV):
            with self.subTest(status=status):
                antwort = self.client.post(ziel, {"status": status, "weiter": liste})
                self.assertRedirects(antwort, liste)
                self.artikel.refresh_from_db()
                self.assertEqual(self.artikel.status, status)

    def test_ware_ignorieren_und_wieder_aufnehmen(self):
        ziel = reverse("ware_status", args=[self.cola.pk])
        self.client.post(ziel, {"status": Artikelstatus.IGNORIERT})
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.IGNORIERT)
        self.client.post(ziel, {"status": "WIEDER_AUFNEHMEN"})
        self.artikel.refresh_from_db()
        self.cola.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.AKTIV)
        self.assertIsNone(self.cola.warenfamilie)

    def test_wieder_aufnehmen_laesst_einer_ware_mit_familie_die_familie(self):
        """A stale page sends the button again. Until 10/2026 the family vanished silently."""
        familie = Warenfamilie.objects.create(name="Warenfamilie F")
        self.cola.warenfamilie = familie
        self.cola.save()

        antwort = self.client.post(
            reverse("ware_status", args=[self.cola.pk]), {"status": "WIEDER_AUFNEHMEN"}, follow=True
        )

        self.assertContains(antwort, "liegt nicht in „Nicht zählbar“")
        self.cola.refresh_from_db()
        self.assertEqual(self.cola.warenfamilie, familie)

    def test_hausartikel_aus_der_liste_umschalten(self):
        liste = reverse("hausartikel_list", args=[self.haus.pk]) + "?q=artikel+c"
        ziel = reverse("hausartikel_status", args=[self.artikel.pk])
        for status in (Artikelstatus.INAKTIV, Artikelstatus.EINGESTELLT, Artikelstatus.AKTIV):
            with self.subTest(status=status):
                antwort = self.client.post(ziel, {"status": status, "weiter": liste})
                self.assertRedirects(antwort, liste)
                self.artikel.refresh_from_db()
                self.assertEqual(self.artikel.status, status)

    def test_blockiertes_aktivieren_kehrt_trotzdem_zur_liste_zurueck(self):
        """The number has been reassigned in the meantime. The message must not lead nowhere."""
        liste = reverse("hausartikel_list", args=[self.haus.pk])
        self.artikel.einstellen()
        Hausartikel.objects.create(
            haus=self.haus,
            ware=Ware.objects.create(name="Artikel C neu", basiseinheit=self.stueck),
            warengruppe=self.gruppe,
            artikelnummer="910001",
            name="Artikel C 0,33 neu",
        )
        antwort = self.client.post(
            reverse("hausartikel_status", args=[self.artikel.pk]),
            {"status": Artikelstatus.AKTIV, "weiter": liste},
        )
        self.assertRedirects(antwort, liste)
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.EINGESTELLT)

    def test_warengruppe_aus_der_liste_umstellen(self):
        liste = reverse("warengruppe_list")
        antwort = self.client.post(
            reverse("warengruppe_inventurart", args=[self.gruppe.pk]),
            {"inventurart": jahresinventur().pk, "weiter": liste},
        )
        self.assertRedirects(antwort, liste)
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.inventurart, jahresinventur())

    # -- The way without a page reload --------------------------------------

    def test_liste_bietet_dem_skript_seine_angriffspunkte(self):
        """Without 'data-liste' and 'data-sofort' the script would fall back to the normal way."""
        html = self.client.get(reverse("ware_list")).content.decode()
        self.assertIn("data-liste>", html)
        self.assertIn("data-sofort", html)
        self.assertIn("data-meldungen", html)

    def test_aktion_liefert_die_frische_liste_zurueck(self):
        """What 'fetch' gets: the redirect leads to the fully rendered list.

        The script relies on that: it renders nothing itself but takes over list
        area and messages from this response. If this chain breaks, one would
        have two truths about what a row looks like.
        """
        liste = reverse("ware_list")
        jahr = jahresinventur()
        antwort = self.client.post(
            reverse("ware_inventurart", args=[self.cola.pk]),
            {"inventurart": jahr.pk, "weiter": liste},
            headers={"x-requested-with": "fetch"},
            follow=True,
        )
        self.assertEqual(antwort.redirect_chain, [(liste, 302)])
        html = antwort.content.decode()
        self.assertIn("data-liste>", html)
        self.assertIn("zählt jetzt in „Jahresinventur“", html)
        self.assertRegex(html, rf'name="inventurart" value="{jahr.pk}"[^>]*disabled')


class LiveFilter(AngemeldeteSeiten):
    """The filters act at once, server-side it stays the same page.

    Checked here is only that the ingredients for that are in the template:
    the script swaps '[data-liste]' and the '[data-ersetzen]' places, and
    without JavaScript "Apply" has to keep working.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = Haus.objects.create(name="Kino Ost")
        cls.stueck = Basiseinheit.objects.get(dimension=Dimension.STUECK)
        Ware.objects.create(name="Artikel C", basiseinheit=cls.stueck)

    def test_zutaten_stehen_in_der_vorlage(self):
        antwort = self.client.get(reverse("ware_list"))
        for stueck in ("data-filter", "data-anwenden", "data-liste", 'data-ersetzen="anzahl"'):
            with self.subTest(stueck=stueck):
                self.assertContains(antwort, stueck)

    def test_anwenden_bleibt_der_weg_ohne_javascript(self):
        """The same address the script fetches, only as a whole page."""
        antwort = self.client.get(reverse("ware_list"), {"q": "artikel c"})
        self.assertEqual([ware.name for ware in antwort.context["ware"]], ["Artikel C"])
        self.assertContains(antwort, "data-liste")


class SortierenUeberSpaltenkoepfe(AngemeldeteSeiten):
    """A click on the header sorts ascending, a second one descending.

    Behind it there is always the secondary key of the list: for house
    articles the number, otherwise the name.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = Haus.objects.create(name="Sortierhaus")
        stueck = Basiseinheit.objects.get(dimension=Dimension.STUECK)
        cls.getraenke = Warengruppe.objects.create(name="Warengruppe G")
        cls.suesses = Warengruppe.objects.create(name="Warengruppe T")
        cls.limo = Warenfamilie.objects.create(name="Warenfamilie M", leiteinheit=stueck)
        for nummer, name, gruppe, familie in (
            ("101003", "Artikel C", cls.getraenke, cls.limo),
            ("101001", "Ware S", cls.suesses, None),
            ("101002", "Artikel F", cls.getraenke, cls.limo),
        ):
            ware = Ware.objects.create(name=name, basiseinheit=stueck, warenfamilie=familie)
            Hausartikel.objects.create(
                haus=cls.haus,
                ware=ware,
                warengruppe=gruppe,
                artikelnummer=nummer,
                name=name,
            )
        cls.hausartikel = reverse("hausartikel_list", args=[cls.haus.pk])

    def nummern(self, **parameter):
        antwort = self.client.get(self.hausartikel, parameter)
        return [artikel.artikelnummer for artikel in antwort.context["hausartikel"]]

    def test_vorgabe_ist_die_nummer(self):
        self.assertEqual(self.nummern(), ["101001", "101002", "101003"])

    def test_absteigend_mit_minus(self):
        self.assertEqual(self.nummern(sortierung="-nummer"), ["101003", "101002", "101001"])

    def test_zweitschluessel_bleibt_aufsteigend(self):
        """Descending by product group, within the group still by number."""
        self.assertEqual(self.nummern(sortierung="-warengruppe"), ["101001", "101002", "101003"])

    def eigene(self, *waren):
        """Own articles without a number, as a workshop carries them."""
        stueck = Basiseinheit.objects.get(dimension=Dimension.STUECK)
        for name in waren:
            Hausartikel.objects.create(
                haus=self.haus,
                ware=Ware.objects.create(name=name, basiseinheit=stueck),
                warengruppe=self.getraenke,
                quelle=QUELLE_EIGEN,
                artikelnummer="",
                name=name,
            )

    def namen(self, **parameter):
        antwort = self.client.get(self.hausartikel, parameter)
        return [
            artikel.artikelnummer or artikel.ware.name for artikel in antwort.context["hausartikel"]
        ]

    def test_eigene_artikel_ohne_nummer_kommen_in_beiden_richtungen_zuletzt(self):
        """Among each other by their product (decided 2026-09-23). Until 10/2026 they came first."""
        self.eigene("Ware Y", "Ware X")
        self.assertEqual(self.namen(), ["101001", "101002", "101003", "Ware X", "Ware Y"])
        self.assertEqual(
            self.namen(sortierung="-nummer"), ["101003", "101002", "101001", "Ware Y", "Ware X"]
        )

    def test_auch_als_zweitschluessel_zuletzt(self):
        """Within a product group the own ones follow the numbered ones."""
        self.eigene("Ware X")
        self.assertEqual(
            self.namen(sortierung="-warengruppe"), ["101001", "101002", "101003", "Ware X"]
        )
        antwort = self.client.get(self.hausartikel, {"gliederung": "warengruppe"})
        self.assertEqual(
            [
                artikel.artikelnummer or artikel.ware.name
                for artikel in antwort.context["gruppen"][0]["eintraege"]
            ],
            ["101002", "101003", "Ware X"],
        )

    def test_der_kopf_zeigt_den_naechsten_klick(self):
        antwort = self.client.get(self.hausartikel, {"sortierung": "name", "status": "alle"})
        self.assertContains(antwort, "sortierung=-name")
        # The active filter rides along in the link.
        self.assertContains(antwort, "status=alle")

    def test_sortierung_faehrt_im_filterformular_mit(self):
        """Otherwise it would drop out at the next filtering."""
        antwort = self.client.get(self.hausartikel, {"sortierung": "-name"})
        self.assertContains(antwort, 'name="sortierung" value="-name"')

    def test_nach_warengruppe_gegliedert_ohne_blaettern(self):
        antwort = self.client.get(self.hausartikel, {"gliederung": "warengruppe"})
        gruppen = antwort.context["gruppen"]
        self.assertEqual([gruppe["name"] for gruppe in gruppen], ["Warengruppe G", "Warengruppe T"])
        self.assertEqual(
            [artikel.artikelnummer for artikel in gruppen[0]["eintraege"]], ["101002", "101003"]
        )
        self.assertFalse(antwort.context["is_paginated"])

    def test_ware_nach_familie_ohne_familie_zuletzt(self):
        antwort = self.client.get(reverse("ware_list"), {"gliederung": "familie"})
        gruppen = antwort.context["gruppen"]
        self.assertEqual([g.name for g in gruppen], ["Warenfamilie M", "Ohne Warenfamilie"])
        self.assertEqual([w.name for w in gruppen[0].eintraege], ["Artikel C", "Artikel F"])

    def test_einfache_liste_nach_zaehlung(self):
        """The count is annotated. Sorting is only possible afterwards."""
        antwort = self.client.get(reverse("warengruppe_list"), {"sortierung": "-artikel"})
        self.assertEqual(
            [g.name for g in antwort.context["warengruppen"]], ["Warengruppe G", "Warengruppe T"]
        )

    def test_unbekannte_spalte_bricht_nichts(self):
        antwort = self.client.get(reverse("behaelter_list"), {"sortierung": "-gibtsnicht"})
        self.assertEqual(antwort.status_code, 200)


class WarengruppeInSeiten(AngemeldeteSeiten):
    """The products of a group come forty at a time. Until 10/2026 all at once."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = Haus.objects.create(name="Kino Ost")
        cls.gruppe = Warengruppe.objects.create(name="Warengruppe G")
        stueck = Basiseinheit.objects.get(dimension=Dimension.STUECK)
        for nummer in range(45):
            ware = Ware.objects.create(name=f"Ware {nummer:02d}", basiseinheit=stueck)
            Hausartikel.objects.create(
                haus=cls.haus,
                ware=ware,
                warengruppe=cls.gruppe,
                artikelnummer=f"101{nummer:03d}",
                name=ware.name,
            )

    def test_vierzig_je_seite_und_die_zahl_im_kopf_bleibt_die_ganze(self):
        antwort = self.client.get(reverse("warengruppe_detail", args=[self.gruppe.pk]))
        self.assertContains(antwort, "45 Waren · 45 Hausartikel")
        self.assertEqual(antwort.context["page_obj"].paginator.num_pages, 2)
        self.assertEqual(len(antwort.context["waren"]), 40)
        self.assertContains(antwort, "Seitennavigation oben")

        zweite = self.client.get(reverse("warengruppe_detail", args=[self.gruppe.pk]), {"page": 2})
        self.assertEqual(len(zweite.context["waren"]), 5)
        self.assertContains(zweite, "Ware 44")
        self.assertNotContains(zweite, "Ware 00")
