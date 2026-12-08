"""The stock the tests build on: houses, areas, inventories.

Imported only by tests, after Django is set up, so the models can be
imported at the top.
"""

from datetime import date

from inventur.models import Inventur
from inventur.services import bemerkungsstand, zaehlstand
from katalog.models import Basiseinheit, Hausartikel, Inventurart, Ware, Warengruppe
from organisation.models import Bereich, Haus

#: The key date of most inventories in the tests. Any date would do, one is enough.
STICHTAG = date(2026, 1, 31)


def bereich(haus, name: str = "Allgemein") -> Bereich:
    """A location needs an area. Where it does not matter, this one will do."""
    return Bereich.objects.get_or_create(haus=haus, name=name)[0]


def monatsinventur():
    """The type every database starts with, the monthly inventory of the migration."""
    return Inventurart.erste()


def jahresinventur():
    """A second type, for what is only counted once a year. Created on first use."""
    return Inventurart.objects.get_or_create(name="Jahresinventur")[0]


def inventur_anlegen(haus, *arten, **felder):
    """An inventory as most tests need it: without count positions, counting the given types.

    Without types it counts the first one, the monthly inventory. Creating
    with positions goes through 'inventur.services.inventuren_anlegen'.
    """
    inventur = Inventur.objects.create(haus=haus, **felder)
    inventur.inventurarten.set(arten or [monatsinventur()])
    return inventur


def gesehene_staende(inventur) -> dict[str, str]:
    """The states a page would carry now, for closing through the service.

    Closing demands both ('inventur.closing.abschliessen'). A test that only
    wants to close passes what is there now.
    """
    return {"gesehen": zaehlstand(inventur), "bemerkungen": bemerkungsstand(inventur)}


def einheit(name: str) -> Basiseinheit:
    return Basiseinheit.objects.get(name=name)


def ware(name: str, einheitenname: str = "Stück(e)", umrechnungen=None, **abweichend) -> Ware:
    """A product, with 'umrechnungen' as its factors per foreign dimension."""
    satz = Ware.objects.create(name=name, basiseinheit=einheit(einheitenname), **abweichend)
    if umrechnungen:
        satz.umrechnungen_setzen(umrechnungen)
    return satz


def hausartikel(haus: Haus, ware: Ware, nummer="101001", **abweichend):
    vorgaben = {
        "name": ware.name,
        "warengruppe": Warengruppe.objects.get_or_create(name="Warengruppe G")[0],
    }
    return Hausartikel.objects.create(
        haus=haus, ware=ware, artikelnummer=nummer, **(vorgaben | abweichend)
    )
