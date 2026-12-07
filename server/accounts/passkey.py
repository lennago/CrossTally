"""Passkeys (WebAuthn): the questions, the checks of the answers, and the rules they share.

The browser does the actual work. It asks the device for FaceID, Touch ID,
Windows Hello or a security key and hands back a signature. The server only
poses the question (a random challenge, bound to the domain) and checks the
answer against the public key it has stored ('accounts.Passkey'). The library
'webauthn' (py_webauthn) does the parsing and the cryptography. The website's
pages are in 'passkey_views.py', the app's endpoints in 'api/passkey.py', the
decoy under '/admin/' in 'honeypot.py'. All of them check through here.

**The domain is the key's address.** The RP id is the host of the request,
without port, and the origin is scheme and host. A passkey made under one
domain does not open under another. Behind the proxy the scheme comes from
'X-Forwarded-Proto' ('SECURE_PROXY_SSL_HEADER'). Passkeys need HTTPS or
'localhost', which is why the e2e tests and the browser probes use the
latter and not '127.0.0.1': an address is no valid RP id.

**Discoverable, with user verification.** The key lives on the device and
knows its account, so signing in needs no user name. The device verifies the
person every time (biometrics or PIN), also with a security key. A key
without that is refused when it is registered.

**The challenge lives in the session** on the website, under one key each
for signing in, registering and confirming: a browser runs one of each at a
time, and the check removes it. It holds two minutes ('GUELTIG_SEKUNDEN'),
and so does the session of a visitor who is not signed in ('challenge_merken').
Nobody is signed in through 'authenticate()', hence past 'axes': there is
nothing to guess here. What an account proves before a new key, before
removing one and before a new address is in 'proof.py'.
"""

import hashlib
import json
import re
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from django.db import IntegrityError, transaction
from django.http import HttpRequest, JsonResponse
from django.utils import formats, timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from django_project.roles import administratoren_sperren, nimmt_den_letzten_weg
from organisation.models import Erscheinungsbild

from .models import CustomUser, Passkey, Sitzung
from .notification import passkey_melden, warnen_wenn_nicht_gesendet
from .sign_out import gesperrtes_konto, ueberall_abmelden

# The refusals of signing in, shared with the decoy ('honeypot.py'). The same
# words at both doors, or one request tells the two apart.

#: The question is too old, already answered, or never asked.
ABGELAUFEN = gettext_lazy("Die Anfrage ist abgelaufen. Bitte noch einmal versuchen.")
#: What the browser sent is no answer of a passkey at all.
UNGUELTIG = gettext_lazy("Der Browser hat keinen gültigen Passkey geliefert.")
#: What a key hears that the server does not know: never stored, or removed since.
UNBEKANNTER_SCHLUESSEL = gettext_lazy("Dieser Passkey ist hier nicht bekannt.")
#: The handle the browser sends along belongs to another account than the key.
ANDERES_KONTO = gettext_lazy("Dieser Passkey gehört zu einem anderen Konto.")
#: The key's account is switched off.
DEAKTIVIERT = gettext_lazy("Dieses Konto ist deaktiviert.")
#: The signature does not hold up, against the stored key or the question.
FEHLGESCHLAGEN = gettext_lazy("Die Anmeldung mit diesem Passkey ist fehlgeschlagen.")

#: What a credential id holds: base64url without padding, the alphabet of WebAuthn.
KENNUNG = re.compile(r"[A-Za-z0-9_-]+")

#: A challenge is good for this long, on the website as in the app ('api/passkey.py').
#: The dialog of the device takes seconds.
GUELTIG_SEKUNDEN = 120

#: Under this key the session holds the open challenge of signing in. The decoy
#: uses one of its own ('honeypot.py'), so its question never opens the real door.
SITZUNGSSCHLUESSEL = "passkey_challenge"

#: Registering has a key of its own, written only once the password held. The
#: question of signing in is open to anyone, and under the shared key it would
#: have served for a new key just as well.
ANLEGESCHLUESSEL = "passkey_anlegen"

#: Under this key the session holds the open challenge of a confirmation. Its
#: own, as registering has one: the question of signing in is open to anyone,
#: and neither may answer for the other.
BESTAETIGUNGSSCHLUESSEL = "passkey_bestaetigen"

#: The signature of a confirmation does not hold up. Signing in says 'FEHLGESCHLAGEN'.
NICHT_BESTAETIGT = gettext_lazy("Die Bestätigung mit diesem Passkey ist fehlgeschlagen.")

