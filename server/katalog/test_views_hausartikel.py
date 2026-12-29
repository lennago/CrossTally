"""House articles through the pages: partial indexes, status, packs and locations on creation."""

import re
from decimal import Decimal

from django.urls import reverse
from django.utils.text import slugify

from django_project.testing import (
    AngemeldeteSeiten,
    KatalogBestand,
    bestand,
    einheit,
    gebinde_anlegen,
    hausartikel,
    jahresinventur,
    monatsinventur,
    skript,
    warengruppe,
)
from organisation.models import Bereich

from .models import (
    Artikelstatus,
    Behaelter,
    Erwartung,
    ErwartungGebinde,
    Hausartikel,
    Rezepturartikel,
    Rezepturkomponente,
    Ware,
    Warenfamilie,
    Warengruppe,
)


class FormsetZeilen(AngemeldeteSeiten):
    """Adding rows, removing them and duplicates in the selection."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.stueck = einheit()
        cls.cola = bestand.ware("Artikel C 1l", cls.stueck)
        cls.becher = bestand.ware("Becher 0,4", cls.stueck)
        cls.zaehl = Rezepturartikel.objects.create(name="Portion G", basiseinheit=cls.stueck)
        cls.komponente = Rezepturkomponente.objects.create(
            rezepturartikel=cls.zaehl, ware=cls.cola, menge_in_basiseinheit=Decimal("1")
        )

    def rezeptur(self, **zeilen):
        daten = {
            "name": self.zaehl.name,
            "basiseinheit": self.stueck.pk,
            "komponenten-TOTAL_FORMS": "2",
            "komponenten-INITIAL_FORMS": "1",
            "komponenten-MIN_NUM_FORMS": "0",
            "komponenten-MAX_NUM_FORMS": "1000",
            "komponenten-0-id": self.komponente.pk,
            "komponenten-0-ware": self.cola.pk,
            "komponenten-0-menge_in_basiseinheit": "1",
        }
        return daten | zeilen

    def test_entfernte_zeile_wird_geloescht(self):
        """The button ticks the delete box and empties the row."""
        antwort = self.client.post(
            reverse("rezepturartikel_edit", args=[self.zaehl.pk]),
            self.rezeptur(
                **{
                    "komponenten-0-ware": "",
                    "komponenten-0-menge_in_basiseinheit": "",
                    "komponenten-0-DELETE": "on",
                }
            ),
        )
        self.assertEqual(antwort.status_code, 302)
        self.assertFalse(self.zaehl.komponenten.exists())

    def test_leere_zusatzzeile_stoert_nicht(self):
        """A row added and removed right away is simply empty."""
        antwort = self.client.post(
            reverse("rezepturartikel_edit", args=[self.zaehl.pk]),
            self.rezeptur(
                **{
                    "komponenten-1-ware": "",
                    "komponenten-1-menge_in_basiseinheit": "",
                }
            ),
        )
        self.assertEqual(antwort.status_code, 302)
        self.assertEqual(self.zaehl.komponenten.count(), 1)

    def test_doppelter_ware_wird_abgewiesen(self):
        antwort = self.client.post(
            reverse("rezepturartikel_edit", args=[self.zaehl.pk]),
            self.rezeptur(
                **{
                    "komponenten-1-ware": self.cola.pk,
                    "komponenten-1-menge_in_basiseinheit": "2",
                }
            ),
        )
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "nur einmal in der Rezeptur")
        self.assertEqual(self.zaehl.komponenten.count(), 1)

    def test_zweiter_ware_geht(self):
        antwort = self.client.post(
            reverse("rezepturartikel_edit", args=[self.zaehl.pk]),
            self.rezeptur(
                **{
                    "komponenten-1-ware": self.becher.pk,
                    "komponenten-1-menge_in_basiseinheit": "1",
                }
            ),
        )
        self.assertEqual(antwort.status_code, 302)
        self.assertEqual(self.zaehl.komponenten.count(), 2)


class StatusUeberKnoepfe(AngemeldeteSeiten):
    """Deactivating and reactivating go through the detail pages, not through ticks."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = bestand.haus("Kino Ost2")
        cls.gruppe = warengruppe("Warengruppe G4")
        cls.stueck = einheit()
        cls.sammel = bestand.ware("Artikel C 0,25", cls.stueck)
        cls.artikel = hausartikel(
            cls.haus, cls.sammel, "601001", warengruppe=cls.gruppe, name="Artikel C klein"
        )
        cls.gebinde = gebinde_anlegen(cls.sammel, "Kasten", 24)

    def status(self, status, **weiter):
        return self.client.post(
            reverse("hausartikel_status", args=[self.artikel.pk]), {"status": status, **weiter}
        )

    def test_hausartikel_inaktiv_setzen(self):
        antwort = self.status(Artikelstatus.INAKTIV)
        self.assertRedirects(antwort, self.artikel.get_absolute_url())
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.INAKTIV)
        self.assertIsNotNone(self.artikel.gueltig_bis)

    def test_hausartikel_einstellen_und_wieder_aktivieren(self):
        """Discontinued is not final. A slip can be taken back."""
        self.status(Artikelstatus.EINGESTELLT)
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.EINGESTELLT)
        self.status(Artikelstatus.AKTIV)
        self.artikel.refresh_from_db()
        self.assertTrue(self.artikel.aktiv)
        self.assertIsNone(self.artikel.gueltig_bis)

    def test_das_menue_traegt_eine_nummer_fuer_den_fokus(self):
        """The chosen value is hidden again afterwards. The script moves the focus to the menu."""
        html = self.client.get(self.artikel.get_absolute_url()).content.decode()
        kennung = slugify(reverse("hausartikel_status", args=[self.artikel.pk]))
        self.assertEqual(html.count(f'id="{kennung}"'), 1)
        self.assertIn(f'aria-labelledby="{kennung}"', html)

    def test_reaktivieren_scheitert_am_nachfolger(self):
        """The number has been reassigned in the meantime. The partial index would not allow it."""
        self.artikel.einstellen()
        nachfolger = hausartikel(
            self.haus,
            bestand.ware("Artikel F 0,25", self.stueck),
            "601001",
            warengruppe=self.gruppe,
            name="Artikel F klein",
        )
        antwort = self.client.post(
            reverse("hausartikel_status", args=[self.artikel.pk]),
            {"status": Artikelstatus.INAKTIV},
            follow=True,
        )
        self.assertContains(antwort, "führt schon 601001 „Artikel F klein“")
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.EINGESTELLT)
        self.assertTrue(Hausartikel.objects.get(pk=nachfolger.pk).aktiv)

    def test_nicht_zaehlbar_aus_der_zeile(self):
        self.status(Artikelstatus.IGNORIERT)
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.ware.warenfamilie, Warenfamilie.nicht_zaehlbar())
        self.assertEqual(self.artikel.status, Artikelstatus.IGNORIERT)

    def test_unbekannter_status_aendert_nichts(self):
        self.status("WEG")
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.AKTIV)

    def test_eingestellten_artikel_bearbeiten_kollidiert_nicht(self):
        """A discontinued row may carry the number of its successor."""
        self.artikel.einstellen()
        hausartikel(
            self.haus,
            bestand.ware("Artikel S 0,25", self.stueck),
            "601001",
            warengruppe=self.gruppe,
            name="Artikel S klein",
        )
        antwort = self.client.post(
            reverse("hausartikel_edit", args=[self.artikel.pk]),
            {
                "artikelnummer": "601001",
                "name": "Artikel C klein, korrigiert",
                "ware": self.sammel.pk,
                "neuer_ware": "",
                "basiseinheit": "",
                "inventurart": monatsinventur().pk,
                "warengruppe": self.gruppe.pk,
                "neue_warengruppe": "",
                "ean": "",
                "gebinde-TOTAL_FORMS": "1",
                "gebinde-INITIAL_FORMS": "0",
                "gebinde-MIN_NUM_FORMS": "0",
                "gebinde-MAX_NUM_FORMS": "1000",
            },
        )
        self.assertEqual(antwort.status_code, 302)
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.name, "Artikel C klein, korrigiert")
        self.assertEqual(self.artikel.status, Artikelstatus.EINGESTELLT)

    def bearbeiten(self, **abweichend):
        daten = {
            "artikelnummer": self.artikel.artikelnummer,
            "name": self.artikel.name,
            "ware": self.sammel.pk,
            "neuer_ware": "",
            "basiseinheit": "",
            "inventurart": monatsinventur().pk,
            "warengruppe": self.gruppe.pk,
            "neue_warengruppe": "",
            "ean": "",
            "gebinde-TOTAL_FORMS": "0",
            "gebinde-INITIAL_FORMS": "0",
            "gebinde-MIN_NUM_FORMS": "0",
            "gebinde-MAX_NUM_FORMS": "1000",
        }
        return self.client.post(
            reverse("hausartikel_edit", args=[self.artikel.pk]), daten | abweichend
        )

    def test_nicht_zaehlbar_ueber_das_formular_und_zurueck(self):
        pfand = bestand.ware("Artikel P", self.stueck, warenfamilie=Warenfamilie.nicht_zaehlbar())
        antwort = self.bearbeiten(ware=pfand.pk)
        self.assertEqual(antwort.status_code, 302)
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.IGNORIERT)

        self.assertEqual(self.bearbeiten().status_code, 302)
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.AKTIV)

    def test_zurueckholen_scheitert_am_belegten_platz(self):
        """Taken up again means active, and that only works if the product is free."""
        self.artikel.ignorieren()
        fassbrause = bestand.ware("Artikel F 0,25", self.stueck)
        hausartikel(
            self.haus, fassbrause, "601002", warengruppe=self.gruppe, name="Artikel F klein"
        )
        antwort = self.bearbeiten(ware=fassbrause.pk)
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "führt „Artikel F 0,25“ bereits")
        self.artikel.refresh_from_db()
        self.assertEqual(self.artikel.status, Artikelstatus.IGNORIERT)

    def test_detailseite_eines_ignorierten_fuehrt_nicht_ins_leere(self):
        """No status buttons and no way to packs of a product that is none."""
        self.artikel.ignorieren()
        antwort = self.client.get(self.artikel.get_absolute_url())
        self.assertNotContains(antwort, reverse("hausartikel_status", args=[self.artikel.pk]))
        self.assertNotContains(antwort, reverse("ware_edit", args=[self.sammel.pk]))

    def test_familie_nicht_zaehlbar_laesst_sich_nicht_loeschen(self):
        kein = Warenfamilie.nicht_zaehlbar()
        adresse = reverse("warenfamilie_delete", args=[kein.pk])
        self.assertEqual(self.client.get(adresse).status_code, 404)
        self.assertEqual(self.client.post(adresse).status_code, 404)
        self.assertTrue(Warenfamilie.objects.filter(pk=kein.pk).exists())
        self.assertNotContains(self.client.get(kein.get_absolute_url()), adresse)

    def test_gebinde_umschalten(self):
        adresse = reverse("gebinde_umschalten", args=[self.gebinde.pk])
        antwort = self.client.post(adresse, {"aktiv": "0"})
        self.assertRedirects(antwort, self.sammel.get_absolute_url())
        self.gebinde.refresh_from_db()
        self.assertFalse(self.gebinde.aktiv)

        self.client.post(adresse, {"aktiv": "1"})
        self.gebinde.refresh_from_db()
        self.assertTrue(self.gebinde.aktiv)

    def test_ein_veralteter_klick_schaltet_nicht_zurueck(self):
        """Sent twice, from a stale tab: the pack stays inactive, and the message says so.

        Until 10/2026 the second click switched the pack on again.
        """
        adresse = reverse("gebinde_umschalten", args=[self.gebinde.pk])
        self.client.post(adresse, {"aktiv": "0"})

        antwort = self.client.post(adresse, {"aktiv": "0"}, follow=True)

        self.gebinde.refresh_from_db()
        self.assertFalse(self.gebinde.aktiv)
        self.assertContains(antwort, "ist schon inaktiv")

    def test_ohne_gewuenschten_zustand_aendert_sich_nichts(self):
        self.client.post(reverse("gebinde_umschalten", args=[self.gebinde.pk]))
        self.gebinde.refresh_from_db()
        self.assertTrue(self.gebinde.aktiv)

    def test_der_knopf_nennt_den_gewuenschten_zustand(self):
        seite = self.client.get(self.sammel.get_absolute_url()).content.decode()
        adresse = reverse("gebinde_umschalten", args=[self.gebinde.pk])
        # The state that applies is no choice, the other one is.
        self.assertRegex(
            seite, rf'name="aktiv" value="1"[^>]*formaction="{adresse}"\s+disabled aria-current'
        )
        self.assertRegex(seite, rf'name="aktiv" value="0"[^>]*formaction="{adresse}"\s+>')

    def test_gebinde_wird_beim_anlegen_aktiv(self):
        daten = {
            "name": "Artikel W 0,25",
            "basiseinheit": self.stueck.pk,
            "inventurart": monatsinventur().pk,
            "gebinde-TOTAL_FORMS": "1",
            "gebinde-INITIAL_FORMS": "0",
            "gebinde-MIN_NUM_FORMS": "0",
            "gebinde-MAX_NUM_FORMS": "1000",
            "gebinde-0-name": "Kasten",
            "gebinde-0-faktor_in_basiseinheit": "12",
        }
        self.client.post(reverse("ware_add"), daten)
        self.assertTrue(Ware.objects.get(name="Artikel W 0,25").gebinde.get().aktiv)


