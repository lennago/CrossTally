"""Step 1 of the import: plan without writing."""

from collections import defaultdict
from decimal import Decimal

import pandas as pd
from django.db.models import Count
from django.utils.translation import gettext as _

from django_project.labels import Beschriftung
from organisation.models import Haus

from ..formats import (
    NAME_LAENGE,
    NUMMER_LAENGE,
    STANDARD,
    Format,
    Zeilenmeldungen,
    format_holen,
    zitat,
)
from ..models import (
    EINZELN_NAME,
    GEBINDENAME_LAENGE,
    GEFUEHRT,
    OHNE_WARENGRUPPE,
    WARENGRUPPENNAME_LAENGE,
    Artikelstatus,
    Basiseinheit,
    Einheitenkennung,
    Hausartikel,
    Ware,
    braucht_faktor,
    einheit_kurz,
    menge_kurz,
)
from .base import (
    AKTIV,
    BEKANNT,
    EINGESTELLT,
    EINHEIT,
    EINSTELLEN,
    FEHLT,
    GEBINDE,
    IGNORIEREN,
    KONFLIKT,
    NEU,
    UEBERGEHEN,
    UMBENANNT,
    WARENGRUPPE,
    Klaerung,
    Planzeile,
    Randnotiz,
    _faktor,
    _text,
    menge_text,
    umrechnung_erbeten,
    warenschluessel,
)
from .pack_field import (
    einheiten_der_zeile,
    gebinde_aus_zeilen,
    gebinde_vorbelegen,
    mengen_vergleichen,
)


class Namensregister:
    """Finds a product by its designation.

    First exactly, then regardless of case: an inventory management system
    does not always write the same product the same way, and whoever imports
    "COLA 0,33" means the existing "Cola 0,33".

    The whole stock is loaded instead of a query with the names from the
    file. On the first import those are over a thousand values in an 'IN',
    and a comparison in memory is cheaper anyway with a few hundred products.

    Also found are the products from "Not countable". That way the import
    recognises deposit and vouchers in every house as soon as one has ignored
    them.
    """

    def __init__(self):
        self.exakt: dict[str, int] = {}
        self.unscharf: dict[str, int] = {}
        #: The products from "Not countable".
        self.ignoriert: set[int] = set()
        #: For hints that name a found product.
        self.namen: dict[int, str] = {}
        #: The unit per product. If the house counts differently, the plan needs the conversion.
        self.einheit: dict[int, Basiseinheit] = {}
        einheiten = {einheit.pk: einheit for einheit in Basiseinheit.objects.all()}
        waren = Ware.objects.values_list(
            "pk", "name", "warenfamilie__sammelt_ignorierte", "basiseinheit_id"
        ).order_by("pk")
        for pk, name, ignoriert, einheit_id in waren:
            self.namen[pk] = name
            self.einheit[pk] = einheiten[einheit_id]
            self.exakt[name] = pk
            # The oldest row wins, so the choice stays reproducible.
            self.unscharf.setdefault(name.lower(), pk)
            if ignoriert:
                self.ignoriert.add(pk)

    def finden(self, name: str) -> int | None:
        return self.exakt.get(name) or self.unscharf.get(name.lower())


def einordnen(name: str, saetze: list[Hausartikel]) -> tuple[str, Hausartikel | None]:
    """How a row relates to what the house already has under its number.

    The yardstick is the model's uniqueness ('Hausartikel.pruefe_eindeutig'):
    house, number and designation together exist only once, in every status.
    If number and designation match, it **is** this row. Discontinued, it can
    be brought back, otherwise it is known. Only if none is called so does
    the partial index count: if the house carries the number under another
    name, it is renamed or reassigned. Everything else is new.

    Plan and form both ask here: 'art' and 'vorhanden_pk' come from outside
    on submit and are measured against this.
    """
    gleich = next((satz for satz in saetze if satz.name == name), None)
    if gleich is not None:
        return (EINGESTELLT if gleich.status == Artikelstatus.EINGESTELLT else BEKANNT), gleich
    gefuehrt = next((satz for satz in saetze if satz.status in GEFUEHRT), None)
    if gefuehrt is not None:
        return UMBENANNT, gefuehrt
    return NEU, None


