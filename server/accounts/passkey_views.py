"""The website's pages for passkeys: registering, confirming, signing in, the list, removing.

The checks are those of 'passkey.py', the proofs before a step those of
'proof.py'. The pages only pose the question, keep it in the session and
answer the script ('static/js/passkey.js').
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, resolve_url
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import TemplateView

from django_project.roles import administratoren_sperren, nimmt_den_letzten_weg
from django_project.views import NurAngemeldet, sicheres_ziel

from .forms import LETZTER_ADMINISTRATOR_BEHAELT_PASSKEY
from .models import CustomUser, Passkey
from .notification import passkey_melden
from .passkey import (
    ABGELAUFEN,
    ANLEGESCHLUESSEL,
    BESTAETIGUNGSSCHLUESSEL,
    PasskeyFehler,
    als_json,
    anlegeoptionen,
    anmelden,
    anmeldeoptionen,
    bestaetigen,
    challenge_holen,
    challenge_merken,
    fehler,
    gelesen,
    registrieren,
)
from .proof import KEIN_PASSKEY, bestaetigung_merken, fehlender_beweis
from .sign_out import ueberall_abmelden

#: Under this key the session holds why a key was not removed, until the list shows
#: it at the key's form ('PasskeyListeView').
NICHT_ENTFERNT = "passkey_nicht_entfernt"


def konto(request: HttpRequest) -> CustomUser:
    benutzer = request.user
    assert isinstance(benutzer, CustomUser)
    return benutzer


class PasskeyAnlegenOptionenView(NurAngemeldet, View):
    """Step one of registering: the password, then what the browser needs to create a key.

    The password is asked as before a new address ('EmailAendernForm'): a
    session does not say who sits at the device. Until 10/2026 it sufficed,
    and whoever found a browser open added a key of their own, which kept
    working after the owner changed the password. An account without a
    usable password has nothing to type. It confirms with one of its keys
    first ('PasskeyBestaetigenView'), and the confirmation in the session
    stands in for the password.

    Asked before the browser's dialog, and the challenge goes into the
    session only once the password or the confirmation held. The second step
    takes no other ('ANLEGESCHLUESSEL'), so the challenge itself proves the
    check.
    """

    def post(self, request):
        benutzer = konto(request)
        if grund := fehlender_beweis(request, benutzer, gelesen(request).get("passwort")):
            return fehler(grund)
        options = anlegeoptionen(request, benutzer)
        challenge_merken(request, options.challenge, ANLEGESCHLUESSEL)
        return als_json(options)


class PasskeyAnlegenView(NurAngemeldet, View):
    """Step two: the browser's answer becomes a stored key."""

    def post(self, request):
        daten = gelesen(request)
        challenge = challenge_holen(request, ANLEGESCHLUESSEL)
        if challenge is None:
            return fehler(str(ABGELAUFEN))
        try:
            passkey = registrieren(
                request,
                konto(request),
                daten.get("credential"),
                challenge,
                str(daten.get("name") or ""),
            )
        except PasskeyFehler as grund:
            return fehler(str(grund))
        passkey_melden(konto(request), passkey.name, angelegt=True)
        messages.success(request, _("Passkey „%(name)s“ ist angelegt.") % {"name": passkey.name})
        return JsonResponse({"ok": True})


class PasskeyBestaetigenOptionenView(NurAngemeldet, View):
    """Step one of a confirmation: the question, for the account's own keys only.

    For an account without a usable password, before a new key or a new
    address, where another account types its password. The challenge lies
    under a key of its own ('BESTAETIGUNGSSCHLUESSEL'), so a question of
    signing in or of registering answers nothing here, and the other way
    round. Without a key there is nothing to ask ('KEIN_PASSKEY').
    """

    def post(self, request):
        benutzer = konto(request)
        if not Passkey.objects.filter(benutzer=benutzer).exists():
            return fehler(str(KEIN_PASSKEY))
        options = anmeldeoptionen(request, benutzer)
        challenge_merken(request, options.challenge, BESTAETIGUNGSSCHLUESSEL)
        return als_json(options)


class PasskeyBestaetigenView(NurAngemeldet, View):
    """Step two: the signature of one of the account's keys, noted in the session.

    The checks are those of signing in ('bestaetigen'). The step that needs
    the confirmation asks the session ('fehlende_bestaetigung').
    """

    def post(self, request):
        daten = gelesen(request)
        challenge = challenge_holen(request, BESTAETIGUNGSSCHLUESSEL)
        if challenge is None:
            return fehler(str(ABGELAUFEN))

        def merken(benutzer: CustomUser) -> None:
            bestaetigung_merken(request, benutzer)

        try:
            bestaetigen(request, konto(request), daten.get("credential"), challenge, merken)
        except PasskeyFehler as grund:
            return fehler(str(grund))
        return JsonResponse({"ok": True})


