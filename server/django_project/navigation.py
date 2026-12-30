from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.db.models import Model
from django.http import HttpRequest
from django.urls import reverse, reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from django_project.mixin_bases import AnsichtBasis
from django_project.validation import ganzzahl
from katalog.models import Hausartikel, Rezepturartikel, Ware, Warenfamilie, Warengruppe
from organisation.models import Bereich, Haus, Ort

if TYPE_CHECKING:
    from django.utils.functional import _StrPromise

    from inventur.models import Inventur
    from inventur.views.run import Lauf


@dataclass(frozen=True)
class Station:
    """One step of the breadcrumb bar. Without 'url' only text."""

    titel: str | _StrPromise
    url: str | _StrPromise = ""


def liste(titel: str | _StrPromise, name: str) -> Station:
    """A station that points to a list view."""
    return Station(titel, reverse_lazy(name))


HAEUSER = liste(_("Häuser"), "haus_list")
WAREN = liste(pgettext_lazy("Liste aller Waren", "Waren"), "ware_list")
WARENGRUPPEN = liste(_("Warengruppen"), "warengruppe_list")
WARENFAMILIEN = liste(_("Warenfamilien"), "warenfamilie_list")
REZEPTURARTIKEL = liste(_("Rezepturartikel"), "rezepturartikel_list")
BEHAELTER = liste(_("Behälter"), "behaelter_list")
INVENTURARTEN = liste(_("Inventurarten"), "inventurart_list")
INVENTUREN = liste(_("Inventuren"), "inventur_list")
BENUTZER = liste(_("Benutzer"), "user_list")


def haus_pfad(haus: Haus) -> list[Station]:
    """The way down to a house, the house included."""
    return [HAEUSER, Station(haus.name, haus.get_absolute_url())]


def bereich_pfad(bereich: Bereich) -> list[Station]:
    return [*haus_pfad(bereich.haus), Station(bereich.name, bereich.get_absolute_url())]


def ort_pfad(ort: Ort) -> list[Station]:
    return [*bereich_pfad(ort.bereich), Station(ort.name, ort.get_absolute_url())]


def hausartikel_pfad(haus: Haus) -> list[Station]:
    """Down to the house article list of a house."""
    return [
        *haus_pfad(haus),
        Station(_("Hausartikel"), reverse("hausartikel_list", args=[haus.pk])),
    ]


def familien_pfad(familien: Iterable[Warenfamilie]) -> list[Station]:
    """Down the family tree, so the place of a family is visible."""
    return [
        WARENFAMILIEN,
        *(Station(familie.anzeigename, familie.get_absolute_url()) for familie in familien),
    ]


def lauf_pfad(lauf: Lauf | None) -> list[Station]:
    """Down to the run of an inventory, where the page knows one."""
    return [INVENTUREN, *([Station(lauf.kurzname, lauf.get_absolute_url())] if lauf else [])]


def inventur_pfad(inventur: Inventur, lauf: Lauf | None = None) -> list[Station]:
    """The way to an inventory, the inventory included."""
    # Behind the day of the run the house alone says which one it is.
    name = inventur.haus.name if lauf else inventur.kurzname
    return [*lauf_pfad(lauf), Station(name, inventur.get_absolute_url())]


def _von(modell: type[Model], pfad: Callable[[Any], list[Station]], *beziehungen: str):
    """The stations of a record by its number, none if it is gone. 'beziehungen' as 'pfad' reads."""

    def stationen_des_satzes(pk: int) -> list[Station]:
        saetze = modell._default_manager.filter(pk=pk)
        # Without a name 'select_related()' would join every relation there is.
        satz = (saetze.select_related(*beziehungen) if beziehungen else saetze).first()
        return pfad(satz) if satz else []

    return stationen_des_satzes


def _unter(liste_davor: Station) -> Callable[[Any], list[Station]]:
    """A record right below its list. A product group shows its name translated."""
    return lambda satz: [
        liste_davor,
        Station(getattr(satz, "anzeigename", satz.name), satz.get_absolute_url()),
    ]


def _hausartikel(artikel: Hausartikel) -> list[Station]:
    return [*haus_pfad(artikel.haus), Station(artikel.name, artikel.get_absolute_url())]