def saetze_je_nummer(haus: Haus, nummern) -> dict[str, list[Hausartikel]]:
    """What the house has for these numbers, in every status and in one query.

    Asking per row cost over a thousand queries on the first import of a
    house.
    """
    saetze: dict[str, list[Hausartikel]] = defaultdict(list)
    for artikel in (
        Hausartikel.objects.filter(haus=haus, artikelnummer__in=nummern)
        .select_related("basiseinheit", "ware__basiseinheit", "warengruppe")
        .prefetch_related("ware__gebinde")
        .order_by("pk")
    ):
        saetze[artikel.artikelnummer].append(artikel)
    return saetze


def planen(
    tabelle: pd.DataFrame, haus: Haus, format: Format | None = None
) -> tuple[list[Planzeile], list[str]]:
    """Says for every row of the file what would happen. Writes nothing.

    Back come the plan and the messages about rows that do not even get into
    it, subtotals for instance that carry no article number. Without this
    list they would vanish without comment.

    Plus what is **not** in the file: see '_fehlende_ergaenzen'.

    Into the plan comes only what needs a decision. What the house already
    carries under number **and** designation and where the file says nothing
    different stays out. On the second import that would otherwise be over a
    thousand rows among which the ten new ones go under. Likewise what is
    already not countable there: exactly for that "Not countable" exists. Of
    both a message with the count remains.
    """
    format = format or format_holen(STANDARD)
    gruppen, meldungen = _zeilen_gruppieren(tabelle, format)
    saetze = saetze_je_nummer(haus, gruppen)
    # Which product the house carries under which number, for the partial index.
    belegt = dict(
        Hausartikel.objects.filter(haus=haus, status__in=GEFUEHRT).values_list(
            "ware_id", "artikelnummer"
        )
    )
    register = Namensregister()
    einheiten = {einheit.kennung: einheit for einheit in Basiseinheit.objects.all()}

    plan = []
    nicht_zaehlbar = 0
    unveraendert = 0
    dubletten = 0
    #: Products an earlier row of this plan already occupies as carried.
    vergeben: dict[str, str] = {}
    for nummer, zeilen in gruppen.items():
        art, alt = einordnen(zeilen[0]["name"], saetze.get(nummer, []))
        if alt is not None and alt.status == Artikelstatus.IGNORIERT:
            nicht_zaehlbar += 1
            continue
        satz = _planzeile(nummer, zeilen, register)
        if alt is not None and art == BEKANNT:
            if not _als_konflikt(satz, alt, zeilen, einheiten):
                unveraendert += 1
                continue
        elif alt is not None and art == EINGESTELLT:
            if alt.zaehlt_als_id is not None:
                # Discontinued on purpose as a duplicate ('ware_merge'). The
                # system still lists the number, and "bring back?" would stand
                # there on every import.
                dubletten += 1
                continue
            _als_eingestellt(satz, alt, saetze[nummer], haus, belegt)
        elif satz.einheit not in einheiten and satz.ware_pk not in register.ignoriert:
            # Should not happen: the normalisation falls back to pieces, and the
            # five ids are in the database. Stays for the case that someone
            # removes a unit by hand.
            meldungen.append(
                _("%(nummer)s „%(name)s“: unbekannte Einheit „%(einheit)s“, übergangen.")
                % {"nummer": nummer, "name": satz.name, "einheit": satz.einheit}
            )
            continue
        elif alt is not None:
            _als_umbenannt(satz, alt)
        else:
            _als_neu(satz, haus, register, belegt, vergeben)
        plan.append(satz)
    gebinde_vorbelegen(plan, register, einheiten)
    _umrechnung_anmerken(plan, register, einheiten)
    plan += _fehlende_ergaenzen(gruppen, haus, meldungen, format.kennung)
    _ausgelassenes_melden(meldungen, haus, unveraendert, nicht_zaehlbar, dubletten)
    if gruppen and not any(zeile["warengruppe"] for zeilen in gruppen.values() for zeile in zeilen):
        # Mostly the wrong list. Every article the house carries would stand
        # as a conflict, about to change into the catch-all group.
        meldungen.insert(
            0,
            _(
                "In der Datei steht keine einzige Warengruppe. Bitte nachsehen, ob es die "
                "richtige Liste ist."
            ),
        )
    return plan, meldungen