# Both doors of signing in say 'no-store' like the decoy under '/admin/'
# ('honeypot.py') and like the login page. Until 10/2026 only the decoy did,
# and one request told the two apart by their headers.
@method_decorator(never_cache, name="dispatch")
class PasskeyAnmeldenOptionenView(View):
    """Step one of signing in: the challenge, without a user name."""

    def post(self, request):
        options = anmeldeoptionen(request)
        challenge_merken(request, options.challenge)
        return als_json(options)


@method_decorator(never_cache, name="dispatch")
class PasskeyAnmeldenView(View):
    """Step two: the signature opens the account the key belongs to.

    Signed in with the model backend, not through 'authenticate()': there is
    no password to check, the signature is the proof. 'next' comes from the
    login form, checked like Django checks it.
    """

    def post(self, request):
        daten = gelesen(request)
        challenge = challenge_holen(request)
        if challenge is None:
            return fehler(str(ABGELAUFEN))

        def einlassen(benutzer: CustomUser) -> None:
            login(request, benutzer, backend="django.contrib.auth.backends.ModelBackend")
            # Saved here, under the account's lock. The middleware writes the
            # account into the session only after the response, and a removal
            # in between ended every session but this one, which did not name
            # the account yet. One that comes after this and before the
            # middleware leaves it nothing to save: Django answers 400
            # ('SessionInterrupted'), and nobody is signed in.
            request.session.save()

        try:
            anmelden(request, daten.get("credential"), challenge, einlassen)
        except PasskeyFehler as grund:
            return fehler(str(grund))
        return JsonResponse({"weiter": self.ziel(request, str(daten.get("next") or ""))})

    @staticmethod
    def ziel(request: HttpRequest, gewuenscht: str) -> str:
        """The target of the login form if it stays on this site, as Django checks it."""
        return sicheres_ziel(request, gewuenscht) or resolve_url(settings.LOGIN_REDIRECT_URL)


class PasskeyListeView(LoginRequiredMixin, TemplateView):
    """The keys of the account, to add to and to withdraw.

    Under '/accounts/', like changing the password: counters get here too,
    although the rest of the site is closed to them. A removal that was
    refused left its reason in the session, and the key's form shows it once
    ('NICHT_ENTFERNT').
    """

    template_name = "accounts/passkey_list.html"

    def get_context_data(self, **kwargs):
        abgelehnt = self.request.session.pop(NICHT_ENTFERNT, None)
        if not isinstance(abgelehnt, dict):
            abgelehnt = {}
        return super().get_context_data(**kwargs) | {
            "passkeys": Passkey.objects.filter(benutzer=konto(self.request)),
            "abgelehnt": abgelehnt.get("passkey"),
            "absage": abgelehnt.get("grund", ""),
        }


class PasskeyLoeschenView(LoginRequiredMixin, View):
    """Withdraws one of the own keys. The device keeps its half and is simply unknown then.

    Whoever signed in with it is signed out, on the website and in the app
    ('sign_out.py'). This session stays: the person is sitting at it.

    **Against the password, as a new key**, or without one against the
    confirmation with one of the account's keys ('fehlender_beweis'). Until
    10/2026 the session sufficed. Whoever found it open removed every key,
    and the owner of an account without a password had no way in left, while
    the session went on and gave the app a pair that renews itself
    ('token_aus_sitzung'). Asked before the transaction: hashing under the
    administrators' lock would hold every other removal as long. A refusal
    goes back to the list and stands at the key's form.
    """

    def post(self, request, pk):
        benutzer = konto(request)
        get_object_or_404(Passkey, pk=pk, benutzer=benutzer)
        if grund := fehlender_beweis(request, benutzer, request.POST.get("passwort")):
            request.session[NICHT_ENTFERNT] = {"passkey": pk, "grund": grund}
            return redirect("passkey_list")
        with transaction.atomic():
            administratoren_sperren()
            passkey = get_object_or_404(Passkey, pk=pk, benutzer=benutzer)
            if nimmt_den_letzten_weg([passkey]):
                messages.error(request, LETZTER_ADMINISTRATOR_BEHAELT_PASSKEY)
                return redirect("passkey_list")
            passkey.delete()
            ueberall_abmelden(benutzer, ausser=request.session.session_key)
        passkey_melden(benutzer, passkey.name, angelegt=False)
        messages.success(request, _("Passkey „%(name)s“ ist entfernt.") % {"name": passkey.name})
        return redirect("passkey_list")
