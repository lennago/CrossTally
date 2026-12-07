"""The app's passkey endpoints: signing in, the list, a new key, a confirmation, removing one.

The same steps as on the website ('accounts/passkey_views.py'), with a token
pair at the end of signing in. How the question travels to the app and back
stands in 'api/passkey.py', the checks in 'accounts/passkey.py' and
'accounts/proof.py'.
"""

from django.contrib.auth.models import update_last_login
from django.db import transaction
from django.utils import translation
from django.utils.translation import gettext_lazy
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.forms import LETZTER_ADMINISTRATOR_BEHAELT_PASSKEY
from accounts.models import CustomUser, Passkey
from accounts.notification import passkey_melden
from accounts.passkey import (
    ABGELAUFEN,
    PasskeyFehler,
    anlegeoptionen,
    anmelden,
    anmeldeoptionen,
    bestaetigen,
    passkeys_entfernen,
    registrieren,
)
from accounts.proof import KEIN_PASSKEY, bestaetigung_signiert
from accounts.sign_out import geltendes_token, gesperrtes_konto, paar_ausstellen
from django_project.roles import administratoren_sperren

from ..passkey import BESTAETIGUNGSFRAGE, abgewiesen, challenge_aus, mit_challenge
from ..permissions import IstAktiverBenutzer
from ..serializers import (
    AnlegenSerializer,
    IchSerializer,
    PasskeySerializer,
    PasswortOderPasskeySerializer,
)
from .base import eingabe

#: What a device hears that removes a key without a sign-in of its own ('loeschen').
NEU_ANMELDEN = gettext_lazy("Bitte melde dich neu an, um den Passkey zu entfernen.")


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def anmelden_optionen(request, version=None):
    """Step one of signing in: the question, without a user name."""
    return mit_challenge(anmeldeoptionen(request._request))


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def anmelden_pruefen(request, version=None):
    """Step two: the signature opens the account and brings a token pair.

    Like 'token_aus_sitzung', with who signed in next to the tokens.
    """
    daten = eingabe(request)
    challenge = challenge_aus(daten.get("challenge"))
    if challenge is None:
        return abgewiesen(str(ABGELAUFEN))

    def einlassen(konto: CustomUser) -> tuple[CustomUser, RefreshToken]:
        # A sign-in, as with the password ('UPDATE_LAST_LOGIN' in 'SIMPLE_JWT'). The
        # sender is the model, as when Django sends 'user_logged_in'. The pair comes
        # within the account's bounds, as every other one ('paar_ausstellen').
        update_last_login(type(konto), konto)
        return konto, paar_ausstellen(konto)

    try:
        benutzer, erneuerung = anmelden(
            request._request, daten.get("credential"), challenge, einlassen
        )
    except PasskeyFehler as grund:
        return abgewiesen(str(grund))
    return Response(
        {
            "access": str(erneuerung.access_token),
            "refresh": str(erneuerung),
            "ich": IchSerializer(benutzer).data,
        }
    )


@api_view(["GET"])
@permission_classes([IstAktiverBenutzer])
def liste(request, version=None):
    """The keys of the signed-in account, for the dialog in the app."""
    eigene = Passkey.objects.filter(benutzer=request.user)
    return Response(PasskeySerializer(eigene, many=True).data)


@api_view(["POST"])
@permission_classes([IstAktiverBenutzer])
def anlegen_optionen(request, version=None):
    """Step one of registering: the password, then the question, signed for this account.

    Without a password the confirmation of a passkey instead ('bestaetigung',
    from 'bestaetigen_pruefen'). The challenge comes only once one of them
    held, so it proves the check to the second step. A refusal stands at its
    field, in the account's language, as for a new address.
    """
    konto = request.user
    anfrage = request._request
    with translation.override(konto.sprache or translation.get_language()):
        AnlegenSerializer(data=request.data, context={"request": anfrage, "konto": konto}).is_valid(
            raise_exception=True
        )
    return mit_challenge(anlegeoptionen(anfrage, konto), konto)


@api_view(["POST"])
@permission_classes([IstAktiverBenutzer])
def anlegen_pruefen(request, version=None):
    """The browser's answer becomes a stored key, named by the person or by its provider."""
    daten = eingabe(request)
    challenge = challenge_aus(daten.get("challenge"), request.user)
    if challenge is None:
        return abgewiesen(str(ABGELAUFEN))
    try:
        passkey = registrieren(
            request._request,
            request.user,
            daten.get("credential"),
            challenge,
            str(daten.get("name") or ""),
        )
    except PasskeyFehler as grund:
        return abgewiesen(str(grund))
    passkey_melden(request.user, passkey.name, angelegt=True)
    return Response(PasskeySerializer(passkey).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IstAktiverBenutzer])
