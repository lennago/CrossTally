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


def familienreste(
    familie: Warenfamilie | None, paare: list[Paar]
) -> list[tuple[Decimal, Basiseinheit] | None]:
    """What stays of a family's deviations, for each article the others work against.

    Someone took one bottle for the other, and one article is short what its
    neighbour has too many of. The remainder is then the better number: how
    much is really missing. None for an article the others do not relieve. A
    single small deviation could otherwise round to 0 in the lead unit and
    pass as made up for, and a sum in the same direction only repeats that
    something is missing.
    """
    rest = in_leiteinheit(familie, paare)
    reste: list[tuple[Decimal, Basiseinheit] | None] = []
    for paar in paare:
        eigene = in_leiteinheit(familie, [paar])
        entlastet = (
            rest is not None and eigene is not None and (rest[0] - eigene[0]) * eigene[0] < 0
        )
        reste.append(rest if entlastet else None)
    return reste