def _ausgelassenes_melden(
    meldungen: list[str], haus: Haus, unveraendert: int, nicht_zaehlbar: int, dubletten: int = 0
) -> None:
    """What stays out of the plan leaves its count at the top of the messages."""
    if dubletten:
        meldungen.insert(
            0,
            Randnotiz(
                _(
                    "%(anzahl)s Nummern sind eingestellte Dubletten und zählen als ein anderer "
                    "Artikel. Sie stehen nicht im Plan."
                )
                % {"anzahl": dubletten}
            ),
        )
    if unveraendert:
        meldungen.insert(
            0,
            Randnotiz(
                _("%(anzahl)s Artikel führt %(haus)s schon genau so. Sie stehen nicht im Plan.")
                % {"anzahl": unveraendert, "haus": haus}
            ),
        )
    if nicht_zaehlbar:
        meldungen.insert(
            0,
            Randnotiz(
                _(
                    "%(anzahl)s nicht zählbare Artikel übersprungen. Ihre Waren gehören zu "
                    "„Nicht zählbar“."
                )
                % {"anzahl": nicht_zaehlbar}
            ),
        )


#: From when on a product group looks suspicious: if more of it is missing,
#: the export was probably filtered and not half the group delisted.
FEHLENDE_WARNSCHWELLE = 0.5


def _fehlende_ergaenzen(
    gruppen: dict[str, list[dict]], haus: Haus, meldungen: list[str], quelle: str
) -> list[Planzeile]:
    """What the house carries from this source and the file no longer knows.

    Only articles of the same source: an own article is in no file of an
    inventory management system, and an article from another system is not
    either.

    Compeso exports per chosen product group everything in it. A number
    missing from the file is thus delisted there. But that applies **only**
    to the product groups someone selected. Whoever knows nothing changed in
    one leaves it out of the export, and its articles must notice nothing of
    it. A product group without a single row in the file therefore stays
    untouched.

    The yardstick is the article number alone. If it is in the file, the row
    from it already holds the row, as a conflict or under a new designation.

    Preselected is "Leave". An accidentally incomplete export should clear
    nothing away only because someone waves the plan through.
    """
    if not gruppen:
        # An empty file does not say that everything is delisted.
        return []
    in_datei = {
        zeile["warengruppe"] or OHNE_WARENGRUPPE for zeilen in gruppen.values() for zeile in zeilen
    }
    offen = (
        Hausartikel.objects.filter(haus=haus, status__in=GEFUEHRT, quelle=quelle)
        .exclude(artikelnummer__in=gruppen)
        .select_related("warengruppe", "basiseinheit", "ware")
        .order_by("warengruppe__name", "artikelnummer")
    )
    plan: list[Planzeile] = []
    unberuehrt: dict[str, int] = {}
    for artikel in offen:
        name = artikel.warengruppe.name
        if name not in in_datei:
            unberuehrt[name] = unberuehrt.get(name, 0) + 1
            continue
        plan.append(_als_fehlend(artikel))
    if unberuehrt:
        meldungen.insert(
            0,
            Randnotiz(
                _(
                    "%(anzahl)s Artikel stehen nicht in der Datei, ihre Warengruppe aber "
                    "auch nicht. Sie bleiben unberührt: %(namen)s."
                )
                % {
                    "anzahl": sum(unberuehrt.values()),
                    "namen": ", ".join(sorted(unberuehrt)),
                }
            ),
        )
    _luecken_melden(plan, haus, in_datei, meldungen)
    return plan


def _als_fehlend(artikel: Hausartikel) -> Planzeile:
    """A carried row of the house as a plan row, without anything from the file."""
    satz = Planzeile(
        artikelnummer=artikel.artikelnummer,
        name=artikel.name,
        warengruppe=artikel.warengruppe.name,
        einheit=artikel.basiseinheit.kennung,
        art=FEHLT,
        vorgehen=UEBERGEHEN,
        vorhanden_pk=artikel.pk,
        ware_pk=artikel.ware_id,
        inventurart=artikel.inventurart_id,
    )
    if artikel.status == Artikelstatus.INAKTIV:
        satz.hinweise.append(_("Steht schon auf inaktiv."))
    return satz


