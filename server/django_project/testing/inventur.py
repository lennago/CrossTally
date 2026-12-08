"""Inventories: the pages, the closing and the stock the races of the rows start from."""

from decimal import Decimal
from urllib.parse import urlencode

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import CustomUser
from inventur.models import (
    Inventur,
    Inventurstatus,
    Zaehlposition,
)
from inventur.services import (
    bemerkungsstand,
    sollbestand_einlesen,
    zaehlstand,
)
from katalog.models import (
    Artikelstatus,
    Basiseinheit,
    Behaelter,
    Erwartung,
    ErwartungGebinde,
    Gebinde,
    Hausartikel,
    Ware,
    Warenfamilie,
    Warengruppe,
)
from katalog.ware_merge import zusammenfuehren
from organisation.models import Bereich, Haus, Ort

from .api import adresse
from .bestand import STICHTAG, einheit, inventur_anlegen, jahresinventur, monatsinventur
from .pages import AngemeldeteSeiten, fuehrungskraft
from .race import Lauf, gleichzeitig


class MitBestand:
    """A house with one location, a product in crates of 20 and a second one to merge into.

    The product that stays has a crate of 20 of its own: the two crates
    merge, and the one of the product that goes is deleted.
    """

    haus: Haus
    ort: Ort
    ware: Ware
    kasten: Gebinde
    artikel: Hausartikel
    ziel: Ware
    bleibt: Gebinde

    def bestand_anlegen(self) -> None:
        self.haus = Haus.objects.create(name="Kino Ost")
        self.ort = Ort.objects.create(
            name="Thekenfront", bereich=Bereich.objects.create(name="Theke", haus=self.haus)
        )
        stueck = Basiseinheit.objects.get(name="Stück(e)")
        self.ware = Ware.objects.create(name="Artikel C", basiseinheit=stueck)
        self.kasten = Gebinde.objects.create(
            ware=self.ware, name="Kasten", faktor_in_basiseinheit=Decimal("20")
        )
        self.artikel = Hausartikel.objects.create(
            haus=self.haus,
            ware=self.ware,
            warengruppe=Warengruppe.objects.create(name="Warengruppe G"),
            artikelnummer="101001",
            name="Artikel C",
        )
        ErwartungGebinde.objects.create(
            erwartung=Erwartung.objects.create(ort=self.ort, artikel=self.artikel),
            gebinde=self.kasten,
        )
        self.ziel = Ware.objects.create(name="Artikel C neu", basiseinheit=stueck)
        self.bleibt = Gebinde.objects.create(
            ware=self.ziel, name="Kasten", faktor_in_basiseinheit=Decimal("20")
        )


class Nebeneinander(MitBestand, TransactionTestCase):
    """Two sides in two threads, the first one held while it holds its locks.

    It goes on once the other side waits for a lock, or is done because
    nothing made it wait ('django_project.testing.gleichzeitig').
    """

    serialized_rollback = True

    def setUp(self):
        self.bestand_anlegen()
        self.chef = fuehrungskraft()

    def gleichzeitig(
        self,
        zuerst,
        danach,
        halt,
        *,
        nach_dem_aufruf: bool = False,
        fehler_erlaubt: tuple[str, ...] = (),
    ) -> Lauf:
        """Runs 'zuerst' until it reaches 'halt', then 'danach' beside it.

        A side in 'fehler_erlaubt' may raise, the test looks at what.
        """
        return gleichzeitig(
            zuerst, danach, halt, nach_dem_aufruf=nach_dem_aufruf, fehler_erlaubt=fehler_erlaubt
        )

    def zusammenfuehren(self):
        zusammenfuehren(Ware.objects.get(pk=self.ware.pk), Ware.objects.get(pk=self.ziel.pk))

    def pruefe_zusammengefuehrt(self) -> None:
        self.assertFalse(Ware.objects.filter(pk=self.ware.pk).exists())
        self.assertFalse(Gebinde.objects.filter(pk=self.kasten.pk).exists())
        self.assertEqual(Hausartikel.objects.get(pk=self.artikel.pk).ware_id, self.ziel.pk)

    def auf_der_website(self, adresse: str):
        def schicken():
            client = Client(raise_request_exception=False)
            client.force_login(self.chef)
            return client.post(adresse)

        return schicken


#: The merge is held once it has re-hung the rows and deleted its crate,
#: while it holds the articles and the rows ('zaehlpositionen_sperren').
ZUSAMMENFUEHREN_HAELT = (Hausartikel, "plaetze_umschreiben")


def gesehen(inventur: Inventur) -> dict[str, str]:
    """What the check list of 'inventur' sends at closing: what its numbers and remarks show."""
    return {"zaehlstand": zaehlstand(inventur), "bemerkungsstand": bemerkungsstand(inventur)}


