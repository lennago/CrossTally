"""What a complete row of the app needs from the database, in a few queries for all rows.

No serializer stands here: the locks read a row with it as well
('api.locks.gesperrte_zeile'), and the serializers build on the locks. The
row itself is 'api.serializers.counting.ZaehlpositionSerializer'.
"""

from collections.abc import Sequence

from inventur.models import Zaehlposition
from katalog.models import ErwartungGebinde, Zaehlumfang, arten_je_artikel


def positionen_geladen(queryset):
    """Everything a complete row needs, without a query per position."""
    return queryset.select_related(
        "ort__bereich",
        # The house's unit and the product's: the row converts from one into
        # the other.
        "artikel__hausartikel__basiseinheit",
        "artikel__hausartikel__ware__basiseinheit",
        "artikel__rezepturartikel__basiseinheit",
        "gebinde",
    ).prefetch_related("wiegungen__behaelter")


def mitgeben(positionen) -> dict:
    """What the serializer draws from the context instead of querying per row."""
    return {
        "erwartete_mengen": erwartete_mengen(positionen),
        "reiter": reiter_je_inventur(positionen),
    }


def reiter_je_inventur(positionen) -> dict[tuple[int, int], int | None]:
    """The tab of every row by inventory and article, each inventory with its own house and types.

    The list of rows answers '?geaendert_seit=' without '?inventur=' for
    every inventory the account counts in. Until 10/2026 all of them got
    the tabs of the first one: a recipe article of another house was read
    with the ingredients of the wrong house, and the same article shared one
    tab in two inventories.
    """
    je_inventur: dict[int, list[Zaehlposition]] = {}
    for position in positionen:
        je_inventur.setdefault(position.inventur_id, []).append(position)
    return {
        (inventur_id, artikel_id): reiter
        for inventur_id, zeilen in je_inventur.items()
        for artikel_id, reiter in reiter_der_artikel(zeilen).items()
    }


def reiter_der_artikel(positionen) -> dict[int, int | None]:
    """Per article of these rows, all of one inventory, the type whose tab it stands in.

    The first type of the inventory among its own: a house article has one,
    a recipe article those of its ingredients. Where the inventory counts
    none of them, its own (the first by order). The app then shows the row
    in its first tab and names the type. Three queries for all rows of an
    inventory.
    """
    positionen = list(positionen)
    if not positionen:
        return {}
    inventur = positionen[0].inventur
    umfang = inventur.zaehlumfang
    arten = arten_je_artikel(inventur.haus_id, {position.artikel_id for position in positionen})
    return {artikel_id: art_fuer_die_app(umfang, eigene) for artikel_id, eigene in arten.items()}


def art_fuer_die_app(umfang: Zaehlumfang, eigene: Sequence[int]) -> int | None:
    """What 'inventurart' means in every answer of the API: the tab, else the article's own type.

    The tab where this inventory counts one of the article's types
    ('Zaehlumfang.reiter'). Where it counts none, the first of its own: the
    app then shows the article in its first tab and names that type. The
    rows ('reiter_der_artikel') and the master data, house article and recipe
    article alike, go through here. Until 12/2026 each of the three fell back
    in its own way. The website shows the tab itself and falls back to the
    inventory's first type, as the app displays it ('inventur.views.detail').
    """
    return umfang.reiter(eigene) or (eigene[0] if eigene else None)


def erwartete_mengen(positionen) -> dict[tuple, object]:
    """The suggested values for these rows, in one query.

    Keyed like the count position itself (location, article, pack), so the
    serializer only looks up.
    """
    orte = {position.ort_id for position in positionen}
    if not orte:
        return {}
    vorgaben = ErwartungGebinde.objects.filter(
        erwartung__ort_id__in=orte, standard_menge__isnull=False
    ).select_related("erwartung")
    return {
        (vorgabe.erwartung.ort_id, vorgabe.erwartung.artikel_id, vorgabe.gebinde_id): (
            vorgabe.standard_menge
        )
        for vorgabe in vorgaben
    }