def _luecken_melden(
    plan: list[Planzeile], haus: Haus, in_datei: set[str], meldungen: list[str]
) -> None:
    """Warns where conspicuously much of a product group is missing.

    Then the export was more likely filtered than a house having delisted
    half the group. Counted against the whole carried stock of the group in
    this house, not against the rows of the file: the file also knows
    articles the house does not carry at all yet.
    """
    fehlend: dict[str, int] = {}
    for satz in plan:
        fehlend[satz.warengruppe] = fehlend.get(satz.warengruppe, 0) + 1
    if not fehlend:
        return
    bestand = dict(
        Hausartikel.objects.filter(haus=haus, status__in=GEFUEHRT, warengruppe__name__in=in_datei)
        .values_list("warengruppe__name")
        .annotate(anzahl=Count("pk"))
    )
    for name, anzahl in sorted(fehlend.items()):
        gesamt = bestand.get(name, anzahl)
        if anzahl <= gesamt * FEHLENDE_WARNSCHWELLE:
            continue
        meldungen.insert(
            0,
            _(
                "In „%(gruppe)s“ fehlen %(anzahl)s von %(gesamt)s Artikeln. Bitte "
                "nachsehen, ob die Warengruppe vollständig exportiert wurde."
            )
            % {"gruppe": name, "anzahl": anzahl, "gesamt": gesamt},
        )


def _planzeile(nummer: str, zeilen: list[dict], register: Namensregister) -> Planzeile:
    """What the file says about a number, still without a look at the stock."""
    mengen = gebinde_aus_zeilen(zeilen)
    satz = Planzeile(
        artikelnummer=nummer,
        name=zeilen[0]["name"],
        warengruppe=zeilen[0]["warengruppe"] or OHNE_WARENGRUPPE,
        einheit=zeilen[0]["einheit"],
        gebinde={gebindename: faktoren[0] for gebindename, faktoren in mengen.items()},
        ware_pk=register.finden(zeilen[0]["name"]),
    )
    for gebindename, faktoren in mengen.items():
        if len(faktoren) > 1:
            gefunden = "; ".join(menge_text(faktor) for faktor in faktoren)
            satz.hinweise.append(
                _("Gebinde „%(name)s“ steht in der Datei mit mehreren Mengen: %(mengen)s.")
                % {"name": zitat(gebindename), "mengen": gefunden}
            )
    # The same number under two product groups or units: the first row applies,
    # but that must not stay silent. A product group that is only in the second
    # row would otherwise drop away without anyone seeing it.
    for feld, vorlage in (
        ("warengruppe", _("Die Nummer steht in der Datei unter mehreren Warengruppen: %(werte)s.")),
        ("einheit", _("Die Nummer steht in der Datei mit mehreren Einheiten: %(werte)s.")),
    ):
        werte = list(dict.fromkeys(zeile[feld] for zeile in zeilen if zeile[feld]))
        if len(werte) > 1:
            satz.hinweise.append(
                vorlage % {"werte": ", ".join(werte)} + " " + _("Es gilt die erste.")
            )
    # Likewise a second designation. Its packs stand in the field all the same.
    # Until 10/2026 it dropped away without a word.
    if len(namen := list(dict.fromkeys(zeile["name"] for zeile in zeilen if zeile["name"]))) > 1:
        satz.hinweise.append(
            _("Die Nummer steht in der Datei unter mehreren Bezeichnungen: %(werte)s.")
            % {"werte": ", ".join(f"„{name}“" for name in namen)}
            + " "
            + _("Es gilt die erste.")
        )
    _einzeln_ergaenzen(satz)
    satz.gebinde_datei = dict(satz.gebinde)
    return satz


def _einzeln_ergaenzen(satz: Planzeile) -> None:
    """Counted goods are also counted singly, whether the file says so or not.

    Compeso knows only the purchase packaging per article. But on the shelf
    stands an opened one, and what stands singly from it wants to be counted.
    The houses have entered that by hand so far: almost every piece good
    with a larger pack carries the loose piece next to it.

    Only for piece goods. A litre in a bottle is a pack itself, and a gram
    as a pack would be nonsense.
    """
    if satz.einheit != Einheitenkennung.STUECK or not satz.gebinde:
        return
    if Decimal(1) in satz.gebinde.values():
        return
    satz.gebinde[EINZELN_NAME] = Decimal(1)


def _als_neu(
    satz: Planzeile,
    haus: Haus,
    register: Namensregister,
    belegt: dict[int, str],
    vergeben: dict[str, str],
) -> None:
    """The house has never seen the number under this designation."""
    # The product belongs to "Not countable". The suggestion is obvious, the
    # decision stays in the plan. Deposit and vouchers need no packs.
    if satz.ware_pk in register.ignoriert:
        satz.vorgehen = IGNORIEREN
        satz.gebinde = {}
        satz.hinweise.append(_("Die Ware gehört zu „Nicht zählbar“, deshalb vorgeschlagen."))
        return

    # No count per pack means: the number is created but without content.
    # That is a dead entry. Discontinued it occupies no slot and yet does not
    # come back on every import.
    if not satz.gebinde:
        satz.vorgehen = EINSTELLEN
        satz.hinweise.append(_("In der Datei steht keine Anzahl je Gebinde."))
        return

    satz.vorgehen = AKTIV
    _ware_schon_gefuehrt(satz, haus, register, belegt, vergeben)