def datei(inhalt: str, name: str = "soll.csv") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, inhalt.encode("utf-8"), content_type="text/csv")


class InventurSeiten(AngemeldeteSeiten):
    """Shared setup: a house, a location, a product with pack."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = Haus.objects.create(name="Kino Ost")
        cls.zweites = Haus.objects.create(name="Kino Süd")
        cls.ort = Ort.objects.create(
            name="Thekenfront", bereich=Bereich.objects.create(name="Theke", haus=cls.haus)
        )
        cls.stueck = Basiseinheit.objects.get(name="Stück(e)")
        cls.ware = Ware.objects.create(name="Artikel C 0,33", basiseinheit=cls.stueck)
        cls.kasten = Gebinde.objects.create(
            ware=cls.ware, name="Kasten", faktor_in_basiseinheit=Decimal("20")
        )
        cls.artikel = Hausartikel.objects.create(
            haus=cls.haus,
            ware=cls.ware,
            warengruppe=Warengruppe.objects.create(name="Warengruppe G"),
            artikelnummer="101001",
            name="Artikel C 0,33 Flasche",
        )
        erwartung = Erwartung.objects.create(ort=cls.ort, artikel=cls.artikel)
        ErwartungGebinde.objects.create(erwartung=erwartung, gebinde=cls.kasten)

    def inventur(self, status=Inventurstatus.VORBEREITUNG, haus=None, **abweichend) -> Inventur:
        """An inventory including its count positions, optionally already in the count."""
        inventur = inventur_anlegen(haus or self.haus, stichtag=STICHTAG, **abweichend)
        inventur.zaehlpositionen_anlegen()
        if status != Inventurstatus.VORBEREITUNG:
            inventur.zaehlung_starten()
        return inventur


class LaufSeiten(InventurSeiten):
    """Kino Ost and Kino Süd carry the same product, each house under its own number."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.sued_ort = Ort.objects.create(
            name="Lager", bereich=Bereich.objects.create(name="Keller", haus=cls.zweites)
        )
        cls.sued_artikel = Hausartikel.objects.create(
            haus=cls.zweites,
            ware=cls.ware,
            warengruppe=Warengruppe.objects.get(name="Warengruppe G"),
            artikelnummer="101002",
            name="Artikel C 0,33 Flasche",
        )
        erwartung = Erwartung.objects.create(ort=cls.sued_ort, artikel=cls.sued_artikel)
        ErwartungGebinde.objects.create(erwartung=erwartung, gebinde=cls.kasten)

    def lauf(self, status=Inventurstatus.ZAEHLUNG) -> tuple[Inventur, Inventur]:
        return self.inventur(status=status), self.inventur(status=status, haus=self.zweites)

    @staticmethod
    def zaehlen(inventur: Inventur, kaesten: str = "2") -> None:
        inventur.zaehlpositionen.update(eingabemenge=Decimal(kaesten))

    @staticmethod
    def adresse(name: str = "inventur_lauf", stichtag=STICHTAG) -> str:
        return reverse(name, kwargs={"stichtag": stichtag.isoformat()})

    def alle_abschliessen(self, gesehen: dict[str, str] | None = None):
        """Sends "Close all" as the tab "Total" does, with both states of every house."""
        if gesehen is None:
            gesehen = self.staende()
        return self.client.post(self.adresse("inventur_lauf_abschluss"), gesehen)

    @staticmethod
    def staende() -> dict[str, str]:
        """The count state and the remarks' state per house, the latter without the notes' text."""
        felder = {}
        for inventur in Inventur.objects.filter(status=Inventurstatus.ZAEHLUNG):
            felder[f"zaehlstand_{inventur.pk}"] = zaehlstand(inventur)
            felder[f"bemerkungsstand_{inventur.pk}"] = bemerkungsstand(inventur, mit_notizen=False)
        return felder

    @staticmethod
    def zwischenformular(inventur: Inventur) -> dict[str, str]:
        """What the form of that page carries: the states it came with, as hidden fields."""
        return {
            "zaehlstand": zaehlstand(inventur),
            "bemerkungsstand": bemerkungsstand(inventur, mit_notizen=False),
        }

    @staticmethod
    def zwischenseite(inventur: Inventur) -> str:
        """The page of a house with questions in the run, with the states it is compared with."""
        ziel = reverse("inventur_abschluss", args=[inventur.pk])
        abfrage = {
            "lauf": 1,
            "stand": zaehlstand(inventur),
            "bemerkungen": bemerkungsstand(inventur, mit_notizen=False),
        }
        return f"{ziel}?{urlencode(abfrage)}"