#: Which store a key came from, by its AAGUID. A suggestion for the name,
#: nothing more: the person may call the key what they like. The ids are
#: published by the providers (FIDO metadata, "passkey-authenticator-aaguids").
#: Two names have a German and an English form. They are translated, the
#: product names are not (until 10/2026 an English account got the German ones).
ANBIETER = {
    "fbfc3007-154e-4ecc-8c0b-6e020557d7bd": gettext_lazy("iCloud-Schlüsselbund"),
    "dd4ec289-e01d-41c9-bb89-70fa845d4bf2": gettext_lazy("iCloud-Schlüsselbund"),
    "ea9b8d66-4d01-1d21-3ce4-b6b48cb575d4": gettext_lazy("Google Passwortmanager"),
    "08987058-cadc-4b81-b6e1-30de50dcbe96": "Windows Hello",
    "9ddd1817-af5a-4672-a2b9-3e3dd95000a9": "Windows Hello",
    "6028b017-b1d4-4c02-b4b3-afcdafc96bb2": "Windows Hello",
    "adce0002-35bc-c60a-648b-0b25f1f05503": "Chrome",
    "bada5566-a7aa-401f-bd96-45619a55120d": "1Password",
    "d548826e-79b4-db40-a3d8-11116f7e8349": "Bitwarden",
    "531126d6-e717-415c-9320-3d9aa6981239": "Dashlane",
    "53414d53-554e-4700-0000-000000000000": "Samsung Pass",
    "fbefdf68-fe86-0106-213e-4d5fa24cbe2e": "KeePassXC",
    "50726f74-6f6e-5061-7373-50726f746f6e": "Proton Pass",
}


def rp_id(request: HttpRequest) -> str:
    """The host without port. An IPv6 literal would otherwise be cut at its first colon."""
    return urlsplit("//" + request.get_host()).hostname or ""


def origin(request: HttpRequest) -> str:
    return f"{'https' if request.is_secure() else 'http'}://{request.get_host()}"


def rp_name() -> str:
    return str(Erscheinungsbild.aktuell().titel)


def user_handle(benutzer: CustomUser) -> bytes:
    """What the browser stores as the account: a hash of the user name.

    Not the number, because a restored backup renumbers the accounts. Not
    the name itself, because the standard wants no personal data in it and
    allows 64 bytes at most.
    """
    return hashlib.sha256(benutzer.username.encode()).digest()


def challenge_merken(
    request: HttpRequest, challenge: bytes, schluessel: str = SITZUNGSSCHLUESSEL
) -> None:
    """With the time of the question: the answer has 'GUELTIG_SEKUNDEN'.

    A visitor who is not signed in gets a session for the question alone,
    and it holds as long as the question. With Django's two weeks every
    anonymous click on the button, and on the decoy's, left a row behind,
    and removing a passkey decoded all of them to find an account's
    sessions. Anyone could send millions of them (until 10/2026). Sessions
    now name their account ('Sitzung'), and the short life keeps the table
    small. The session of a signed-in person keeps its age, and signing in
    gives the short one its full age ('frist_aufheben').

    **The rows of the last two minutes, no more.** A visitor who sends its
    session back keeps its one row. A new row first deletes the ones
    without an account that ran out: they stayed until the nightly cleanup
    otherwise, and a caller without a cookie wrote one per request (until
    10/2026). No limit per sender: the session has no column for the
    address. A limit for all would let anyone switch the passkey sign-in
    off for everyone. Both doors ask here, so the decoy answers the same.
    """
    request.session[schluessel] = {
        "challenge": bytes_to_base64url(challenge),
        "gefragt": time.time(),
    }
    if not request.user.is_authenticated:
        request.session.set_expiry(GUELTIG_SEKUNDEN)
        if request.session.session_key is None:
            Sitzung.objects.filter(konto__isnull=True, expire_date__lte=timezone.now()).delete()


def frist_aufheben(sender, request: HttpRequest | None, user, **kwargs) -> None:
    """Whoever signs in gets a session of the full age, also after a passkey's question.

    Django keeps the content of the session when it signs someone in, under
    a new key ('cycle_key'), and with it the short expiry of
    'challenge_merken'. Without this a password typed after a click on the
    passkey button signed in for two minutes. Connected to 'user_logged_in'
    ('apps.py'). Nothing else sets an expiry of its own.
    """
    sitzung = getattr(request, "session", None)
    if sitzung is not None:
        sitzung.set_expiry(None)