class WarengruppeBeimAnlegen(AngemeldeteSeiten):
    """The product group can be created along with the house article."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = bestand.haus("Kino West2")
        cls.gruppe = warengruppe("Warengruppe G5")
        cls.stueck = einheit()

    def daten(self, **abweichend):
        basis = {
            "artikelnummer": "101700",
            "name": "Ware P süß",
            "ware": "",
            "neuer_ware": "",
            "basiseinheit": self.stueck.pk,
            "inventurart": monatsinventur().pk,
            "warengruppe": "",
            "neue_warengruppe": "",
            "ean": "",
            "gebinde-TOTAL_FORMS": "1",
            "gebinde-INITIAL_FORMS": "0",
            "gebinde-MIN_NUM_FORMS": "0",
            "gebinde-MAX_NUM_FORMS": "1000",
            "orte-TOTAL_FORMS": "0",
            "orte-INITIAL_FORMS": "0",
            "orte-MIN_NUM_FORMS": "0",
            "orte-MAX_NUM_FORMS": "1000",
        }
        return basis | abweichend

    def anlegen(self, **abweichend):
        return self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]), self.daten(**abweichend)
        )

    def test_neue_warengruppe_entsteht_mit(self):
        antwort = self.anlegen(neue_warengruppe="Warengruppe S süß")
        self.assertEqual(antwort.status_code, 302)
        artikel = Hausartikel.objects.get(artikelnummer="101700")
        self.assertEqual(artikel.warengruppe.name, "Warengruppe S süß")

    def test_vorhandene_warengruppe_bleibt_moeglich(self):
        self.anlegen(warengruppe=self.gruppe.pk)
        self.assertEqual(Hausartikel.objects.get(artikelnummer="101700").warengruppe, self.gruppe)

    def test_beides_wird_abgewiesen(self):
        antwort = self.anlegen(warengruppe=self.gruppe.pk, neue_warengruppe="Warengruppe S süß")
        self.assertContains(antwort, "nicht beides")
        self.assertFalse(Hausartikel.objects.filter(artikelnummer="101700").exists())

    def test_keines_von_beiden_wird_abgewiesen(self):
        antwort = self.anlegen()
        self.assertContains(antwort, "braucht eine Bezeichnung")

    def test_vorhandener_name_verweist_auf_die_auswahl(self):
        antwort = self.anlegen(neue_warengruppe=self.gruppe.name)
        self.assertContains(antwort, "gibt es bereits")
        self.assertFalse(Warengruppe.objects.filter(name=self.gruppe.name).count() > 1)


class GebindeBeimHausartikel(AngemeldeteSeiten):
    """If a pack is missing, it arises when editing the house article."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = bestand.haus("Kino Süd3")
        cls.gruppe = warengruppe("Warengruppe G6")
        cls.stueck = einheit()
        cls.sammel = bestand.ware("Artikel B 0,33", cls.stueck)
        cls.artikel = hausartikel(
            cls.haus, cls.sammel, "800001", warengruppe=cls.gruppe, name="Artikel B klein"
        )

    def bearbeiten(self, **abweichend):
        daten = {
            "artikelnummer": self.artikel.artikelnummer,
            "name": self.artikel.name,
            "ware": self.sammel.pk,
            "neuer_ware": "",
            "basiseinheit": "",
            "inventurart": monatsinventur().pk,
            "warengruppe": self.gruppe.pk,
            "neue_warengruppe": "",
            "ean": "",
            "gebinde-TOTAL_FORMS": "1",
            "gebinde-INITIAL_FORMS": "0",
            "gebinde-MIN_NUM_FORMS": "0",
            "gebinde-MAX_NUM_FORMS": "1000",
        }
        return self.client.post(
            reverse("hausartikel_edit", args=[self.artikel.pk]), daten | abweichend
        )

    def test_seite_zeigt_die_gebinde_des_wares(self):
        gebinde_anlegen(self.sammel, "Kasten", 20)
        antwort = self.client.get(reverse("hausartikel_edit", args=[self.artikel.pk]))
        self.assertContains(antwort, "Kasten")

    def test_neues_gebinde_entsteht_am_ware(self):
        antwort = self.bearbeiten(
            **{"gebinde-0-name": "Sixpack", "gebinde-0-faktor_in_basiseinheit": "6"}
        )
        self.assertEqual(antwort.status_code, 302)
        gebinde = self.sammel.gebinde.get()
        self.assertEqual((gebinde.name, gebinde.faktor_in_basiseinheit), ("Sixpack", 6))

    def test_gebinde_ohne_menge_wird_abgewiesen(self):
        antwort = self.bearbeiten(**{"gebinde-0-name": "Sixpack"})
        self.assertContains(antwort, "Ohne Menge je Gebinde")
        self.assertFalse(self.sammel.gebinde.exists())

    def test_ein_vergebener_name_mit_anderer_menge_wird_gemeldet(self):
        """Until 10/2026 the second pack vanished without a word."""
        sixpack = gebinde_anlegen(self.sammel, "Sixpack", 6)
        antwort = self.bearbeiten(
            **{"gebinde-0-name": "Sixpack", "gebinde-0-faktor_in_basiseinheit": "8"}
        )
        self.assertEqual(antwort.status_code, 302)
        self.assertContains(
            self.client.get(antwort["Location"]),
            f"„Sixpack“ steht bei „Artikel B 0,33“ schon für 6 {self.stueck.kurz}.",
        )
        self.assertEqual(list(self.sammel.gebinde.all()), [sixpack])


