"""The rules a plan row keeps, asked by the form before any lock and by adopting under it.

The form ('forms.imports.BaseImportFormSet') marks the row and lets nothing
through. Adopting ('apply.ausfuehren') asks again once its articles are
locked, because the stock may have changed in between, and reports the row.
One function per rule, so both ask the same thing and say it in the same
words. Where the two deliberately ask with different strength, both stand
here side by side and say why.
"""

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from organisation.models import Haus

from ..models import GEFUEHRT, Artikelstatus, Hausartikel, Ware, Warenfamilie
from .base import BEKANNT, EINGESTELLT, FEHLT, KONFLIKT
from .planning import einordnen

#: The error of a row no choice can settle: only reading the file in anew helps.
VERALTET = "veraltet"


def passt_nicht_mehr(haus: Haus, nummer: str) -> str:
    """The row was planned against a stock that is no longer there. Only reading anew helps."""
    return _(
        "Diese Zeile passt nicht mehr zu dem, was %(haus)s unter %(nummer)s hat. Bitte die "
        "Datei neu einlesen."
    ) % {"haus": haus, "nummer": nummer}


def wie_eingeordnet(zeile: dict, saetze: list[Hausartikel]) -> tuple[bool, Hausartikel | None]:
    """Whether the row is still what 'einordnen' makes of it now, and the row it concerns.

    'art', 'vorhanden_pk' and the designation come from the form, from outside.
    They are measured against what the house has under the number **now**,
    with the same rule as when planning. That holds two things: a tampered
    form does not rename or discontinue the article of another house, and
    what someone else created between planning and submitting does not arise
    as a twin, because house, number and designation together exist only
    once, in every status.

    The form asks this one. Adopting asks 'noch_wie_geplant', which leaves a
    twin to the row.
    """
    art, satz = einordnen(zeile["name"], saetze)
    gefuehrt = satz is not None and satz.status in GEFUEHRT
    if zeile["art"] == FEHLT:
        # This row comes from the stock, not from the file. It has to find its
        # carried row under number and designation still exactly like that.
        art = FEHLT if art == BEKANNT and gefuehrt else None
    elif art == BEKANNT:
        # Not countable does not even get into the plan.
        art = KONFLIKT if gefuehrt else None
    passt = art == zeile["art"] and getattr(satz, "pk", None) == zeile.get("vorhanden_pk")
    return passt, satz


def noch_wie_geplant(zeile: dict, saetze: list[Hausartikel]) -> bool:
    """Whether what the house has under the row's number is still what the plan found there.

    Asked by adopting once the articles are locked. The row a plan row
    concerns still stands under its number, carried or discontinued as the
    plan found it. A new row finds no carried one there under another
    designation: the house carries a number once.

    Weaker than the form's 'wie_eingeordnet', and on purpose: a twin by
    designation is left to the steps, which report it row by row as for every
    path past the form ('apply._zwilling_melden'), and a row past the form
    need not bring its 'art'.
    """
    if (pk := zeile.get("vorhanden_pk")) is None:
        return not any(satz.status in GEFUEHRT and satz.name != zeile["name"] for satz in saetze)
    satz = next((satz for satz in saetze if satz.pk == pk), None)
    return satz is not None and (satz.status in GEFUEHRT) == (zeile.get("art") != EINGESTELLT)


def nicht_zaehlbar_verwehrt(ware: Ware, nicht_zaehlbar: Warenfamilie | None = None) -> list[str]:
    """Why an ignored row cannot take this product to "Not countable". Empty if it can.

    Ignored is the product, and thus in every house: a product a house really
    carries stays where it is. Otherwise the rule of the product's button
    ('Ware.pruefe_familienwechsel'), which a product in a recipe does not pass.
    A product already in "Not countable" takes the row as it is.
    """
    if ware.ist_nicht_zaehlbar:
        return []
    if ware.hausartikel.exclude(status=Artikelstatus.IGNORIERT).exists():
        return [
            _(
                "„%(name)s“ wird als Ware geführt. Nicht zählbar wäre sie dann in jedem Haus. "
                "Für diese Zeile deshalb eine neue Ware benennen."
            )
            % {"name": ware.name}
        ]
    try:
        ware.pruefe_familienwechsel(nicht_zaehlbar or Warenfamilie.nicht_zaehlbar())
    except ValidationError as fehler:
        return [
            _("„%(name)s“: %(text)s") % {"name": ware.name, "text": text}
            for text in fehler.messages
        ]
    return []
