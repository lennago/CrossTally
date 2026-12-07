"""The recipe article and its recipe: what a counted mix is made of.

It lives apart from the house article: nothing in 'artikel' needs it, and
it reads the house articles only to know where its products are carried.
"""

from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from .artikel import Artikel, Hausartikel
from .base import GEFUEHRT, Artikelstatus
from .inventurart import Zaehlumfang
from .units import Basiseinheit, Dimension, menge_kurz, netto_in_basiseinheit
from .ware import Behaelter, Ware

if TYPE_CHECKING:
    # Only for pyright, as explained in 'base.py'.
    from django.db.models.fields.related_descriptors import RelatedManager


#: The whole, in percent: the shares of a weighed mix add up to it.
GANZES = Decimal("100")

ANTEILE_NUR_BEIM_WIEGEN = _(
    "In %(einheit)s wird abgezählt, nicht gewogen. Anteile in Prozent gibt es nur beim Wiegen."
)


class Rezepturartikel(Artikel):
    """Composite article that exists only for counting.

    Maintained exclusively in this application. It never stands in the result
    itself, only its ingredients.

    Two constructions: counted portions (unit pieces, say assembled nachos)
    and goods that go on the scale as a whole and are only distributed over
    several house articles through the recipe (unit g). For the second case
    the containers whose tare is subtracted stand here. A recipe article has
    no packs, those hang on the product.

    A weighed mix may state its recipe as **shares of the weight** in percent
    ('anteilig'). Then the way from the gram into the product's unit goes
    through what the product says a unit of it weighs, the same entry the
    scale uses. Without the flag the number is a quantity per unit of the
    recipe article, as for the counted portion.
    """

    basiseinheit = models.ForeignKey(
        Basiseinheit,
        on_delete=models.PROTECT,
        related_name="rezepturartikel",
        verbose_name=_("Einheit"),
        help_text=_("Stück(e) für abgezählte Portionen, g für alles, was auf die Waage kommt."),
    )
    behaelter = models.ManyToManyField(
        "katalog.Behaelter",
        blank=True,
        related_name="rezepturartikel",
        verbose_name=pgettext_lazy("Feld", "Behälter"),
        help_text=_("Behälter, in denen dieser Artikel gewogen wird."),
        db_table="behaelter_rezepturartikel",
    )
    anteilig = models.BooleanField(
        default=False,
        verbose_name=_("Anteile in Prozent"),
        help_text=_(
            "Die Rezeptur nennt je Ware ihren Anteil am Gewicht in Prozent, zusammen 100. "
            "Nur beim Wiegen."
        ),
    )

    # Created by Django at runtime. Only named here so pyright knows them.
    artikel_ptr: Artikel
    artikel_ptr_id: int
    basiseinheit_id: int
    komponenten: RelatedManager[Rezepturkomponente]

    class Meta:
        verbose_name = _("Rezepturartikel")
        verbose_name_plural = _("Rezepturartikel")
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name}"

    def get_absolute_url(self):
        return reverse("rezepturartikel_detail", kwargs={"pk": self.pk})

    def clean(self) -> None:
        """The name is the key of this product. Twice it would only exist confused.

        No database constraint: 'name' is in the article table, which recipe
        articles share with the house articles, and their names certainly repeat
        across the houses.
        """
        if Rezepturartikel.objects.filter(name=self.name).exclude(pk=self.pk).exists():
            raise ValidationError(
                {"name": _("„%(name)s“ gibt es als Rezepturartikel bereits.") % {"name": self.name}}
            )

        if self.basiseinheit_id is None:
            return

        if self.anteilig and not self.wird_gewogen:
            raise ValidationError(
                {"anteilig": ANTEILE_NUR_BEIM_WIEGEN % {"einheit": self.basiseinheit.kurz}}
            )

        if not self.waehlbare_einheiten().filter(pk=self.basiseinheit_id).exists():
            erlaubt = ", ".join(einheit.kurz for einheit in self.waehlbare_einheiten())
            raise ValidationError(
                {
                    "basiseinheit": _(
                        "Ein Rezepturartikel wird in %(einheiten)s geführt, sonst nirgends."
                    )
                    % {"einheiten": erlaubt}
                }
            )

        # Containers belong to the scale. The assignment is in a table of its
        # own and exists only after the first save. Before that there is nothing
        # to check, which is why the form takes over the case "new".
        if self.pk and not self.wird_gewogen and self.behaelter.exists():
            raise ValidationError(
                {
                    "basiseinheit": _(
                        "In %(einheit)s wird gezählt, nicht gewogen. Dann dürfen keine "
                        "Behälter zugeordnet sein."
                    )
                    % {"einheit": self.basiseinheit.kurz}
                }
            )

    @staticmethod
    def waehlbare_einheiten():
        """Pieces for counting, g for weighing. A recipe article needs no more."""
        return Basiseinheit.objects.filter(
            models.Q(dimension=Dimension.STUECK)
            | models.Q(dimension=Dimension.MASSE, faktor_zur_referenz=Decimal("1"))
        )

    @property
    def wird_gewogen(self) -> bool:
        """Whether the quantity comes via the scale instead of piece counts."""
        return self.basiseinheit.dimension == Dimension.MASSE

    @property
    def abwiegbare_ware(self) -> bool:
        """Never: what goes onto the scale here is the recipe article itself."""
        return False

    def waehlbare_behaelter(self):
        """The assigned containers plus "without container"."""
        return Behaelter.objects.filter(
            models.Q(rezepturartikel=self) | models.Q(immer_erlaubt=True)
        ).distinct()

    def in_basiseinheit(self, eingabemenge: Decimal, behaelter=None) -> Decimal:
        """Converts a count input into the unit of this recipe article.

        When weighing, 'eingabemenge' is the gross weight in grams, otherwise the
        counted piece count, which stays as it is.
        """
        if not self.wird_gewogen:
            return eingabemenge
        return netto_in_basiseinheit(eingabemenge, self.basiseinheit.faktor_zur_referenz, behaelter)

    def mengen_je_ware(self, eingabemenge: Decimal, behaelter=None) -> dict[Ware, Decimal]:
        """How a count input distributes over the recipe onto the products."""
        return self.verteilen(self.in_basiseinheit(eingabemenge, behaelter))

    def verteilen(self, menge: Decimal) -> dict[Ware, Decimal]:
        """The same for a quantity that is already in the unit of this article.

        Needed since a weighed recipe article can consist of **several**
        weighings: there the tare per vessel has long been subtracted, and a
        gross weight no longer exists at all, only the sum.
        """
        return {
            komponente.ware: menge * komponente.menge_je_einheit()
            for komponente in self.komponenten.select_related(
                "ware__basiseinheit"
            ).prefetch_related("ware__umrechnungen")
        }

    @staticmethod
    def anteile_pruefen(anteile: Iterable[Decimal]) -> None:
        """Shares of the weight have to make up the whole. Raises otherwise.

        Checked where all rows are together (the formset, the demo), not on
        the single row: it does not know its neighbours. Water in a mix has
        no place in this, because water is not a product.
        """
        summe = sum(anteile, Decimal("0"))
        if summe != GANZES:
            raise ValidationError(
                _("Die Anteile ergeben %(summe)s %%, nicht 100 %%.") % {"summe": menge_kurz(summe)}
            )

    def _aufgeloest_in(self, haus_id: int, status: tuple[str, ...]) -> bool:
        ware_ids = set(self.komponenten.values_list("ware_id", flat=True))
        if not ware_ids:
            return False
        vorhanden = (
            Hausartikel.objects.filter(haus_id=haus_id, status__in=status, ware_id__in=ware_ids)
            .values_list("ware_id", flat=True)
            .distinct()
        )
        return ware_ids == set(vorhanden)

    @staticmethod
    def status_je_artikel() -> dict[int, str]:
        """How every recipe article stands, across all houses, for list and filter.

        It has no status of its own (§ "Rezepturartikel-Verfügbarkeit"). It stands
        like the house in which it is doing best:

        - **active** as soon as it is available somewhere (all ingredients active).
        - **inactive** if it is available nowhere but resolvable somewhere. An
          ingredient is inactive there, it can still be added.
        - **discontinued** if it can be resolved nowhere: an ingredient is
          discontinued or missing everywhere, or there is no recipe.

        Collected in two queries instead of 'verfuegbar_in' per article and house.
        """
        zutaten: dict[int, set[int]] = {
            pk: set() for pk in Rezepturartikel.objects.values_list("pk", flat=True)
        }
        for rezepturartikel_id, ware_id in Rezepturkomponente.objects.values_list(
            "rezepturartikel_id", "ware_id"
        ):
            zutaten[rezepturartikel_id].add(ware_id)

        aktiv: dict[int, set[int]] = {}
        gefuehrt: dict[int, set[int]] = {}
        alle_waren = set().union(*zutaten.values()) if zutaten else set()
        for haus_id, ware_id, status in Hausartikel.objects.filter(
            ware_id__in=alle_waren, status__in=GEFUEHRT
        ).values_list("haus_id", "ware_id", "status"):
            gefuehrt.setdefault(haus_id, set()).add(ware_id)
            if status == Artikelstatus.AKTIV:
                aktiv.setdefault(haus_id, set()).add(ware_id)

        def steht(waren: set[int]) -> str:
            if waren and any(waren <= vorrat for vorrat in aktiv.values()):
                return Artikelstatus.AKTIV
            if waren and any(waren <= vorrat for vorrat in gefuehrt.values()):
                return Artikelstatus.INAKTIV
            return Artikelstatus.EINGESTELLT

        return {pk: steht(waren) for pk, waren in zutaten.items()}

    def verfuegbar_in(self, haus_id: int) -> bool:
        """Whether every component has an **active** house article in this house.

        The normal case: that is how the recipe article stands in the counting
        list and gets its row when an inventory is created.
        """
        return self._aufgeloest_in(haus_id, (Artikelstatus.AKTIV,))

    def verfuegbar_in_haeusern(self) -> set[int]:
        """The houses for which 'verfuegbar_in' holds, in two queries instead of two per house.

        For the detail page, which names every house with its answer.
        """
        return self._haeuser_mit((Artikelstatus.AKTIV,))

    def aufloesbar_in_haeusern(self) -> set[int]:
        """The houses for which 'aufloesbar_in' holds, the same way."""
        return self._haeuser_mit(GEFUEHRT)

    def _haeuser_mit(self, status: tuple[str, ...]) -> set[int]:
        ware_ids = set(self.komponenten.values_list("ware_id", flat=True))
        if not ware_ids:
            return set()
        je_haus: dict[int, set[int]] = {}
        for haus_id, ware_id in Hausartikel.objects.filter(
            ware_id__in=ware_ids, status__in=status
        ).values_list("haus_id", "ware_id"):
            je_haus.setdefault(haus_id, set()).add(ware_id)
        return {haus_id for haus_id, waren in je_haus.items() if waren == ware_ids}

    def aufloesbar_in(self, haus_id: int) -> bool:
        """Whether every component has a **carried** house article in this house.

        Wider than 'verfuegbar_in': an ingredient may be inactive. Then the
        recipe article is like an inactive house article. It gets no row by
        itself but can be added in the app, and its share lands on the inactive
        row when resolving, which can be reactivated before closing.
        Discontinued or ignored does not count: there the share could no longer
        be booked anywhere.
        """
        return self._aufgeloest_in(haus_id, GEFUEHRT)

    def umfang_passt(self, umfang: Zaehlumfang, haus_id: int) -> bool:
        """Whether an inventory of these types means the recipe article in this house at all.

        As soon as **one** component is due ('Zaehlumfang.rezepturartikel').
        Otherwise exactly the nachos that are in the prepared portions would be
        missing from the monthly inventory.
        """
        return (
            Rezepturartikel.objects.filter(pk=self.pk)
            .filter(umfang.rezepturartikel(haus_id))
            .exists()
        )

    def zaehlpflichtig_bei(self, umfang: Zaehlumfang, haus_id: int) -> bool:
        """Due for counting if it is available here and one ingredient is due."""
        return self.verfuegbar_in(haus_id) and self.umfang_passt(umfang, haus_id)