class BehaelterAmHausartikel(AngemeldeteSeiten):
    """The detail page of a house article shows and maintains the weighing of its product."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        kg = einheit("KILOGRAMM")
        stueck = einheit()
        haus = bestand.haus("Kino Ost8")
        gruppe = warengruppe("Kino8")
        cls.schale = Behaelter.objects.create(name="Schale", tara=Decimal("250"))
        cls.eimer = Behaelter.objects.create(name="Eimer", tara=Decimal("900"))

        cls.nachos = bestand.ware("Artikel N lose", kg, abwiegbar=True)
        cls.cola = bestand.ware("Artikel C 0,33", stueck)
        cls.gewogen = hausartikel(
            haus, cls.nachos, "960001", warengruppe=gruppe, name="Artikel N lose"
        )
        cls.gezaehlt = hausartikel(
            haus, cls.cola, "960002", warengruppe=gruppe, name="Artikel C 0,33"
        )

    # -- What the page shows -----------------------------------------------

    def test_abwiegen_steht_auf_der_seite(self):
        antwort = self.client.get(self.gewogen.get_absolute_url())
        self.assertContains(antwort, "Wird gewogen")

    def test_bei_gezaehlter_ware_steht_es_auch_da(self):
        antwort = self.client.get(self.gezaehlt.get_absolute_url())
        self.assertContains(antwort, "Nur in Gebinden gezählt")

    def test_behaelterkarte_nur_beim_abwiegen(self):
        self.assertContains(self.client.get(self.gewogen.get_absolute_url()), "Übliche Behälter")
        self.assertNotContains(
            self.client.get(self.gezaehlt.get_absolute_url()), "Übliche Behälter"
        )

    def test_die_jetzige_wahl_ist_angehakt(self):
        self.nachos.behaelter.set([self.schale])
        wahl = dict(self.client.get(self.gewogen.get_absolute_url()).context["behaelterwahl"])
        self.assertTrue(wahl[self.schale])
        self.assertFalse(wahl[self.eimer])

    def test_ohne_behaelter_steht_nicht_zur_wahl(self):
        wahl = dict(self.client.get(self.gewogen.get_absolute_url()).context["behaelterwahl"])
        self.assertNotIn(Behaelter.ohne_behaelter(), wahl)

    # -- What saving causes -------------------------------------------------

    def test_speichern_setzt_die_behaelter(self):
        seite = self.gewogen.get_absolute_url()
        antwort = self.client.post(
            reverse("ware_behaelter", args=[self.nachos.pk]),
            {
                "behaelter": [self.schale.pk, self.eimer.pk],
                "weiter": seite,
            },
        )
        self.assertRedirects(antwort, seite)
        self.assertCountEqual(self.nachos.behaelter.all(), [self.schale, self.eimer])

    def test_leeres_formular_loest_alle(self):
        self.nachos.behaelter.set([self.schale])
        self.client.post(reverse("ware_behaelter", args=[self.nachos.pk]), {})
        self.assertEqual(self.nachos.behaelter.count(), 0)

    def test_nicht_abgewogene_ware_wird_abgewiesen(self):
        self.client.post(
            reverse("ware_behaelter", args=[self.cola.pk]),
            {"behaelter": [self.schale.pk]},
        )
        self.assertEqual(self.cola.behaelter.count(), 0)

    def test_ohne_behaelter_kommt_nicht_durch(self):
        """It applies everywhere. An assignment would be a sham decision."""
        self.client.post(
            reverse("ware_behaelter", args=[self.nachos.pk]),
            {"behaelter": [Behaelter.ohne_behaelter().pk]},
        )
        self.assertEqual(self.nachos.behaelter.count(), 0)

    def test_unsinnige_nummer_stoert_nicht(self):
        self.client.post(
            reverse("ware_behaelter", args=[self.nachos.pk]),
            {"behaelter": ["xyz", self.schale.pk]},
        )
        self.assertCountEqual(self.nachos.behaelter.all(), [self.schale])


class OrtswahlAmHausartikel(AngemeldeteSeiten):
    """The other side of the selection tab of the counting list.

    There one chooses the articles for a location, here the locations for an
    article. Switched is the same expectation through the same endpoint,
    only from the other direction and with another return target.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = bestand.haus("Kino Ost9")
        cls.theke = Bereich.objects.create(name="Theke", haus=cls.haus)
        cls.lager = Bereich.objects.create(name="Lager", haus=cls.haus)
        cls.vorne = bestand.ort(cls.theke, "Thekenfront")
        cls.fach = bestand.ort(cls.theke, "Gefrierfach")
        cls.trocken = bestand.ort(cls.lager, "Trockenlager")

        stueck = einheit()
        cls.artikel = hausartikel(
            cls.haus,
            bestand.ware("Artikel C 0,9", stueck),
            "940001",
            warengruppe=warengruppe("Warengruppe H"),
            name="Artikel C 0,9",
        )

    def orte(self):
        return sorted(
            erwartung.ort.name
            for erwartung in Erwartung.objects.filter(artikel=self.artikel.artikel_ptr)
        )

    def test_seite_zeigt_alle_orte_des_hauses_nach_bereich(self):
        antwort = self.client.get(self.artikel.get_absolute_url())
        gliederung = {
            bereich.name: [zeile.ort.name for zeile in orte]
            for bereich, orte in antwort.context["ortswahl"]
        }
        self.assertEqual(
            gliederung,
            {"Lager": ["Trockenlager"], "Theke": ["Gefrierfach", "Thekenfront"]},
        )

    def test_seite_kennt_die_stellung_in_der_zaehlliste(self):
        Erwartung.objects.create(ort=self.vorne, artikel=self.artikel)
        antwort = self.client.get(self.artikel.get_absolute_url())
        stellung = {
            zeile.ort.name: (zeile.erwartung.sortierung if zeile.erwartung else None)
            for _, orte in antwort.context["ortswahl"]
            for zeile in orte
        }
        self.assertEqual(stellung, {"Thekenfront": 1, "Gefrierfach": None, "Trockenlager": None})

    def test_ort_hinzufuegen(self):
        antwort = self.client.post(
            reverse("erwartung_umschalten", args=[self.trocken.pk]),
            {
                "artikel": self.artikel.pk,
                "aktion": "aufnehmen",
                "weiter": self.artikel.get_absolute_url(),
            },
        )
        self.assertRedirects(antwort, self.artikel.get_absolute_url())
        self.assertEqual(self.orte(), ["Trockenlager"])

    def test_ort_wieder_entfernen(self):
        Erwartung.objects.create(ort=self.vorne, artikel=self.artikel)
        self.client.post(
            reverse("erwartung_umschalten", args=[self.vorne.pk]),
            {
                "artikel": self.artikel.pk,
                "aktion": "entfernen",
                "weiter": self.artikel.get_absolute_url(),
            },
        )
        self.assertEqual(self.orte(), [])

    def test_die_knoepfe_sagen_was_sie_wollen(self):
        """A stale click changes nothing (until 10/2026 the button only toggled)."""
        Erwartung.objects.create(ort=self.vorne, artikel=self.artikel)
        html = self.client.get(self.artikel.get_absolute_url()).content.decode()
        # One button per location of the house: Thekenfront, Gefrierfach, Trockenlager.
        self.assertEqual(
            sorted(re.findall(r'name="aktion"\s+value="(\w+)"', html)),
            ["aufnehmen", "aufnehmen", "entfernen"],
        )

    def test_fremdes_haus_steht_nicht_zur_wahl(self):
        fremd = bestand.ort(bestand.haus("Kino Süd9"), "Theke", "Theke")
        antwort = self.client.get(self.artikel.get_absolute_url())
        alle = [zeile.ort for _, orte in antwort.context["ortswahl"] for zeile in orte]
        self.assertNotIn(fremd, alle)

    def test_eingestellter_artikel_kommt_nirgends_neu_hinzu(self):
        """'Erwartung.clean()' would reject it. The button must not create it at all."""
        self.artikel.einstellen()
        self.client.post(
            reverse("erwartung_umschalten", args=[self.fach.pk]),
            {
                "artikel": self.artikel.pk,
                "aktion": "aufnehmen",
                "weiter": self.artikel.get_absolute_url(),
            },
        )
        self.assertEqual(self.orte(), [])

    def test_inaktiver_artikel_laesst_sich_noch_entfernen(self):
        Erwartung.objects.create(ort=self.vorne, artikel=self.artikel)
        self.artikel.deaktivieren()
        self.client.post(
            reverse("erwartung_umschalten", args=[self.vorne.pk]),
            {
                "artikel": self.artikel.pk,
                "aktion": "entfernen",
                "weiter": self.artikel.get_absolute_url(),
            },
        )
        self.assertEqual(self.orte(), [])

    def test_knoepfe_wirken_ohne_seitenneuladen(self):
        html = self.client.get(self.artikel.get_absolute_url()).content.decode()
        self.assertIn("data-liste", html)
        self.assertIn("data-sofort", html)
        self.assertIn(reverse("erwartung_umschalten", args=[self.vorne.pk]), html)