def challenge_holen(request: HttpRequest, schluessel: str = SITZUNGSSCHLUESSEL) -> bytes | None:
    """Once, and only within 'GUELTIG_SEKUNDEN' of the question.

    Whoever answers twice to the same question is refused the second time.
    Until 10/2026 a question stayed in the session for as long as the
    session lived: a dialog of the device that was broken off left it lying
    for whoever sat down at the browser later. The app's challenge always
    had its two minutes. A question stored without its time, by the state
    from before, counts as expired. The decoy asks and checks through the
    same two functions, so a late answer reads the same there ('honeypot.py').
    """
    wert = request.session.pop(schluessel, None)
    if not isinstance(wert, dict) or time.time() - wert.get("gefragt", 0) > GUELTIG_SEKUNDEN:
        return None
    return base64url_to_bytes(wert["challenge"])


def als_json(options) -> JsonResponse:
    return JsonResponse(json.loads(options_to_json(options)))


def fehler(text: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"fehler": text}, status=status)


def gelesen(request: HttpRequest) -> dict:
    """The JSON body of the script, or an empty dict for anything else.

    A text with a lone surrogate ('\\ud800') counts as anything else. JSON
    lets one in by its escape, and no browser sends one: no database stores
    it, and no hash takes it. Until 10/2026 it ended in a server error, at
    the sign-in, at the decoy's record of the attempt and with a password.
    """
    try:
        daten = json.loads(request.body or b"{}")
        json.dumps(daten, ensure_ascii=False).encode()
    except ValueError:
        return {}
    return daten if isinstance(daten, dict) else {}


def ohne_unspeicherbares(text: str) -> str:
    """The text without what no database stores: a NUL and lone surrogates.

    PostgreSQL refuses a NUL in a text column, and no backend encodes a lone
    surrogate. Nobody types either into a name.
    """
    return text.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")


def vorgeschlagener_name(aaguid: str) -> str:
    """In the active language. Stored is the text, so it stays when the language changes."""
    if anbieter := ANBIETER.get(aaguid):
        return str(anbieter)
    return _("Passkey vom %(datum)s") % {
        "datum": formats.date_format(timezone.localdate(), "SHORT_DATE_FORMAT")
    }


def anmeldeoptionen(request: HttpRequest, benutzer: CustomUser | None = None):
    """The question for signing in, or with 'benutzer' for confirming that account.

    The decoy asks the one without ('honeypot.py'). A confirmation names the
    account's keys, so the device offers no key of another account.
    """
    return generate_authentication_options(
        rp_id=rp_id(request),
        allow_credentials=None
        if benutzer is None
        else [
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(passkey.kennung))
            for passkey in Passkey.objects.filter(benutzer=benutzer)
        ],
        user_verification=UserVerificationRequirement.REQUIRED,
    )


def anlegeoptionen(request: HttpRequest, benutzer: CustomUser):
    """The question for registering: the account, and which keys it already has."""
    return generate_registration_options(
        rp_id=rp_id(request),
        rp_name=rp_name(),
        user_id=user_handle(benutzer),
        user_name=benutzer.username,
        user_display_name=str(benutzer),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        # The device must not make a second key for the same account.
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(passkey.kennung))
            for passkey in Passkey.objects.filter(benutzer=benutzer)
        ],
    )


class PasskeyFehler(Exception):
    """A refused step. The text is the sentence for the person."""


def _geprueft(credential) -> dict:
    """The browser's answer as a dict, or the refusal the page knows.

    The library parses a dict or a JSON text. Anything else, a list or a
    number, ran into an 'AttributeError' before it until 10/2026: a server
    error with a traceback for a request anyone can send without signing in.
    'response' has to be a dict as well, 'vor_der_signatur' reads the user
    handle from it.

    **The id is base64url**, WebAuthn's alphabet ('KENNUNG'), before any
    query. Anything else is no browser's either. PostgreSQL does not compare
    an id with a NUL to a text column, and no backend encodes one with a lone
    surrogate ('\\ud800'): looking either up ended in a server error, at
    both doors and in the app (until 10/2026). Only the NUL was refused then.
    """
    credential = credential or {}
    if (
        not isinstance(credential, dict)
        or not isinstance(credential.get("response", {}), dict)
        or not isinstance(kennung := credential.get("id"), str)
        or not KENNUNG.fullmatch(kennung)
    ):
        raise PasskeyFehler(str(UNGUELTIG))
    return credential


