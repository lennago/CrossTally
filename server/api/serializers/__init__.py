"""What the PWA gets to see and what it may write.

Reading is nested: a count position brings location, article, pack and unit
along, so the PWA can display a complete row offline without reloading.
Writing is flat and **tightly limited** to the input and the container on an
existing position. Everything else is structure and belongs to the
preparation.

Spread over modules by subject: numbers as the app writes them
('numbers'), the master data and the inventory itself ('inventory'), the
count positions with their weighings ('counting'), the check list
('review'), the account ('account') and its passkeys ('passkey'). The
views fetch them from here, and nothing changes there when one switches
modules. The sentences they answer with are the checks' ('api/checks.py')
and stand here too. The locks and what a row loads are not serializers
('api/locks.py', 'api/rows.py'). A test patches a function in the module
that calls it, not here: a name below is only a second one for the same
object.
"""

from ..checks import (
    ARTIKEL_WEG,
    GEBINDE_WEG,
    NICHT_ZUGEORDNET,
    ORT_WEG,
    UNBEKANNTE_ZEILE,
    ZEILE_ENTFERNT,
)
from .account import (
    EinstellungenSerializer,
    EmailAendernSerializer,
    IchSerializer,
    PasswortAendernSerializer,
    PasswortOderPasskeySerializer,
    TokenErneuernSerializer,
)
from .counting import (
    Mengenkonflikt,
    WiegungSerializer,
    ZaehlpositionAnlegenSerializer,
    ZaehlpositionEingabeSerializer,
    ZaehlpositionSerializer,
    gleiche_menge,
    vorhandene_zeile,
)
from .inventory import (
    ArtikelSerializer,
    BehaelterSerializer,
    GebindeSerializer,
    InventurSerializer,
    OrtSerializer,
)
from .numbers import Dezimalzahl
from .passkey import AnlegenSerializer, PasskeySerializer
from .review import PrueflisteZeileSerializer, VermerkSerializer, zahl

__all__ = [
    "AnlegenSerializer",
    "ARTIKEL_WEG",
    "ArtikelSerializer",
    "BehaelterSerializer",
    "Dezimalzahl",
    "EinstellungenSerializer",
    "EmailAendernSerializer",
    "GEBINDE_WEG",
    "GebindeSerializer",
    "IchSerializer",
    "InventurSerializer",
    "Mengenkonflikt",
    "NICHT_ZUGEORDNET",
    "ORT_WEG",
    "OrtSerializer",
    "PasskeySerializer",
    "PasswortAendernSerializer",
    "PasswortOderPasskeySerializer",
    "PrueflisteZeileSerializer",
    "TokenErneuernSerializer",
    "UNBEKANNTE_ZEILE",
    "VermerkSerializer",
    "WiegungSerializer",
    "ZEILE_ENTFERNT",
    "ZaehlpositionAnlegenSerializer",
    "ZaehlpositionEingabeSerializer",
    "ZaehlpositionSerializer",
    "gleiche_menge",
    "vorhandene_zeile",
    "zahl",
]
