"""What the server checks before the counting app may write, and what it answers then.

The same rules as when listing: counting happens only in a running
inventory, and only for what the house still carries. The locks the writes
take stand beside it ('api/locks.py'), the checks they ask once more under
the lock stand here.

Every check raises its messages as a list per field. DRF wraps them so only
for errors from 'validate', and most of these run in 'create' or under a
lock as well. A bare value arrives there as it is, and the app reads a
field as a list ('dublette' tells what that did to a number).
"""

from collections.abc import Mapping
from http import HTTPStatus

from django.core.exceptions import ValidationError as ModellFehler
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import APIException

from inventur.models import (
    GEWOGEN,
    NICHT_GEWOGEN,
    NICHT_ZUR_WAHL,
    Inventur,
    Inventurstatus,
    Zaehlposition,
)
from katalog.models import (
    Artikelstatus,
    Behaelter,
    Hausartikel,
    Rezepturartikel,
)

from .master_data import _mit_freiem_platz

#: What a weighing hears for a row that does not exist, and for one of an
#: inventory the account does not count in ('pruefe_zugeordnet').
UNBEKANNTE_ZEILE = _("Diese Zählposition ist hier nicht (mehr) bekannt.")

#: What a quantity hears for a row another device removed, before or while it was sent.
ZEILE_ENTFERNT = _("Die Zeile wurde inzwischen entfernt.")

#: The same for a new row: an inventory that does not exist and one the
#: account does not count in get the same answer.
NICHT_ZUGEORDNET = _("Für diese Inventur bist du nicht als zählend eingetragen.")

#: What a new row hears for a pack that no longer exists: merged into
#: another one when two products became one, deleted on the website, or set
#: inactive. The app then fetches its master data anew, and the pack to
#: choose is there.
GEBINDE_WEG = _(
    "Dieses Gebinde gibt es nicht mehr, denn die Ware wurde inzwischen geändert. "
    "Bitte wähle das Gebinde neu."
)

#: The same for an article that was deleted on the website.
ARTIKEL_WEG = _("Diesen Artikel gibt es nicht mehr.")

#: What a weighing hears for a container deleted on the website or in the
#: administration. The app then fetches its master data anew.
BEHAELTER_WEG = _(
    "Diesen Behälter gibt es nicht mehr, denn er wurde inzwischen gelöscht. "
    "Bitte wähle den Behälter neu."
)

#: The same for a location: merged into another one, or deleted on the website.
ORT_WEG = _(
    "Diesen Ort gibt es nicht mehr, denn er wurde inzwischen zusammengeführt oder gelöscht. "
    "Bitte wähle den Ort neu."
)


def pruefen(position: Zaehlposition) -> None:
    """The model's rules apply here too, translated into a response with 400.

    'Zaehlposition.clean()' watches over location and pack fitting the
    inventory and the article. DRF does not call 'full_clean' by itself, and
    Django's 'ValidationError' uncaught would be a server error instead of an
    answer to the PWA.
    """
    try:
        position.full_clean()
    except ModellFehler as fehler:
        raise serializers.ValidationError(fehler.message_dict) from fehler


def pruefe_nicht_aktiv(artikel, inventur: Inventur) -> None:
    """A non-active article only if the app would offer it too.

    For the house article that means: an **inactive** one of a type this
    inventory counts, or a **discontinued** one whose number and product are
    still free in the house. What was delisted is sometimes still on the
    shelf. If the slot has since been reassigned, the count belongs to the new
    row. Of two free discontinued rows of one product or number only the one
    discontinued last, as the app offers it. Ignored was never a product. The
    app does not offer that, and it must not come in through a stale offline
    state either. A recipe article hangs on its ingredients: it works as long
    as each is carried in the house. If one is only inactive, it works like an
    inactive house article only if one ingredient is due and every inactive
    one is.

    The offer is the same rule built from sets for all articles at once
    ('api.master_data.artikel_des_hauses'). 'api/test_offer_rule.py' holds the
    two side by side for every combination of status, type and recipe. Until
    12/2026 the server let in an older discontinued row next to its younger
    one, and a recipe article whose inactive ingredient was not due.
    """
    konkret = artikel.konkret()
    if isinstance(konkret, Rezepturartikel):
        if not konkret.aufloesbar_in(inventur.haus_id):
            raise _artikel_abgewiesen(
                _(
                    "„%(name)s“ lässt sich in %(haus)s nicht auflösen. Eine Zutat hat "
                    "dort keinen geführten Hausartikel."
                )
                % {"name": konkret.name, "haus": inventur.haus}
            )
        if not konkret.verfuegbar_in(inventur.haus_id) and not (
            konkret.umfang_passt(inventur.zaehlumfang, inventur.haus_id)
            and _zutaten_zur_hand(konkret, inventur)
        ):
            raise _artikel_abgewiesen(
                _("„%(name)s“ ist bei dieser Inventur nicht dran.") % {"name": konkret.name}
            )
        return
    if not isinstance(konkret, Hausartikel) or konkret.aktiv:
        return
    werte = {"name": konkret.name, "status": konkret.get_status_display().lower()}
    if konkret.status == Artikelstatus.EINGESTELLT:
        if (belegt := konkret.blockiert_durch()) is not None:
            raise _artikel_abgewiesen(
                _(
                    "„%(name)s“ ist eingestellt, und %(haus)s führt an seiner Stelle "
                    "%(nummer)s „%(ersatz)s“."
                )
                % {
                    "name": konkret.name,
                    "haus": inventur.haus,
                    "nummer": belegt.artikelnummer,
                    "ersatz": belegt.name,
                }
            )
    elif konkret.status != Artikelstatus.INAKTIV:
        raise _artikel_abgewiesen(
            _("„%(name)s“ ist %(status)s und wird nicht mehr gezählt.") % werte
        )
    if not inventur.zaehlumfang.umfasst(konkret):
        raise _artikel_abgewiesen(
            _("„%(name)s“ ist %(status)s und bei dieser Inventur nicht dran.") % werte
        )
    if konkret.status == Artikelstatus.EINGESTELLT and not _zuletzt_eingestellt(konkret, inventur):
        raise _artikel_abgewiesen(
            _(
                "„%(name)s“ ist eingestellt, und eine später eingestellte Zeile derselben "
                "Ware oder Nummer steht an seiner Stelle."
            )
            % werte
        )


