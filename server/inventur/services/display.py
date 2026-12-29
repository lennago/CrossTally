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


#: How far off a row is. Light carries a yellow edge, strong a yellow ground.
LEICHT = "leicht"
STARK = "stark"

#: The class of a row per level ('static/site.css').
STUFENKLASSE = {LEICHT: "tabellenzeile-abweichend", STARK: "tabellenzeile-auffaellig"}


def abweichungsstufe(
    differenz: Decimal | None,
    einheit: Basiseinheit,
    *,
    gebinde: Decimal | None,
    lose: bool,
) -> str:
    """Whether a row deviates lightly, strongly, or not worth a mark (empty).

    'gebinde' is the smallest pack of the product in the row's unit. From a
    whole one on a deviation is strong: a crate is missing or was counted
    twice. What is weighed or poured ('lose') never comes out exactly, so
    below a pack only its number is coloured. A piece is there or it is not,
    so there every deviation counts. Without a pack nothing says how much is
    much, and the row carries the light mark.

    Until 12/2026 a tenth of the target decided. That said little: with a high
    stock a missing crate stayed quiet, with a low one a single piece stood out.
    """
    if differenz is None or not auffaellig(differenz, einheit):
        return ""
    if gebinde is None:
        return LEICHT
    if abs(einheit.runden(differenz)) >= gebinde:
        return STARK
    return "" if lose else LEICHT
