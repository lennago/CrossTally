"""The stock the tests build on: houses, locations, products, inventories.

One place that knows what a record needs. A new required field then changes
here and not in every test file. Each factory takes the values a test cares
about as arguments and fills the rest with defaults that do not matter.

Imported only by tests, after Django is set up, so the models can be
imported at the top.
"""

from datetime import date
from decimal import Decimal

from inventur.models import Inventur
from inventur.services import bemerkungsstand, zaehlstand
from katalog.models import (
    KENNUNG_JE_NAME,
    Basiseinheit,
    Gebinde,
    Hausartikel,
    Inventurart,
    Ware,
    Warengruppe,
)
from organisation.models import Bereich, Haus, Ort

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


def einheit(kennung: str = "STUECK") -> Basiseinheit:
    """A base unit by its id, or by the name the export gives it ("Stück(e)", "kg").

    Looked up by the id either way: the display name follows the language.
    """
    return Basiseinheit.objects.get(kennung=KENNUNG_JE_NAME.get(kennung, kennung))


def haus(name: str = "Kino Nord", **abweichend) -> Haus:
    return Haus.objects.create(name=name, **abweichend)


def ort(
    haus: Haus | Bereich, name: str = "Lager", bereich_name: str = "Allgemein", **abweichend
) -> Ort:
    """A location in an area of the house, or in the area a test already holds."""
    if isinstance(haus, Haus):
        haus = bereich(haus, bereich_name)
    return Ort.objects.create(name=name, bereich=haus, **abweichend)


def warengruppe(name: str = "Warengruppe G") -> Warengruppe:
    return Warengruppe.objects.get_or_create(name=name)[0]


def ware(
    name: str,
    kennung: str | Basiseinheit = "STUECK",
    umrechnungen=None,
    *,
    gebinde: dict[str, Decimal | int | str] | None = None,
    **abweichend,
) -> Ware:
    """A product, with 'umrechnungen' as its factors per foreign dimension.

    'gebinde' names its packs with their factor, sorted in the order given.
    The unit is an id or a unit the test already holds.
    """
    basiseinheit = einheit(kennung) if isinstance(kennung, str) else kennung
    satz = Ware.objects.create(name=name, basiseinheit=basiseinheit, **abweichend)
    if umrechnungen:
        satz.umrechnungen_setzen(umrechnungen)
    for gebindename, faktor in (gebinde or {}).items():
        gebinde_anlegen(satz, gebindename, faktor)
    return satz


def gebinde_anlegen(ware: Ware, name: str, faktor: Decimal | int | str = 1, **abweichend):
    return Gebinde.objects.create(
        ware=ware, name=name, faktor_in_basiseinheit=Decimal(faktor), **abweichend
    )


def hausartikel(haus: Haus, ware: Ware, nummer="101001", **abweichend) -> Hausartikel:
    vorgaben = {"name": ware.name, "warengruppe": warengruppe()}
    return Hausartikel.objects.create(
        haus=haus, ware=ware, artikelnummer=nummer, **(vorgaben | abweichend)
    )


def laufende_inventur(haus: Haus, *arten, zaehlende=(), **felder) -> Inventur:
    """An inventory that is counted: created with its rows, counters assigned, started."""
    inventur = inventur_anlegen(haus, *arten, **({"stichtag": STICHTAG} | felder))
    inventur.zaehlpositionen_anlegen()
    inventur.zaehlende.add(*zaehlende)
    inventur.zaehlung_starten()
    return inventur