class GebindeJeOrt(AngemeldeteSeiten):
    """The article's page says per location in which packs the article is counted there.

    Until 12/2026 "add" ticked every active pack. Whoever wanted only the box
    in storage had to open the counting list of each location afterwards.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = bestand.haus("Kino Ost")
        cls.ort = bestand.ort(cls.haus, "Trockenlager", "Lager")
        cls.ware = bestand.ware("Artikel C", einheit())
        cls.karton = bestand.gebinde_anlegen(cls.ware, "Karton", 24)
        cls.tray = bestand.gebinde_anlegen(cls.ware, "Tray", 6)
        cls.alt = bestand.gebinde_anlegen(cls.ware, "Altkarton", 12, aktiv=False)
        cls.artikel = hausartikel(cls.haus, cls.ware)

    def senden(self, aktion, gebinde=(), *, angeboten=None, artikel=None, **mehr):
        return self.client.post(
            reverse("erwartung_umschalten", args=[self.ort.pk]),
            {
                "artikel": (artikel or self.artikel).pk,
                "aktion": aktion,
                "gebindewahl": "1",
                "angeboten": [satz.pk for satz in (angeboten or (self.karton, self.tray))],
                "gebinde": [satz.pk for satz in gebinde],
                "weiter": self.artikel.get_absolute_url(),
            }
            | mehr,
            follow=True,
        )

    def vorgaben(self):
        return {
            satz.gebinde.name: satz.standard_menge
            for satz in ErwartungGebinde.objects.filter(erwartung__ort=self.ort).select_related(
                "gebinde"
            )
        }

    def erwarten(self, *vorgaben, wiegen=False, artikel=None):
        return Erwartung.anlegen(
            self.ort, artikel or self.artikel, wiegen=wiegen, vorgaben=vorgaben
        )

    def zeile(self, artikel=None):
        antwort = self.client.get((artikel or self.artikel).get_absolute_url())
        ((_bereich, (zeile,)),) = antwort.context["ortswahl"]
        return zeile

    def gewogen(self):
        ware = bestand.ware("Ware N", einheit("GRAMM"), abwiegbar=True)
        eimer = bestand.gebinde_anlegen(ware, "Eimer", 5000)
        return hausartikel(self.haus, ware, "101002"), eimer

    def test_ein_neuer_ort_bietet_alle_aktiven_angehakt_an(self):
        zeile = self.zeile()
        namen = {gebinde.name: an for gebinde, an in zeile.gebinde}
        self.assertTrue(namen["Karton"] and namen["Tray"])
        self.assertNotIn("Altkarton", namen)
        self.assertIsNone(zeile.wiegen)

    def test_ein_vorhandener_ort_zeigt_was_dort_erwartet_wird(self):
        self.erwarten((self.tray.pk, None), (self.alt.pk, None))
        zeile = self.zeile()
        self.assertEqual([g.name for g, an in zeile.gebinde if an], ["Tray"])
        self.assertEqual([g.name for g in zeile.inaktive], ["Altkarton"])

    def test_hinzufuegen_nimmt_nur_die_angehakten(self):
        self.senden("aufnehmen", [self.karton])
        self.assertEqual(self.vorgaben(), {"Karton": None})

    def test_hinzufuegen_ohne_gebinde_wird_abgewiesen(self):
        antwort = self.senden("aufnehmen")
        self.assertContains(antwort, "Ohne Gebinde bekäme der Artikel hier keine Zeile.")
        self.assertFalse(Erwartung.objects.exists())

    def test_aendern_behaelt_die_standardmenge(self):
        self.erwarten((self.karton.pk, Decimal("4")))
        self.senden("aendern", [self.karton, self.tray])
        self.assertEqual(self.vorgaben(), {"Karton": Decimal("4"), "Tray": None})
        self.senden("aendern", [self.karton])
        self.assertEqual(self.vorgaben(), {"Karton": Decimal("4")})

    def test_aendern_laesst_nicht_angebotene_stehen(self):
        """An inactive pack, and one switched on since the page was opened."""
        self.erwarten((self.karton.pk, None), (self.tray.pk, Decimal("2")), (self.alt.pk, None))
        self.senden("aendern", [self.karton], angeboten=[self.karton])
        self.assertEqual(self.vorgaben(), {"Karton": None, "Tray": Decimal("2"), "Altkarton": None})

    def test_aendern_ohne_gebinde_laesst_alles_wie_es_war(self):
        self.erwarten((self.karton.pk, None))
        antwort = self.senden("aendern")
        self.assertContains(antwort, "Ohne Gebinde bekäme der Artikel hier keine Zeile.")
        self.assertEqual(self.vorgaben(), {"Karton": None})

    def test_aendern_legt_einen_entfernten_ort_nicht_wieder_an(self):
        antwort = self.senden("aendern", [self.karton])
        self.assertContains(antwort, "steht nicht mehr in der Zählliste von Trockenlager.")
        self.assertFalse(Erwartung.objects.exists())

    def test_fremde_und_inaktive_gebinde_kommen_nicht_hinein(self):
        fremd = bestand.gebinde_anlegen(bestand.ware("Artikel F", einheit()), "Kasten", 12)
        alle = [self.karton, self.alt, fremd]
        self.senden("aufnehmen", alle, angeboten=alle)
        self.assertEqual(self.vorgaben(), {"Karton": None})

    def test_das_wiegen_steht_daneben_zur_wahl(self):
        artikel, eimer = self.gewogen()
        self.assertIs(self.zeile(artikel).wiegen, False)

        antwort = self.senden("aufnehmen", artikel=artikel, angeboten=[eimer])
        self.assertContains(antwort, "Ohne Gebinde und ohne Wiegen")

        self.senden("aufnehmen", artikel=artikel, angeboten=[eimer], wiegen="1")
        self.assertTrue(Erwartung.objects.get().wiegen_erwartet)
        self.assertEqual(self.vorgaben(), {})

        self.senden("aendern", [eimer], artikel=artikel, angeboten=[eimer])
        self.assertFalse(Erwartung.objects.get().wiegen_erwartet)
        self.assertEqual(self.vorgaben(), {"Eimer": None})

    def test_ohne_die_wahl_kommen_wie_bisher_alle_aktiven(self):
        """The selection tab of the counting list has no ticks and sends no choice."""
        self.client.post(
            reverse("erwartung_umschalten", args=[self.ort.pk]),
            {"artikel": self.artikel.pk, "aktion": "aufnehmen"},
        )
        self.assertLessEqual({"Karton", "Tray"}, set(self.vorgaben()))
        self.assertNotIn("Altkarton", self.vorgaben())

    def test_ohne_die_wahl_aendert_sich_nichts(self):
        self.erwarten((self.karton.pk, None))
        antwort = self.client.post(
            reverse("erwartung_umschalten", args=[self.ort.pk]),
            {"artikel": self.artikel.pk, "aktion": "aendern"},
            follow=True,
        )
        self.assertContains(antwort, "Unbekannte Aktion.")
        self.assertEqual(self.vorgaben(), {"Karton": None})


class StatusFilter(AngemeldeteSeiten):
    """Lists show by default what the house carries **today**.

    Discontinued is history: it hangs on old inventory results and should
    stay findable, but not clog every list.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = bestand.haus("Kino Ost")
        cls.gruppe = warengruppe("Warengruppe G")
        cls.stueck = einheit()

        cls.laufend = bestand.ware("Artikel C", cls.stueck)
        cls.inaktiv = bestand.ware("Artikel B", cls.stueck)
        cls.ohne = bestand.ware("Frisch angelegt", cls.stueck)

        hausartikel(cls.haus, cls.laufend, "101001", warengruppe=cls.gruppe, name="Artikel C 0,33")
        alt = hausartikel(
            cls.haus, cls.inaktiv, "101002", warengruppe=cls.gruppe, name="Artikel B alt"
        )
        alt.deaktivieren()

    def namen(self, **filter):
        antwort = self.client.get(reverse("ware_list"), filter)
        return sorted(ware.name for ware in antwort.context["ware"])

    def test_ware_ohne_angabe_die_gefuehrten(self):
        self.assertEqual(self.namen(), ["Artikel B", "Artikel C", "Frisch angelegt"])
        self.assertEqual(self.namen(status="aktiv"), ["Artikel C", "Frisch angelegt"])

    def test_ware_eingestellt_erst_wenn_alle_es_sind(self):
        self.assertEqual(self.namen(status="eingestellt"), [])
        Hausartikel.objects.get(artikelnummer="101002").einstellen()
        self.assertEqual(self.namen(status="eingestellt"), ["Artikel B"])
        self.assertEqual(self.namen(), ["Artikel C", "Frisch angelegt"])

    def test_ware_nur_inaktive(self):
        self.assertEqual(self.namen(status="inaktiv"), ["Artikel B"])

    def test_ware_alle(self):
        self.assertEqual(self.namen(status="alle"), ["Artikel B", "Artikel C", "Frisch angelegt"])

    def test_ware_ohne_hausartikel_bleibt_sichtbar(self):
        """Otherwise it would vanish at the very moment someone creates it."""
        self.assertIn("Frisch angelegt", self.namen())
        self.assertNotIn("Frisch angelegt", self.namen(status="inaktiv"))

    def test_hausartikelliste_ohne_angabe_die_gefuehrten(self):
        antwort = self.client.get(reverse("hausartikel_list", args=[self.haus.pk]))
        self.assertEqual(
            sorted(artikel.artikelnummer for artikel in antwort.context["hausartikel"]),
            ["101001", "101002"],
        )


