"""The catalogue: import rows, workbooks, deleting in the administration, locations."""

import io
import zipfile
from decimal import Decimal
from http import HTTPStatus

import openpyxl
from django.test import Client, TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import CustomUser
from inventur.models import Inventur, Zaehlposition
from katalog.models import (
    Einheitenkennung,
    Erwartung,
    ErwartungGebinde,
    Gebinde,
    Hausartikel,
    Inventurart,
    Rezepturartikel,
    Rezepturkomponente,
    Ware,
    Warengruppe,
)
from organisation.models import Bereich, Haus, Ort

from . import bestand
from .api import adresse
from .bestand import (
    gebinde_anlegen,
    hausartikel,
)
from .pages import AngemeldeteSeiten
from .race import Lauf, gleichzeitig

#: The ids as they stand in the table after normalisation.
STUECK = Einheitenkennung.STUECK.value


SPALTEN = ["artikelnummer", "name", "warengruppe", "gebinde", "anzahl", "einheit", "haus"]


def importzeile(nummer, name, gebinde, anzahl, einheit=STUECK, warengruppe="Warengruppe G"):
    """A row as it comes from normalisation: 'einheit' is the id."""
    return {
        "artikelnummer": nummer,
        "name": name,
        "warengruppe": warengruppe,
        "gebinde": gebinde,
        "anzahl": anzahl,
        "einheit": einheit,
        "haus": "Kino Ost",
    }


HAUPT = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


BLATT = "xl/worksheets/sheet1.xml"


def grundmappe() -> bytes:
    """A real workbook as openpyxl writes it: one sheet, one row."""
    arbeitsmappe = openpyxl.Workbook()
    blatt = arbeitsmappe.active
    assert blatt is not None
    blatt.append(["101001", "Artikel C", "12"])
    puffer = io.BytesIO()
    arbeitsmappe.save(puffer)
    return puffer.getvalue()


def umbauen(
    mappe: bytes,
    teile: dict[str, bytes] | None = None,
    ersetzen: dict[str, tuple[bytes, bytes]] | None = None,
    methode: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    """The workbook with parts swapped or added ('teile') and text replaced in parts."""
    teile, ersetzen = teile or {}, ersetzen or {}
    puffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(mappe)) as alt,
        zipfile.ZipFile(puffer, "w", methode) as neu,
    ):
        for eintrag in alt.infolist():
            if eintrag.filename in teile:
                continue
            inhalt = alt.read(eintrag.filename)
            if eintrag.filename in ersetzen:
                vorher, nachher = ersetzen[eintrag.filename]
                assert vorher in inhalt, (eintrag.filename, vorher)
                inhalt = inhalt.replace(vorher, nachher)
            neu.writestr(eintrag.filename, inhalt)
        for name, inhalt in teile.items():
            neu.writestr(name, inhalt)
    return puffer.getvalue()


def blatt(*zeilen: str, vorne: str = "") -> bytes:
    """A sheet in the namespace openpyxl reads, with the given rows."""
    return (
        f'<worksheet xmlns="{HAUPT}">{vorne}<sheetData>{"".join(zeilen)}</sheetData></worksheet>'
    ).encode()


def mappenzeile(nummer: int | None, *zellen: str) -> str:
    kopf = "<row>" if nummer is None else f'<row r="{nummer}">'
    return kopf + "".join(zellen) + "</row>"


def geschuetzt(antwort) -> bool:
    """Whether the administration answered that PROTECT holds what it was to delete.

    The delete page and the action name it in 'protected', an inline in the
    error of its formset.
    """
    if antwort.status_code != HTTPStatus.OK:
        return False
    kontext = antwort.context
    if "protected" in kontext:
        return bool(kontext["protected"])
    return any(
        fehler.code == "deleting_protected"
        for satz in kontext["inline_admin_formsets"]
        for fehler in satz.formset.non_form_errors().as_data()
    )


def loeschseite(client, satz):
    """The delete page of the administration, confirmed."""
    meta = type(satz)._meta
    return client.post(
        reverse(f"admin:{meta.app_label}_{meta.model_name}_delete", args=[satz.pk]),
        {"post": "yes"},
    )


