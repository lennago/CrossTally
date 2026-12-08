"""Accounts, passkeys and tokens: the forms, the software key, the renewal."""

import hashlib
import json
import secrets
import struct
import time
from datetime import timedelta
from http import HTTPStatus
from unittest import mock

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken
from webauthn.helpers import bytes_to_base64url

from accounts import proof
from accounts.models import CustomUser, Passkey
from accounts.passkey import user_handle
from accounts.proof import bestaetigung_signiert

from .api import adresse
from .pages import administrator, fuehrungskraft
from .race import Lauf, gleichzeitig

PASSWORT = "ziemlich-geheim-2026"


def konto_anlegen(**abweichend) -> CustomUser:
    angaben = {
        "username": "nele",
        "email": "nele@example.com",
        "password": PASSWORT,
        "first_name": "Nele",
        "last_name": "Nachtigall",
    } | abweichend
    return CustomUser.objects.create_user(**angaben)


def formular(konto: CustomUser, **abweichend) -> dict:
    """The site's user form as the browser sends it. An unticked box is missing."""
    daten = {
        "username": konto.username,
        "email": konto.email,
        "first_name": konto.first_name,
        "last_name": konto.last_name,
        "is_staff": konto.is_staff,
        "is_active": konto.is_active,
        "haeuser": [haus.pk for haus in konto.haeuser.all()],
    } | abweichend
    return {
        feld: "on" if wert is True else wert for feld, wert in daten.items() if wert is not False
    }


def verwaltungsformular(konto: CustomUser, **abweichend) -> dict:
    """The administration's change form as the browser sends it."""
    verwaltung = {
        "is_superuser": konto.is_superuser,
        "date_joined_0": konto.date_joined.strftime("%Y-%m-%d"),
        "date_joined_1": konto.date_joined.strftime("%H:%M:%S"),
    }
    return formular(konto, **(verwaltung | abweichend))


RP_ID = "testserver"


ORIGIN = "http://testserver"


#: The id of the iCloud keychain. The name of a new key is suggested from it.
ICLOUD = bytes.fromhex("fbfc3007154e4ecc8c0b6e020557d7bd")


#: The password of the accounts from 'django_project.testing'. A new key asks for it.
PASSWORT_DER_LEITUNG = "geheim"


#: How long a question holds, on the website as in the app.
ZWEI_MINUTEN = 120


#: What a step of an account without a password hears, as the person reads it.
BESTAETIGUNG_FEHLT = "Bitte bestätige zuerst mit einem deiner Passkeys."


BESTAETIGUNG_ABGELAUFEN = (
    "Die Bestätigung ist abgelaufen. Bitte bestätige noch einmal mit einem deiner Passkeys."
)


KEIN_PASSKEY = (
    "Dein Konto hat keinen Passkey, mit dem du bestätigen könntest. "
    "Ein Administrator kann dir ein Passwort setzen."
)


NICHT_BESTAETIGT = "Die Bestätigung mit diesem Passkey ist fehlgeschlagen."


class Authenticator:
    """Enough of a device to register a key and to sign with it."""

    def __init__(self, aaguid: bytes = b"\x00" * 16):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = secrets.token_bytes(32)
        self.aaguid = aaguid
        self.counter = 0

    @property
    def kennung(self) -> str:
        return bytes_to_base64url(self.credential_id)

    def cose_key(self) -> bytes:
        zahlen = self.key.public_key().public_numbers()
        return cbor2.dumps(
            {1: 2, 3: -7, -1: 1, -2: zahlen.x.to_bytes(32, "big"), -3: zahlen.y.to_bytes(32, "big")}
        )

    @staticmethod
    def client_data(art: str, challenge: str, origin: str = ORIGIN) -> bytes:
        return json.dumps({"type": art, "challenge": challenge, "origin": origin}).encode()

    def registrierung(self, challenge: str, flags: int = 0x45, origin: str = ORIGIN) -> dict:
        """The attestation: 'UP | UV | AT' is 0x45, the credential data follow the flags."""
        auth_data = (
            hashlib.sha256(RP_ID.encode()).digest()
            + bytes([flags])
            + struct.pack(">I", self.counter)
            + self.aaguid
            + struct.pack(">H", len(self.credential_id))
            + self.credential_id
            + self.cose_key()
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {
            "id": self.kennung,
            "rawId": self.kennung,
            "type": "public-key",
            "response": {
                "clientDataJSON": bytes_to_base64url(
                    self.client_data("webauthn.create", challenge, origin)
                ),
                "attestationObject": bytes_to_base64url(attestation),
                "transports": ["internal"],
            },
        }

    def anmeldung(
        self,
        challenge: str,
        handle: bytes,
        flags: int = 0x05,
        origin: str = ORIGIN,
        counter: int | None = None,
    ) -> dict:
        """The assertion: 'UP | UV' is 0x05, the counter climbs with every use."""
        self.counter = self.counter + 1 if counter is None else counter
        client_data = self.client_data("webauthn.get", challenge, origin)
        auth_data = (
            hashlib.sha256(RP_ID.encode()).digest()
            + bytes([flags])
            + struct.pack(">I", self.counter)
        )
        signatur = self.key.sign(
            auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256())
        )
        return {
            "id": self.kennung,
            "rawId": self.kennung,
            "type": "public-key",
            "response": {
                "clientDataJSON": bytes_to_base64url(client_data),
                "authenticatorData": bytes_to_base64url(auth_data),
                "signature": bytes_to_base64url(signatur),
                "userHandle": bytes_to_base64url(handle),
            },
        }


