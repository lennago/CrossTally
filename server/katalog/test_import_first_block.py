"""What holds the import plan up stands on top, and all of it at once.

Until 01/2027 a refused row stood marked in its place among hundreds, and the
checks hid one another: a typing error in one row kept those across the rows
from running, so the plan came back again and again with something new. One
import took eight submits.
"""

from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from django_project.testing import (
    AngemeldeteSeiten,
    bestand,
    gebinde_anlegen,
    haus,
    hausartikel,
    skript,
    warengruppe,
)

from .models import Hausartikel


class Grundlage(AngemeldeteSeiten):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = haus("Kino Nord")
        cls.stueck = bestand.einheit()
        cls.gruppe = warengruppe("Warengruppe G")

    @property
    def adresse(self) -> str:
        return reverse("hausartikel_import", args=[self.haus.pk])

    def hochladen(self, *zeilen: str):
        kopf = "artikelnummer;name;warengruppe;gebinde;anzahl;einheit;haus"
        datei = SimpleUploadedFile(
            "export.csv", "\n".join([kopf, *zeilen]).encode("utf-8"), "text/csv"
        )
        return self.client.post(self.adresse, {"datei": datei, "format": "winticket"})

    def absenden(self, antwort, **abweichend):
        formset = antwort.context["formset"]
        daten = {
            "schritt": "uebernehmen",
            "format": "winticket",
            "plan-TOTAL_FORMS": str(len(formset.forms)),
            "plan-INITIAL_FORMS": str(len(formset.forms)),
        }
        for stelle, form in enumerate(formset.forms):
            for feld, wert in form.initial.items():
                daten[f"plan-{stelle}-{feld}"] = "" if wert is None else wert
        return self.client.post(self.adresse, daten | abweichend)

    @staticmethod
    def nummern_oben(antwort) -> list[str]:
        erster = antwort.context["formset"].bloecke()[0]
        if not erster.zuerst:
            return []
        return [
            form["artikelnummer"].value() for gruppe in erster.gruppen for form in gruppe.zeilen
        ]