def _ware_schon_gefuehrt(
    satz: Planzeile,
    haus: Haus,
    register: Namensregister,
    belegt: dict[int, str],
    vergeben: dict[str, str],
) -> None:
    """The partial index allows only one carried row per product per house.

    The same designation under another number is no conflict as a house
    article, as a product it is, because the plan finds it by name. It then
    does not preselect it: the row needs a product of its own, and the name
    for it can only be assigned by whoever keeps the two apart.
    """
    ware = satz.ware_pk
    schluessel = warenschluessel(ware, satz.name)
    if ware is not None and ware in belegt:
        wo = _("%(haus)s führt „%(name)s“ bereits unter %(nummer)s") % {
            "haus": haus,
            "name": register.namen[ware],
            "nummer": belegt[ware],
        }
    elif schluessel in vergeben:
        wo = _("Dieselbe Ware belegt in dieser Datei schon %(nummer)s") % {
            "nummer": vergeben[schluessel]
        }
    else:
        vergeben[schluessel] = satz.artikelnummer
        return
    satz.zu_klaeren = True
    satz.vorschlag_ware = ware
    satz.ware_pk = None
    satz.hinweise.append(
        Klaerung(
            _(
                "%(wo)s, und ein Haus führt jede Ware nur einmal. Ist es etwas anderes, braucht "
                "es eine eigene Ware: Bitte unter der Auswahl einen Namen eintragen. Ist die "
                "Nummer überholt, „Eingestellt“ wählen und dazu die vorhandene Ware."
            )
            % {"wo": wo}
        )
    )


def _als_eingestellt(
    satz: Planzeile,
    alt: Hausartikel,
    saetze: list[Hausartikel],
    haus: Haus,
    belegt: dict[int, str],
) -> None:
    """Exactly this article lies discontinued. It can be brought back.

    A twin must not arise. What the row offers is the model's path:
    reactivate the existing row.
    """
    satz.art = EINGESTELLT
    satz.vorgehen = UEBERGEHEN
    satz.vorhanden_pk = alt.pk
    satz.ware_pk = alt.ware_id
    satz.inventurart = alt.inventurart_id
    satz.gebinde = {}
    inhaber = next((anderer for anderer in saetze if anderer.status in GEFUEHRT), None)
    if inhaber is not None:
        satz.hinweise.append(
            _("Die Nummer führt zurzeit „%(name)s“. Beim Zurückholen wird dieser Satz eingestellt.")
            % {"name": inhaber.name}
        )
    nummer = belegt.get(alt.ware_id)
    if nummer is not None and nummer != satz.artikelnummer:
        satz.hinweise.append(
            _(
                "%(haus)s führt die Ware „%(name)s“ inzwischen unter %(nummer)s. "
                "Zurückholen lässt sich dieser Artikel erst, wenn sie dort frei ist."
            )
            % {"haus": haus, "name": alt.ware.name, "nummer": nummer}
        )


def _einheit_uebernehmen(satz: Planzeile, alt: Hausartikel) -> None:
    """What the house's row carries for the unit keeps applying as long as the file confirms it."""
    if alt.basiseinheit.kennung == satz.einheit:
        satz.faktor_zur_ware = alt.faktor_zur_ware


def _abweichung_anmerken(
    satz: Planzeile,
    feld: Beschriftung,
    aus_datei: Beschriftung,
    bisher: Beschriftung,
    gezeigt: Beschriftung | None = None,
) -> bool:
    """Whether the file says something different about a field, with the hint for it.

    Compared against the stored name, shown is the display name. For the
    catch-all group the two differ.
    """
    if aus_datei == bisher:
        return False
    satz.hinweise.append(
        _("%(feld)s bisher „%(bisher)s“, in der Datei „%(datei)s“.")
        % {"feld": feld, "bisher": gezeigt or bisher, "datei": aus_datei}
    )
    return True


