"""Where an article was counted: the way from a deviation back to the shelf."""

from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q
from django.utils.translation import gettext as _

from django_project.labels import Beschriftung
from katalog.models import GEFUEHRT, Hausartikel, Rezepturartikel, menge_kurz
from organisation.models import Ort

from ..models import Inventur, Zaehlposition
from ..models.base import verteilt_ueber_rezepturen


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
    positionen = (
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
    je_ort: dict[int, Fundort] = {}
    for position in positionen:
        menge = position.menge_in_basiseinheit()
        artikel = position.artikel.konkret()
        if isinstance(artikel, Rezepturartikel):
            if menge is None:
                continue
            anteil = verteilt_ueber_rezepturen({artikel.pk: menge})[hausartikel.ware_id]
            teil = f"{menge_kurz(menge)} {artikel.basiseinheit.kurz} {artikel.name}"
            menge = hausartikel.in_hauseinheit(anteil)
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
