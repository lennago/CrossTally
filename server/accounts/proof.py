"""What an account proves before a step that could take it: its password, or one of its passkeys.

Without views and without forms, so the forms, the passkey pages and the
app's serializers all ask here, and a rule added here reaches every door.

**A new key needs the account's password**, on the website asked before the
browser's dialog, and so does removing one and a new address. A session or a
token does not say who sits at the device. Checked through 'authenticate()'
('passwort_haelt'), so 'axes' counts a wrong one as at the sign-in.

**Without a password one of the account's own keys confirms instead.** The
confirmation is the ceremony of signing in for an account already known
('passkey.bestaetigen'): a question of its own that names the account's
keys, and an answer signed by one of them, with the person verified. It
holds 'GUELTIG_SEKUNDEN' for every step in that time: in the session on the
website ('BESTAETIGT'), signed in the app ('bestaetigung_signiert'). An
account with neither a password nor a key confirms nothing. Only a password
from the administration helps it on.
"""

import time

from django.contrib.auth import authenticate
from django.core import signing
from django.http import HttpRequest
from django.utils.translation import gettext_lazy

from .models import CustomUser, Passkey
from .passkey import GUELTIG_SEKUNDEN

#: A wrong password before a new key, removing one or a new address.
PASSWORT_FALSCH = gettext_lazy("Das Passwort stimmt nicht.")

#: Sent without one, where the account has a password.
PASSWORT_FEHLT = gettext_lazy("Bitte gib dein Passwort ein.")

#: Under this key the session holds the website's confirmation: the account, and when it signed.
BESTAETIGT = "passkey_bestaetigt"

#: The salt of the app's confirmation, its own: no challenge passes for one.
BESTAETIGUNGSSALZ = "api.passkey.bestaetigung"

#: A step of an account without a password that came without a confirmation.
BESTAETIGUNG_FEHLT = gettext_lazy("Bitte bestätige zuerst mit einem deiner Passkeys.")

#: One that came too late, for another account, or forged.
BESTAETIGUNG_ABGELAUFEN = gettext_lazy(
    "Die Bestätigung ist abgelaufen. Bitte bestätige noch einmal mit einem deiner Passkeys."
)

#: Neither a password nor a key: nothing confirms, and the person cannot help themselves.
KEIN_PASSKEY = gettext_lazy(
    "Dein Konto hat keinen Passkey, mit dem du bestätigen könntest. "
    "Ein Administrator kann dir ein Passwort setzen."
)


def passwort_haelt(request: HttpRequest, benutzer: CustomUser, passwort: str) -> bool:
    """Whether the typed password is the account's, counted like a sign-in.

    Through 'authenticate()' and not 'check_password()': that way the bolt of
    'axes' counts a wrong one here as at the sign-in, and five of them lock
    this door with the others. The request has to be Django's, also for the
    API: 'axes' notes the lock on the one it gets ('TokenHolenView'). Every
    door that asks for the password asks here.
    """
    return authenticate(request, username=benutzer.get_username(), password=passwort) is not None


def bestaetigung_merken(request: HttpRequest, benutzer: CustomUser) -> None:
    """The website's confirmation, with its account and its time.

    It holds 'GUELTIG_SEKUNDEN' for every step in that time and is not used
    up: a dialog of the device broken off may be tried again, as a password
    typed once stays in its field. The app's is not used up either, for it
    is signed and stored nowhere ('bestaetigung_signiert'). Whoever wants to
    use it within the two minutes needs this very session.
    """
    request.session[BESTAETIGT] = {"konto": benutzer.get_username(), "gefragt": time.time()}


def bestaetigung_signiert(benutzer: CustomUser) -> str:
    """The app's confirmation. It has no session, so the confirmation travels signed.

    Only the device that confirmed reads it, in the answer to its signature.
    A phone with nothing but a leftover access token gets none.
    """
    return signing.dumps(benutzer.get_username(), salt=BESTAETIGUNGSSALZ)


def _unbestaetigt(benutzer: CustomUser, gegeben: bool) -> str:
    """Why a step of an account without a password waits, as a sentence for the person."""
    if not Passkey.objects.filter(benutzer=benutzer).exists():
        return str(KEIN_PASSKEY)
    return str(BESTAETIGUNG_ABGELAUFEN if gegeben else BESTAETIGUNG_FEHLT)


def fehlende_bestaetigung(request: HttpRequest, benutzer: CustomUser) -> str:
    """'' if the session holds a confirmation of this account, otherwise why the step waits.

    Of this account and no other: whoever signs in as another one gets an
    empty session from Django anyway.
    """
    wert = request.session.get(BESTAETIGT)
    if (
        isinstance(wert, dict)
        and wert.get("konto") == benutzer.get_username()
        and 0 <= time.time() - wert.get("gefragt", 0) <= GUELTIG_SEKUNDEN
    ):
        return ""
    return _unbestaetigt(benutzer, BESTAETIGT in request.session)


def fehlende_bestaetigung_der_app(token, benutzer: CustomUser) -> str:
    """'' if the app sent a confirmation of this account in time, otherwise why the step waits."""
    try:
        name = signing.loads(str(token or ""), salt=BESTAETIGUNGSSALZ, max_age=GUELTIG_SEKUNDEN)
    except signing.BadSignature, TypeError, ValueError:
        name = None
    if name == benutzer.get_username():
        return ""
    return _unbestaetigt(benutzer, bool(token))


def fehlender_beweis(request: HttpRequest, benutzer: CustomUser, passwort) -> str:
    """'' if a step that could take the account may go ahead, otherwise why it waits.

    The account's password, typed with the step. Without a usable password
    the confirmation with one of its keys in the session ('fehlende_bestaetigung').
    A new key, removing one and a new address ask the same, on the website and
    for the app's password ('PasswortOderPasskeySerializer'). The app's
    confirmation travels signed ('fehlende_bestaetigung_der_app'). Called
    before any transaction, for 'passwort_haelt' hashes.
    """
    if not benutzer.has_usable_password():
        return fehlende_bestaetigung(request, benutzer)
    if not isinstance(passwort, str) or not passwort:
        return str(PASSWORT_FEHLT)
    if not passwort_haelt(request, benutzer, passwort):
        return str(PASSWORT_FALSCH)
    return ""