def hinterlegen(konto: CustomUser, geraet: Authenticator, name: str = "Handy") -> Passkey:
    """A key the device made earlier, stored as registering stores it.

    Past the two steps of registering, which an account without a password
    can only take with a key it already has.
    """
    return Passkey.objects.create(
        benutzer=konto,
        kennung=geraet.kennung,
        oeffentlicher_schluessel=geraet.cose_key(),
        name=name,
    )


def bestaetigt(browser: Client, konto: CustomUser) -> None:
    """A confirmation with one of the account's keys just now, as 'PasskeyBestaetigenView' notes it.

    For the steps of an account without a password that come after it. The
    ceremony itself is tested in 'BestaetigenOhnePasswort'.
    """
    sitzung = browser.session
    sitzung[proof.BESTAETIGT] = {"konto": konto.get_username(), "gefragt": time.time()}
    sitzung.save()


def spaeter(sekunden: float):
    """The clock this many seconds after now, for the period of a question or a confirmation."""
    return mock.patch("time.time", return_value=time.time() + sekunden)


class PasskeyTests(TestCase):
    """Shared: an account, a device, and the two steps of each flow as methods."""

    @classmethod
    def setUpTestData(cls):
        cls.leitung = fuehrungskraft(email="leitung@example.com", first_name="L", last_name="M")

    def setUp(self):
        self.geraet = Authenticator()

    def json_post(self, name, daten, **kwargs):
        return self.client.post(
            reverse(name, **kwargs), json.dumps(daten), content_type="application/json"
        )

    def anlegeoptionen(self, passwort=PASSWORT_DER_LEITUNG):
        """Step one of registering, with the account's password."""
        return self.json_post("passkey_anlegen_optionen", {"passwort": passwort})

    def registrieren(self, name="", geraet=None, **abweichend) -> tuple:
        """Both steps of registering, signed in as the manager."""
        geraet = geraet or self.geraet
        optionen = self.anlegeoptionen().json()
        credential = geraet.registrierung(optionen["challenge"], **abweichend)
        antwort = self.json_post("passkey_anlegen", {"credential": credential, "name": name})
        return optionen, antwort

    def anmelden(self, konto, geraet=None, weiter="", **abweichend):
        """Both steps of signing in, from a signed-out browser."""
        geraet = geraet or self.geraet
        optionen = self.client.post(reverse("passkey_anmelden_optionen")).json()
        credential = geraet.anmeldung(optionen["challenge"], user_handle(konto), **abweichend)
        return self.json_post("passkey_anmelden", {"credential": credential, "next": weiter})

    def angemeldet_als(self, konto) -> bool:
        return self.client.session.get("_auth_user_id") == str(konto.pk)


def zaehlerin(passwort: str = "x") -> CustomUser:
    return CustomUser.objects.create_user(
        username="zoe", email="zoe@example.com", password=passwort, first_name="Z", last_name="Z"
    )


def schluessel(konto: CustomUser, kennung: str = "abc") -> Passkey:
    return Passkey.objects.create(
        benutzer=konto, kennung=kennung, oeffentlicher_schluessel=b"x", name="Handy"
    )


def erneuern(refresh: str) -> int:
    return APIClient().post(adresse("token_erneuern"), {"refresh": refresh}).status_code


def erneuerung(refresh: str):
    return APIClient().post(adresse("token_erneuern"), {"refresh": refresh})


