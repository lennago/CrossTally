"""Quantities and differences as the pages show them."""

from decimal import Decimal

from katalog.models import Basiseinheit

#: The colour for the difference. What the classes do is in 'static/site.css'.
#: Green means it fits. Red means something is missing. Yellow means there is
#: more than expected. A surplus is no loss, hence not the same colour.
PASST = "differenz-passt"
FEHLT = "differenz-fehlt"
MEHR = "differenz-mehr"


def differenz_klasse(wert: Decimal | None) -> str:
    """Expects the already rounded value, so colour and number say the same.

    Empty where there is no difference: without a target nothing was
    compared, and a colour would claim a result.
    """
    if wert is None:
        return ""
    if wert > 0:
        return MEHR
    return FEHLT if wert < 0 else PASST


def gerundete_klasse(differenz: Decimal | None, einheit: Basiseinheit) -> str:
    """The colour of a difference as its row shows it, rounded to the unit's places first."""
    return "" if differenz is None else differenz_klasse(einheit.runden(differenz))


def auffaellig(differenz: Decimal | None, einheit: Basiseinheit) -> bool:
    """Whether a difference should catch the eye: rounded to the unit's places, it is not 0.

    One that rounds to 0 stands as "0" in green and is no deviation. The rows
    of the check list ('Ergebniszeile') and of the evaluation ('Warenzeile')
    both ask here. The rule once differed between app and website (until
    10/2026), and two copies of it would drift apart again.
    """
    return differenz is not None and bool(einheit.runden(differenz))