def _zutaten_zur_hand(rezeptur: Rezepturartikel, inventur: Inventur) -> bool:
    """Whether every ingredient is carried active, or inactive and due, as the offer reads it.

    An inactive ingredient of a type this inventory does not count has no
    row here to take its share.
    """
    zutaten = set(rezeptur.komponenten.values_list("ware_id", flat=True))
    zur_hand = Hausartikel.objects.filter(haus_id=inventur.haus_id, ware_id__in=zutaten).filter(
        Q(status=Artikelstatus.AKTIV)
        | (Q(status=Artikelstatus.INAKTIV) & inventur.zaehlumfang.hausartikel())
    )
    return zutaten <= set(zur_hand.values_list("ware_id", flat=True))


def _zuletzt_eingestellt(artikel: Hausartikel, inventur: Inventur) -> bool:
    """Whether the offer shows this discontinued row, by the offer's own rule ('_mit_freiem_platz').

    A query over the house's discontinued rows, only for a discontinued
    article, which comes rarely.
    """
    eingestellte = Hausartikel.objects.filter(
        haus_id=inventur.haus_id, status=Artikelstatus.EINGESTELLT
    ).filter(inventur.zaehlumfang.hausartikel())
    return artikel in _mit_freiem_platz(inventur.haus_id, list(eingestellte))


def _artikel_abgewiesen(text) -> serializers.ValidationError:
    """The refusal of 'pruefe_nicht_aktiv', as a list like every check here."""
    return serializers.ValidationError({"artikel": [text]})


class NichtInDerZaehlung(APIException):
    """Writing outside the count: a matter of the inventory's state, not of the value.

    409 and not 400, because the counting app takes a 400 as the verdict on
    the job and drops it. An inventory taken back into preparation is counted
    again later, and the numbers from a dead spot wait for that on the device
    ('vorlaeufig'). A closed inventory is frozen for good: there the app shows
    the number with the notice, so it can be passed on.

    The answer is 'daten', not 'detail': DRF turns every value of 'detail'
    into text, and the app needs 'vorlaeufig' as a boolean. The handler in
    'api/exceptions.py' sends 'daten' as they are.
    """

    status_code = HTTPStatus.CONFLICT

    def __init__(self, inventur: Inventur, mit_namen: bool = True):
        super().__init__()
        werte = {"inventur": inventur, "status": inventur.get_status_display()}
        # Without the name where the caller was never assigned: a closed
        # inventory is found for everyone ('zum_schreiben'), and its name
        # would tell a stranger house, day and types (until 10/2026).
        detail = (
            _("„%(inventur)s“ steht auf %(status)s. Gezählt wird nur in der Zählung.")
            if mit_namen
            else _("Diese Inventur steht auf %(status)s. Gezählt wird nur in der Zählung.")
        )
        self.daten: dict[str, object] = {
            "konflikt": "status",
            "status": inventur.status,
            "vorlaeufig": inventur.status == Inventurstatus.VORBEREITUNG,
            "detail": detail % werte,
        }


class Gesperrt(APIException):
    """The count is locked: checking goes on, counting waits ('Inventur.sperre_setzen').

    Answered like an inventory in preparation, so the app keeps the job and
    sends it once the lock opens: it reads 'konflikt' and 'vorlaeufig', and
    'gesperrt' tells it that the check list goes on. Rejected, a count from a
    dead spot would be gone, although someone only has to open the lock for
    it. An app built before 2026-10-10 knows no held jobs at all and takes
    the 409 as a rejection, so a device loads the new version first.
    """

    status_code = HTTPStatus.CONFLICT

    def __init__(self, inventur: Inventur):
        super().__init__()
        self.daten: dict[str, object] = {
            "konflikt": "status",
            "status": inventur.status,
            "vorlaeufig": True,
            "gesperrt": True,
            "detail": _(
                "„%(inventur)s“ ist gesperrt. Gezählt wird erst wieder, wenn eine "
                "Führungskraft sie öffnet."
            )
            % {"inventur": inventur},
        }