class GebindereihenfolgeAmHausartikel(AngemeldeteSeiten):
    """The order of the packs belongs to the product and is sorted from the house too."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = bestand.haus("Kino Nord")
        gruppe = warengruppe("Warengruppe G")
        stueck = einheit()
        cls.ware = bestand.ware("Artikel C 0,33", stueck)
        cls.artikel = hausartikel(
            cls.haus, cls.ware, "101001", warengruppe=gruppe, name="Artikel C klein"
        )
        cls.kasten = gebinde_anlegen(cls.ware, "Kasten", 24)
        cls.flasche = gebinde_anlegen(cls.ware, "Flasche")

    def reihenfolge(self):
        return list(self.ware.gebinde.order_by("sortierung").values_list("name", flat=True))

    def test_die_seite_traegt_die_liste_zum_ziehen(self):
        html = self.client.get(self.artikel.get_absolute_url()).content.decode()
        for stueck in (
            reverse("gebinde_sortieren", args=[self.ware.pk]),
            "data-sortierbar",
            "data-griff",
            "data-reihenfolge-speichern",
            "js/sortable.js",
            "Gilt an jedem Ort und in jedem Haus.",
        ):
            with self.subTest(stueck=stueck):
                self.assertIn(stueck, html)

    def test_der_knopf_sagt_nur_bei_einer_aenderung_speichern(self):
        """Two states in the script: changed is green, in step with the server is outlined."""
        quelle = skript("sortable")
        self.assertIn('knopf.classList.toggle("btn-success", geaendert)', quelle)
        self.assertIn('knopf.classList.toggle("btn-outline-success", !geaendert)', quelle)
        self.assertIn("knopf.textContent = geaendert ? SPEICHERN : GESPEICHERT", quelle)

    def test_aendern_springt_zu_den_gebinden_der_ware(self):
        html = self.client.get(self.artikel.get_absolute_url()).content.decode()
        self.assertIn(reverse("ware_edit", args=[self.ware.pk]) + "#gebinde", html)
        bearbeiten = self.client.get(reverse("ware_edit", args=[self.ware.pk]))
        self.assertContains(bearbeiten, 'id="gebinde"')

    def test_ein_pfeil_fuehrt_zurueck_zum_hausartikel(self):
        """Without that the answer would be the product's page, and the list would be gone."""
        seite = self.artikel.get_absolute_url()
        antwort = self.client.post(
            reverse("gebinde_sortieren", args=[self.ware.pk]),
            {"runter": str(self.kasten.pk), "weiter": seite},
            headers={"X-Requested-With": "fetch"},
        )
        self.assertRedirects(antwort, seite)
        self.assertEqual(self.reihenfolge(), ["Flasche", "Kasten"])

    def test_die_gezogene_reihenfolge_wird_im_hintergrund_gespeichert(self):
        antwort = self.client.post(
            reverse("gebinde_sortieren", args=[self.ware.pk]),
            {
                "reihenfolge": [str(self.flasche.pk), str(self.kasten.pk)],
                "weiter": self.artikel.get_absolute_url(),
            },
            headers={"X-Requested-With": "fetch"},
        )
        self.assertEqual(antwort.status_code, 204)
        self.assertEqual(self.reihenfolge(), ["Flasche", "Kasten"])

    def test_inaktiv_setzen_bleibt_auf_der_seite(self):
        seite = self.artikel.get_absolute_url()
        antwort = self.client.post(
            reverse("gebinde_umschalten", args=[self.kasten.pk]), {"weiter": seite, "aktiv": "0"}
        )
        self.assertRedirects(antwort, seite)
        self.kasten.refresh_from_db()
        self.assertFalse(self.kasten.aktiv)

    def test_fremdes_ziel_wird_verworfen(self):
        antwort = self.client.post(
            reverse("gebinde_sortieren", args=[self.ware.pk]),
            {"runter": str(self.kasten.pk), "weiter": "https://example.org/"},
        )
        self.assertRedirects(antwort, self.ware.get_absolute_url())

    def test_die_seite_der_ware_sagt_dasselbe(self):
        """The order is one, wherever it is changed. Both pages say how far it reaches."""
        html = self.client.get(self.ware.get_absolute_url()).content.decode()
        self.assertIn("data-sortierbar", html)
        self.assertIn("Gilt an jedem Ort und in jedem Haus.", html)

    def test_was_keine_ware_ist_hat_nichts_zu_sortieren(self):
        self.artikel.ignorieren()
        html = self.client.get(self.artikel.get_absolute_url()).content.decode()
        self.assertNotIn(reverse("gebinde_sortieren", args=[self.ware.pk]), html)
        self.assertNotIn("data-sortierbar", html)


