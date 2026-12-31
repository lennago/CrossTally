"""Where an article was counted: the way from a deviation back to the shelf."""

from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q
from django.utils.translation import gettext as _

from django_project.labels import Beschriftung
from katalog.models import (
    GEFUEHRT,
    Hausartikel,
    Rezepturartikel,
    Rezepturkomponente,
    menge_kurz,
)
from organisation.models import Ort

from ..models import Inventur, Zaehlposition


@dataclass
class Fundort:
    """A location with everything of one article that was counted there.

    The sum in the house's unit, like the row it belongs to. None as long as
    nobody entered anything here: that is the location to go and look at.
    """

    ort: Ort
    artikel: Hausartikel
    menge: Decimal | None = None
    #: How it was counted: "2 × Karton", "abgewogen", or the recipe article.
    teile: list[str] = field(default_factory=list)
    #: Whether the article has a row of its own here. Where only a recipe
    #: article was counted, it has none, and nobody should be sent to count it.
    eigene_zeile: bool = False
    #: The recipe articles counted here, whose share stands in 'menge'.
    rezepturen: list[Rezepturartikel] = field(default_factory=list)

    @property
    def menge_text(self) -> str:
        if self.menge is None:
            return ""
        return menge_kurz(self.artikel.basiseinheit.runden(self.menge))


def worin(position: Zaehlposition, einheit) -> Beschriftung:
    """What is counted in on this row: pack, scale or bare unit.

    A counted recipe article has neither pack nor scale. A missing pack alone
    therefore does not yet mean "weighed".
    """
    if position.gebinde_id:
        return str(position.gebinde.anzeigename)
    return _("abgewogen") if position.wird_gewogen else einheit.kurz


def _anteil_je_einheit(ware_id: int, rezepturartikel: set[int]) -> dict[int, Decimal]:
    """How much of the product one unit of each recipe article holds, in the product's unit.

    Asked once for all of them. The check list distributes by the same number
    ('verteilt_ueber_rezepturen').
    """
    if not rezepturartikel:
        return {}
    return {
        komponente.rezepturartikel_id: komponente.menge_je_einheit()
        for komponente in Rezepturkomponente.objects.filter(
            ware_id=ware_id, rezepturartikel_id__in=rezepturartikel
        )
        .select_related("rezepturartikel", "ware__basiseinheit")
        .prefetch_related("ware__umrechnungen")
    }


def fundorte(inventur: Inventur, hausartikel: Hausartikel) -> list[Fundort]:
    """The locations of an article in this inventory, with what was counted at each.

    The sum over them is the actual of the check list
    ('Inventur.mengen_je_hausartikel'). A counted recipe article therefore
    belongs here as well, with its share of this product: a portion
    counted at the counter otherwise stood in the sum and at no location.
    But only once it was counted. Uncounted it is no place where this article
    is missing. In the order of the areas and locations, as on the
    inventory's page.
    """
    zutat = Q()
    if hausartikel.status in GEFUEHRT:
        zutat = Q(artikel__rezepturartikel__komponenten__ware=hausartikel.ware_id)
    positionen = list(
        Zaehlposition.objects.filter(inventur=inventur, aktiv=True)
        .filter(Q(artikel=hausartikel.pk) | zutat if zutat else Q(artikel=hausartikel.pk))
        .select_related(
            "ort__bereich",
            "artikel__hausartikel__basiseinheit",
            "artikel__hausartikel__ware__basiseinheit",
            "artikel__rezepturartikel__basiseinheit",
            "gebinde",
        )
        .prefetch_related("wiegungen__behaelter")
        .order_by("ort__bereich__name", "ort__name", "ort_id", "gebinde__sortierung", "pk")
        .distinct()
    )
    mengen = {position.pk: position.menge_in_basiseinheit() for position in positionen}
    # Only the counted ones: an uncounted recipe article is skipped below.
    gezaehlt = {position.artikel_id for position in positionen if mengen[position.pk] is not None}
    anteile = _anteil_je_einheit(hausartikel.ware_id, gezaehlt - {hausartikel.pk})
    je_ort: dict[int, Fundort] = {}
    for position in positionen:
        menge = mengen[position.pk]
        artikel = position.artikel.konkret()
        if isinstance(artikel, Rezepturartikel):
            if menge is None:
                continue
            teil = f"{menge_kurz(menge)} {artikel.basiseinheit.kurz} {artikel.name}"
            menge = hausartikel.in_hauseinheit(menge * anteile[artikel.pk])
        elif position.eingabemenge is not None and position.gebinde_id:
            teil = f"{menge_kurz(position.eingabemenge)} × {worin(position, artikel.basiseinheit)}"
        else:
            teil = str(worin(position, artikel.basiseinheit))
        fundort = je_ort.setdefault(position.ort_id, Fundort(position.ort, hausartikel))
        if isinstance(artikel, Rezepturartikel):
            fundort.rezepturen.append(artikel)
        else:
            fundort.eigene_zeile = True
        if menge is not None:
            fundort.menge = (fundort.menge or Decimal("0")) + menge
            fundort.teile.append(teil)
    return list(je_ort.values())