def alle_loeschen(client, *saetze):
    """The action "Delete selected", confirmed, as the page sends it after asking."""
    meta = type(saetze[0])._meta
    return client.post(
        reverse(f"admin:{meta.app_label}_{meta.model_name}_changelist"),
        {
            "action": "delete_selected",
            "_selected_action": [str(satz.pk) for satz in saetze],
            "post": "yes",
        },
    )


def zuerst_gesperrt(test, abfragen, modell, *, ohne_schluessel: bool) -> None:
    """'modell' locked by number and alone, before PROTECT looks at the count positions."""
    gesperrt = [
        stelle for stelle, (art, sperre, *_rest) in enumerate(abfragen) if art is modell and sperre
    ]
    test.assertTrue(gesperrt, f"{modell.__name__} nicht gesperrt")
    _art, _sperre, ohne, reihenfolge, sql = abfragen[gesperrt[0]]
    test.assertEqual(ohne, ohne_schluessel)
    test.assertEqual(reihenfolge, ("pk",))
    test.assertNotIn("JOIN", sql.upper())
    geschaut = next(stelle for stelle, (art, *_rest) in enumerate(abfragen) if art is Zaehlposition)
    test.assertLess(gesperrt[0], geschaut)


class LoeschenNebeneinander:
    """Two threads: the app's new row and the administration, the first one held at its lock.

    Each side waits until the other one waits for a lock or is done
    ('django_project.testing.gleichzeitig'), as 'api.test_deletion_race' does
    for the website. The new row is held right before it is written
    ('Zaehlposition.save'), the administration where 'halt' names.
    """

    konto: CustomUser
    chef: CustomUser
    inventur: Inventur

    def neue_zeile(self, ort: Ort, artikel: Hausartikel, gebinde: Gebinde):
        """What the app sends for a row nobody expected."""

        def senden():
            client = APIClient(raise_request_exception=False)
            client.force_authenticate(self.konto)
            return client.post(
                adresse("zaehlposition-list"),
                {
                    "inventur": self.inventur.pk,
                    "ort": ort.pk,
                    "artikel": artikel.pk,
                    "gebinde": gebinde.pk,
                    "eingabemenge": "2",
                },
                format="json",
            )

        return senden

    def in_der_verwaltung(self, senden):
        def schicken():
            client = Client(raise_request_exception=False)
            client.force_login(self.chef)
            return senden(client)

        return schicken

    def gleichzeitig(self, app, verwaltung, halt, *, app_zuerst: bool) -> Lauf:
        """Runs both in two threads, the first one held while it holds its lock.

        The new row is held right before it is written ('Zaehlposition.save'),
        the administration where 'halt' names, before it deletes.
        """
        if app_zuerst:
            return gleichzeitig(
                app, verwaltung, (Zaehlposition, "save"), namen=("app", "verwaltung")
            )
        return gleichzeitig(verwaltung, app, halt, namen=("verwaltung", "app"))


def alles_loeschen():
    """Everything except the master data from the migration, the monthly inventory included."""
    ErwartungGebinde.objects.all().delete()
    Erwartung.objects.all().delete()
    Rezepturkomponente.objects.all().delete()
    Rezepturartikel.objects.all().delete()
    Hausartikel.objects.all().delete()
    # After the house articles: they hold their type ('PROTECT').
    Inventurart.objects.exclude(pk=Inventurart.erste().pk).delete()
    Gebinde.objects.all().delete()
    Ware.objects.all().delete()
    Warengruppe.objects.all().delete()
    Ort.objects.all().delete()
    Haus.objects.all().delete()