class KontenNebeneinander(TransactionTestCase):
    """An account with a passkey, and two sides in two threads, the first one held at 'halt'.

    The administrator comes after the counter, with the higher number: the
    passkey's removal locks the administrators first ('administratoren_sperren').
    """

    serialized_rollback = True

    def setUp(self):
        self.zoe = zaehlerin()
        self.chef = administrator(email="chef@example.com")
        self.passkey = schluessel(self.zoe)

    def gleichzeitig(
        self, zuerst, danach, halt, *, nach_dem_aufruf: bool = False, autospec: bool = True
    ) -> Lauf:
        """Runs 'zuerst' until it reaches 'halt', then 'danach' beside it. Neither may raise."""
        return gleichzeitig(
            zuerst, danach, halt, nach_dem_aufruf=nach_dem_aufruf, autospec=autospec
        )

    def pruefe_nichts_gilt_mehr(self, *tokens: str) -> None:
        """Every token the phone holds afterwards is refused."""
        for token in tokens:
            with self.subTest(token=token[-12:]):
                self.assertEqual(erneuern(token), HTTPStatus.UNAUTHORIZED)


class MitEchtemSchluessel:
    """The counter's own key, registered on a software device ('Authenticator')."""

    zoe: CustomUser

    def schluessel_des_geraets(self) -> Passkey:
        self.geraet = Authenticator()
        return Passkey.objects.create(
            benutzer=self.zoe,
            kennung=self.geraet.kennung,
            oeffentlicher_schluessel=self.geraet.cose_key(),
            name="Handy",
        )

    def in_der_app_vorbereitet(self) -> dict:
        """The answer of the device to the app's question, before anyone starts."""
        schritt = APIClient().post(adresse("passkey_anmelden_optionen_api")).data
        credential = self.geraet.anmeldung(schritt["options"]["challenge"], user_handle(self.zoe))
        return {"credential": credential, "challenge": schritt["challenge"]}


def ausgegeben(benutzer: CustomUser, anzahl: int, vor: timedelta = timedelta(0)) -> None:
    """Tokens the account got earlier, written as the package writes them, all valid.

    A millisecond apart, the newest 'vor' ago: thousands of them still fit into an hour.
    """
    jetzt = timezone.now() - vor
    OutstandingToken.objects.bulk_create(
        OutstandingToken(
            user=benutzer,
            jti=f"101{benutzer.pk:04d}{i:025d}",
            token="x",
            created_at=jetzt - timedelta(milliseconds=i),
            expires_at=jetzt + timedelta(days=14),
        )
        for i in range(anzahl)
    )


def link_aus(nachricht) -> str:
    """The address of the link in a mail, as the person would click it."""
    return next(zeile for zeile in nachricht.body.splitlines() if "/bestaetigen/" in zeile)


def entfernen(app: APIClient, pk: int, refresh: object, **beweis):
    """Removes a key as the app does it: the device's own refresh token goes along.

    And what adding asks: the password, or without one the confirmation ('beweis_fuer').
    """
    koerper = {"refresh": refresh} | beweis
    return app.delete(adresse("passkey_loeschen_api", pk), koerper, format="json")


def beweis_fuer(konto: CustomUser, passwort: str | None = None) -> dict:
    """The password of the account, or without one a confirmation with a key just now."""
    if konto.has_usable_password():
        return {"passwort": passwort}
    return {"bestaetigung": bestaetigung_signiert(konto)}


def geraet(konto: CustomUser) -> tuple[APIClient, str]:
    """A device signed in to the app: a client with its access token, and its refresh token."""
    erneuerung = RefreshToken.for_user(konto)
    app = APIClient()
    app.credentials(HTTP_AUTHORIZATION=f"Bearer {erneuerung.access_token}")
    return app, str(erneuerung)


def in_der_app_entfernen(konto: CustomUser, pk: int, passwort: str | None = None):
    """Removes a key from a device of the account signed in to the app."""
    app, refresh = geraet(konto)
    return entfernen(app, pk, refresh, **beweis_fuer(konto, passwort))


def nur_mit_passkey(username: str, kennung: str) -> CustomUser:
    """An administrator without a password who signs in with one passkey."""
    konto = administrator(username=username, email=f"{username}@example.com")
    konto.set_unusable_password()
    konto.save()
    Passkey.objects.create(
        benutzer=konto, kennung=kennung, oeffentlicher_schluessel=b"x", name="Handy"
    )
    return konto


def sitzungsschluessel(browser: Client) -> str:
    """The key of the website session this browser holds."""
    return browser.cookies[settings.SESSION_COOKIE_NAME].value


#: Credential ids outside base64url: lone surrogates, characters outside the
#: alphabet, padding, and nothing at all.
KENNUNGEN_AUSSERHALB = ("\ud800", "AA\udfffAA", "AA+/AA", "AA AA", "AA==", "Ärger", "")