#: Key in 'von' -> the stations that lead back there.
HERKUENFTE = {
    "haus": _von(Haus, haus_pfad),
    "haus_artikel": _von(Haus, hausartikel_pfad),
    "bereich": _von(Bereich, bereich_pfad, "haus"),
    "ort": _von(Ort, ort_pfad, "bereich__haus"),
    "warengruppe": _von(Warengruppe, _unter(WARENGRUPPEN)),
    "ware": _von(Ware, _unter(WAREN)),
    "rezepturartikel": _von(Rezepturartikel, _unter(REZEPTURARTIKEL)),
    "hausartikel": _von(Hausartikel, _hausartikel, "haus"),
}


#: Nobody remembers more steps, and every station costs a query.
MAX_SCHRITTE = 6


def kette(von: str | None) -> list[str]:
    """The usable parts of an origin entry, in their order."""
    glieder = []
    for glied in (von or "").split(",")[:MAX_SCHRITTE]:
        schluessel, _trenner, rohwert = glied.partition(":")
        if schluessel in HERKUENFTE and ganzzahl(rohwert) is not None:
            glieder.append(f"{schluessel}:{rohwert}")
    return glieder


def _aufloesen(glied: str) -> list[Station]:
    schluessel, _trenner, rohwert = glied.partition(":")
    return HERKUENFTE[schluessel](int(rohwert))


def stationen(von: str | None) -> list[Station]:
    """Resolves an origin chain. Unknown parts yield an empty list."""
    aufgeloest = []
    for stelle, glied in enumerate(kette(von)):
        if not (teil := _aufloesen(glied)):
            continue
        aufgeloest.extend(teil if stelle == 0 else teil[-1:])
    return aufgeloest


def weiterreichen(von: str | None, kennung: str) -> str:
    """The origin that links of *this* page pass on: path plus own station.

    If the path already passes through this page, it is cut there: whoever
    jumps back and forth between two pages should not build an ever longer bar
    but find their way back to their starting point.
    """
    glieder = kette(von)
    if kennung in glieder:
        glieder = glieder[: glieder.index(kennung)]
    return ",".join([*glieder, kennung][-MAX_SCHRITTE:])


#: Start of a URL name -> the entry of the menu it belongs to. The first match
#: counts, so "inventurart" stands before "inventur". House articles, areas,
#: locations and their counting lists hang below a house.
MENUEPUNKTE = (
    ("inventurart", "inventurart_list"),
    ("inventur", "inventur_list"),
    ("auswertung", "auswertung"),
    ("user", "user_list"),
    ("warenfamilie", "warenfamilie_list"),
    ("warengruppe", "warengruppe_list"),
    ("ware_", "ware_list"),
    ("rezepturartikel", "rezepturartikel_list"),
    ("behaelter", "behaelter_list"),
    ("haus", "haus_list"),
    ("bereich", "haus_list"),
    ("ort_", "haus_list"),
    ("zaehlliste", "haus_list"),
)

#: The entries that stand in the bar themselves. The others are under "Master data".
IN_DER_LEISTE = ("inventur_list", "auswertung", "user_list")


def menuepunkt(url_name: str) -> str:
    """The menu entry a page belongs to, empty for one outside the menu (passkeys, say)."""
    return next((punkt for anfang, punkt in MENUEPUNKTE if url_name.startswith(anfang)), "")


def menue(request: HttpRequest) -> dict[str, str | bool]:
    """Context processor: which entry of the menu is marked.

    By the page, not by the way there: an article opened from a product still
    belongs to its house. The breadcrumbs show the way.
    """
    treffer = request.resolver_match
    if treffer is None or not treffer.url_name or treffer.namespace:
        return {}
    punkt = menuepunkt(treffer.url_name)
    return {
        "menuepunkt": punkt,
        "in_stammdaten": bool(punkt) and punkt not in IN_DER_LEISTE,
    }


class PfadMixin(AnsichtBasis):
    """Supplies the template with 'pfad' and 'herkunft'.

    'pfad' is the breadcrumb bar of this page. Without a usable origin it is the
    path the page knows by itself. 'herkunft' is what its own links pass on as
    'von', so the chain does not break. A page whose way back never changes
    names it in 'grundpfad' and needs no method.
    """

    grundpfad: Sequence[Station] = ()

    def standard_pfad(self) -> list[Station]:
        return list(self.grundpfad)

    def pfad_kennung(self) -> str:
        """What this page is called in an origin chain."""
        return ""

    def get_context_data(self, **kwargs) -> dict[str, Any]:
        von = self.request.GET.get("von")
        kennung = self.pfad_kennung()
        return super().get_context_data(**kwargs) | {
            "pfad": stationen(von) or self.standard_pfad(),
            "herkunft": weiterreichen(von, kennung) if kennung else "",
        }