class ZuerstKlaeren(Grundlage):
    def test_was_scheitern_wird_steht_schon_im_ersten_plan_oben(self):
        ware = bestand.ware("Artikel C", self.stueck)
        hausartikel(self.haus, ware, "101001", warengruppe=self.gruppe, name="Artikel C alt")
        plan = self.hochladen(
            "101001;Artikel C alt;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
            "101002;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
            "101003;Artikel C;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
        )
        self.assertEqual(self.nummern_oben(plan), ["101003"])
        self.assertContains(plan, 'data-gruppe="import:zuerst"')

    def test_eine_neue_zeile_ohne_umrechnung_steht_oben(self):
        ware = bestand.ware("Ware K", bestand.einheit("KILOGRAMM"))
        gebinde_anlegen(ware, "Karton", Decimal(5))
        plan = self.hochladen("101005;Ware K;Warengruppe G;Karton;8;Stück(e);Kino Nord")
        self.assertEqual(self.nummern_oben(plan), ["101005"])

    def test_ohne_solche_zeilen_gibt_es_den_block_nicht(self):
        plan = self.hochladen("101002;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        self.assertEqual(self.nummern_oben(plan), [])
        self.assertNotContains(plan, "import:zuerst")

    def test_ein_absenden_nennt_alle_fehler_und_stellt_sie_nach_oben(self):
        """Three rows, three checks that used to hide one another."""
        vorhanden = bestand.ware("Artikel C", self.stueck)
        hausartikel(self.haus, vorhanden, "101009", warengruppe=self.gruppe, name="Artikel C alt")
        bestand.ware("Ware N", self.stueck)
        plan = self.hochladen(
            "101001;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
            "101002;Artikel G;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
            "101003;Artikel H;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
            "101004;Artikel I;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
        )
        antwort = self.absenden(
            plan,
            **{
                "plan-1-gebinde": "kaputt",
                "plan-2-neuer_ware": "Ware N",
                "plan-3-ware": str(vorhanden.pk),
            },
        )
        self.assertEqual(self.nummern_oben(antwort), ["101002", "101003", "101004"])
        self.assertContains(antwort, "3 Zeilen sind noch zu klären")
        self.assertContains(antwort, "erwartet wird „Name = Menge“")
        self.assertContains(antwort, "Eine Ware „Ware N“ gibt es schon")
        self.assertContains(antwort, "führt diese Ware schon unter 101009")
        # Top of the page, not the height one left it at.
        self.assertContains(antwort, "data-von-oben")
        self.assertIn("[data-von-oben]", skript("view_state"))
        self.assertEqual(Hausartikel.objects.count(), 1)

    def test_jeder_fehler_steht_genau_einmal_da(self):
        plan = self.hochladen("101001;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        antwort = self.absenden(plan, **{"plan-0-vorgehen": ""})
        self.assertEqual(antwort.content.decode().count("zwingend erforderlich"), 1)

    def test_ein_fehler_an_der_ware_zieht_keinen_falschen_nach(self):
        """'add_error' takes the product away, and the row then looked like a new product."""
        ware = bestand.ware("Artikel C", self.stueck)
        gebinde_anlegen(ware, "Kasten", Decimal(24))
        hausartikel(self.haus, ware, "101009", warengruppe=self.gruppe, name="Artikel C alt")
        plan = self.hochladen("101001;Artikel C;Warengruppe G;Kasten;6;Stück(e);Kino Nord")
        antwort = self.absenden(
            plan, **{"plan-0-ware": str(ware.pk), "plan-0-gebinde_von": str(ware.pk)}
        )
        self.assertContains(antwort, "führt diese Ware schon unter 101009")
        self.assertNotContains(antwort, "Angelegt wird eine neue Ware.")

    def test_die_vorhandene_ware_steht_als_knopf_daneben(self):
        ware = bestand.ware("Ware N", self.stueck)
        plan = self.hochladen("101001;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        antwort = self.absenden(plan, **{"plan-0-neuer_ware": "ware n"})
        self.assertContains(antwort, f'data-ware-nehmen="{ware.pk}"')
        self.assertContains(antwort, 'data-ware-vorgehen=""')
        self.assertContains(antwort, "Ist dieselbe: „Ware N“ auswählen")

    def test_ohne_eine_einzige_warengruppe_fragt_der_plan_nach_der_liste(self):
        ohne = self.hochladen("101001;Artikel F;;Kasten;24;Stück(e);Kino Nord")
        self.assertContains(ohne, "keine einzige Warengruppe")
        mit = self.hochladen("101001;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        self.assertNotContains(mit, "keine einzige Warengruppe")


class GebindeDerGewaehltenWare(Grundlage):
    """The script asks for them at once, so the plan need not come back for it."""

    def setUp(self):
        super().setUp()
        self.ware = bestand.ware("Ware N", self.stueck)
        gebinde_anlegen(self.ware, "Kasten", Decimal(20))

    def fragen(self, **daten):
        return self.client.post(
            reverse("hausartikel_import_gebinde", args=[self.haus.pk]),
            {"einheit": "STUECK", "gebinde_datei": "Kasten = 24\nEinzeln = 1"} | daten,
        )

    def test_mit_der_antwort_geht_der_plan_im_ersten_zug_durch(self):
        plan = self.hochladen("101001;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        feld = self.fragen(ware=self.ware.pk).json()
        self.assertEqual(feld["gebinde"], "Kasten = 20\nKasten 24 = 24\nEinzeln = 1")
        self.assertIn("als eigenes Gebinde", " ".join(feld["hinweise"]))

        antwort = self.absenden(
            plan,
            **{
                "plan-0-ware": str(self.ware.pk),
                "plan-0-gebinde": feld["gebinde"],
                "plan-0-gebinde_von": feld["gebinde_von"],
                "plan-0-gebinde_faktor": feld["gebinde_faktor"],
            },
        )
        self.assertRedirects(antwort, self.haus.get_absolute_url())
        self.assertEqual(Hausartikel.objects.get().ware, self.ware)

    def test_ueber_dimensionen_hinweg_erst_mit_der_umrechnung(self):
        kilo = bestand.ware("Ware K", bestand.einheit("KILOGRAMM"))
        gebinde_anlegen(kilo, "Karton", Decimal(5))
        ohne = self.fragen(ware=kilo.pk).json()
        self.assertEqual(ohne["gebinde_von"], "")
        mit = self.fragen(ware=kilo.pk, faktor_zur_ware="0,5").json()
        self.assertEqual((mit["gebinde_von"], mit["gebinde_faktor"]), (str(kilo.pk), "0.5"))
        self.assertIn("Karton = 10", mit["gebinde"])

    def test_unsinn_wird_abgewiesen_und_gelesen_wird_nicht(self):
        self.assertEqual(self.fragen(ware="999999").status_code, 400)
        adresse = reverse("hausartikel_import_gebinde", args=[self.haus.pk])
        self.assertEqual(self.client.get(adresse).status_code, 405)


class AnzeigeBeimWarten(Grundlage):
    """Both steps say that they are running. Until 01/2027 the page stood still and looked dead."""

    def test_beide_formulare_zeigen_dass_etwas_laeuft(self):
        for antwort in (
            self.client.get(self.adresse),
            self.hochladen("101001;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord"),
        ):
            with self.subTest(vorlage=antwort.templates[0].name):
                self.assertContains(antwort, "data-einmal=")
                self.assertContains(antwort, "data-warten hidden")
                self.assertContains(antwort, "js/submit_once.js")
        self.assertIn("[data-warten]", skript("submit_once"))


class OffenUndGeklaert(Grundlage):
    """What holds the plan up looks open, and the page has what it needs to see it settled."""

    def test_eine_zeile_die_aufhaelt_ist_offen_und_nicht_gruen(self):
        ware = bestand.ware("Artikel C", self.stueck)
        hausartikel(self.haus, ware, "101001", warengruppe=self.gruppe, name="Artikel C alt")
        plan = self.hochladen("101003;Artikel C;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        zeile = plan.context["formset"].bloecke()[0].gruppen[0].zeilen[0]
        self.assertEqual(zeile.stand, "offen")
        self.assertContains(plan, '<tr data-zeile data-stand="offen" data-zuerst>')
        self.assertContains(plan, "data-geklaert-vermerk hidden")

    def test_jeder_fehler_sagt_worum_es_geht(self):
        """By it the script knows whether it can judge the error itself."""
        vorhanden = bestand.ware("Artikel C", self.stueck)
        hausartikel(self.haus, vorhanden, "101009", warengruppe=self.gruppe, name="Artikel C alt")
        frei = bestand.ware("Ware N", self.stueck)
        plan = self.hochladen(
            *(
                f"10100{i};Artikel {name};Warengruppe G;;;Stück(e);Kino Nord"
                for i, name in enumerate("FGHIJK", 1)
            )
        )
        antwort = self.absenden(
            plan,
            **{f"plan-{i}-vorgehen": "aktiv" for i in range(6)},
            **{
                "plan-0-neuer_ware": "ware n",
                "plan-1-neuer_ware": "Artikel C",
                "plan-2-ware": str(vorhanden.pk),
                "plan-3-ware": str(frei.pk),
                "plan-4-ware": str(frei.pk),
                "plan-5-gebinde": "kaputt",
            },
        )
        arten = [
            [fehler.art for fehler in form.zeilenfehler]
            for form in antwort.context["formset"].forms
        ]
        # The first also finds its product carried by a row of the plan. The last one is
        # the house's own article, missing from the file.
        self.assertEqual(
            arten, [["name_gefuehrt"], ["name_gefuehrt"], ["gefuehrt"], [], ["doppelt"], [""], []]
        )
        skripte = skript("import_checks")
        for art in ("name", "name_gefuehrt", "gefuehrt", "doppelt", "nicht_zaehlbar", "umrechnung"):
            with self.subTest(art=art):
                self.assertIn(f'"{art}"', skripte)
                self.assertIn(f"data-{art}=", antwort.content.decode())

    def test_zum_pruefen_zurueckgekommen_haelt_nichts_auf(self):
        """The button would otherwise wait for a change nobody has to make."""
        ware = bestand.ware("Ware N", self.stueck)
        gebinde_anlegen(ware, "Kasten", Decimal(20))
        plan = self.hochladen("101001;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        antwort = self.absenden(plan, **{"plan-0-ware": str(ware.pk)})
        form = antwort.context["formset"].forms[0]
        self.assertTrue(form.nur_pruefen)
        self.assertEqual(form.stand, "aktiv")
        self.assertNotContains(antwort, "data-geklaert-vermerk")

    def test_die_umrechnung_steht_nicht_doppelt_da(self):
        ware = bestand.ware("Ware K", bestand.einheit("KILOGRAMM"))
        gebinde_anlegen(ware, "Karton", Decimal(5))
        plan = self.hochladen("101005;Ware K;Warengruppe G;Karton;8;Stück(e);Kino Nord")
        antwort = self.absenden(plan)
        form = antwort.context["formset"].forms[0]
        texte = [*(fehler.text for fehler in form.zeilenfehler), *form.hinweiszeilen]
        self.assertEqual(sum("Umrechnung angeben" in text for text in texte), 1)

    def test_der_grund_geht_sobald_die_zeile_geklaert_ist(self):
        """The plan's reason is marked for the script, and a settled row comes back without it."""
        belegt = bestand.hausartikel(self.haus, bestand.ware("Artikel C", self.stueck), "101009")
        plan = self.hochladen(
            f"101001;{belegt.ware.name};Warengruppe G;Kasten;24;Stück(e);Kino Nord",
            "101002;Artikel G;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
        )
        grund = "ein Haus führt jede Ware nur einmal"
        self.assertContains(plan, "<div data-klaerung>", count=1)
        zeile = next(
            f for f in plan.context["formset"].forms if f["artikelnummer"].value() == "101001"
        )
        self.assertIn(grund, " ".join(zeile.klaerungen))
        self.assertEqual(zeile.hinweiszeilen, [])
        geklaert = self.absenden(
            plan, **{"schritt": "entwurf", f"{zeile.prefix}-neuer_ware": "Ware N"}
        )
        self.assertNotContains(geklaert, "data-klaerung>")
        self.assertEqual(self.nummern_oben(geklaert), [])

    def test_die_seite_kennt_die_belegung_des_hauses(self):
        ware = bestand.ware("Artikel C", self.stueck)
        artikel = hausartikel(self.haus, ware, "101001", warengruppe=self.gruppe, name="C alt")
        hausartikel(haus("Kino Ost"), bestand.ware("Ware N", self.stueck), "101002")
        plan = self.hochladen("101003;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        self.assertEqual(
            plan.context["formset"].belegung,
            {str(ware.pk): {"pk": artikel.pk, "nummer": "101001", "name": "C alt"}},
        )
        self.assertContains(plan, 'id="ware-belegung"')

    def test_zahlen_ohne_folgen_stehen_nicht_bei_den_warnungen(self):
        hausartikel(
            self.haus, bestand.ware("Artikel C"), "101001", warengruppe=self.gruppe, name="C"
        )
        hausartikel(
            self.haus,
            bestand.ware("Ware N"),
            "101002",
            warengruppe=warengruppe("Warengruppe H"),
            name="N",
        )
        plan = self.hochladen("101003;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord")
        self.assertIn("unberührt", " ".join(plan.context["randnotizen"]))
        self.assertNotIn("unberührt", " ".join(plan.context["hinweise"]))
        self.assertIn("vollständig exportiert", " ".join(plan.context["hinweise"]))


class GleicherNameZweiNummern(Grundlage):
    """Two numbers of one file mean the same product in "Not countable".

    Nothing is open about them: not countable, they occupy no slot. Until
    01/2027 the browser lost the product of one of the two, and the server said
    its name was taken, whichever row it was chosen in again.
    """

    def setUp(self):
        super().setUp()
        self.ware = bestand.ware("Gutschein G", self.stueck)
        # Another house has sorted it out already.
        hausartikel(haus("Kino Ost"), self.ware, "101901").ignorieren()
        self.plan = self.hochladen(
            "101901;Gutschein G;Warengruppe G;;;Stück(e);Kino Nord",
            "101902;Gutschein G;Warengruppe G;;;Stück(e);Kino Nord",
        )

    def test_beide_sind_vorgeschlagen_und_gehen_im_ersten_zug_durch(self):
        for form in self.plan.context["formset"].forms:
            self.assertEqual(form.initial["ware"], self.ware.pk)
            self.assertEqual(form.stand, "ignorieren")
        antwort = self.absenden(self.plan)
        self.assertRedirects(antwort, self.haus.get_absolute_url())
        self.assertEqual(Hausartikel.objects.filter(haus=self.haus, ware=self.ware).count(), 2)

    def test_ohne_die_ware_in_einer_zeile_sagt_der_server_der_name_sei_vergeben(self):
        """What the browser sent until 01/2027."""
        antwort = self.absenden(self.plan, **{"plan-0-ware": ""})
        self.assertEqual(self.nummern_oben(antwort), ["101901"])
        self.assertContains(antwort, "gibt es schon")


class Entwurf(Grundlage):
    """The browser brings back what it had put aside. Looked at, never written."""

    def setUp(self):
        super().setUp()
        self.plan = self.hochladen(
            "101001;Artikel F;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
            "101002;Artikel G;Warengruppe G;Kasten;24;Stück(e);Kino Nord",
        )

    def test_der_entwurf_kommt_mit_allen_eingaben_zurueck(self):
        antwort = self.absenden(
            self.plan,
            **{"schritt": "entwurf", "plan-0-neuer_ware": "Ware N", "plan-1-vorgehen": "inaktiv"},
        )
        self.assertEqual(antwort.status_code, 200)
        formen = antwort.context["formset"].forms
        self.assertEqual(formen[0]["neuer_ware"].value(), "Ware N")
        self.assertEqual(formen[1].stand, "inaktiv")
        self.assertContains(antwort, "Das ist dein Entwurf")
        self.assertNotContains(antwort, "Es wurde nichts angelegt")
        # Once it is complete as well, only the button writes.
        self.assertFalse(Hausartikel.objects.exists())

    def test_er_wird_am_heutigen_bestand_geprueft(self):
        bestand.ware("Ware N", self.stueck)
        antwort = self.absenden(self.plan, **{"schritt": "entwurf", "plan-0-neuer_ware": "Ware N"})
        self.assertEqual(self.nummern_oben(antwort), ["101001"])

    def test_nach_dem_uebernehmen_raeumt_die_hausseite_ihn_einmal_weg(self):
        self.absenden(self.plan)
        erste = self.client.get(self.haus.get_absolute_url())
        self.assertContains(erste, "data-fertig")
        kennung = f'data-kennung="importentwurf:{self.user.pk}:{self.haus.pk}"'
        self.assertContains(erste, kennung)
        self.assertContains(self.plan, kennung)
        self.assertNotContains(self.client.get(self.haus.get_absolute_url()), "data-fertig")

    def test_abgewiesen_bleibt_er(self):
        antwort = self.absenden(self.plan, **{"plan-0-gebinde": "kaputt"})
        self.assertContains(antwort, "data-entwurf-sofort")
        self.assertNotContains(self.client.get(self.haus.get_absolute_url()), "data-fertig")

    def test_ein_ueberholter_plan_sagt_es_einmal_ganz_oben(self):
        """Imported elsewhere meanwhile: no choice helps, and the page must not say it does."""
        self.absenden(self.plan)
        for schritt in ("entwurf", "uebernehmen"):
            with self.subTest(schritt=schritt):
                antwort = self.absenden(self.plan, schritt=schritt)
                self.assertEqual(antwort.context["formset"].veraltete, 2)
                self.assertContains(antwort, "2 Zeilen passen nicht mehr zum Bestand.")
                self.assertContains(antwort, f'class="alert-link" href="{self.adresse}"')
                self.assertContains(antwort, 'data-art="veraltet"', count=2)
                self.assertNotContains(antwort, "Das ist dein Entwurf")
                self.assertNotContains(antwort, "noch zu klären")

    def test_die_dateiseite_bietet_ihn_an(self):
        seite = self.client.get(self.adresse)
        self.assertContains(seite, "data-entwurf-angebot hidden")
        self.assertContains(seite, 'name="schritt" value="entwurf"')
