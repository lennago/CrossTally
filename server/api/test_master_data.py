"""The master data the app counts with: articles, packs, units, containers, names."""

from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework import serializers

from api.checks import pruefe_nicht_aktiv
from django_project.testing import (
    STICHTAG,
    ApiGrundlagen,
    adresse,
    inventur_anlegen,
    jahresinventur,
    monatsinventur,
)
from inventur.models import Wiegung, Zaehlposition
from katalog.models import (
    Artikelstatus,
    Basiseinheit,
    Behaelter,
    Gebinde,
    Hausartikel,
    Ware,
    Warenfamilie,
)


class InaktiveArtikel(ApiGrundlagen):
    """The shelf sometimes holds seasonal goods that are currently not in the range.

    They should be countable, but only if the inventory counts their type.
    The same applies to discontinued ones as long as number and
    product are free in the house: delisted goods are still on the shelf too.
    Ignored was never a product.
    """

    def neue_ware(self, name, **abweichend):
        return Ware.objects.create(name=name, basiseinheit=self.stueck, **abweichend)

    def nicht_aktiv(self, ware, nummer, status=Artikelstatus.INAKTIV, art=None):
        return Hausartikel.objects.create(
            haus=self.haus,
            ware=ware,
            warengruppe=self.gruppe,
            artikelnummer=nummer,
            name=ware.name,
            status=status,
            inventurart=art or monatsinventur(),
        )

    def artikel(self):
        self.anmelden()
        return self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data["artikel"]

    def test_inaktive_stehen_hinter_allen_aktiven(self):
        self.nicht_aktiv(self.neue_ware("Artikel A"), "200001")
        eintraege = self.artikel()
        self.assertEqual(eintraege[-1]["name"], "Artikel A")
        self.assertFalse(eintraege[-1]["aktiv"])
        self.assertTrue(all(eintrag["aktiv"] for eintrag in eintraege[:-1]))

    def test_inaktiver_einer_anderen_art_fehlt(self):
        self.nicht_aktiv(self.neue_ware("Artikel G"), "200002", art=jahresinventur())
        self.assertNotIn("Artikel G", {eintrag["name"] for eintrag in self.artikel()})

    def ignoriert(self, name, nummer):
        ware = self.neue_ware(name, warenfamilie=Warenfamilie.nicht_zaehlbar())
        return self.nicht_aktiv(ware, nummer, Artikelstatus.IGNORIERT)

    def test_ignorierte_werden_nicht_angeboten(self):
        self.ignoriert("Artikel P", "200004")
        self.assertNotIn("Artikel P", {eintrag["name"] for eintrag in self.artikel()})

    def test_die_pruefung_meldet_als_liste_auch_ausserhalb_von_validate(self):
        """Like every check: DRF wraps the messages only from 'validate', and it also runs later."""
        artikel = self.ignoriert("Artikel P", "200004")

        with self.assertRaises(serializers.ValidationError) as abgewiesen:
            pruefe_nicht_aktiv(artikel, self.inventur)

        self.assertEqual(abgewiesen.exception.get_codes(), {"artikel": ["invalid"]})

    def test_eingestellte_mit_freiem_platz_stehen_ganz_hinten(self):
        self.nicht_aktiv(self.neue_ware("Artikel A"), "200001")
        self.nicht_aktiv(self.neue_ware("Artikel 0 alt"), "200003", Artikelstatus.EINGESTELLT)
        eintraege = self.artikel()
        self.assertEqual([e["name"] for e in eintraege[-2:]], ["Artikel A", "Artikel 0 alt"])
        self.assertTrue(eintraege[-1]["eingestellt"])
        # For an app from before the change: there it stands at the back as inactive.
        self.assertFalse(eintraege[-1]["aktiv"])
        self.assertFalse(any(e["eingestellt"] for e in eintraege[:-1]))

    def test_neu_belegte_nummer_oder_ware_nimmt_den_eingestellten_heraus(self):
        """There the new row is available. Two entries could not be told apart."""
        self.nicht_aktiv(
            self.neue_ware("Artikel C alt"), self.cola.artikelnummer, Artikelstatus.EINGESTELLT
        )
        alte_cola = self.nicht_aktiv(self.cola.ware, "200010", Artikelstatus.EINGESTELLT)
        eintraege = self.artikel()
        self.assertNotIn("Artikel C alt", {e["name"] for e in eintraege})
        self.assertNotIn(alte_cola.pk, {e["id"] for e in eintraege})

    def test_auch_ein_inaktiver_einer_anderen_art_haelt_den_platz(self):
        """It is not in the list itself. The house carries the number nonetheless."""
        self.nicht_aktiv(self.neue_ware("Artikel G"), "200011", art=jahresinventur())
        self.nicht_aktiv(self.neue_ware("Artikel G alt"), "200011", Artikelstatus.EINGESTELLT)
        self.assertNotIn("Artikel G alt", {e["name"] for e in self.artikel()})

    def test_von_zwei_eingestellten_derselben_ware_kommt_der_juengere(self):
        ware = self.neue_ware("Artikel D")
        self.nicht_aktiv(ware, "200012", Artikelstatus.EINGESTELLT)
        juenger = self.nicht_aktiv(ware, "200013", Artikelstatus.EINGESTELLT)
        treffer = [e["id"] for e in self.artikel() if e["name"] == "Artikel D"]
        self.assertEqual(treffer, [juenger.pk])

    def test_eingestellter_einer_anderen_art_fehlt(self):
        self.nicht_aktiv(
            self.neue_ware("Artikel G"), "200014", Artikelstatus.EINGESTELLT, jahresinventur()
        )
        self.assertNotIn("Artikel G", {e["name"] for e in self.artikel()})

    def test_rezepturartikel_ueber_inaktive_zutat_steht_hinten(self):
        """It hangs on its ingredient: if that is inactive, so is it, and it stays countable."""
        self.nachos.deaktivieren()
        eintraege = self.artikel()
        portion = next(e for e in eintraege if e["name"] == "Anteil N")
        self.assertFalse(portion["aktiv"])
        self.assertTrue(all(e["aktiv"] for e in eintraege[: eintraege.index(portion)]))

    def test_rezepturartikel_mit_eingestellter_zutat_faellt_weg(self):
        """Discontinued is over. The share could not be booked anywhere any more."""
        self.nachos.einstellen()
        self.assertNotIn("Anteil N", {eintrag["name"] for eintrag in self.artikel()})

    def test_rezepturartikel_ueber_inaktive_zutat_einer_anderen_art_fehlt(self):
        """As with the inactive house article: only if the inventory counts the type."""
        Hausartikel.objects.filter(pk=self.nachos.pk).update(inventurart=jahresinventur())
        self.nachos.deaktivieren()
        self.assertNotIn("Anteil N", {eintrag["name"] for eintrag in self.artikel()})

    def test_rezepturartikel_ueber_inaktive_zutat_laesst_sich_zaehlen(self):
        self.nachos.deaktivieren()
        self.anmelden()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.theke.pk,
                "artikel": self.portion.pk,
                "eingabemenge": "3",
            },
        )
        self.assertEqual(rsp.status_code, 201, rsp.data)
        # 3 portions of 140 g land on the inactive row. It thus appears in the clarification.
        self.assertEqual(self.inventur.mengen_je_hausartikel(), {self.nachos.pk: Decimal("420")})

    def test_rezepturartikel_mit_eingestellter_zutat_wird_abgewiesen(self):
        self.nachos.einstellen()
        self.anmelden()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {"inventur": self.inventur.pk, "ort": self.theke.pk, "artikel": self.portion.pk},
        )
        self.assertEqual(rsp.status_code, 400)
        self.assertIn("artikel", rsp.data)

    def test_angebotenen_inaktiven_artikel_zaehlen(self):
        ware = self.neue_ware("Artikel A")
        kiste = Gebinde.objects.create(ware=ware, name="Kiste", faktor_in_basiseinheit=Decimal("6"))
        artikel = self.nicht_aktiv(ware, "200006")
        self.anmelden()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.theke.pk,
                "artikel": artikel.pk,
                "gebinde": kiste.pk,
                "eingabemenge": "2",
            },
        )
        self.assertEqual(rsp.status_code, 201, rsp.data)

    def test_nicht_angebotene_werden_auch_beim_anlegen_abgewiesen(self):
        """The same rule on the server. The app is not the only one that can send."""
        gluehwein = self.nicht_aktiv(self.neue_ware("Artikel G"), "200007", art=jahresinventur())
        # Discontinued, and the number is by now carried by another row.
        ersetzt = self.nicht_aktiv(
            self.neue_ware("Artikel E"), self.cola.artikelnummer, Artikelstatus.EINGESTELLT
        )
        ignoriert = self.ignoriert("Artikel P", "200009")
        self.anmelden()
        for artikel in (gluehwein, ersetzt, ignoriert):
            with self.subTest(artikel=artikel.name):
                rsp = self.client.post(
                    adresse("zaehlposition-list"),
                    {"inventur": self.inventur.pk, "ort": self.theke.pk, "artikel": artikel.pk},
                )
                self.assertEqual(rsp.status_code, 400)
                self.assertIn("artikel", rsp.data)

    def test_eingestellter_mit_freiem_platz_laesst_sich_zaehlen(self):
        ware = self.neue_ware("Artikel E")
        kiste = Gebinde.objects.create(ware=ware, name="Kiste", faktor_in_basiseinheit=Decimal("6"))
        artikel = self.nicht_aktiv(ware, "200015", Artikelstatus.EINGESTELLT)
        self.anmelden()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.theke.pk,
                "artikel": artikel.pk,
                "gebinde": kiste.pk,
                "eingabemenge": "2",
            },
        )
        self.assertEqual(rsp.status_code, 201, rsp.data)
        self.assertTrue(Zaehlposition.objects.get(artikel=artikel).unerwartet)


