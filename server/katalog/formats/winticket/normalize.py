"""Turn Compeso's words into the house's terms.

Two mappings, both shown on the real exports:

**The unit.** Compeso often carries no unit at all there but a packaging:
"Becher", "Eimer", "Flasche(n)", "Tüte(n)", "Dose", "Glas". Real units are
only pieces, grams, kilograms, millilitres and litres. Everything else is
counted, i.e. runs as pieces.

**The pack.** With a count of 1 the designation says nothing: in the exports
it reads sometimes "Kiste(n)", sometimes "Karton", sometimes "Stück(e)", and
what is meant is always the same loose single unit. But that applies only to
piece goods: "gekauft in Flasche(n) zu 1 Liter" is a one-litre bottle and
very much a pack.
"""

import math
from decimal import Decimal

from django_project.decimals import dezimal_normalisieren

from ...models import EINZELN_NAME, Einheitenkennung

#: What is no recognisable unit is counted.
RUECKFALL = Einheitenkennung.STUECK.value

#: Per unit the spellings (lower case) that occurred in the files or suggest
#: themselves. The id itself counts too: that way an already normalised file
#: can be read in again without anything tipping over.
_SCHREIBWEISEN: dict[Einheitenkennung, tuple[str, ...]] = {
    Einheitenkennung.STUECK: (
        "stück(e)",
        "stücke",
        "stück",
        "stk",
        "stk.",
        "st",
        "st.",
        "pcs",
        "pieces",
        "piece(s)",
    ),
    Einheitenkennung.GRAMM: ("g", "gr", "gram", "grams"),
    Einheitenkennung.KILOGRAMM: ("kg", "kilo", "kilogram", "kilograms"),
    Einheitenkennung.MILLILITER: ("ml", "millilitre", "millilitres"),
    Einheitenkennung.LITER: ("l", "ltr", "litre", "litres"),
}

#: Spelling (lower case) to the id.
EINHEITEN: dict[str, str] = {
    wort: kennung.value
    for kennung, woerter in _SCHREIBWEISEN.items()
    for wort in (*woerter, kennung.value.casefold())
}

#: Compeso designation to the name usual in the house. What is missing here
#: stays: "Karton", "Becher", "Beutel", "Eimer", "Dose" and "Glas" are
#: already called so.
GEBINDE: dict[str, str] = {
    "kiste(n)": "Kasten",
    "flasche(n)": "Flasche",
    "sack(säcke)": "Sack",
    "tüte(n)": "Tüte",
    "schale(n)": "Schale",
    "karnister": "Kanister",  # that is how it stands in the file
    "pom": "BiB",  # postmix syrup in a bag
    # Here the file has the unit where a pack belongs. With a count above one
    # it is the outer packaging, and that is what it is called in the house.
    "stück(e)": "Karton",
    "kg": "Karton",
}


def einheitenkennung(wort: object) -> tuple[str, bool]:
    """The id for a spelling, and whether it had to be guessed.

    The second field decides whether the plan shows a hint. Silently turning a
    unit into pieces would be a loss nobody notices.
    """
    gestrafft = _wort(wort)
    kennung = EINHEITEN.get(gestrafft.casefold())
    return (kennung, False) if kennung else (RUECKFALL, True)


def gebindename(bezeichnung: object, anzahl: object, kennung: str) -> str:
    """The name under which a pack is carried in the house.

    A count of 1 on piece goods is no pack but the single piece. For
    everything else the designation from the file counts, translated into the
    house term.
    """
    gestrafft = _wort(bezeichnung)
    if kennung == Einheitenkennung.STUECK and _als_zahl(anzahl) == 1:
        return EINZELN_NAME
    return GEBINDE.get(gestrafft.casefold(), gestrafft)


def _wort(wert: object) -> str:
    """A cell as text. An empty one comes from pandas as NaN, and "nan" is no pack."""
    if wert is None or (isinstance(wert, float) and math.isnan(wert)):
        return ""
    return str(wert).strip()


def _als_zahl(wert: object) -> Decimal | None:
    """The count as a number, with comma as with point. Unreadable yields nothing."""
    try:
        return Decimal(dezimal_normalisieren(str(wert)))
    except ArithmeticError, ValueError:
        return None