class OrteGrundlagen(TestCase):
    """An area with two locations and four products, each with crate and bottle."""

    @classmethod
    def setUpTestData(cls):
        cls.haus = bestand.haus("Kino Ost")
        cls.bereich = Bereich.objects.create(name="Theke", haus=cls.haus)
        stueck = bestand.einheit()
        gruppe = bestand.warengruppe("Warengruppe G")
        cls.artikel = {}
        cls.kasten = {}
        cls.flasche = {}
        for nummer, name in enumerate(
            ("Artikel C", "Artikel F", "Artikel S", "Artikel W"), start=1
        ):
            ware = bestand.ware(name, stueck)
            cls.kasten[name] = gebinde_anlegen(ware, "Kasten", 24)
            cls.flasche[name] = gebinde_anlegen(ware, "Flasche")
            cls.artikel[name] = hausartikel(
                cls.haus, ware, f"{101000 + nummer}", warengruppe=gruppe, name=name
            )

        cls.a = Ort.objects.create(name="Front", bereich=cls.bereich)
        cls.b = Ort.objects.create(name="Rückseite", bereich=cls.bereich)

    def erwarten(self, ort, name, *gebinde, menge=None):
        erwartung = Erwartung.objects.create(ort=ort, artikel=self.artikel[name])
        for satz in gebinde:
            ErwartungGebinde.objects.create(erwartung=erwartung, gebinde=satz, standard_menge=menge)
        return erwartung

    def liste(self, ort):
        return list(
            Erwartung.objects.filter(ort=ort)
            .order_by("sortierung")
            .values_list("artikel__name", "sortierung")
        )


class MitLager:
    """A counter expected at the counter, and a store area with a cold room nobody expects it in."""

    haus: Haus
    lager: Bereich
    kuehlraum: Ort
    artikel: Hausartikel
    kasten: Gebinde

    def lager_anlegen(self) -> None:
        self.haus = bestand.haus("Kino Ost")
        theke = bestand.ort(self.haus, "Thekenfront", "Theke")
        self.lager = Bereich.objects.create(name="Lager", haus=self.haus)
        self.kuehlraum = Ort.objects.create(name="Kühlraum", bereich=self.lager)
        ware = bestand.ware("Artikel C", bestand.einheit())
        self.kasten = gebinde_anlegen(ware, "Kasten", 20)
        self.artikel = hausartikel(self.haus, ware, "101001", name="Artikel C")
        ErwartungGebinde.objects.create(
            erwartung=Erwartung.objects.create(ort=theke, artikel=self.artikel),
            gebinde=self.kasten,
        )


class KatalogBestand(AngemeldeteSeiten):
    """A house with a location, a product in pieces with its crate, one by weight, a recipe.

    The stock the page tests of the catalog share: the counting list, the
    house article, the product, the product group and the recipe article.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.haus = bestand.haus("Kino Ost")
        cls.ort = bestand.ort(cls.haus, "Theke")
        cls.stueck = bestand.einheit()
        cls.gramm = bestand.einheit("GRAMM")
        cls.gruppe = bestand.warengruppe("Warengruppe G")
        cls.sammel = bestand.ware("Artikel C 0,33", cls.stueck)
        cls.sammel2 = bestand.ware("Artikel C 033", cls.stueck)
        gebinde_anlegen(cls.sammel, "Kasten", 20)
        cls.nachos = bestand.ware("Artikel N", cls.gramm, abwiegbar=True)
        cls.grund = hausartikel(
            cls.haus, cls.sammel, "101001", warengruppe=cls.gruppe, name="Artikel C 0,33 Flasche"
        )
        cls.zaehl = Rezepturartikel.objects.create(name="Portion N", basiseinheit=cls.stueck)
        Rezepturkomponente.objects.create(
            rezepturartikel=cls.zaehl,
            ware=cls.sammel,
            menge_in_basiseinheit=Decimal("1"),
        )
        cls.erwartung = Erwartung.objects.create(ort=cls.ort, artikel=cls.grund)

    def leeres_formset(self, prefix, extra=1):
        return {
            f"{prefix}-TOTAL_FORMS": str(extra),
            f"{prefix}-INITIAL_FORMS": "0",
            f"{prefix}-MIN_NUM_FORMS": "0",
            f"{prefix}-MAX_NUM_FORMS": "1000",
        }
