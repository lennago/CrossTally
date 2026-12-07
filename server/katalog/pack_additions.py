"""Typed pack rows from the house article's page added to the product.

"Per product every quantity only once" applies on every way a pack arises.
The ways differ in what they do about a clash, and on purpose:

- **Here** (the house article's page) nothing is created over a clash. The
  row takes the pack that is there, and the page says so. An inactive pack
  is switched on or stays inactive, as its row answered.
- **The import** reconciles the whole field by quantity and gives a typed
  name that is taken a free one ('services.apply._gebinde_sichern').
- **The product's page** refuses the formset ('BaseGebindeFormSet').

What happened comes back as events. The page makes messages of them.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from .forms import WIEDER_AKTIVIEREN
from .models import Gebinde, Ware

#: The typed quantity is taken under another name. The row took that pack.
MENGE_BELEGT = "menge_belegt"
#: The typed name is taken under another quantity. The row took that pack.
NAME_BELEGT = "name_belegt"
#: An inactive pack the row landed on is active again.
REAKTIVIERT = "reaktiviert"
#: An inactive pack the row landed on stays inactive.
BLEIBT_INAKTIV = "bleibt_inaktiv"


@dataclass(frozen=True)
class Gebindeereignis:
    art: str
    gebinde: Gebinde
    #: The name the row typed.
    name: str


@dataclass
class Gebindeergaenzung:
    #: Every typed name with the pack it ends up on, beside the product's own.
    gebinde: dict[str, Gebinde]
    angelegt: int
    ereignisse: list[Gebindeereignis]


def gebinde_ergaenzen(
    ware: Ware,
    zeilen: Iterable[tuple[str, Decimal]],
    entscheidungen: dict[int, str] | None = None,
) -> Gebindeergaenzung:
    """Creates the typed packs the product lacks and finds the ones it has.

    An existing name stays as it is. Under another quantity that is
    reported: until 10/2026 the new pack vanished silently, and its
    locations hung on the old one. An already taken quantity is not
    created a second time (that would be the same crate under a second
    name) and is reported too. A location that named it gets the pack
    that holds the quantity. Until 10/2026 it got none and stood in the
    counting list without a row.

    An inactive pack is switched on or left as it is, as its row answered
    ('entscheidungen', per pack, see 'NeuesGebindeForm'). Either way an
    event says so, once per pack: two rows can lead to the same one, by name
    and by quantity. Without an answer it stays. That is only the case if
    the pack went inactive between the check and the saving.
    """
    ergebnis = Gebindeergaenzung({satz.name: satz for satz in ware.gebinde.all()}, 0, [])
    beantwortet: set[int] = set()
    for name, faktor in zeilen:
        vorhanden = Gebinde.vorhandenes(ware, name, faktor)
        if vorhanden is None:
            ergebnis.gebinde[name] = Gebinde.objects.create(
                ware=ware, name=name, faktor_in_basiseinheit=faktor
            )
            ergebnis.angelegt += 1
            continue
        if vorhanden.name != name:
            ergebnis.ereignisse.append(Gebindeereignis(MENGE_BELEGT, vorhanden, name))
        elif vorhanden.faktor_in_basiseinheit != faktor:
            ergebnis.ereignisse.append(Gebindeereignis(NAME_BELEGT, vorhanden, name))
        if not vorhanden.aktiv and vorhanden.pk not in beantwortet:
            beantwortet.add(vorhanden.pk)
            if (entscheidungen or {}).get(vorhanden.pk) == WIEDER_AKTIVIEREN:
                vorhanden.aktiv_setzen(True)
                ergebnis.ereignisse.append(Gebindeereignis(REAKTIVIERT, vorhanden, name))
            else:
                ergebnis.ereignisse.append(Gebindeereignis(BLEIBT_INAKTIV, vorhanden, name))
        ergebnis.gebinde[name] = vorhanden
    return ergebnis