def bestaetigen_optionen(request, version=None):
    """Step one of a confirmation: the question for the account's own keys, signed for it.

    For an account without a usable password, before a new key or a new
    address ('PasswortOderPasskeySerializer'). Without a key there is nothing
    to ask, and the refusal says who helps.
    """
    konto = request.user
    with translation.override(konto.sprache or translation.get_language()):
        if not Passkey.objects.filter(benutzer=konto).exists():
            return abgewiesen(str(KEIN_PASSKEY))
    return mit_challenge(anmeldeoptionen(request._request, konto), konto, BESTAETIGUNGSFRAGE)


@api_view(["POST"])
@permission_classes([IstAktiverBenutzer])
def bestaetigen_pruefen(request, version=None):
    """Step two: the signature of one of the account's keys brings the signed confirmation.

    The checks are the website's ('accounts.passkey.bestaetigen'). Only the
    device that confirmed reads the answer, and it takes one of the account's
    keys with the person verified: a leftover access token alone brings none.
    """
    konto = request.user
    daten = eingabe(request)
    with translation.override(konto.sprache or translation.get_language()):
        challenge = challenge_aus(daten.get("challenge"), konto, BESTAETIGUNGSFRAGE)
        if challenge is None:
            return abgewiesen(str(ABGELAUFEN))
        try:
            bestaetigung = bestaetigen(
                request._request, konto, daten.get("credential"), challenge, bestaetigung_signiert
            )
        except PasskeyFehler as grund:
            return abgewiesen(str(grund))
    return Response({"bestaetigung": bestaetigung})


@api_view(["DELETE"])
@permission_classes([IstAktiverBenutzer])
def loeschen(request, version=None, pk=None):
    """Withdraws one of the own keys. A foreign one does not exist from here.

    Whoever signed in with it is signed out, on the website and in the app
    ('accounts/sign_out.py'), but not this device. It sends its refresh
    token along, and that one stays, as the website's session in the same
    browser does: an app that has its sign-in from there would otherwise
    sign out on its next start. The answer is 204 and brings no tokens.

    **Against the password, as a new key**, or without one against a
    passkey's confirmation ('PasswortOderPasskeySerializer', with the
    refusals of 'anlegen_optionen'). Until 10/2026 the refresh token
    sufficed: whoever held the unlocked phone removed every key, and the
    owner was signed out everywhere else. Asked before the transaction:
    hashing under the administrators' lock would hold every other removal as
    long.

    **The refresh token shows the sign-in, the access token does not.**
    Signing out blocks the refresh tokens, an access token runs on for up to
    an hour. Until 10/2026 this answered any access token with a fresh pair.
    A phone signed out by an earlier removal took a lasting sign-in from it
    and could remove the owner's other keys. Without a refresh token that
    still holds nothing is removed (403), and the app asks for a new sign-in.
    It is asked under the account's lock, after the administrators', as the
    renewal asks it ('geltendes_token').
    """
    with translation.override(request.user.sprache or translation.get_language()):
        PasswortOderPasskeySerializer(
            data=request.data, context={"request": request._request, "konto": request.user}
        ).is_valid(raise_exception=True)
    gegeben = eingabe(request).get("refresh")
    if not isinstance(gegeben, str) or not gegeben.isascii():
        # A token is ASCII. One with a lone surrogate raised past 'TokenError'
        # while it was read, a server error under the lock (until 10/2026).
        gegeben = None
    with transaction.atomic():
        administratoren_sperren()
        konto = gesperrtes_konto(request.user.get_username())
        jti = None if konto is None else geltendes_token(konto, gegeben)
        if konto is None or jti is None:
            return Response({"detail": str(NEU_ANMELDEN)}, status=status.HTTP_403_FORBIDDEN)
        passkey = Passkey.objects.filter(benutzer=konto, pk=pk).first()
        if passkey is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        sitzung = request._request.session.session_key
        if not passkeys_entfernen([passkey], ausser=sitzung, ausser_token=jti):
            return abgewiesen(str(LETZTER_ADMINISTRATOR_BEHAELT_PASSKEY))
    return Response(status=status.HTTP_204_NO_CONTENT)