class HausartikelImBestand(KatalogBestand):
    """The list of house articles, and creating and editing one with its packs."""

    def _gefundene_nummern(self, parameter):
        antwort = self.client.get(reverse("hausartikel_list", args=[self.haus.pk]), parameter)
        return [artikel.artikelnummer for artikel in antwort.context["hausartikel"]]

    def test_hausartikelliste_sucht_ueber_alles_was_in_der_zeile_steht(self):
        """Number, designation, product and product group: whatever someone is looking for."""
        for parameter in (
            {"q": "101001"},
            {"q": "flasche"},
            {"q": "Artikel C 0,33"},
            {"q": "warengruppe g"},
        ):
            with self.subTest(parameter=parameter):
                self.assertEqual(self._gefundene_nummern(parameter), ["101001"])
        self.assertEqual(self._gefundene_nummern({"q": "gibtesnicht"}), [])

    def test_hausartikelliste_sortiert_nach_der_ware(self):
        """The same product stands together, even if the houses name it differently."""
        # Smaller number, but the product comes later alphabetically: only that
        # way the test says something. Otherwise every sort would happen to agree.
        hausartikel(
            self.haus, self.sammel2, "101000", warengruppe=self.gruppe, name="Anders benannt"
        )
        self.assertEqual(self._gefundene_nummern({"sortierung": "name"}), ["101001", "101000"])
        self.assertEqual(self._gefundene_nummern({"sortierung": "nummer"}), ["101000", "101001"])

    def test_hausartikelliste_zeigt_nur_das_eigene_haus(self):
        anderes = bestand.haus("Kino Süd")
        hausartikel(
            anderes, self.sammel, "200002", warengruppe=self.gruppe, name="Artikel C Kino Süd"
        )
        self.assertEqual(self._gefundene_nummern({}), ["101001"])

    def test_hausartikelliste_filtert_nach_status_und_warengruppe(self):
        """Without an entry the carried ones: active and inactive."""
        self.grund.deaktivieren()
        self.assertEqual(self._gefundene_nummern({}), ["101001"])
        self.assertEqual(self._gefundene_nummern({"status": "aktiv"}), [])
        self.assertEqual(self._gefundene_nummern({"status": "inaktiv"}), ["101001"])
        self.assertEqual(self._gefundene_nummern({"status": "alle"}), ["101001"])
        self.assertEqual(
            self._gefundene_nummern({"status": "alle", "warengruppe": self.gruppe.pk}),
            ["101001"],
        )

    def test_hausartikelliste_uebergeht_unsinnigen_filter(self):
        """A broken parameter must not drag the other filters down."""
        self.assertEqual(
            self._gefundene_nummern({"q": "artikel c", "warengruppe": "99999"}), ["101001"]
        )

    def _anlegen_daten(self, **abweichend):
        """The creation form including its three sections."""
        daten = {
            "artikelnummer": "101002",
            "name": "Artikel F Flasche",
            "ware": self.sammel2.pk,
            "neuer_ware": "",
            "basiseinheit": "",
            "inventurart": "",
            "warengruppe": self.gruppe.pk,
            "neue_warengruppe": "",
            "ean": "",
        }
        daten |= self.leeres_formset("gebinde", extra=3)
        daten |= self.leeres_formset("orte", extra=1) | {"orte-0-ort": self.ort.pk}
        return daten | abweichend

    def test_hausartikel_anlegen_im_haus(self):
        antwort = self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]), self._anlegen_daten()
        )
        self.assertEqual(antwort.status_code, 302)
        self.assertEqual(Hausartikel.objects.get(artikelnummer="101002").haus, self.haus)

    def test_hausartikel_mit_neuem_ware(self):
        self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(
                ware="",
                neuer_ware="Artikel F 0,33",
                basiseinheit=self.stueck.pk,
                inventurart=jahresinventur().pk,
            ),
        )
        artikel = Hausartikel.objects.get(artikelnummer="101002")
        self.assertEqual(artikel.ware.name, "Artikel F 0,33")
        self.assertEqual(artikel.inventurart, jahresinventur())

    def test_neuer_ware_erbt_die_bezeichnung(self):
        self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(ware="", basiseinheit=self.stueck.pk),
        )
        artikel = Hausartikel.objects.get(artikelnummer="101002")
        self.assertEqual(artikel.ware.name, "Artikel F Flasche")

    def test_anlegen_weist_ab_und_legt_nichts_an(self):
        doppelt = {
            "gebinde-0-name": "Kasten",
            "gebinde-0-faktor_in_basiseinheit": "24",
            "gebinde-1-name": "Kasten",
            "gebinde-1-faktor_in_basiseinheit": "20",
        }
        faelle = (
            # Case, deviating entries, what the page says about it (None: only the rejection counts)
            (
                "Ware gewählt und neue benannt",
                {"neuer_ware": "Noch einer", "basiseinheit": self.stueck.pk},
                "nicht beides",
            ),
            ("neue Ware ohne Basiseinheit", {"ware": ""}, "Einheit gebraucht"),
            # The location row knows only the product's packs and the newly typed ones.
            ("unbekanntes Gebinde am Ort", {"orte-0-gebinde": ["Gibtesnicht"]}, None),
            ("Gebinde ohne Menge", {"gebinde-0-name": "Kasten"}, "Ohne Menge je Gebinde"),
            ("derselbe Gebindename zweimal", doppelt, "nur einmal vorkommen"),
        )
        adresse = reverse("hausartikel_add", args=[self.haus.pk])
        for fall, angaben, meldung in faelle:
            with self.subTest(fall=fall):
                antwort = self.client.post(adresse, self._anlegen_daten(**angaben))
                self.assertEqual(antwort.status_code, 200)
                if meldung:
                    self.assertContains(antwort, meldung)
                self.assertFalse(Hausartikel.objects.filter(artikelnummer="101002").exists())

    def test_belegte_nummer_wird_abgewiesen(self):
        antwort = self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(artikelnummer=self.grund.artikelnummer),
        )
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "bereits vergeben")
        # The refused number is empty for the model, whose hint would be wrong here.
        self.assertNotContains(antwort, "beginnt mit einer Ziffer")

    def test_ortszeile_bietet_gebinde_erst_wenn_es_welche_gibt(self):
        """The product is new: no empty box, but the selection is ready."""
        antwort = self.client.get(reverse("hausartikel_add", args=[self.haus.pk]))
        self.assertNotContains(antwort, 'id="id_orte-0-gebinde"')
        self.assertContains(antwort, "data-gebindeauswahl")

    def test_anlegen_mit_gebinden_und_erwartung(self):
        antwort = self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(
                ware="",
                neuer_ware="Artikel F 0,33",
                basiseinheit=self.stueck.pk,
                **{
                    "gebinde-0-name": "Kasten",
                    "gebinde-0-faktor_in_basiseinheit": "24",
                    "gebinde-1-name": "Flasche(n)",
                    "gebinde-1-faktor_in_basiseinheit": "1",
                    "orte-0-erwartet": "on",
                    "orte-0-gebinde": ["Kasten", "Flasche(n)"],
                },
            ),
        )
        self.assertEqual(antwort.status_code, 302)
        artikel = Hausartikel.objects.get(artikelnummer="101002")
        self.assertEqual(
            sorted(artikel.ware.gebinde.values_list("name", flat=True)),
            ["Flasche(n)", "Kasten"],
        )
        erwartung = Erwartung.objects.get(ort=self.ort, artikel=artikel)
        self.assertEqual(
            sorted(erwartung.gebinde_vorgaben.values_list("gebinde__name", flat=True)),
            ["Flasche(n)", "Kasten"],
        )

    def test_angehaktes_gebinde_genuegt_als_erwartung(self):
        """Whoever ticks a pack means the location, even without a tick in front."""
        self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(
                **{
                    "gebinde-0-name": "Kasten",
                    "gebinde-0-faktor_in_basiseinheit": "24",
                    "orte-0-gebinde": ["Kasten"],
                }
            ),
        )
        artikel = Hausartikel.objects.get(artikelnummer="101002")
        self.assertTrue(Erwartung.objects.filter(ort=self.ort, artikel=artikel).exists())

    def test_vorhandene_gebinde_des_wares_stehen_zur_wahl(self):
        sammel = bestand.ware("Artikel W 0,5", self.stueck)
        gebinde_anlegen(sammel, "Karton", 12)
        self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(ware=sammel.pk, **{"orte-0-gebinde": ["Karton"]}),
        )
        erwartung = Erwartung.objects.get(ort=self.ort, artikel__hausartikel__ware=sammel)
        self.assertEqual(erwartung.gebinde_vorgaben.get().gebinde.name, "Karton")

    def test_abwiegbare_ware_mit_gebinde_am_ort_wird_dort_nicht_gewogen(self):
        """Whoever ticks the box has said how it is counted there."""
        sammel = bestand.ware("Ware N", self.stueck, abwiegbar=True)
        gebinde_anlegen(sammel, "Karton", 12)
        self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(ware=sammel.pk, **{"orte-0-gebinde": ["Karton"]}),
        )
        erwartung = Erwartung.objects.get(ort=self.ort, artikel__hausartikel__ware=sammel)
        self.assertFalse(erwartung.wiegen_erwartet)

    def test_abwiegbare_ware_ohne_gebinde_am_ort_bleibt_bei_der_waage(self):
        """Otherwise the article would be expected there and get no row."""
        sammel = bestand.ware("Ware N", self.stueck, abwiegbar=True)
        self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(ware=sammel.pk, **{"orte-0-erwartet": "on"}),
        )
        erwartung = Erwartung.objects.get(ort=self.ort, artikel__hausartikel__ware=sammel)
        self.assertTrue(erwartung.wiegen_erwartet)

    def test_ort_ohne_gebinde_wird_abgewiesen(self):
        """The article would be expected there and get no row. Until 10/2026 it was taken."""
        antwort = self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(
                **{
                    "gebinde-0-name": "Kasten",
                    "gebinde-0-faktor_in_basiseinheit": "24",
                    "orte-0-erwartet": "on",
                }
            ),
        )
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(
            antwort.context["orte_formset"].forms[0].errors,
            {"gebinde": ["Ohne Gebinde bekäme der Artikel hier keine Zeile."]},
        )
        self.assertFalse(Hausartikel.objects.filter(artikelnummer="101002").exists())

    def test_danach_stehen_die_gebinde_der_vorhandenen_ware_zur_wahl(self):
        """The first view does not know them yet. With the message they stand at every location."""
        sammel = bestand.ware("Artikel W 0,5", self.stueck)
        gebinde_anlegen(sammel, "Karton", 12)
        antwort = self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(ware=sammel.pk, **{"orte-0-erwartet": "on"}),
        )
        self.assertContains(antwort, "Ohne Gebinde bekäme der Artikel hier keine Zeile.")
        self.assertContains(antwort, 'name="orte-0-gebinde" value="Karton"')

    def test_nicht_zaehlbar_fragt_nicht_nach_gebinden(self):
        """A product in "Not countable" is expected nowhere. The location's tick falls away."""
        sammel = bestand.ware("Ware N", self.stueck, warenfamilie=Warenfamilie.nicht_zaehlbar())
        antwort = self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(ware=sammel.pk, **{"orte-0-erwartet": "on"}),
        )
        self.assertEqual(antwort.status_code, 302)
        artikel = Hausartikel.objects.get(artikelnummer="101002")
        self.assertEqual(artikel.status, Artikelstatus.IGNORIERT)
        self.assertFalse(Erwartung.objects.filter(artikel=artikel).exists())

    def anlegen_mit_gebinde(self, name, menge, **abweichend):
        """A new pack typed in at the top, ticked at the location below. Followed to the page."""
        return self.client.post(
            reverse("hausartikel_add", args=[self.haus.pk]),
            self._anlegen_daten(
                **{
                    "gebinde-0-name": name,
                    "gebinde-0-faktor_in_basiseinheit": menge,
                    "orte-0-gebinde": [name],
                }
                | abweichend
            ),
            follow=True,
        )

    def test_ein_vergebener_name_mit_anderer_menge_wird_gemeldet(self):
        """Until 10/2026 the new pack vanished silently, and the location hung on the old one."""
        karton = gebinde_anlegen(self.sammel2, "Karton", 12)
        antwort = self.anlegen_mit_gebinde("Karton", "24")

        self.assertContains(
            antwort,
            f"„Karton“ steht bei „Artikel C 033“ schon für 12 {self.stueck.kurz}. "
            "Ein zweites Gebinde mit diesem Namen wurde nicht angelegt.",
        )
        self.assertContains(antwort, "0 neue Gebinde an der Ware")
        self.assertEqual(list(self.sammel2.gebinde.all()), [karton])
        erwartung = Erwartung.objects.get(
            ort=self.ort, artikel__hausartikel__artikelnummer="101002"
        )
        self.assertEqual(erwartung.gebinde_vorgaben.get().gebinde, karton)

    def test_eine_belegte_menge_gibt_dem_ort_das_gebinde_das_sie_traegt(self):
        """Until 10/2026 the location got no pack at all and stood in the list without a row."""
        kiste = gebinde_anlegen(self.sammel2, "Kiste", 24)
        antwort = self.anlegen_mit_gebinde("Kasten", "24")

        self.assertContains(antwort, "„Kiste“ steht bei „Artikel C 033“ schon für diese Menge.")
        self.assertContains(antwort, "0 neue Gebinde an der Ware")
        erwartung = Erwartung.objects.get(
            ort=self.ort, artikel__hausartikel__artikelnummer="101002"
        )
        self.assertEqual(erwartung.gebinde_vorgaben.get().gebinde, kiste)

    def test_ein_vergebener_name_mit_gleicher_menge_bleibt_still(self):
        """The row names the pack the product carries already: nothing to report, nothing new."""
        karton = gebinde_anlegen(self.sammel2, "Karton", 12)
        antwort = self.anlegen_mit_gebinde("Karton", "12")

        self.assertNotContains(antwort, "schon für")
        self.assertContains(antwort, "0 neue Gebinde an der Ware")
        self.assertEqual(list(self.sammel2.gebinde.all()), [karton])
        erwartung = Erwartung.objects.get(
            ort=self.ort, artikel__hausartikel__artikelnummer="101002"
        )
        self.assertEqual(erwartung.gebinde_vorgaben.get().gebinde, karton)

    def test_zwei_namen_fuer_eine_menge_geben_dem_ort_eine_vorgabe(self):
        """The new name leads to the pack that holds the quantity, the old name too.

        One default per pack, the database allows no second. Until 10/2026 that
        ended as a server error and nothing was created.
        """
        kiste = gebinde_anlegen(self.sammel2, "Kiste", 24)
        antwort = self.anlegen_mit_gebinde(
            "Kasten", "24", **{"orte-0-gebinde": ["Kiste", "Kasten"]}
        )

        self.assertEqual(antwort.redirect_chain[0][1], 302)
        self.assertContains(antwort, "„Kiste“ steht bei „Artikel C 033“ schon für diese Menge.")
        erwartung = Erwartung.objects.get(
            ort=self.ort, artikel__hausartikel__artikelnummer="101002"
        )
        self.assertEqual([v.gebinde for v in erwartung.gebinde_vorgaben.all()], [kiste])

    def test_die_meldung_zaehlt_nur_die_neuen_gebinde(self):
        """The product's existing packs do not count. Until 10/2026 they did."""
        gebinde_anlegen(self.sammel2, "Kiste", 24)
        antwort = self.anlegen_mit_gebinde("Sixpack", "6")
        self.assertContains(antwort, "1 neue Gebinde an der Ware")

    def test_neu_angelegt_ist_immer_aktiv(self):
        """There is no tick any more. What arises here is carried."""
        self.client.post(reverse("hausartikel_add", args=[self.haus.pk]), self._anlegen_daten())
        artikel = Hausartikel.objects.get(artikelnummer="101002")
        self.assertTrue(artikel.aktiv)
        self.assertIsNone(artikel.gueltig_bis)

    def test_hausartikel_bearbeiten_behaelt_den_ware(self):
        """Editing does not know packs and locations. Those lie in their places."""
        antwort = self.client.post(
            reverse("hausartikel_edit", args=[self.grund.pk]),
            {
                "artikelnummer": self.grund.artikelnummer,
                "name": "Artikel C 0,33 Flasche neu",
                "ware": self.sammel.pk,
                "neuer_ware": "",
                "basiseinheit": "",
                "inventurart": self.grund.inventurart_id,
                "warengruppe": self.gruppe.pk,
                "neue_warengruppe": "",
                "ean": "",
            }
            | self.leeres_formset("gebinde"),
        )
        self.assertEqual(antwort.status_code, 302)
        self.grund.refresh_from_db()
        self.assertEqual(self.grund.name, "Artikel C 0,33 Flasche neu")
        self.assertEqual(self.grund.ware, self.sammel)
