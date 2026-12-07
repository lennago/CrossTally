"""The pack field of a plan row: the product's packs in the row's unit, then the file's.

The most frequent reason to change the import, kept apart from planning and
reading the file. The plan fills the field ('gebinde_vorbelegen'), the form
refills it for a product chosen by hand ('gebindefeld_fuer'), and comparing
an existing row asks what the product carries ('mengen_vergleichen').
"""

from decimal import Decimal
from typing import TYPE_CHECKING

from django.utils.translation import gettext as _

from ..formats import zitat
from ..models import (
    EINZELN_NAME,
    Basiseinheit,
    Gebinde,
    Hausartikel,
    Ware,
    braucht_faktor,
    einheit_kurz,
    gebindemenge_gerundet,
    umrechnung,
)
from .base import EINGESTELLT, FEHLT, IGNORIEREN, Planzeile, freier_gebindename, menge_text

if TYPE_CHECKING:
    from .planning import Namensregister


def einheiten_der_zeile(
    satz: Planzeile, register: Namensregister, einheiten: dict[str, Basiseinheit]
) -> tuple[Basiseinheit | None, Basiseinheit | None]:
    """The unit the house counts the row in, and the one of its product, as far as known."""
    return einheiten.get(satz.einheit), register.einheit.get(satz.ware_pk or 0)


def _faktor_der_zeile(
    satz: Planzeile, register: Namensregister, einheiten: dict[str, Basiseinheit]
) -> Decimal | None:
    """How many units of the product one unit of the row is, as far as it is fixed.

    Within a dimension the units compute. Across dimensions what the house's
    row already carries applies ('faktor_zur_ware'). Otherwise 'None': the
    entry only comes from the form.
    """
    haus, ware = einheiten_der_zeile(satz, register, einheiten)
    if haus is None or ware is None:
        return None
    return umrechnung(haus, ware, satz.faktor_zur_ware)


def _im_haus(mengen: dict[Decimal, str], faktor: Decimal) -> dict[Decimal, str]:
    """The pack quantities of the product in the house's unit, to three places."""
    return {gebindemenge_gerundet(menge / faktor): name for menge, name in mengen.items()}


def _aufgezaehlt(mengen: dict[Decimal, str]) -> str:
    """Packs as a list in a sentence: "Kasten = 24; Flasche = 1"."""
    return "; ".join(f"{name} = {menge_text(menge)}" for menge, name in mengen.items())


def mengen_vergleichen(
    satz: Planzeile, alt: Hausartikel, zeilen: list[dict], einheiten: dict[str, Basiseinheit]
) -> bool:
    """Whether the file names a count per pack the product does not carry, with the hints.

    Measured against the **quantities** of the product, not against the pack
    names: "Kiste" of 24 is stored if the product knows a "Kasten" of 24.
    Measured in the unit of the file: the product's quantities are converted
    there. If that does not work because the dimension changes and the factor
    only comes from the form, nothing can be compared. What the file brings
    then counts as not stored and is added along with the conversion.

    Only active packs count (decision of 2026-10-18). If the file carries the
    quantity of an inactive one, the row becomes a conflict. Until then an
    inactive pack counted as stored, and no import ever brought it back. The
    field shows it under its own name and the hint says so ('_gebindefeld'),
    and "Change" brings it back ('_gebinde_sichern').
    """
    ware = alt.ware
    haus = einheiten.get(satz.einheit)
    faktor = umrechnung(haus, ware.basiseinheit, satz.faktor_zur_ware) if haus else None
    if faktor is None:
        hinterlegt = {}
        bekannt = str(
            _("Mengen der Ware in %(einheit)s lassen sich erst mit der Umrechnung vergleichen")
            % {"einheit": ware.basiseinheit.kurz}
        )
    else:
        hinterlegt = _im_haus(
            {g.faktor_in_basiseinheit: str(g.anzeigename) for g in ware.gebinde.all() if g.aktiv},
            faktor,
        )
        bekannt = _aufgezaehlt(hinterlegt)
    unbekannt = [
        (name, menge)
        for name, mengen in gebinde_aus_zeilen(zeilen).items()
        for menge in mengen
        if menge not in hinterlegt
    ]
    satz.hinweise += [
        _(
            "In der Datei steht „%(name)s = %(menge)s“. Diese Menge ist bei „%(ware)s“ "
            "nicht hinterlegt (%(bekannt)s)."
        )
        % {
            "name": zitat(name),
            "menge": menge_text(menge),
            "ware": ware.name,
            "bekannt": bekannt or _("keine Gebinde"),
        }
        for name, menge in unbekannt
    ]
    return bool(unbekannt)


