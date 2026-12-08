"""Which inventories the app sees, and the tabs of their rows per type."""

from datetime import timedelta
from decimal import Decimal
from http import HTTPStatus

from accounts.models import CustomUser
from django_project.testing import (
    STICHTAG,
    ApiGrundlagen,
    adresse,
    inventur_anlegen,
    jahresinventur,
    monatsinventur,
)
from katalog.models import (
    Erwartung,
    Hausartikel,
    Inventurart,
    Rezepturkomponente,
)
from organisation.models import Bereich, Ort


class InventurenSehen(ApiGrundlagen):
    def test_nur_zugeordnete(self):
        self.anmelden(self.fremder)
        self.assertEqual(self.client.get(adresse("inventur-list")).data, [])

        self.anmelden()
        ergebnisse = self.client.get(adresse("inventur-list")).data
        self.assertEqual([eintrag["id"] for eintrag in ergebnisse], [self.inventur.pk])
        self.assertTrue(ergebnisse[0]["zaehlbar"])
        self.assertEqual(ergebnisse[0]["anzahl_positionen"], 1)

    def test_admin_sieht_alles_ohne_zuordnung(self):
        admin = CustomUser.objects.create_superuser(
            username="admin",
            password="geheim",
            email="admin@example.org",
            first_name="Ada",
            last_name="Admin",
        )
        self.anmelden(admin)
        self.assertEqual(len(self.client.get(adresse("inventur-list")).data), 1)

    def test_fuehrungskraft_ohne_zuordnung_sieht_nichts(self):
        """Unlike in the web interface, only whoever is entered counts here."""
        chef = CustomUser.objects.create_user(
            username="chef",
            password="geheim",
            email="chef@example.org",
            first_name="Chris",
            last_name="Chef",
            is_staff=True,
        )
        self.anmelden(chef)
        self.assertEqual(self.client.get(adresse("inventur-list")).data, [])

    def test_abgeschlossene_taucht_nicht_mehr_auf(self):
        self.inventur.abschliessen()
        self.anmelden()
        self.assertEqual(self.client.get(adresse("inventur-list")).data, [])

    def test_in_vorbereitung_taucht_noch_nicht_auf(self):
        """Only "Start counting" releases. Before that the target stock is not in place."""
        self.inventur.zurueck_in_vorbereitung()
        self.anmelden()
        self.assertEqual(self.client.get(adresse("inventur-list")).data, [])
        self.assertEqual(
            self.client.get(adresse("inventur-detail", self.inventur.pk)).status_code, 404
        )

    def test_detail_bringt_die_zaehlpositionen_mit(self):
        self.anmelden()
        daten = self.client.get(adresse("inventur-detail", self.inventur.pk)).data
        self.assertEqual(daten["haus"], "Kino Ost")
        position = daten["zaehlpositionen"][0]
        self.assertEqual(position["artikel"], "Artikel C 0,33")
        self.assertEqual(position["ort"]["name"], "Thekenfront")
        self.assertEqual(position["gebinde"]["name"], "Kasten")
        self.assertEqual(position["einheit"], "STUECK")
        self.assertIsNone(position["menge_basiseinheit"])

    def test_fremde_inventur_bleibt_verborgen(self):
        self.anmelden(self.fremder)
        self.assertEqual(
            self.client.get(adresse("inventur-detail", self.inventur.pk)).status_code, 404
        )

    def test_stammdaten_fuers_offline_anlegen(self):
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        # By area, then location: "Lager" comes before "Theke".
        self.assertEqual([ort["name"] for ort in daten["orte"]], ["Trockenlager", "Thekenfront"])
        namen = {artikel["name"] for artikel in daten["artikel"]}
        self.assertEqual(namen, {"Artikel C 0,33", "Artikel N", "Anteil N"})

        cola = next(a for a in daten["artikel"] if a["name"] == "Artikel C 0,33")
        self.assertEqual({g["name"] for g in cola["gebinde"]}, {"Kasten", "Flasche"})
        nachos = next(a for a in daten["artikel"] if a["name"] == "Artikel N")
        self.assertTrue(nachos["wird_gewogen"])
        self.assertIn(self.schale.pk, nachos["behaelter"])

    def test_stammdaten_nennen_auch_orte_ohne_erwartung(self):
        """The app shows such a location from here. No row of the inventory names it."""
        self.assertFalse(Erwartung.objects.filter(ort=self.lager).exists())
        self.assertFalse(self.inventur.zaehlpositionen.filter(ort=self.lager).exists())
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        self.assertIn(
            {"id": self.lager.pk, "name": "Trockenlager", "bereich": "Lager"},
            [dict(ort) for ort in daten["orte"]],
        )

    def test_rezepturartikel_ohne_ware_im_haus_faellt_weg(self):
        """Without a resolvable recipe the counted quantity could not be distributed."""
        self.cola.deaktivieren()
        self.nachos.einstellen()
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        namen = {artikel["name"]: artikel for artikel in daten["artikel"]}
        self.assertNotIn("Anteil N", namen)
        # The inactive product stays countable, at the back, as an inactive
        # article. The discontinued one too, but as an ingredient it carries nothing.
        self.assertFalse(namen["Artikel C 0,33"]["aktiv"])
        self.assertTrue(namen["Artikel N"]["eingestellt"])

    def test_liste_der_positionen_nur_in_der_zaehlung(self):
        """Like the list of inventories. A single row, by contrast, stays reachable."""
        self.anmelden()
        position = self.inventur.zaehlpositionen.get()
        self.inventur.zurueck_in_vorbereitung()
        liste = self.client.get(adresse("zaehlposition-list"), {"inventur": self.inventur.pk})
        self.assertEqual(liste.data, [])
        self.assertEqual(
            self.client.get(adresse("zaehlposition-detail", position.pk)).status_code, 200
        )