class Klaerung(InventurSeiten):
    """The basis: Artikel C is expected at the counter in the crate."""

    def setUp(self):
        super().setUp()
        self.inv = self.inventur(status=Inventurstatus.ZAEHLUNG)
        self.kasten_vorgabe = ErwartungGebinde.objects.get()
        self.flasche = Gebinde.objects.create(
            ware=self.ware, name="Flasche", faktor_in_basiseinheit=Decimal("1")
        )

    def zaehlen(self, menge="2"):
        self.inv.zaehlpositionen.update(eingabemenge=Decimal(menge))

    def nicht_aktiv(self, name, nummer, status=Artikelstatus.INAKTIV):
        ware = Ware.objects.create(name=name, basiseinheit=self.stueck)
        artikel = Hausartikel.objects.create(
            haus=self.haus,
            ware=ware,
            warengruppe=Warengruppe.objects.get(name="Warengruppe G"),
            artikelnummer=nummer,
            name=name,
            status=status,
        )
        karton = Gebinde.objects.create(
            ware=ware, name="Karton", faktor_in_basiseinheit=Decimal("10")
        )
        return artikel, karton

    def unerwartet(self, artikel, gebinde=None, menge="3", ort=None):
        return Zaehlposition.objects.create(
            inventur=self.inv,
            ort=ort or self.ort,
            artikel=artikel,
            gebinde=gebinde,
            eingabemenge=Decimal(menge),
            unerwartet=True,
        )


