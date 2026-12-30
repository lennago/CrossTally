"""A new inventory type reaches the counting app: the rows that stand in its tab are touched.

The app reads the tab from the row ('ZaehlpositionSerializer.get_inventurart')
and fetches only rows that changed since its last sync. The type hangs on the
house article, so a change touched no row, and the article stayed in the old
tab until the app loaded the inventory anew. A recipe article has the types of
its ingredients. It changes its tab with its recipe as well, and with what the
house carries for an ingredient.
"""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from django_project.testing import (
    bestand,
    einheit,
    hausartikel,
    jahresinventur,
    laufende_inventur,
    monatsinventur,
    warengruppe,
)

from .models import Artikelstatus, Inventurart, Rezepturartikel, Rezepturkomponente
from .ware_merge import zusammenfuehren
from .ware_split import aufteilen


class LaufendeZeilen(TestCase):
    """Kino Nord counts C, D and the portion, made of D. Kino Ost counts C. All monthly."""

    @classmethod
    def setUpTestData(cls):
        cls.monat = monatsinventur()
        cls.jahr = jahresinventur()
        cls.stueck = einheit()
        cls.gruppe = warengruppe("Warengruppe G")
        cls.nord, cls.ost = bestand.haus("Kino Nord"), bestand.haus("Kino Ost")
        cls.ware_c = bestand.ware("Artikel C", cls.stueck)
        cls.ware_d = bestand.ware("Ware D", cls.stueck)
        cls.c_nord = hausartikel(cls.nord, cls.ware_c, "101001", warengruppe=cls.gruppe)
        cls.c_ost = hausartikel(cls.ost, cls.ware_c, "101001", warengruppe=warengruppe("Gruppe O"))
        cls.d = hausartikel(cls.nord, cls.ware_d, "101002", warengruppe=cls.gruppe)
        cls.portion = Rezepturartikel.objects.create(name="Portion N", basiseinheit=cls.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=cls.portion, ware=cls.ware_d, menge_in_basiseinheit=Decimal("1")
        )
        # Counted unexpectedly: no counting list names any of them.
        cls.zeilen = {}
        for haus, artikel in (
            (cls.nord, (cls.c_nord, cls.d, cls.portion)),
            (cls.ost, (cls.c_ost,)),
        ):
            inventur = laufende_inventur(haus, cls.monat, cls.jahr)
            ort = bestand.ort(haus, "Theke")
            for einer in artikel:
                cls.zeilen[einer.pk] = inventur.zaehlpositionen.create(
                    ort=ort, artikel_id=einer.pk, eingabemenge=Decimal("1")
                )
        cls.frueher = timezone.now() - timedelta(hours=1)
        for zeile in cls.zeilen.values():
            type(zeile).objects.filter(pk=zeile.pk).update(zuletzt_geaendert=cls.frueher)

    def beruehrt(self, aendern) -> set[str]:
        """The names of the articles whose rows the app fetches after 'aendern'."""
        with self.captureOnCommitCallbacks(execute=True):
            aendern()
        namen = set()
        for zeile in self.zeilen.values():
            zeile.refresh_from_db()
            if zeile.zuletzt_geaendert > self.frueher:
                namen.add(f"{zeile.artikel.name} {zeile.inventur.haus.name}")
        return namen


class ZeilenBeimArtwechsel(LaufendeZeilen):
    """The type of an article changes, on every path that changes one."""

    def test_die_ganze_ware_in_jedem_haus(self):
        self.assertEqual(
            self.beruehrt(lambda: self.ware_c.inventurart_setzen(self.jahr)),
            {f"{self.c_nord.name} Kino Nord", f"{self.c_ost.name} Kino Ost"},
        )

    def test_nur_der_eine_artikel(self):
        self.assertEqual(
            self.beruehrt(lambda: self.c_nord.inventurart_setzen(self.jahr)),
            {f"{self.c_nord.name} Kino Nord"},
        )

    def test_der_rezepturartikel_folgt_seiner_zutat(self):
        self.assertEqual(
            self.beruehrt(lambda: self.d.inventurart_setzen(self.jahr)),
            {f"{self.d.name} Kino Nord", "Portion N Kino Nord"},
        )

    def test_die_warengruppe(self):
        self.assertEqual(
            self.beruehrt(lambda: self.gruppe.inventurart_setzen(self.jahr)),
            {f"{self.c_nord.name} Kino Nord", f"{self.d.name} Kino Nord", "Portion N Kino Nord"},
        )

    def test_eine_geloeschte_art(self):
        """An inventory never counted it, but the app names the type of what came on top."""
        dritte = Inventurart.objects.create(name="Becherinventur", reihenfolge=9)
        self.c_ost.inventurart_setzen(dritte)
        self.assertEqual(
            self.beruehrt(lambda: dritte.loeschen(self.monat)), {f"{self.c_ost.name} Kino Ost"}
        )

    def test_beim_zusammenfuehren_zieht_der_rezepturartikel_mit(self):
        """D goes into a product of the annual inventory, and the portion made of it follows."""
        ziel = bestand.ware("Ware E", self.stueck)
        hausartikel(self.ost, ziel, "101005", warengruppe=self.gruppe, inventurart=self.jahr)
        self.assertIn(
            "Portion N Kino Nord", self.beruehrt(lambda: zusammenfuehren(self.ware_d, ziel))
        )

    def test_ohne_wechsel_bleibt_alles(self):
        self.assertEqual(self.beruehrt(lambda: self.ware_c.inventurart_setzen(self.monat)), set())