class ReiterDerZeilen(ApiGrundlagen):
    """The app shows a tab per type the inventory counts and sorts the rows by 'inventurart'."""

    def setUp(self):
        super().setUp()
        self.inventur.zaehlpositionen.all().delete()
        self.inventur.inventurarten.set([monatsinventur(), jahresinventur()])
        Erwartung.objects.create(ort=self.theke, artikel=self.portion)
        self.inventur.zaehlpositionen_anlegen()

    def reiter(self) -> dict[str, int | None]:
        daten = self.client.get(adresse("inventur-detail", self.inventur.pk)).data
        return {zeile["artikel"]: zeile["inventurart"] for zeile in daten["zaehlpositionen"]}

    def test_die_liste_nennt_die_arten_in_ihrer_reihenfolge(self):
        monat, jahr = monatsinventur(), jahresinventur()
        jahr.verschieben(-1)
        self.anmelden()
        eintraege = {e["id"]: e for e in self.client.get(adresse("inventur-list")).data}
        eintrag = eintraege[self.inventur.pk]
        self.assertEqual(
            eintrag["inventurarten"],
            [{"id": jahr.pk, "name": "Jahresinventur"}, {"id": monat.pk, "name": "Monatsinventur"}],
        )
        self.assertEqual(eintrag["arten_anzeige"], "Jahresinventur + Monatsinventur")

    def test_zeile_nennt_die_art_ihres_artikels(self):
        self.anmelden()
        monat, jahr = monatsinventur().pk, jahresinventur().pk
        self.assertEqual(self.reiter(), {"Artikel C 0,33": monat, "Anteil N": monat})
        self.cola.inventurart_setzen(jahresinventur())
        self.assertEqual(self.reiter(), {"Artikel C 0,33": jahr, "Anteil N": monat})

    def test_rezepturartikel_steht_im_ersten_reiter_seiner_zutaten(self):
        """In the order of the inventory's types, wherever an ingredient is due."""
        self.anmelden()
        Rezepturkomponente.objects.create(
            rezepturartikel=self.portion,
            ware=self.ware,
            menge_in_basiseinheit=Decimal("1"),
        )
        self.nachos.inventurart_setzen(jahresinventur())
        self.assertEqual(self.reiter()["Anteil N"], monatsinventur().pk)
        self.cola.inventurart_setzen(jahresinventur())
        self.assertEqual(self.reiter()["Anteil N"], jahresinventur().pk)

    def test_ueber_alle_inventuren_nennt_jede_zeile_den_reiter_ihrer_inventur(self):
        """'?geaendert_seit=' alone answers for every inventory the account counts in.

        Kino Süd carries the ingredient in the annual inventory, Kino Ost in
        the monthly one: the same recipe article stands in another tab there.
        """
        theke_sued = Ort.objects.create(
            name="Theke Süd", bereich=Bereich.objects.create(name="Theke", haus=self.fremdes_haus)
        )
        Hausartikel.objects.create(
            haus=self.fremdes_haus,
            ware=self.nachos_ware,
            warengruppe=self.gruppe,
            artikelnummer="101002",
            name="Artikel N lose",
            inventurart=jahresinventur(),
        )
        Erwartung.objects.create(ort=theke_sued, artikel=self.portion)
        sued = inventur_anlegen(
            self.fremdes_haus, monatsinventur(), jahresinventur(), stichtag=STICHTAG
        )
        sued.zaehlpositionen_anlegen()
        self.zaehler.haeuser.add(self.fremdes_haus)
        sued.zaehlende.add(self.zaehler)
        sued.zaehlung_starten()
        self.anmelden()

        rsp = self.client.get(adresse("zaehlposition-list"), {"geaendert_seit": "2000-01-01T00:00"})

        self.assertEqual(rsp.status_code, 200, rsp.data)
        reiter = {
            (zeile["inventur_id"], zeile["artikel"]): zeile["inventurart"] for zeile in rsp.data
        }
        self.assertEqual(reiter[(self.inventur.pk, "Anteil N")], monatsinventur().pk)
        self.assertEqual(reiter[(sued.pk, "Anteil N")], jahresinventur().pk)

    def test_artikel_einer_art_ausserhalb_steht_unter_seiner_art(self):
        """Counted on top. The app shows it in its first tab and names the type."""
        becher = Inventurart.objects.create(name="Becherinventur")
        self.cola.inventurart_setzen(becher)
        self.anmelden()
        self.assertEqual(self.reiter()["Artikel C 0,33"], becher.pk)

    def test_stammdaten_sagen_es_fuer_selbst_angelegte_zeilen(self):
        self.nachos.inventurart_setzen(jahresinventur())
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", self.inventur.pk)).data
        nach_name = {artikel["name"]: artikel["inventurart"] for artikel in daten["artikel"]}
        monat, jahr = monatsinventur().pk, jahresinventur().pk
        self.assertEqual(nach_name, {"Artikel C 0,33": monat, "Artikel N": jahr, "Anteil N": jahr})
        # The search names a type by this, also one the inventory does not count.
        self.assertEqual(
            [art["name"] for art in daten["inventurarten"]], ["Monatsinventur", "Jahresinventur"]
        )

    def test_angelegte_zeile_bringt_es_in_der_antwort_mit(self):
        self.cola.inventurart_setzen(jahresinventur())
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
        self.assertEqual(rsp.data["inventurart"], jahresinventur().pk)