def pruefe_in_der_zaehlung(inventur: Inventur) -> None:
    """Writing happens only during the count. Before it nothing is released, after it frozen.

    That is all the check list asks: its notes and differences go on when the
    count is locked, because that is when checking begins.
    """
    if inventur.status != Inventurstatus.ZAEHLUNG:
        raise NichtInDerZaehlung(inventur)


def pruefe_zaehlbar(inventur: Inventur) -> None:
    """Counting happens only during the count, and only while it is not locked."""
    pruefe_in_der_zaehlung(inventur)
    if inventur.gesperrt:
        raise Gesperrt(inventur)


def pruefe_zugeordnet(inventur: Inventur, benutzer, unbekannt: dict) -> None:
    """Only who counts here writes here, and a stranger learns nothing about the inventory.

    Asked before the state, because the answer about the state names the
    inventory. Until 10/2026 an account assigned to nothing learned house, day
    and types of every inventory in preparation or locked over its number. A
    stranger now hears what a number that does not exist gets ('unbekannt').
    Closing clears who counted, so a closed inventory says only that it is
    closed, without its name, as on the paths of the check list
    ('views.review.zum_schreiben'). A device that still holds a number for it learns
    that waiting makes no sense.
    """
    if inventur.darf_zaehlen(benutzer):
        return
    if inventur.status == Inventurstatus.ABGESCHLOSSEN:
        raise NichtInDerZaehlung(inventur, mit_namen=False)
    raise serializers.ValidationError(unbekannt)


def behaelter_erlaubt(position: Zaehlposition, behaelter: Behaelter) -> bool:
    """Whether weighing in this container is allowed on this row, by the model's rule."""
    return position.behaelter_zur_wahl().filter(pk=behaelter.pk).exists()


def pruefe_gewogen(position: Zaehlposition) -> None:
    """A weighing needs a row the scale fills. Asked before the row's lock and once more under it.

    Under the lock because the row may stop weighing in between: a merge
    hangs its article on a product that is not weighed, the product goes off
    the scale, a recipe article moves to pieces. A bowl on such a row adds
    nothing ('menge_in_basiseinheit'). Until 10/2026 it was asked only
    before the lock.

    The rule and its sentence are the model's ('Wiegung.clean'). Asked here
    one by one and not over 'full_clean': what the row weighs is checked
    once the weighing is written ('Zaehlposition.wiegung_pruefen').
    """
    if not position.wird_gewogen:
        raise serializers.ValidationError(
            {"zaehlposition": [NICHT_GEWOGEN % {"name": position.artikel.name}]}
        )


def pruefe_behaelter(position: Zaehlposition, behaelter: Behaelter) -> None:
    """The container has to be one the app offers for the row, before the lock and under it.

    By the same rule the model knows ('behaelter_erlaubt'): a wrong tare
    goes unnoticed by everyone counting. Under the lock because the row's
    product may have changed in between, or lost the container. Until
    10/2026 the bowl landed in a container the row no longer offered.
    """
    if not behaelter_erlaubt(position, behaelter):
        raise serializers.ValidationError(
            {
                "behaelter": [
                    NICHT_ZUR_WAHL
                    % {"behaelter": behaelter.anzeigename, "artikel": position.artikel.name}
                ]
            }
        )


def pruefe_ohne_anzahl(position: Zaehlposition) -> None:
    """A row the scale fills takes no quantity, not even an empty one.

    The rule for a number lies at the model ('Zaehlposition.clean'), and every
    write asks it there ('pruefen'). Asked here for the early answer, and for a
    quantity sent to such a row, before the lock and once more under it: a
    recipe article moved from pieces to grams in between makes its row one the
    scale fills. The app never sends one there.
    """
    if position.wird_gewogen:
        raise serializers.ValidationError({"eingabemenge": [GEWOGEN]})


def zugeordnet_zuerst(
    serializer: serializers.Serializer, data, feld: str, unbekannt
) -> Inventur | None:
    """The field that leads to the inventory, checked alone and before every other field.

    Field by field, a number that does not exist failed along with the other
    fields, one of an inventory the account does not count in only after
    them. With a second wrong field the two answers differed, and the
    difference told a stranger which numbers exist (until 10/2026). Checked
    first and alone, a stranger hears what a number that does not exist
    hears, whatever else came along ('pruefe_zugeordnet'). What is no
    mapping at all is left to DRF's own answer. Back comes the inventory, the
    caller may narrow the other fields to its house.
    """
    if not isinstance(data, Mapping):
        return None
    eingabe = serializer.fields[feld]
    try:
        wert = eingabe.run_validation(eingabe.get_value(data))
    except serializers.ValidationError as fehler:
        raise serializers.ValidationError({feld: fehler.detail}) from None
    inventur = wert if isinstance(wert, Inventur) else wert.inventur
    pruefe_zugeordnet(inventur, serializer.context["request"].user, {feld: [unbekannt]})
    return inventur
