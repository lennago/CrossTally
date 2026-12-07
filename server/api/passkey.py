"""Passkeys for the counting app: the questions and how they travel. The steps are in views.

The endpoints are in 'api/views/passkey.py', their serializers in
'api/serializers/passkey.py'. What they share about the question stands here.

The website keeps its challenge in the session ('accounts/passkey.py'). The
app has no session, only a token, and when signing in not even that. So the
challenge travels **signed** to the app and back ('signing.dumps', two
minutes). The checks themselves are the website's ('registrieren', 'anmelden').

**Each question answers once.** A row notes it as open ('Passkeyfrage'),
and the first answer deletes it, whatever the answer says. Until 10/2026 the
signature was all the server asked: the same answer let the account in as
often as it came within the two minutes. Whoever saw the body of a request
and not its answer (a proxy, a firewall, an extension of the browser) got a
token pair of their own. The library compares the counter only where the
key counts, and two answers at once both read it before either wrote it.
Asking needs no sign-in, so the table holds the questions of the last two
minutes and no more: each new question deletes the ones that ran out.

**A new key needs the account's password**, as on the website, asked before
the device's dialog. Its challenge is signed with a salt of its own and names
the account ('ANLEGESALZ'): the question of signing in is open to anyone, and
under the shared salt it would have served for a new key just as well. So
would the question of another account whose password someone knows.

**Without a password one of the account's keys confirms instead**
('bestaetigen_optionen', 'bestaetigen_pruefen'), before a new key as before
a new address. The checks are the website's ('accounts.passkey.bestaetigen').
Its challenge has a salt of its own and names the account
('BESTAETIGUNGSFRAGE'), and so has the confirmation it brings
('accounts.proof.BESTAETIGUNGSSALZ'): none of the four passes for another.
The app sends the confirmation with the step, and it holds 'GUELTIG_SEKUNDEN'.

The language of a refusal: for Django a call with a token is anonymous, so
the app names its language in the 'X-Sprache' header of every request
('SprachwahlMiddleware'). Unlike '?sprache=' it leaves no cookie behind.
Where the account is known and a person reads the refusal on a form, the
account's language applies, as for a new address.
"""

import hashlib
import json
from datetime import timedelta

from django.core import signing
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from webauthn import options_to_json
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from accounts.models import CustomUser
from accounts.passkey import GUELTIG_SEKUNDEN

from .models import Passkeyfrage

SALZ = "api.passkey.challenge"

#: The salt of a challenge for a new key. Only the step that checked the
#: password signs with it, and the account it was asked for stands inside.
ANLEGESALZ = "api.passkey.anlegen"

#: The salt of a confirmation's challenge, with the account inside like a new key's.
BESTAETIGUNGSFRAGE = "api.passkey.bestaetigen"


def pruefsumme(challenge: bytes) -> str:
    return hashlib.sha256(challenge).hexdigest()


def frage_stellen(challenge: bytes) -> None:
    """The row of a question the app is handed, after the rows of those that ran out.

    Asking needs no sign-in, and a row nobody answers would stay otherwise.
    So each question deletes the ones that ran out, and the table never
    holds more than two minutes of asking.
    """
    jetzt = timezone.now()
    Passkeyfrage.objects.filter(gefragt_am__lt=jetzt - timedelta(seconds=GUELTIG_SEKUNDEN)).delete()
    Passkeyfrage.objects.create(pruefsumme=pruefsumme(challenge), gefragt_am=jetzt)


def frage_beantworten(challenge: bytes) -> bool:
    """Whether the question was open and in time. Afterwards it is not, and one answer hears yes.

    One statement deletes the row, and the number it deleted answers. Under
    PostgreSQL a second delete at the same moment waits for the first one's
    row and then finds none. Outside a transaction, as signing in runs, the
    row is gone before the signature is checked.
    """
    grenze = timezone.now() - timedelta(seconds=GUELTIG_SEKUNDEN)
    offen = Passkeyfrage.objects.filter(pruefsumme=pruefsumme(challenge), gefragt_am__gte=grenze)
    return offen.delete()[0] > 0


def mit_challenge(options, konto: CustomUser | None = None, salz: str = ANLEGESALZ) -> Response:
    """The options as JSON, and the challenge once more, signed, for the way back.

    With 'konto' for a new key or a confirmation: then under 'salz' and with
    the account's name. The question is noted as open ('frage_stellen').
    """
    frage_stellen(options.challenge)
    challenge = bytes_to_base64url(options.challenge)
    return Response(
        {
            "options": json.loads(options_to_json(options)),
            "challenge": (
                signing.dumps(challenge, salt=SALZ)
                if konto is None
                else signing.dumps([challenge, konto.get_username()], salt=salz)
            ),
        }
    )


def challenge_aus(token, konto: CustomUser | None = None, salz: str = ANLEGESALZ) -> bytes | None:
    """The challenge the app sends back, if it is ours, in time and not answered before.

    With 'konto' only one signed under 'salz' for exactly this account. The
    signature says the server asked, the row that nobody answered yet
    ('frage_beantworten'). The row goes with this answer, whatever the
    answer says: as on the website, whoever answers twice is refused.
    """
    try:
        if konto is None:
            wert = signing.loads(str(token or ""), salt=SALZ, max_age=GUELTIG_SEKUNDEN)
        else:
            wert, name = signing.loads(str(token or ""), salt=salz, max_age=GUELTIG_SEKUNDEN)
            if name != konto.get_username():
                return None
        challenge = base64url_to_bytes(wert)
    except signing.BadSignature, TypeError, ValueError:
        return None
    return challenge if frage_beantworten(challenge) else None


def abgewiesen(text: str) -> Response:
    """Like every other refusal of the API: 'detail'. Until 10/2026 this one said 'fehler'."""
    return Response({"detail": text}, status=status.HTTP_400_BAD_REQUEST)