def registrieren(
    request: HttpRequest, benutzer: CustomUser, credential, challenge: bytes, name: str
) -> Passkey:
    """The browser's answer to 'anlegeoptionen' becomes a stored key.

    Shared by the website and the API of the counting app: the same checks,
    the same sentences on refusal.
    """
    try:
        ergebnis = verify_registration_response(
            credential=_geprueft(credential),
            expected_challenge=challenge,
            expected_rp_id=rp_id(request),
            expected_origin=origin(request),
            require_user_verification=True,
        )
    except WebAuthnException as grund:
        raise PasskeyFehler(str(UNGUELTIG)) from grund
    if not (name := ohne_unspeicherbares(name).strip()[:100]):
        # In the account's language, as its mails: the request of the app may carry another.
        with translation.override(benutzer.sprache):
            name = vorgeschlagener_name(ergebnis.aaguid)
    try:
        # Its own savepoint: a refused row must not spoil the enclosing transaction.
        with transaction.atomic():
            return Passkey.objects.create(
                benutzer=benutzer,
                kennung=bytes_to_base64url(ergebnis.credential_id),
                oeffentlicher_schluessel=ergebnis.credential_public_key,
                signaturzaehler=ergebnis.sign_count,
                name=name,
            )
    except IntegrityError as grund:
        raise PasskeyFehler(_("Dieser Passkey ist schon hinterlegt.")) from grund


def vor_der_signatur(credential, angemeldet: CustomUser | None = None) -> tuple[dict, Passkey]:
    """The checks of signing in before the signature: the answer, its key, the key's account.

    The answer has to be one ('_geprueft'), its key has to be stored, the
    handle the browser sends along has to fit the key's account, and the
    account has to be active. Each refusal is the sentence for the person.
    The decoy runs the same checks and says "failed" only after them
    ('honeypot.py'). Its own copy of them had drifted (until 10/2026): what
    was no browser's answer at all heard "not known" there, a known key with
    a foreign handle or of a deactivated account "failed".

    **With 'angemeldet' the account is known before**, as for a confirmation
    ('bestaetigen'): the key has to be one of its own. Then the device may
    leave the handle out, as the standard allows once the question named the
    account's keys (WebAuthn, 7.2 step 6). One it sends has to fit all the same.
    """
    credential = _geprueft(credential)
    passkey = Passkey.objects.select_related("benutzer").filter(kennung=credential["id"]).first()
    if passkey is None:
        raise PasskeyFehler(str(UNBEKANNTER_SCHLUESSEL))
    benutzer = passkey.benutzer
    handle = str((credential.get("response") or {}).get("userHandle") or "")
    if angemeldet is not None and benutzer.pk != angemeldet.pk:
        raise PasskeyFehler(str(ANDERES_KONTO))
    if (handle or angemeldet is None) and handle != bytes_to_base64url(user_handle(benutzer)):
        raise PasskeyFehler(str(ANDERES_KONTO))
    if not benutzer.is_active:
        raise PasskeyFehler(str(DEAKTIVIERT))
    return credential, passkey