class ErwarteteMenge(ApiGrundlagen):
    """The usual refill stock stands on the row as an input aid."""

    def setUp(self):
        super().setUp()
        vorgabe = self.cola.erwartet_an.get(ort=self.theke).gebinde_vorgaben.get()
        vorgabe.standard_menge = Decimal("6")
        vorgabe.save()

    def test_vorgabe_kommt_mit(self):
        self.anmelden()
        daten = self.client.get(adresse("inventur-detail", self.inventur.pk)).data
        zeile = daten["zaehlpositionen"][0]
        self.assertEqual(zeile["erwartete_menge"], "6.000")

    def test_vorgabe_bleibt_nach_dem_zaehlen_stehen(self):
        """The PWA replaces its row with the response. The aid must not vanish."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "2"})
        self.assertEqual(rsp.data["erwartete_menge"], "6.000")

    def test_ohne_vorgabe_bleibt_es_leer(self):
        self.cola.erwartet_an.get(ort=self.theke).gebinde_vorgaben.update(standard_menge=None)
        self.anmelden()
        daten = self.client.get(adresse("inventur-detail", self.inventur.pk)).data
        self.assertIsNone(daten["zaehlpositionen"][0]["erwartete_menge"])


class ReihenfolgeDerZaehlliste(ApiGrundlagen):
    """Counting happens in the order the goods stand on the shelf."""

    def test_stellung_kommt_beim_anlegen_aus_der_erwartung(self):
        """A **snapshot**: whoever re-sorts the counting list later turns nothing running around."""
        erwartung = self.cola.erwartet_an.get(ort=self.theke)
        erwartung.sortierung = 3
        erwartung.save()
        neue = inventur_anlegen(self.haus, stichtag=STICHTAG + timedelta(1))
        neue.zaehlpositionen_anlegen()
        neue.zaehlende.add(self.zaehler)
        neue.zaehlung_starten()

        self.anmelden()
        daten = self.client.get(adresse("inventur-detail", neue.pk)).data
        self.assertEqual(daten["zaehlpositionen"][0]["sortierung"], 3)

        # Re-sorting does not act retroactively.
        erwartung.sortierung = 9
        erwartung.save()
        daten = self.client.get(adresse("inventur-detail", neue.pk)).data
        self.assertEqual(daten["zaehlpositionen"][0]["sortierung"], 3)

    def test_unerwartetes_rutscht_ans_ende(self):
        self.anmelden()
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.inventur.pk,
                "ort": self.lager.pk,
                "artikel": self.cola.pk,
                "gebinde": self.einzeln.pk,
            },
        )
        self.assertEqual(rsp.status_code, 201, rsp.data)
        self.assertEqual(rsp.data["sortierung"], 10_000)


class HausZaehltAnders(ApiGrundlagen):
    """Kino Ost carries Artikel C in litres, one litre is two bottles."""

    def setUp(self):
        super().setUp()
        Hausartikel.objects.filter(pk=self.cola.pk).update(
            basiseinheit=Basiseinheit.objects.get(name="Liter"), faktor_zur_ware=Decimal("2")
        )
        self.anmelden()

    def test_die_app_bekommt_die_einheit_des_hauses(self):
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        artikel = next(eintrag for eintrag in daten["artikel"] if eintrag["id"] == self.cola.pk)
        self.assertEqual(artikel["einheit"], "LITER")
        # The crate holds 20 bottles, for the house that is 10 litres.
        kasten = next(g for g in artikel["gebinde"] if g["name"] == "Kasten")
        self.assertEqual(kasten["faktor_in_basiseinheit"], "10.000")

    def test_ein_gebinde_wird_nicht_auf_die_stellen_des_hauses_gerundet(self):
        """A box of 2.4 kg in a house that counts pieces of 125 g is 19.2 pieces, not 19."""
        kilo = Basiseinheit.objects.get(name="kg")
        ware = Ware.objects.create(name="Ware K", basiseinheit=kilo)
        Gebinde.objects.create(ware=ware, name="Karton", faktor_in_basiseinheit=Decimal("2.4"))
        Hausartikel.objects.create(
            haus=self.haus,
            ware=ware,
            warengruppe=self.gruppe,
            artikelnummer="101009",
            name="Ware K im Stück",
            basiseinheit=self.stueck,
            faktor_zur_ware=Decimal("0.125"),
        )
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        artikel = next(eintrag for eintrag in daten["artikel"] if eintrag["name"] == "Ware K")
        self.assertEqual(artikel["gebinde"][0]["faktor_in_basiseinheit"], "19.200")

    def test_die_menge_kommt_in_der_einheit_des_hauses(self):
        position = self.inventur.zaehlpositionen.get(artikel=self.cola)
        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"})
        self.assertEqual(rsp.status_code, 200)
        self.assertEqual(rsp.data["einheit"], "LITER")
        self.assertEqual(rsp.data["menge_basiseinheit"], "30.000")

    def test_die_zeile_nennt_ihr_gebinde_in_der_einheit_des_hauses(self):
        """Next to "LITER" the crate holds 10, as in the master data, not the product's 20."""
        position = self.inventur.zaehlpositionen.get(artikel=self.cola)
        daten = self.client.get(adresse("inventur-detail", self.inventur.pk)).data
        zeile = next(z for z in daten["zaehlpositionen"] if z["id"] == position.pk)
        self.assertEqual(zeile["einheit"], "LITER")
        self.assertEqual(zeile["gebinde"]["faktor_in_basiseinheit"], "10.000")

        rsp = self.client.patch(adresse("zaehlposition-detail", position.pk), {"eingabemenge": "3"})
        self.assertEqual(rsp.data["gebinde"]["faktor_in_basiseinheit"], "10.000")