def _als_konflikt(
    satz: Planzeile, alt: Hausartikel, zeilen: list[dict], einheiten: dict[str, Basiseinheit]
) -> bool:
    """The article is carried. Does the file say something different about it?

    Three things count: the product group (it controls booking in WinTICKET),
    the unit and the count per pack ('mengen_vergleichen'). If the dimension
    changes, the count cannot be compared. The unit itself is then the
    conflict.
    """
    _einheit_uebernehmen(satz, alt)
    gruppe = alt.warengruppe
    abweichungen = []
    if _abweichung_anmerken(
        satz, _("Warengruppe"), satz.warengruppe, gruppe.name, gruppe.anzeigename
    ):
        abweichungen.append(WARENGRUPPE)
    if _abweichung_anmerken(satz, _("Einheit"), einheit_kurz(satz.einheit), alt.basiseinheit.kurz):
        abweichungen.append(EINHEIT)
    if mengen_vergleichen(satz, alt, zeilen, einheiten):
        abweichungen.append(GEBINDE)
    if not abweichungen:
        return False

    satz.abweichungen = abweichungen
    satz.art = KONFLIKT
    satz.vorgehen = UEBERGEHEN
    satz.vorhanden_pk = alt.pk
    satz.ware_pk = alt.ware_id
    satz.inventurart = alt.inventurart_id
    if alt.status == Artikelstatus.INAKTIV:
        satz.hinweise.append(_("Der vorhandene Satz ist inaktiv. „Ändern“ lässt ihn das auch."))
    return True


def _als_umbenannt(satz: Planzeile, alt: Hausartikel) -> None:
    """The house carries the number under another designation.

    Rename or reassignment? That cannot be derived from the export, so
    whoever sits in front decides. For the reassignment what the new row
    would arise with is already ready.

    Without a product of the new name the old row's product is preselected,
    right for "Rename". A reassigned number mostly belongs to another one,
    which is why the row says so (decision of 2026-10-19).
    """
    satz.art = UMBENANNT
    satz.vorgehen = UEBERGEHEN
    satz.status_neu = AKTIV if satz.gebinde else EINSTELLEN
    satz.vorhanden_pk = alt.pk
    satz.inventurart = alt.inventurart_id
    if satz.ware_pk is None:
        satz.ware_pk = alt.ware_id
        _einheit_uebernehmen(satz, alt)
        satz.hinweise.append(
            _(
                "Vorgewählt ist die Ware des bisherigen Satzes. Für „Ersetzen“ bitte die Ware "
                "prüfen."
            )
        )
    if alt.status == Artikelstatus.INAKTIV:
        satz.hinweise.append(_("Der vorhandene Satz ist inaktiv. „Umbenennen“ lässt ihn das auch."))

    for feld, aus_datei, bisher, gezeigt in (
        (_("Bezeichnung"), satz.name, alt.name, None),
        (_("Warengruppe"), satz.warengruppe, alt.warengruppe.name, alt.warengruppe.anzeigename),
        (_("Einheit"), einheit_kurz(satz.einheit), alt.basiseinheit.kurz, None),
    ):
        if aus_datei:
            _abweichung_anmerken(satz, feld, aus_datei, bisher, gezeigt)


def _umrechnung_anmerken(
    plan: list[Planzeile], register: Namensregister, einheiten: dict[str, Basiseinheit]
) -> None:
    """Where the house counts in a different dimension than the product, the factor is part of it.

    The hint stands on every row that chooses such a product, even if the
    house's row already carries the factor. Then it is prefilled, and
    whoever changes the row sees what it refers to.
    """
    for satz in plan:
        if satz.vorgehen == IGNORIEREN or satz.art in (EINGESTELLT, FEHLT):
            continue
        haus, ware = einheiten_der_zeile(satz, register, einheiten)
        if haus is None or ware is None or not braucht_faktor(haus.dimension, ware.dimension):
            continue
        # A new row is written as it stands, and without the conversion it cannot be.
        fehlt = satz.art == NEU and satz.faktor_zur_ware is None
        satz.zu_klaeren |= fehlt
        frage = umrechnung_erbeten(register.namen[satz.ware_pk or 0], ware.kurz, haus.kurz)
        satz.hinweise.append(Klaerung(frage) if fehlt else frage)
        if satz.faktor_zur_ware is not None:
            satz.hinweise[-1] += " " + _("Hinterlegt ist %(faktor)s.") % {
                "faktor": menge_kurz(satz.faktor_zur_ware)
            }