class DifferenzVonHand(AngemeldeteSeiten):
    """Kino Ost counts Artikel C in crates of 20. Ware N is carried but not expected."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = Haus.objects.create(name="Kino Ost")
        cls.ort = Ort.objects.create(
            name="Thekenfront", bereich=Bereich.objects.create(name="Theke", haus=cls.haus)
        )
        stueck = Basiseinheit.objects.get(name="Stück(e)")
        gruppe = Warengruppe.objects.create(name="Warengruppe G")
        ware = Ware.objects.create(name="Artikel C 0,33", basiseinheit=stueck)
        kasten = Gebinde.objects.create(
            ware=ware, name="Kasten", faktor_in_basiseinheit=Decimal("20")
        )
        cls.artikel = Hausartikel.objects.create(
            haus=cls.haus,
            ware=ware,
            warengruppe=gruppe,
            artikelnummer="101001",
            name="Artikel C 0,33 Flasche",
        )
        erwartung = Erwartung.objects.create(ort=cls.ort, artikel=cls.artikel)
        ErwartungGebinde.objects.create(erwartung=erwartung, gebinde=kasten)
        cls.anderer = Hausartikel.objects.create(
            haus=cls.haus,
            ware=Ware.objects.create(name="Ware N", basiseinheit=stueck),
            warengruppe=gruppe,
            artikelnummer="101002",
            name="Ware N",
        )

    def inventur(self, status=Inventurstatus.ZAEHLUNG, von_hand=True) -> Inventur:
        """Two crates of Artikel C counted, the difference by hand switched on."""
        inventur = inventur_anlegen(self.haus, stichtag=STICHTAG)
        inventur.zaehlpositionen_anlegen()
        inventur.zaehlpositionen.update(eingabemenge=Decimal("2"))
        if von_hand:
            inventur.differenz_von_hand_setzen(True)
        if status != Inventurstatus.VORBEREITUNG:
            inventur.zaehlung_starten()
        return inventur


class Sollgrundlagen(InventurSeiten):
    def einlesen(self, inventur, inhalt: str):
        return sollbestand_einlesen(datei(inhalt), inventur)

    def zweiter_artikel(self, name="Artikel F", nummer="101002", **abweichend) -> Hausartikel:
        ware = Ware.objects.create(name=name, basiseinheit=self.stueck)
        return Hausartikel.objects.create(
            haus=self.haus,
            ware=ware,
            warengruppe=Warengruppe.objects.get(),
            artikelnummer=nummer,
            name=name,
            **abweichend,
        )

    def dublette(self, ziel=None, **abweichend) -> Hausartikel:
        """The same product under a second number, discontinued and counting as 'ziel'."""
        ziel = ziel or self.artikel
        angaben = {
            "haus": self.haus,
            "ware": ziel.ware,
            "warengruppe": Warengruppe.objects.get(),
            "artikelnummer": "101009",
            "name": "Artikel C Dose",
            "status": Artikelstatus.EINGESTELLT,
            "zaehlt_als": ziel,
        }
        return Hausartikel.objects.create(**(angaben | abweichend))


class InventurGrundlagen(TestCase):
    """Shared setup: a house with counter and storage, a few products."""

    @classmethod
    def setUpTestData(cls):
        cls.haus = Haus.objects.create(name="Kino Ost")
        cls.theke = Ort.objects.create(
            name="Thekenfront", bereich=Bereich.objects.create(name="Theke", haus=cls.haus)
        )
        cls.lager = Ort.objects.create(
            name="Trockenlager", bereich=Bereich.objects.create(name="Lager", haus=cls.haus)
        )
        cls.gruppe = Warengruppe.objects.create(name="Warengruppe G")
        cls.nummer = 0

    @classmethod
    def ware(cls, name, einheitenname="Stück(e)", **abweichend) -> Ware:
        return Ware.objects.create(name=name, basiseinheit=einheit(einheitenname), **abweichend)

    @classmethod
    def artikel(cls, ware, haus=None, **abweichend) -> Hausartikel:
        cls.nummer += 1
        return Hausartikel.objects.create(
            haus=haus or cls.haus,
            ware=ware,
            warengruppe=cls.gruppe,
            artikelnummer=f"{101000 + cls.nummer}",
            name=ware.name,
            **abweichend,
        )

    @classmethod
    def inventur(cls, jahr=False, haus=None) -> Inventur:
        """A monthly inventory, or with 'jahr' one that also counts the annual goods."""
        arten = [monatsinventur(), jahresinventur()] if jahr else [monatsinventur()]
        return inventur_anlegen(haus or cls.haus, *arten, stichtag=STICHTAG)


class MitZaehlung(MitBestand):
    """The crate of Artikel C and the scale of Ware N in a running count, one counter assigned."""

    inventur: Inventur
    konto: CustomUser
    lose: Ware
    schale: Behaelter
    lose_artikel: Hausartikel
    kastenzeile: Zaehlposition
    waage: Zaehlposition

    def zaehlung_anlegen(self) -> None:
        self.bestand_anlegen()
        self.lose = Ware.objects.create(
            name="Ware N", basiseinheit=Basiseinheit.objects.get(name="g"), abwiegbar=True
        )
        self.schale = Behaelter.objects.create(name="Schale", tara=Decimal("250"))
        self.lose.behaelter.add(self.schale)
        self.lose_artikel = Hausartikel.objects.create(
            haus=self.haus,
            ware=self.lose,
            warengruppe=self.artikel.warengruppe,
            artikelnummer="101002",
            name="Ware N",
        )
        Erwartung.objects.create(ort=self.ort, artikel=self.lose_artikel, wiegen_erwartet=True)
        self.inventur = inventur_anlegen(self.haus, stichtag=STICHTAG)
        self.inventur.zaehlpositionen_anlegen()
        self.konto = CustomUser.objects.create_user(
            username="erste", password="geheim", email="erste@example.org"
        )
        self.konto.haeuser.add(self.haus)
        self.inventur.zaehlende.add(self.konto)
        self.inventur.zaehlung_starten()
        self.kastenzeile = self.inventur.zaehlpositionen.get(gebinde=self.kasten)
        self.waage = self.inventur.zaehlpositionen.get(gebinde__isnull=True)

    def client_der_app(self) -> APIClient:
        client = APIClient(raise_request_exception=False)
        client.force_authenticate(self.konto)
        return client

    def menge(self):
        return self.client_der_app().patch(
            adresse("zaehlposition-detail", self.kastenzeile.pk),
            {"eingabemenge": "7"},
            format="json",
        )

    def wiegung(self):
        return self.client_der_app().post(
            adresse("wiegung-list"),
            {
                "zaehlposition": self.waage.pk,
                "brutto_gramm": "1250",
                "behaelter": self.schale.pk,
                "kennung": "7b0c2f8e-6a8e-4f62-9a3c-0b8f2f1d9a11",
            },
            format="json",
        )

    def ignorieren(self, ware: Ware):
        return lambda: Ware.objects.get(pk=ware.pk).ignorieren()

    def ware_wechseln(self) -> None:
        """Artikel C hangs on the other product now. Its crate is foreign to it."""
        artikel = Hausartikel.objects.get(pk=self.artikel.pk)
        artikel.ware = Ware.objects.get(pk=self.ziel.pk)
        artikel.save()

    def zeile(self, zeile: Zaehlposition) -> tuple[bool, Decimal | None, int]:
        """Whether the row counts, its number and how many weighings it holds."""
        frisch = Zaehlposition.objects.get(pk=zeile.pk)
        return frisch.aktiv, frisch.eingabemenge, frisch.wiegungen.count()

    def stand(self, ware: Ware, artikel: Hausartikel) -> tuple[bool, str]:
        """Whether the product lies in "Not countable", and the status of its article."""
        familie = Ware.objects.get(pk=ware.pk).warenfamilie_id
        status = Hausartikel.objects.get(pk=artikel.pk).status
        return familie == Warenfamilie.nicht_zaehlbar().pk, status