class GrossesGebindeImHaus(ApiGrundlagen):
    """Every pack the catalog accepts reaches the app, however large it is in the house's unit.

    The field kept the model's ten digits. A silo of 10,000 kg in a house
    that counts in g reads ten million there, and every answer with its row
    ended in a server error, the PATCH after saving (until 10/2026). The app
    sent the quantity again on every sync and could no longer load the
    inventory.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.kilo = Basiseinheit.objects.get(name="kg")
        ware = Ware.objects.create(name="Ware K", basiseinheit=cls.kilo)
        cls.silo = Gebinde.objects.create(
            ware=ware, name="Silo", faktor_in_basiseinheit=Decimal("10000")
        )
        in_gramm = Hausartikel.objects.create(
            haus=cls.haus,
            ware=ware,
            warengruppe=cls.gruppe,
            artikelnummer="101009",
            name="Ware K in g",
            basiseinheit=cls.gramm,
        )
        cls.zeile = Zaehlposition.objects.create(
            inventur=cls.inventur,
            ort=cls.lager,
            artikel=in_gramm,
            gebinde=cls.silo,
            unerwartet=True,
        )

    def setUp(self):
        super().setUp()
        self.anmelden()

    def faktor_in(self, zeilen, pk) -> str:
        return next(zeile for zeile in zeilen if zeile["id"] == pk)["gebinde"][
            "faktor_in_basiseinheit"
        ]

    def test_die_inventur_laedt_mit_der_zeile(self):
        rsp = self.client.get(adresse("inventur-detail", self.inventur.pk))

        self.assertEqual(rsp.status_code, 200)
        self.assertEqual(self.faktor_in(rsp.data["zaehlpositionen"], self.zeile.pk), "10000000.000")

    def test_die_zeile_allein_und_im_abgleich(self):
        einzeln = self.client.get(adresse("zaehlposition-detail", self.zeile.pk))
        liste = self.client.get(adresse("zaehlposition-list"), {"inventur": self.inventur.pk})

        self.assertEqual(einzeln.status_code, 200)
        self.assertEqual(einzeln.data["gebinde"]["faktor_in_basiseinheit"], "10000000.000")
        self.assertEqual(self.faktor_in(liste.data, self.zeile.pk), "10000000.000")

    def test_die_menge_bekommt_ihre_antwort(self):
        rsp = self.client.patch(
            adresse("zaehlposition-detail", self.zeile.pk), {"eingabemenge": "2"}
        )

        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.assertEqual(rsp.data["eingabemenge"], "2.000")
        self.assertEqual(rsp.data["gebinde"]["faktor_in_basiseinheit"], "10000000.000")

    def test_die_stammdaten_nennen_es(self):
        rsp = self.client.get(adresse("inventur-stammdaten", self.inventur.pk))

        self.assertEqual(rsp.status_code, 200)
        artikel = next(eintrag for eintrag in rsp.data["artikel"] if eintrag["name"] == "Ware K")
        self.assertEqual(artikel["gebinde"][0]["faktor_in_basiseinheit"], "10000000.000")

    def test_auch_das_groesste_das_der_katalog_fasst(self):
        """The largest pack, in a house whose piece is the smallest factor the article takes."""
        ware = Ware.objects.create(name="Ware W", basiseinheit=self.kilo)
        gebinde = Gebinde.objects.create(
            ware=ware, name="Lager", faktor_in_basiseinheit=Decimal("9999999.999")
        )
        im_stueck = Hausartikel.objects.create(
            haus=self.haus,
            ware=ware,
            warengruppe=self.gruppe,
            artikelnummer="101010",
            name="Ware W im Stück",
            basiseinheit=self.stueck,
            faktor_zur_ware=Decimal("0.000000000001"),
        )
        zeile = Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.theke, artikel=im_stueck, gebinde=gebinde
        )
        erwartet = "9999999999000000000.000"

        inventur = self.client.get(adresse("inventur-detail", self.inventur.pk))
        stammdaten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk))

        self.assertEqual(self.faktor_in(inventur.data["zaehlpositionen"], zeile.pk), erwartet)
        artikel = next(e for e in stammdaten.data["artikel"] if e["name"] == "Ware W")
        self.assertEqual(artikel["gebinde"][0]["faktor_in_basiseinheit"], erwartet)


class RezepturartikelInDenStammdaten(ApiGrundlagen):
    def test_rezepturartikel_ist_gekennzeichnet(self):
        """Its quantity is only distributed at closing. A sum says nothing before."""
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        nach_name = {artikel["name"]: artikel for artikel in daten["artikel"]}
        self.assertTrue(nach_name["Anteil N"]["ist_rezepturartikel"])
        self.assertFalse(nach_name["Artikel C 0,33"]["ist_rezepturartikel"])


class NamenDerWare(ApiGrundlagen):
    """When counting, the product is on the shelf, not the Compeso record."""

    def test_angezeigt_wird_der_ware(self):
        self.anmelden()
        zeile = self.client.get(adresse("inventur-detail", self.inventur.pk)).data[
            "zaehlpositionen"
        ][0]
        self.assertEqual(zeile["artikel"], "Artikel C 0,33")
        self.assertEqual(zeile["artikel_im_haus"], "Artikel C 0,33 Flasche")

    def test_stammdaten_fuehren_beide_namen_der_rezepturartikel_nur_seinen(self):
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        je_artikel = {a["id"]: (a["name"], a["name_im_haus"]) for a in daten["artikel"]}
        self.assertEqual(je_artikel[self.cola.pk], ("Artikel C 0,33", "Artikel C 0,33 Flasche"))
        self.assertEqual(
            je_artikel[self.portion.pk],
            ("Anteil N", ""),
            "Ein Rezepturartikel gehört keinem Haus und hat nur seinen eigenen Namen.",
        )


class BehaelterDerHaeuser(ApiGrundlagen):
    """Three groups in the app: on the article, in this house, in other houses.

    A container without a house that only hangs on other articles is not
    available: the spray can never holds anything but Posten S. The server
    checks the same rule by which the app builds its selection.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.eimer = Behaelter.objects.create(name="Eimer", tara=Decimal("300"))
        cls.eimer.haeuser.add(cls.haus)
        cls.wanne = Behaelter.objects.create(name="Wanne", tara=Decimal("900"))
        cls.wanne.haeuser.add(cls.fremdes_haus)
        cls.flasche = Behaelter.objects.create(name="Druckflasche", tara=Decimal("120"))
        sahne = Ware.objects.create(name="Posten S", basiseinheit=cls.gramm, abwiegbar=True)
        sahne.behaelter.add(cls.flasche)

    def waage(self) -> Zaehlposition:
        return Zaehlposition.objects.create(
            inventur=self.inventur, ort=self.theke, artikel=self.nachos, unerwartet=True
        )

    def test_stammdaten_sagen_wie_jeder_behaelter_zum_haus_steht(self):
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        lage = {b["name"]: b["haus"] for b in daten["behaelter"]}
        self.assertEqual(lage["Eimer"], "dieses")
        self.assertEqual(lage["Wanne"], "anderes")
        self.assertEqual(lage["Druckflasche"], "", "Ohne Haus steht er nur bei seiner Ware.")
        self.assertEqual(lage["Schale"], "")
        # On the article itself still only what is assigned to it. That is the first group.
        nachos = next(a for a in daten["artikel"] if a["id"] == self.nachos.pk)
        self.assertCountEqual(nachos["behaelter"], [self.schale.pk, Behaelter.ohne_behaelter().pk])

    def test_gewogen_wird_nur_in_dem_was_zur_wahl_steht(self):
        self.anmelden()
        position = self.waage()
        faelle = (
            ("dem Artikel zugeordnet", self.schale, 201),
            ("Ohne Behälter", Behaelter.ohne_behaelter(), 201),
            ("aus diesem Haus", self.eimer, 201),
            ("aus einem anderen Haus geliehen", self.wanne, 201),
            ("ohne Haus, an einer anderen Ware", self.flasche, 400),
        )
        for fall, behaelter, status in faelle:
            with self.subTest(fall=fall):
                antwort = self.client.post(
                    adresse("wiegung-list"),
                    {
                        "zaehlposition": position.pk,
                        "brutto_gramm": "900",
                        "behaelter": behaelter.pk,
                    },
                )
                self.assertEqual(antwort.status_code, status, antwort.data)
        self.assertEqual(position.wiegungen.count(), 4)

    def test_auch_eine_berichtigung_prueft_den_behaelter(self):
        self.anmelden()
        wiegung = Wiegung.objects.create(
            zaehlposition=self.waage(), brutto_gramm=Decimal("900"), behaelter=self.schale
        )
        antwort = self.client.patch(
            adresse("wiegung-detail", wiegung.pk), {"behaelter": self.flasche.pk}
        )
        self.assertEqual(antwort.status_code, 400)
        self.assertIn("behaelter", antwort.data)

    def test_die_stammdaten_fragen_nicht_je_behaelter(self):
        self.anmelden()
        ziel = adresse("inventur-stammdaten", self.inventur.pk)
        self.client.get(ziel)
        with CaptureQueriesContext(connection) as wenige:
            self.client.get(ziel)
        for i in range(5):
            Behaelter.objects.create(name=f"Kiste {i}", tara=Decimal("50")).haeuser.add(self.haus)
        with CaptureQueriesContext(connection) as viele:
            self.client.get(ziel)
        self.assertEqual(len(viele), len(wenige))
