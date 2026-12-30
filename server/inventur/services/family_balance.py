"""Quantities of a product family in one unit, and whether its deviations cancel out."""

from decimal import Decimal

from katalog.models import Basiseinheit, Ware, Warenfamilie

#: A product and a quantity in its unit, or none where there was nothing.
Paar = tuple[Ware, Decimal | None]


def in_leiteinheit(
    familie: Warenfamilie | None, paare: list[Paar]
) -> tuple[Decimal, Basiseinheit] | None:
    """Everything in the family's lead unit, already rounded.

    Every product converts for itself ('Ware.faktor_nach'): within the lead
    dimension through its unit, across dimensions through its stored factor.
    None where that does not work out: without a family, without a quantity
    and where a product lacks its factor. Then the sums are shown separately
    instead of adding two things wrongly.
    """
    if familie is None or familie.leiteinheit_id is None:
        return None
    einheit = familie.leiteinheit
    gesamt = Decimal("0")
    gezaehlt = False
    for ware, menge in paare:
        if menge is None:
            continue
        faktor = ware.faktor_nach(einheit.dimension)
        if faktor is None:
            return None
        gesamt += menge * faktor / einheit.faktor_zur_referenz
        gezaehlt = True
    if not gezaehlt:
        return None
    return einheit.runden(gesamt), einheit


def gleichen_sich_aus(familie: Warenfamilie | None, paare: list[Paar]) -> list[bool]:
    """Whether a family's deviations cancel out, for each article that takes part.

    Someone took one bottle for the other, and one article is short what its
    neighbour has too many of. Only where nothing at all remains: until
    12/2026 the rows also named a remainder, and nobody understood which of
    the two numbers counted. No for an article whose own deviation rounds to 0
    in the lead unit. It would otherwise pass as made up for by others that
    have nothing to do with it.
    """
    rest = in_leiteinheit(familie, paare)
    if rest is None or rest[0]:
        return [False] * len(paare)
    eigene = [in_leiteinheit(familie, [paar]) for paar in paare]
    return [menge is not None and bool(menge[0]) for menge in eigene]
