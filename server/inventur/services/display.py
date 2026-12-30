"""Quantities and differences as the pages show them."""

from decimal import Decimal

from katalog.models import Basiseinheit, Dimension, Ware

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


def kleinstes_gebinde(ware: Ware, einheit: Basiseinheit, faktor: Decimal | None) -> Decimal | None:
    """The smallest pack of the product in 'einheit', against which a deviation is measured.

    'faktor' is how many units of the product one 'einheit' is. A pack of a
    single piece is none: it says nothing beyond the piece. None where the
    product has no pack, or no way into the unit.
    """
    if not faktor:
        return None
    mengen = [
        einheit.runden(gebinde.faktor_in_basiseinheit / faktor)
        for gebinde in ware.gebinde.all()
        if gebinde.aktiv and not gebinde.ist_einzeln
    ]
    in_stueck = einheit.dimension == Dimension.STUECK
    return min((menge for menge in mengen if menge > (1 if in_stueck else 0)), default=None)


def abweichungsstufe(
    differenz: Decimal | None,
    einheit: Basiseinheit,
    *,
    gebinde: Decimal | None,
) -> str:
    """Whether a row deviates lightly, strongly, or not at all (empty).

    Every deviation is marked, also of what is weighed or poured. How much of
    it is normal only the consumption between two counts could say, and that
    is not known yet. 'gebinde' is the smallest pack of the product in the
    row's unit and only tells large from small: from a whole one on a crate is
    missing or was counted twice. Without a pack nothing says how much is
    much, and the row carries the light mark.

    A share of the target does not serve: with a high stock a missing crate
    stayed quiet, with a low one a single piece stood out.
    """
    if differenz is None or not auffaellig(differenz, einheit):
        return ""
    if gebinde is not None and abs(einheit.runden(differenz)) >= gebinde:
        return STARK
    return LEICHT