def gebinde_vorbelegen(
    plan: list[Planzeile], register: Namensregister, einheiten: dict[str, Basiseinheit]
) -> None:
    """Puts into the pack field what the product carries and adds what the file brings.

    Until 09/2026 the field stayed empty as soon as the article had a
    product. The file would otherwise have overwritten maintained quantities
    and silently turned "Kasten = 20" into "Kasten = 24". Only then nobody
    saw what the product carries at all either, and a wrong name could only
    be fixed in product maintenance.

    Now everything is there. What is right stays untouched when adopting, and
    whoever changes or strikes a line means it. Matching goes by
    **quantity**, not by name, see '_gebinde_sichern'.

    For the whole plan at once: the packs of all affected products come from
    one query.

    The field is in the **unit of the row**, i.e. the house's. The product
    carries its quantities in its own, and they are converted. If the
    dimension changes and the factor only comes from the form, the product's
    quantities stay out and stand next to it as a hint. Adopting is then
    only additive ('_gebinde_sichern').

    The row notes whose packs the field shows ('gebinde_von'). Only for that
    product is the field everything it carries. A product chosen by hand
    comes back with its own packs first ('BaseImportFormSet'), and so does a
    row whose factor was missing here: its field showed none of the product's
    packs. Until 10/2026 adopting such a row renamed a pack the field had
    never shown, or switched an inactive one on, once a converted quantity
    happened to match it.

    The inactive packs come along for '_gebindefeld': their names are taken,
    and a quantity of theirs that the file carries goes into the field under
    their name, with a hint.
    """
    betroffen = [
        satz
        for satz in plan
        if satz.ware_pk is not None
        and satz.vorgehen != IGNORIEREN
        and satz.art not in (EINGESTELLT, FEHLT)
    ]
    if not betroffen:
        return
    gefuehrt: dict[int | None, dict[Decimal, str]] = {}
    inaktiv: dict[int | None, dict[Decimal, str]] = {}
    for ware_id, name, faktor, aktiv in (
        Gebinde.objects.filter(ware_id__in={satz.ware_pk for satz in betroffen})
        .order_by("ware_id", "sortierung")
        .values_list("ware_id", "name", "faktor_in_basiseinheit", "aktiv")
    ):
        (gefuehrt if aktiv else inaktiv).setdefault(ware_id, {})[faktor] = name

    for satz in betroffen:
        faktor = _faktor_der_zeile(satz, register, einheiten)
        satz.gebinde, hinweise = _feld_der_ware(
            satz.gebinde,
            gefuehrt.get(satz.ware_pk, {}),
            inaktiv.get(satz.ware_pk, {}),
            faktor,
            register.namen[satz.ware_pk or 0],
            register.einheit[satz.ware_pk or 0],
            satz.einheit,
        )
        satz.hinweise += hinweise
        # Without the factor the field holds only the file's quantities. Adopting
        # then leaves the product's packs as they are ('_gebinde_sichern', 'fremd'),
        # and the form shows them once the factor is typed ('BaseImportFormSet').
        satz.gebinde_von = satz.ware_pk if faktor is not None else None
        haus, ware = einheiten_der_zeile(satz, register, einheiten)
        quer = (
            haus is not None and ware is not None and braucht_faktor(haus.dimension, ware.dimension)
        )
        satz.gebinde_faktor = satz.faktor_zur_ware if satz.gebinde_von and quer else None


def gebindefeld_fuer(
    ware: Ware, datei: dict[str, Decimal], einheit: str, faktor_zur_ware: Decimal | None
) -> tuple[dict[str, Decimal], list[str]]:
    """The pack field for a product chosen in the form, as the plan would have shown it.

    The plan fills the field for the product it preselected. A product chosen
    by hand finds the file's quantities there, or another product's packs,
    and adopting would retire its own. So the row comes back with this field
    first ('BaseImportFormSet._gebinde_nachfuellen'). 'datei' is what the file
    brought ('Planzeile.gebinde_datei').
    """
    haus = Basiseinheit.objects.filter(kennung=einheit).first()
    gefuehrt: dict[Decimal, str] = {}
    inaktiv: dict[Decimal, str] = {}
    for menge, name, aktiv in ware.gebinde.order_by("sortierung").values_list(
        "faktor_in_basiseinheit", "name", "aktiv"
    ):
        (gefuehrt if aktiv else inaktiv)[menge] = name
    faktor = umrechnung(haus, ware.basiseinheit, faktor_zur_ware) if haus is not None else None
    return _feld_der_ware(datei, gefuehrt, inaktiv, faktor, ware.name, ware.basiseinheit, einheit)


def _feld_der_ware(
    datei: dict[str, Decimal],
    gefuehrt: dict[Decimal, str],
    inaktiv: dict[Decimal, str],
    faktor: Decimal | None,
    warenname: str,
    wareneinheit: Basiseinheit,
    einheit: str,
) -> tuple[dict[str, Decimal], list[str]]:
    """The field for one row and its hints: the product's packs in the row's unit, then the file's.

    'gefuehrt' are the product's active packs in its own unit, 'inaktiv' the
    inactive ones, 'faktor' how many units of the product one unit of the row
    is. Without it across dimensions the product's packs cannot be shown in
    the row's unit. They stay out, and the hint names them. Nor can a name
    from the file be judged then: the product's pack of that name may hold
    the very same quantity. Adopting compares in the product's unit
    ('_gebinde_sichern').
    """
    hinweise: list[str] = []
    if faktor is None:
        if gefuehrt:
            hinweise.append(
                _(
                    "„%(name)s“ führt in %(einheit)s: %(gebinde)s. Diese Gebinde bleiben. "
                    "Hier stehen Mengen in %(haus)s, sie kommen dazu."
                )
                % {
                    "name": warenname,
                    "einheit": wareneinheit.kurz,
                    "gebinde": _aufgezaehlt(gefuehrt),
                    "haus": einheit_kurz(einheit),
                }
            )
        return _gebindefeld(datei, {}, {}, hinweise), hinweise
    feld = _gebindefeld(datei, _im_haus(gefuehrt, faktor), _im_haus(inaktiv, faktor), hinweise)
    return feld, hinweise