def anmelden[T](
    request: HttpRequest,
    credential,
    challenge: bytes,
    einlassen: Callable[[CustomUser], T],
    angemeldet: CustomUser | None = None,
) -> T:
    """The browser's answer to 'anmeldeoptionen' lets the key's account in, or nothing.

    Who signs in says the key, not a user name. The handle the browser sends
    along has to fit the key's account, the account has to be active
    ('vor_der_signatur'), and the signature has to hold up against the
    stored public key. How the account is let in is the caller's: a session
    on the website, a token pair in the app ('einlassen').

    **Under the account's lock**, as a renewal ('sign_out.py'). Removing the
    key signs the account out everywhere. A sign-in that read the key just
    before still let the account in afterwards, and its session or pair
    outlived the removal (until 10/2026). So the key is asked once more under
    the lock, and only then is the account let in.

    **The account as it stands under the lock**, read there and let in as
    such. A deactivation signs the account out everywhere as well. Until
    10/2026 the account read before the lock was let in, active or not: a
    deactivation that came in between had signed out what was there, the
    session or pair came afterwards, and it held again once the account was
    switched on. One switched off meanwhile hears 'DEAKTIVIERT'. One deleted
    or renamed meanwhile hears 'UNBEKANNTER_SCHLUESSEL', as a key never
    stored does. A new password in between goes into the session's check
    value, not the old one.

    The counter is written before the lock and on its own, so call this
    outside 'transaction.atomic()'. Under the lock, its row would wait for a
    removal that deleted the key and waits for the account. Held in a
    transaction while waiting for the account, it would stop an
    administrator's removal, which holds the account before it deletes the
    key. Both ended in "deadlock detected" under PostgreSQL. A key gone by
    the time the counter is written is refused like one never stored. Until
    10/2026 that was a server error.

    With 'angemeldet' the same ceremony confirms an account that is signed in
    already ('bestaetigen'), and 'einlassen' notes the confirmation.
    """
    credential, passkey = vor_der_signatur(credential, angemeldet)
    benutzer = passkey.benutzer
    try:
        ergebnis = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id(request),
            expected_origin=origin(request),
            credential_public_key=bytes(passkey.oeffentlicher_schluessel),
            credential_current_sign_count=passkey.signaturzaehler,
            require_user_verification=True,
        )
    except WebAuthnException as grund:
        absage = FEHLGESCHLAGEN if angemeldet is None else NICHT_BESTAETIGT
        raise PasskeyFehler(str(absage)) from grund
    gezaehlt = Passkey.objects.filter(pk=passkey.pk).update(
        signaturzaehler=ergebnis.new_sign_count,
        zuletzt_benutzt=timezone.now(),
    )
    if not gezaehlt:
        raise PasskeyFehler(str(UNBEKANNTER_SCHLUESSEL))
    with transaction.atomic():
        gesperrt = gesperrtes_konto(benutzer.get_username())
        if (
            gesperrt is None
            or gesperrt.pk != benutzer.pk
            or not Passkey.objects.filter(pk=passkey.pk, benutzer=gesperrt).exists()
        ):
            raise PasskeyFehler(str(UNBEKANNTER_SCHLUESSEL))
        if not gesperrt.is_active:
            raise PasskeyFehler(str(DEAKTIVIERT))
        return einlassen(gesperrt)


def bestaetigen[T](
    request: HttpRequest,
    benutzer: CustomUser,
    credential,
    challenge: bytes,
    merken: Callable[[CustomUser], T],
) -> T:
    """The answer to a confirmation's question, from an account that is signed in already.

    The checks of signing in, every one of them ('anmelden'): the person
    verified, origin and RP id, the signature against the stored key, the
    counter, and key and account asked once more under the account's lock.
    Only the key has to be one of this account's own ('vor_der_signatur').
    What the confirmation becomes is the caller's: a note in the session on
    the website ('bestaetigung_merken'), a signed token in the app
    ('bestaetigung_signiert'). Called outside 'transaction.atomic()', like
    signing in.
    """
    return anmelden(request, credential, challenge, merken, angemeldet=benutzer)


def passkeys_entfernen(
    passkeys: list[Passkey],
    *,
    ausser: str | None = None,
    ausser_token: str | None = None,
    von: object = None,
    request: HttpRequest | None = None,
) -> bool:
    """Removes the keys unless that takes the last administrator's way in. Returns whether it did.

    The core of the three doors: the website's list ('PasskeyLoeschenView'),
    the app ('api/passkey.py') and the administration ('PasskeyAdmin'). Each
    door proves what it has to beforehand, outside the transaction: hashing a
    password under the administrators' lock would hold every other removal as
    long. Here, in one transaction under that lock: whether the keys take the
    last way in ('nimmt_den_letzten_weg'), the deletion, and every account of
    the keys signed out everywhere, by number ('ueberall_abmelden'). Only the
    session 'ausser' and the refresh token 'ausser_token' of the device that
    removes stay signed in.

    The mails go out after the commit, naming 'von' where someone else
    removed the key, with a warning on 'request' where one did not leave.
    Sent under the lock, a mail server that did not answer held every
    administrator's renewal and sign-in, ten seconds per key.
    """
    with transaction.atomic():
        administratoren_sperren()
        if nimmt_den_letzten_weg(passkeys):
            return False
        Passkey.objects.filter(pk__in=[passkey.pk for passkey in passkeys]).delete()
        konten = {passkey.benutzer_id: passkey.benutzer for passkey in passkeys}
        for nummer in sorted(konten):
            ueberall_abmelden(konten[nummer], ausser=ausser, ausser_token=ausser_token)
        transaction.on_commit(lambda: _entfernt_melden(passkeys, von, request))
    return True


def _entfernt_melden(passkeys: list[Passkey], von: object, request: HttpRequest | None) -> None:
    """One mail per removed key, to its account."""
    for passkey in passkeys:
        gesendet = passkey_melden(passkey.benutzer, passkey.name, angelegt=False, von=von)
        if request is not None:
            warnen_wenn_nicht_gesendet(request, passkey.benutzer, gesendet)
