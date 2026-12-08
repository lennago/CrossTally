"""What the check list's form sends: per row a note, a tick, a difference and what it showed."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import ClassVar

from django.core.exceptions import ValidationError

from django_project.form_fields import Dezimalfeld
from django_project.validation import ganzzahl


@dataclass
class PrueflisteEingabe:
    """The fields of the check list, taken apart in one pass ('aus_post').

    Every field is '<family>_<house article pk>'. The family is what stands
    before the last underscore, so 'notiz_vorher_12' is the note row 12
    showed and never the note of an article "vorher_12". Whether a number
    belongs to the house is checked by 'notizen_speichern'.
    """

    #: Prefix of the note fields in the form: 'notiz_<house article pk>'.
    NOTIZFELD: ClassVar[str] = "notiz_"
    #: The same for the tick "Target counts".
    UEBERNAHMEFELD: ClassVar[str] = "sollstattist_"
    #: The difference by hand, where the inventory takes it: 'differenz_<pk>'.
    DIFFERENZFELD: ClassVar[str] = "differenz_"
    #: What the row showed when the page was built, per field: 'notiz_vorher_<pk>'.
    #: Against it 'notizen_speichern' decides what was changed on this page.
    VORHER: ClassVar[str] = "vorher_"

    #: The notes, per house article.
    eingaben: dict[int, str] = field(default_factory=dict)
    #: Where the tick is set. An unticked box sends nothing at all, so
    #: everything else counts as deselected: the rows in the form are exactly
    #: those someone is seeing right now.
    uebernahmen: set[int] = field(default_factory=set)
    #: What each row showed of note and tick. Only rows that say so: a page
    #: from before carries no such field, and its rows are written as they
    #: stand. The tick's field exists only where the row has a box.
    vorher: dict[int, tuple[str, bool]] = field(default_factory=dict)
    #: The differences by hand as (typed, shown).
    differenzen: dict[int, tuple[Decimal | None, Decimal | None]] = field(default_factory=dict)
    #: The rows whose difference is no number. They are not stored.
    keine_zahl: list[int] = field(default_factory=list)

    @classmethod
    def aus_post(cls, daten) -> PrueflisteEingabe:
        """Takes the form apart. What does not look like '<family>_<number>' is thrown out.

        A difference reads with a comma or a point, as every number field
        ('Dezimalfeld'). The shown value is read the same way: the page wrote
        it in the account's language.
        """
        eingabe = cls()
        zahlfeld = Dezimalfeld(max_digits=12, decimal_places=3, required=False)
        for name, wert in daten.items():
            familie, _trenner, nummer = name.rpartition("_")
            pk = ganzzahl(nummer)
            if pk is None:
                continue
            praefix = f"{familie}_"
            if praefix == cls.NOTIZFELD:
                eingabe.eingaben[pk] = wert
            elif praefix == cls.UEBERNAHMEFELD:
                eingabe.uebernahmen.add(pk)
            elif praefix == cls.DIFFERENZFELD:
                gezeigt = daten.get(f"{cls.DIFFERENZFELD}{cls.VORHER}{nummer}", "")
                try:
                    eingabe.differenzen[pk] = (zahlfeld.clean(wert), zahlfeld.clean(gezeigt))
                except ValidationError:
                    eingabe.keine_zahl.append(pk)
            elif praefix == cls.NOTIZFELD + cls.VORHER:
                haken = daten.get(f"{cls.UEBERNAHMEFELD}{cls.VORHER}{pk}") == "1"
                eingabe.vorher[pk] = (wert, haken)
        return eingabe