def _gebindefeld(
    datei: dict[str, Decimal],
    gefuehrt: dict[Decimal, str],
    inaktiv: dict[Decimal, str],
    hinweise: list[str],
) -> dict[str, Decimal]:
    """The carried packs first, behind them the quantities that are only in the file.

    The name from the file counts only for a new quantity. If the product
    already gives it to another one, the pack gets its own ("Kasten 20").
    Otherwise "Change" would rewrite the existing one, and for every house at
    that. But a house with a deviating size gets a second pack. An inactive
    pack holds its name as well, though the field does not show it.

    A quantity the file carries for an inactive pack goes into the field under
    the pack's own name, and the hint at the row says that adopting brings it
    back, in every house (decided on 2026-10-18: if the file carries it, the
    import brings it back). Whoever does not want that takes the line out, as
    on the house article form the person decides ('NeuesGebindeForm'). Until
    10/2026 the quantity stood in the field under the file's name like a new
    one, and adopting brought the pack back without a word, renamed if the
    file called it differently. The loose piece the plan adds by itself
    ('_einzeln_ergaenzen') is not carried by the file. If the product has it
    inactive, someone switched it off, and it stays out with a hint. A file
    that names its own loose piece "Einzeln" is read the same way.
    """
    feld = {name: menge for menge, name in gefuehrt.items()}
    namen = set(feld) | set(inaktiv.values())
    for aus_datei, menge in datei.items():
        if menge in gefuehrt:
            continue
        if (ruhend := inaktiv.get(menge)) is not None:
            if aus_datei == EINZELN_NAME:
                hinweise.append(_inaktive_menge(aus_datei, ruhend, menge, im_feld=False))
            elif ruhend not in feld:
                feld[ruhend] = menge
                hinweise.append(_inaktive_menge(aus_datei, ruhend, menge, im_feld=True))
            continue
        name = aus_datei
        if name in namen:
            name = freier_gebindename(aus_datei, menge, namen)
            if aus_datei in inaktiv.values():
                vorlage = _(
                    "„%(datei)s“ gibt es bei der Ware schon, aber inaktiv und mit einer anderen "
                    "Menge. Vorgeschlagen ist deshalb „%(name)s“ als eigenes Gebinde."
                )
            else:
                vorlage = _(
                    "„%(datei)s“ gibt es bei der Ware schon mit einer anderen Menge. "
                    "Vorgeschlagen ist deshalb „%(name)s“ als eigenes Gebinde."
                )
            hinweise.append(vorlage % {"datei": aus_datei, "name": name})
        feld[name] = menge
        namen.add(name)
    return feld


def _inaktive_menge(aus_datei: str, name: str, menge: Decimal, *, im_feld: bool) -> str:
    """What becomes of the quantity of an inactive pack, said at the row.

    'im_feld': it stands in the field under the pack's name, and adopting
    brings the pack back. Otherwise it stays out. The plan reports it like
    the house article form ('NeuesGebindeForm'): a hit by quantity names the
    inactive pack the quantity belongs to.
    """
    werte = {"datei": zitat(aus_datei), "name": name, "menge": menge_text(menge)}
    if aus_datei == name:
        satz = _("„%(name)s = %(menge)s“ führt die Ware nur inaktiv.")
    else:
        satz = _("„%(datei)s = %(menge)s“ hat die Menge des inaktiven Gebindes „%(name)s“.")
    if im_feld:
        weg = _(
            "Im Feld steht es als „%(name)s = %(menge)s“, und Übernehmen holt es zurück, in "
            "allen Häusern. Wer das nicht will, nimmt die Zeile aus dem Feld."
        )
    else:
        weg = _(
            "Es bleibt so und steht deshalb nicht im Feld. Wer es wieder braucht, trägt "
            "„%(name)s = %(menge)s“ ein. Beim Übernehmen ist es dann wieder aktiv, in allen "
            "Häusern."
        )
    return f"{satz % werte} {weg % werte}"


def gebinde_aus_zeilen(zeilen: list[dict]) -> dict[str, list[Decimal]]:
    """Per pack name all quantities from the file, without repetitions.

    More than one quantity means: the file contradicts itself already. That
    comes into the plan as a hint. Offered is the first.
    """
    gefunden: dict[str, list[Decimal]] = {}
    for zeile in zeilen:
        if not zeile["gebinde"] or zeile["faktor"] is None:
            continue
        faktoren = gefunden.setdefault(zeile["gebinde"], [])
        if zeile["faktor"] not in faktoren:
            faktoren.append(zeile["faktor"])
    return gefunden