#: What the column of a recipe row holds: twelve digits, six of them after the
#: point ('Rezepturkomponente.menge_in_basiseinheit').
REZEPTUR_STELLEN_GESAMT = 12
REZEPTUR_NACHKOMMASTELLEN = 6

#: The precision of a recipe quantity. Below it, it would be lost when saving.
REZEPTUR_STELLEN = Decimal(1).scaleb(-REZEPTUR_NACHKOMMASTELLEN)

#: The first quantity the column no longer holds. PostgreSQL rejects more,
#: and SQLite would store it.
REZEPTUR_HOECHSTMENGE = Decimal(1).scaleb(REZEPTUR_STELLEN_GESAMT - REZEPTUR_NACHKOMMASTELLEN)


class Rezepturkomponente(models.Model):
    """Mapping of recipe article to product (e.g. assembled small nachos).

    The stored number means one of two things, and the recipe article says
    which ('anteilig'): a quantity in the product's unit per unit of the
    recipe article, or a share of the weight in percent. 'menge_je_einheit'
    turns both into the first, so nobody else has to know the difference.
    """

    rezepturartikel = models.ForeignKey(
        Rezepturartikel,
        on_delete=models.CASCADE,
        related_name="komponenten",
        verbose_name=_("Rezepturartikel"),
    )
    ware = models.ForeignKey(
        Ware,
        on_delete=models.PROTECT,
        related_name="verwendet_in",
        verbose_name=_("Ware"),
    )
    menge_in_basiseinheit = models.DecimalField(
        max_digits=REZEPTUR_STELLEN_GESAMT,
        decimal_places=REZEPTUR_NACHKOMMASTELLEN,
        validators=[MinValueValidator(REZEPTUR_STELLEN)],
        help_text=_(
            "Je Einheit des Rezepturartikels, in der Basiseinheit der Ware, z. B. 0,14 kg Nachos "
            "je Portion. Mit „Anteile in Prozent“ stattdessen der Anteil am Gewicht, z. B. 40."
        ),
        verbose_name=_("Menge in Basiseinheit"),
    )

    # Created by Django at runtime. Only named here so pyright knows them.
    rezepturartikel_id: int
    ware_id: int

    class Meta:
        verbose_name = _("Rezepturkomponente")
        verbose_name_plural = _("Rezepturkomponenten")
        ordering = ["ware__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["rezepturartikel", "ware"],
                name="komponente_je_rezepturartikel_eindeutig",
                violation_error_message=_(
                    "Jede Ware darf nur einmal in der Rezeptur stehen. "
                    "Die Mengen gehören in eine Zeile."
                ),
            )
        ]

    def __str__(self) -> str:
        menge = menge_kurz(self.menge_in_basiseinheit)
        if self.rezepturartikel.anteilig:
            return f"{menge} % {self.ware.name}"
        einheit = self.ware.basiseinheit
        if einheit.dimension == Dimension.STUECK:
            return f"{menge} × {self.ware.name}"
        return f"{menge} {einheit.kurz} {self.ware.name}"

    def menge_je_einheit(self) -> Decimal:
        """What one unit of the recipe article holds of this product, in the product's unit.

        For a share, one gram of the mix holds that percentage of a gram of
        this product. The gram then goes the way the scale takes into the
        product's unit ('Ware.in_basiseinheit'): for kg through the unit
        itself, for litres or pieces through what the product says a unit
        weighs. 'clean' insists on that entry, so the fallback in there does
        not come into play.
        """
        if not self.rezepturartikel.anteilig:
            return self.menge_in_basiseinheit
        return self.ware.in_basiseinheit(self.menge_in_basiseinheit / GANZES)

    def ohne_gewicht(self) -> bool:
        """Whether a share could not be converted: the product does not know its weight."""
        if not self.rezepturartikel.anteilig or self.ware_id is None:
            return False
        return (
            self.ware.basiseinheit.dimension != Dimension.MASSE
            and self.ware.gramm_je_einheit is None
        )

    def clean(self) -> None:
        if self.ware_id is not None and self.ware.ist_nicht_zaehlbar:
            raise ValidationError(
                {
                    "ware": _("„%(name)s“ gehört zu „Nicht zählbar“ und damit in keine Rezeptur.")
                    % {"name": self.ware.name}
                }
            )
        if self.rezepturartikel_id is None:
            return
        if self.ohne_gewicht():
            raise ValidationError(
                {
                    "ware": _(
                        "„%(name)s“ wird in %(einheit)s geführt. Trag an der Ware ein, wie viel "
                        "Gramm eine Einheit wiegt, sonst lässt sich der Anteil nicht umrechnen."
                    )
                    % {"name": self.ware.name, "einheit": self.ware.basiseinheit.kurz}
                }
            )
        if (
            self.rezepturartikel.anteilig
            and self.menge_in_basiseinheit is not None
            and self.menge_in_basiseinheit > GANZES
        ):
            raise ValidationError(
                {"menge_in_basiseinheit": _("Ein Anteil liegt zwischen 0 und 100 Prozent.")}
            )