class DritteInventurart(ApiGrundlagen):
    """An inventory of a third type alone: the app sees its name and only its products."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.becher = Inventurart.objects.create(name="Becherinventur")
        cls.nachos.inventurart_setzen(cls.becher)

    def setUp(self):
        super().setUp()
        self.eigene = inventur_anlegen(self.haus, self.becher, stichtag=STICHTAG + timedelta(1))
        self.eigene.zaehlpositionen_anlegen()
        self.eigene.zaehlende.add(self.zaehler)
        self.eigene.zaehlung_starten()

    def test_die_liste_nennt_den_namen_der_art(self):
        self.anmelden()
        eintraege = {e["id"]: e for e in self.client.get(adresse("inventur-list")).data}
        eintrag = eintraege[self.eigene.pk]
        self.assertEqual(
            eintrag["inventurarten"], [{"id": self.becher.pk, "name": "Becherinventur"}]
        )
        self.assertEqual(eintrag["arten_anzeige"], "Becherinventur")
        self.assertIn("Becherinventur", eintrag["bezeichnung"])

    def test_ein_inaktiver_ausserhalb_der_art_wird_abgewiesen(self):
        """Inactive and not of this type: not due, as an annual article in the month."""
        self.cola.deaktivieren()
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", self.eigene.pk)).data
        self.assertNotIn("Artikel C 0,33", {eintrag["name"] for eintrag in daten["artikel"]})
        rsp = self.client.post(
            adresse("zaehlposition-list"),
            {
                "inventur": self.eigene.pk,
                "ort": self.theke.pk,
                "artikel": self.cola.pk,
                "gebinde": self.kasten.pk,
            },
        )
        self.assertEqual(rsp.status_code, HTTPStatus.BAD_REQUEST, rsp.data)

    def test_ohne_die_art_fehlt_ihr_inaktiver_artikel(self):
        """No type includes another: monthly and annual together still lack the cups."""
        self.nachos.deaktivieren()
        jahr = inventur_anlegen(
            self.haus, monatsinventur(), jahresinventur(), stichtag=STICHTAG + timedelta(2)
        )
        jahr.zaehlende.add(self.zaehler)
        jahr.zaehlung_starten()
        self.anmelden()
        daten = self.client.get(adresse("inventur-stammdaten", jahr.pk)).data
        self.assertNotIn("Artikel N", {eintrag["name"] for eintrag in daten["artikel"]})

    def test_die_positionen_sind_nur_die_der_art(self):
        """Artikel C is expected at the counter, but the inventory does not count it."""
        Erwartung.objects.create(ort=self.theke, artikel=self.nachos, wiegen_erwartet=True)
        self.eigene.zurueck_in_vorbereitung()
        self.eigene.zaehlpositionen_anlegen()
        self.eigene.zaehlung_starten()
        self.anmelden()
        daten = self.client.get(adresse("inventur-detail", self.eigene.pk)).data
        self.assertEqual(
            [(zeile["artikel"], zeile["inventurart"]) for zeile in daten["zaehlpositionen"]],
            [("Artikel N", self.becher.pk)],
        )