class ZeilenBeiAndererZutat(LaufendeZeilen):
    """No type changes, but the ingredients the portion takes its types from do.

    Beside D the portion holds F, counted yearly, so it stands in two tabs.
    No row names F itself.
    """

    PORTION = "Portion N Kino Nord"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.ware_f = bestand.ware("Ware F", cls.stueck)
        cls.f = hausartikel(
            cls.nord, cls.ware_f, "101006", warengruppe=cls.gruppe, inventurart=cls.jahr
        )
        cls.zutat_f = Rezepturkomponente.objects.create(
            rezepturartikel=cls.portion, ware=cls.ware_f, menge_in_basiseinheit=Decimal("1")
        )
        cls.verwaltung = CustomUser.objects.create_superuser(
            "verwaltung", "verwaltung@example.org", "probe"
        )

    def ohne_f_senden(self, adresse: str) -> None:
        """The recipe's page as it stands, with F ticked for removal."""
        self.client.force_login(self.verwaltung)
        zutat_d = self.portion.komponenten.get(ware=self.ware_d)
        daten = {
            "name": self.portion.name,
            "basiseinheit": self.stueck.pk,
            "komponenten-TOTAL_FORMS": 2,
            "komponenten-INITIAL_FORMS": 2,
            "komponenten-MIN_NUM_FORMS": 0,
            "komponenten-MAX_NUM_FORMS": 1000,
            "komponenten-1-DELETE": "on",
        }
        for nummer, zutat in enumerate((zutat_d, self.zutat_f)):
            daten |= {
                f"komponenten-{nummer}-id": zutat.pk,
                f"komponenten-{nummer}-rezepturartikel": self.portion.pk,
                f"komponenten-{nummer}-ware": zutat.ware_id,
                f"komponenten-{nummer}-menge_in_basiseinheit": "1",
            }
        antwort = self.client.post(reverse(adresse, args=[self.portion.pk]), daten)
        self.assertEqual(antwort.status_code, 302)
        self.assertFalse(self.portion.komponenten.filter(ware=self.ware_f).exists())

    def test_die_rezeptur_verliert_eine_zutat(self):
        self.assertEqual(
            self.beruehrt(lambda: self.ohne_f_senden("rezepturartikel_edit")), {self.PORTION}
        )

    def test_in_der_verwaltung_ebenso(self):
        adresse = "admin:katalog_rezepturartikel_change"
        self.assertEqual(self.beruehrt(lambda: self.ohne_f_senden(adresse)), {self.PORTION})

    def test_eine_zutat_wird_eingestellt(self):
        self.assertEqual(self.beruehrt(self.f.einstellen), {self.PORTION})

    def test_eine_zutat_kommt_zurueck(self):
        self.f.einstellen()
        self.assertEqual(self.beruehrt(self.f.aktivieren), {self.PORTION})

    def test_eine_inaktive_zutat_zaehlt_weiter_mit(self):
        """Still carried, so the portion keeps its tabs, and nothing is fetched for it."""
        self.assertEqual(self.beruehrt(self.f.deaktivieren), set())

    def test_eine_zutat_kommt_neu_ins_haus(self):
        ware = bestand.ware("Ware G", self.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=self.portion, ware=ware, menge_in_basiseinheit=Decimal("1")
        )
        self.assertEqual(
            self.beruehrt(lambda: hausartikel(self.nord, ware, "101007", warengruppe=self.gruppe)),
            {self.PORTION},
        )

    def test_eine_zutat_wird_geloescht(self):
        self.assertEqual(self.beruehrt(self.f.delete), {self.PORTION})

    def test_eine_zutat_wird_zu_einer_anderen_ware(self):
        self.f.ware = bestand.ware("Ware H", self.stueck)
        self.assertEqual(self.beruehrt(self.f.save), {self.PORTION})

    def test_eine_zutat_geht_beim_aufteilen(self):
        self.assertEqual(
            self.beruehrt(lambda: aufteilen(self.ware_f, "Ware F", "Ware F2", [self.f])),
            {self.PORTION},
        )

    def test_ein_anderes_haus_geht_die_portion_nichts_an(self):
        artikel = hausartikel(self.ost, self.ware_f, "101006", warengruppe=self.gruppe)
        self.assertEqual(self.beruehrt(artikel.einstellen), set())

    def test_der_platz_in_der_zaehlliste_bleibt(self):
        """Discontinued and brought back, the portion stands where it stood."""
        ort = bestand.ort(self.nord, "Lager")
        erste = self.portion.erwartet_an.create(ort=ort)
        self.d.erwartet_an.create(ort=ort)
        # Without D only the yearly F is left, which is another section.
        self.beruehrt(self.d.einstellen)
        self.beruehrt(self.d.aktivieren)
        self.assertEqual(self.d.status, Artikelstatus.AKTIV)
        stelle = erste.sortierung
        erste.refresh_from_db()
        self.assertEqual(erste.sortierung, stelle)