def _zeilen_gruppieren(
    tabelle: pd.DataFrame, format: Format
) -> tuple[dict[str, list[dict]], list[str]]:
    """Bundle rows per article number.

    Within a file a number occurs several times when the article is
    purchased in different packs. What a number is, the format knows: it
    normalises it as it stands on the house article.

    A product group longer than its column stays out with a message. It
    rides along hidden, nobody could correct it in the plan, and until
    10/2026 adopting it ended on the error page under PostgreSQL. So do an
    article number and a designation longer than theirs: the number ended
    on the error page as well, the designation held up the whole plan with
    an error in a hidden field. A pack name longer than its column likewise:
    adopting refused it, and until 10/2026 the plan copied it into the
    fields and hints of its row first.

    A message quotes a cell short, and past a hundred rows they are only
    counted ('Zeilenmeldungen'). Until 10/2026 every message carried the
    whole cell: a number of a megabyte in five hundred rows of a workbook of
    a few kilobytes made a gigabyte of messages.
    """
    # Column, its limit and what the message says. The number is checked
    # apart: it counts as normalised by the format.
    laengen = (
        (
            "name",
            NAME_LAENGE,
            _("%(nummer)s: Die Bezeichnung ist länger als %(laenge)s Zeichen, übergangen."),
        ),
        (
            "warengruppe",
            WARENGRUPPENNAME_LAENGE,
            _(
                "%(nummer)s „%(name)s“: Die Warengruppe ist länger als %(laenge)s Zeichen, "
                "übergangen."
            ),
        ),
        (
            "gebinde",
            GEBINDENAME_LAENGE,
            _(
                "%(nummer)s „%(name)s“: Der Name des Gebindes ist länger als %(laenge)s "
                "Zeichen, übergangen."
            ),
        ),
    )
    gruppen: dict[str, list[dict]] = {}
    fehler = Zeilenmeldungen()
    for zeile in tabelle.to_dict("records"):
        nummer = format.artikelnummer(_text(zeile["artikelnummer"]))
        if nummer is None:
            fehler.melden(
                _("„%(wert)s“ ist keine Artikelnummer, wie %(format)s sie führt.")
                % {"wert": zitat(_text(zeile["artikelnummer"])), "format": format.name}
            )
            continue
        if len(nummer) > NUMMER_LAENGE:
            fehler.melden(
                _("„%(nummer)s“: Die Artikelnummer ist länger als %(laenge)s Zeichen, übergangen.")
                % {"nummer": zitat(nummer), "laenge": NUMMER_LAENGE}
            )
            continue
        zu_lang = next(
            (
                (grenze, vorlage)
                for spalte, grenze, vorlage in laengen
                if len(_text(zeile[spalte])) > grenze
            ),
            None,
        )
        if zu_lang is not None:
            grenze, vorlage = zu_lang
            fehler.melden(
                vorlage % {"nummer": nummer, "name": zitat(_text(zeile["name"])), "laenge": grenze}
            )
            continue
        gruppen.setdefault(nummer, []).append(
            {
                "name": _text(zeile["name"]),
                "warengruppe": _text(zeile["warengruppe"]),
                "einheit": _text(zeile["einheit"]),
                "gebinde": _text(zeile["gebinde"]),
                "faktor": _faktor(zeile["anzahl"]),
            }
        )
    return gruppen, fehler.liste()


def als_daten(satz: Planzeile) -> dict:
    """A plan row as the form would return it unchanged.

    The path past the form: for tests and for the day a checked list should
    be loaded without asking.
    """
    return {
        "artikelnummer": satz.artikelnummer,
        "warengruppe": satz.warengruppe,
        "einheit": satz.einheit,
        "art": satz.art,
        "vorhanden_pk": satz.vorhanden_pk,
        "name": satz.name,
        "ware": Ware.objects.filter(pk=satz.ware_pk).first(),
        "neuer_ware": satz.neuer_ware,
        "inventurart": satz.inventurart,
        "gebinde": dict(satz.gebinde),
        "gebinde_datei": dict(satz.gebinde_datei),
        "gebinde_von": satz.gebinde_von,
        "gebinde_faktor": satz.gebinde_faktor,
        "vorgehen": satz.vorgehen,
        "status_neu": satz.status_neu,
        "uebernehmen": list(satz.abweichungen),
        "faktor_zur_ware": satz.faktor_zur_ware,
    }
