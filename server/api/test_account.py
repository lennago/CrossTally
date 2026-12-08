"""The account endpoints of the app: signing in, and what a request writes of the account."""

import json
from smtplib import SMTPException
from unittest import mock
from urllib.parse import urlencode

from axes.models import AccessAttempt
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from rest_framework.authentication import SessionAuthentication
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import CustomUser, Passkey, Sitzung
from api.serializers import EinstellungenSerializer
from api.views import account as konto_ansichten
from django_project.testing import (
    ApiGrundlagen,
    adresse,
)
from organisation.models import Erscheinungsbild

#: The console backend: the mail would only end in the log.
NUR_LOG = {"default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}}

PASSWORT = "ziemlich-geheim-2026"
NEU = "ganz-anderes-Passwort-47"


class Dazwischen(EinstellungenSerializer):
    """Runs 'tun' after the request has read its account and before the serializer writes."""

    tun = staticmethod(lambda: None)

    def is_valid(self, *, raise_exception=False):
        type(self).tun()
        return super().is_valid(raise_exception=raise_exception)


class EinstellungenSchreibenNurSichSelbst(TestCase):
    """PATCH on '/ich/' writes appearance and language and nothing else of the account.

    DRF's 'ModelSerializer' saved the whole row, as the authentication read
    it. What was saved in between went back: a new password, a demotion, a
    deactivation. A deleted account came back with its number and its old
    password, and the old tokens worked again (until 10/2026).
    """

    def setUp(self):
        self.konto = CustomUser.objects.create_user(
            username="chefin",
            password=PASSWORT,
            email="chefin@example.com",
            first_name="Carla",
            last_name="Chefin",
            is_staff=True,
            is_superuser=True,
        )
        Passkey.objects.create(
            benutzer=self.konto, kennung="k101", oeffentlicher_schluessel=b"x", name="Handy"
        )
        self.erneuerung = RefreshToken.for_user(self.konto)
        self.app = APIClient()
        self.app.credentials(HTTP_AUTHORIZATION=f"Bearer {self.erneuerung.access_token}")

    def dunkel_mit(self, tun):
        """Switches to dark, with 'tun' done by someone else in between."""
        Dazwischen.tun = staticmethod(tun)
        with mock.patch.object(konto_ansichten, "EinstellungenSerializer", Dazwischen):
            return self.app.patch(adresse("ich"), {"darstellung": "dark"}, format="json")

    def gespeichert(self) -> CustomUser:
        return CustomUser.objects.get(pk=self.konto.pk)

    def test_ein_neues_passwort_bleibt(self):
        def neues_passwort():
            anderes = CustomUser.objects.get(pk=self.konto.pk)
            anderes.set_password(NEU)
            anderes.save(update_fields=["password"])

        self.assertEqual(self.dunkel_mit(neues_passwort).status_code, 200)

        konto = self.gespeichert()
        self.assertTrue(konto.check_password(NEU))
        self.assertEqual(konto.darstellung, "dark")
        # The token from before the new password stays refused.
        self.assertEqual(self.app.get(adresse("ich")).status_code, 401)

    def test_rolle_und_sperre_bleiben(self):
        def zurueckgestuft():
            CustomUser.objects.filter(pk=self.konto.pk).update(
                is_superuser=False, is_staff=False, is_active=False, sprache="en"
            )

        self.assertEqual(self.dunkel_mit(zurueckgestuft).status_code, 200)

        konto = self.gespeichert()
        self.assertEqual(
            (konto.is_superuser, konto.is_staff, konto.is_active, konto.sprache),
            (False, False, False, "en"),
        )
        self.assertEqual(konto.darstellung, "dark")

    def test_ein_geloeschtes_konto_kommt_nicht_wieder(self):
        """401, as for a token whose account is gone: the app asks for a new sign-in."""
        antwort = self.dunkel_mit(lambda: CustomUser.objects.filter(pk=self.konto.pk).delete())

        self.assertEqual(antwort.status_code, 401)
        self.assertFalse(CustomUser.objects.filter(username="chefin").exists())
        self.assertFalse(Passkey.objects.exists())
        erneuert = APIClient().post(
            adresse("token_erneuern"), {"refresh": str(self.erneuerung)}, format="json"
        )
        self.assertEqual(erneuert.status_code, 401)

    def test_ohne_aenderung_wird_nichts_geschrieben(self):
        antwort = self.app.patch(adresse("ich"), {}, format="json")
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(self.gespeichert().darstellung, "auto")


class AnmeldenNurMitJson(TestCase):
    """The token endpoint reads JSON only, so a foreign page cannot lock a name.

    The endpoint needs no session and no CSRF token, it is the door of the
    app. A form on any page reaches it from the visitor's browser without a
    preflight: as a form, as multipart or as plain text. 'axes' counted such
    a failed sign-in under the name and the visitor's address, and the fifth
    locked that name for everyone behind the address, at every door (until
    10/2026). A body in JSON needs a preflight, and the server answers none.
    """

    def setUp(self):
        self.zoe = CustomUser.objects.create_user(
            username="zoe",
            password=PASSWORT,
            email="zoe@example.com",
            first_name="Zoe",
            last_name="Zähler",
        )

    def test_was_ein_fremdes_formular_schicken_kann_zaehlt_nicht(self):
        fremd = Client(enforce_csrf_checks=True)
        felder = {"username": "zoe", "password": "falsch"}
        arten = {
            "Formular": ("application/x-www-form-urlencoded", urlencode(felder)),
            "Text": ("text/plain", json.dumps(felder)),
        }
        for art, (typ, inhalt) in arten.items():
            with self.subTest(art):
                for _ in range(5):
                    antwort = fremd.post(
                        adresse("token_holen"),
                        inhalt,
                        content_type=typ,
                        REMOTE_ADDR="198.51.100.7",
                        HTTP_ORIGIN="https://fremd.example",
                    )
                    self.assertEqual(antwort.status_code, 415)
        with self.subTest("Multipart"):
            for _ in range(5):
                antwort = fremd.post(adresse("token_holen"), felder, REMOTE_ADDR="198.51.100.7")
                self.assertEqual(antwort.status_code, 415)
        self.assertFalse(AccessAttempt.objects.exists())

        # The owner signs in from the same address as before.
        antwort = APIClient().post(
            adresse("token_holen"),
            {"username": "zoe", "password": PASSWORT},
            format="json",
            REMOTE_ADDR="198.51.100.7",
        )
        self.assertEqual(antwort.status_code, 200)

    def test_die_anderen_tueren_die_zaehlen_verlangen_eine_anmeldung(self):
        """A token the page cannot send, a session the CSRF check guards."""
        fremd = Client(enforce_csrf_checks=True)
        felder = {
            "altes_passwort": "falsch",
            "neues_passwort": "x",
            "passwort": "falsch",
            "email": "fremd@example.org",
        }

        def senden(tuer: str) -> int:
            return fremd.post(
                adresse(tuer), urlencode(felder), content_type="application/x-www-form-urlencoded"
            ).status_code

        tueren = ("passwort_aendern", "email_aendern_api", "passkey_anlegen_optionen_api")
        for tuer in tueren:
            with self.subTest(tuer, angemeldet=False):
                self.assertEqual(senden(tuer), 401)
        fremd.force_login(self.zoe)
        for tuer in tueren:
            with self.subTest(tuer, angemeldet=True):
                self.assertEqual(senden(tuer), 403)
        self.assertFalse(AccessAttempt.objects.exists())

    def test_die_app_meldet_sich_mit_json_an(self):
        antwort = Client(enforce_csrf_checks=True).post(
            adresse("token_holen"),
            {"username": "zoe", "password": PASSWORT},
            content_type="application/json",
        )
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(set(antwort.json()), {"access", "refresh"})


class Anmeldung(ApiGrundlagen):
    def test_ohne_token_kein_zutritt(self):
        self.assertEqual(self.client.get(adresse("inventur-list")).status_code, 401)

    def test_keine_antwort_der_api_wird_gespeichert(self):
        """'no-store' on everything under /api/. Until 10/2026 no answer said so."""
        self.anmelden()
        rsp = self.client.get(adresse("ich"))
        self.assertIn("no-store", rsp["Cache-Control"])

    def test_das_ich_nennt_den_namen_der_anwendung(self):
        """The tab of the app shows it. The precached start page cannot (until 10/2026 it tried)."""
        self.anmelden()
        rsp = self.client.get(adresse("ich"))
        self.assertEqual(rsp.data["anwendungsname"], Erscheinungsbild.aktuell().titel)

    def test_das_ich_nennt_die_adresse_fuer_rueckmeldungen(self):
        """Without one the account menu of the app has no "Report a problem or suggestion"."""
        self.anmelden()
        self.assertEqual(self.client.get(adresse("ich")).data["rueckmeldeadresse"], "")

        fassung = Erscheinungsbild.standard().kopie("Eigene")
        fassung.rueckmeldeadresse = "rueckmeldung@example.org"
        fassung.save()
        fassung.aktivieren()

        rsp = self.client.get(adresse("ich"))
        self.assertEqual(rsp.data["rueckmeldeadresse"], "rueckmeldung@example.org")

    def test_token_und_ich(self):
        self.anmelden()
        rsp = self.client.get(adresse("ich"))
        self.assertEqual(rsp.data["benutzername"], "zaehler")
        self.assertEqual(rsp.data["haeuser"], [{"id": self.haus.pk, "name": "Kino Ost"}])
        self.assertFalse(rsp.data["ist_fuehrungskraft"])

    def test_falsches_passwort(self):
        rsp = self.client.post(
            adresse("token_holen"), {"username": "zaehler", "password": "daneben"}
        )
        self.assertEqual(rsp.status_code, 401)

    def test_zu_viele_fehlversuche_sperren_den_token_endpunkt(self):
        """The bolt sits in front of Django's 'authenticate()' and thus applies here too.

        The rejection comes as **JSON**: the app reads every response with
        'JSON.parse', and that breaks on a line of text. Its error path would
        then take the lock for a fault of the line and resubmit the job again
        and again.
        """
        for _ in range(5):
            rsp = self.client.post(
                adresse("token_holen"), {"username": "zaehler", "password": "daneben"}
            )
        self.assertEqual(rsp.status_code, 429)
        self.assertEqual(rsp["Content-Type"], "application/json")
        self.assertTrue(rsp.json()["gesperrt"])

        # Even with the right password it is closed now.
        self.assertEqual(
            self.client.post(
                adresse("token_holen"), {"username": "zaehler", "password": "geheim"}
            ).status_code,
            429,
        )

    def test_deaktiviertes_konto_kommt_nicht_mehr_durch(self):
        """The check applies on **every** request, not only on the next sign-in."""
        self.anmelden()
        self.assertEqual(self.client.get(adresse("inventur-list")).status_code, 200)

        self.zaehler.is_active = False
        self.zaehler.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(adresse("inventur-list")).status_code, 401)

    def test_token_erneuern(self):
        refresh = self.anmelden()
        rsp = self.client.post(adresse("token_erneuern"), {"refresh": refresh})
        self.assertEqual(rsp.status_code, 200)
        self.assertIn("access", rsp.data)

    def test_die_anmeldung_ist_die_letzte_anmeldung(self):
        """The column "Last sign-in" knows the app too (until 10/2026 it said "never").

        Only signing in counts. The silent renewal of the token leaves the time alone.
        """
        self.assertIsNone(self.zaehler.last_login)
        refresh = self.anmelden()
        self.zaehler.refresh_from_db()
        angemeldet = self.zaehler.last_login
        self.assertIsNotNone(angemeldet)

        self.assertEqual(
            self.client.post(adresse("token_erneuern"), {"refresh": refresh}).status_code, 200
        )
        self.zaehler.refresh_from_db()
        self.assertEqual(self.zaehler.last_login, angemeldet)

    def test_altes_erneuerungstoken_gilt_nach_dem_tausch_nicht_mehr(self):
        """Rotation with blocklist: a lost token is worthless with it."""
        refresh = self.anmelden()
        self.client.post(adresse("token_erneuern"), {"refresh": refresh})
        zweiter = self.client.post(adresse("token_erneuern"), {"refresh": refresh})
        self.assertEqual(zweiter.status_code, 401)

    def test_erneuern_ohne_konto_ist_abgemeldet_und_keine_stoerung(self):
        """The app reads 401 as "sign in again" and everything from 500 as a fault
        where it waits. A deleted account must therefore not be a 500.
        """
        refresh = self.anmelden()
        self.zaehler.delete()
        rsp = self.client.post(adresse("token_erneuern"), {"refresh": refresh})
        self.assertEqual(rsp.status_code, 401)
        self.assertEqual(rsp.data["code"], "token_not_valid")


class PasswortGeaendert(ApiGrundlagen):
    """A new password ends every sign-in made with the old one.

    Whoever changes it because a phone is gone wants the phone locked out.
    Until 09/2026 it kept counting: the whole access token lifetime, two
    weeks with the refresh token.
    """

    def neues_passwort(self):
        self.zaehler.set_password("ganz-anders")
        self.zaehler.save()

    def test_das_zugriffstoken_gilt_nicht_mehr(self):
        self.anmelden()
        self.assertEqual(self.client.get(adresse("ich")).status_code, 200)

        self.neues_passwort()

        rsp = self.client.get(adresse("ich"))
        self.assertEqual(rsp.status_code, 401)
        self.assertEqual(rsp.data["code"], "password_changed")

    def test_das_erneuerungstoken_gilt_nicht_mehr(self):
        """With 401 the app forgets its tokens and shows the login form."""
        refresh = self.anmelden()
        self.neues_passwort()

        rsp = self.client.post(adresse("token_erneuern"), {"refresh": refresh})

        self.assertEqual(rsp.status_code, 401)
        self.assertEqual(rsp.data["code"], "token_not_valid")
        self.assertIn("Passwort", str(rsp.data["detail"]))

    def test_die_abgelehnte_erneuerung_tauscht_nichts(self):
        """Nothing is issued and nothing blocked for a request that fails."""
        refresh = self.anmelden()
        self.neues_passwort()
        ausgestellt = OutstandingToken.objects.count()

        self.client.post(adresse("token_erneuern"), {"refresh": refresh})

        self.assertEqual(OutstandingToken.objects.count(), ausgestellt)
        self.assertFalse(BlacklistedToken.objects.exists())

    def test_ein_token_ohne_pruefwert_gilt_nicht_mehr(self):
        """Issued before the check existed: the device signs in once more."""
        erneuerung = RefreshToken.for_user(self.zaehler)
        del erneuerung.payload["hash_password"]
        zugriff = erneuerung.access_token

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {zugriff}")
        self.assertEqual(self.client.get(adresse("ich")).status_code, 401)
        self.client.credentials()
        rsp = self.client.post(adresse("token_erneuern"), {"refresh": str(erneuerung)})
        self.assertEqual(rsp.status_code, 401)

    def test_mit_dem_neuen_passwort_geht_es_weiter(self):
        self.anmelden()
        self.neues_passwort()

        rsp = self.client.post(
            adresse("token_holen"), {"username": "zaehler", "password": "ganz-anders"}
        )
        self.assertEqual(rsp.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {rsp.data['access']}")
        self.assertEqual(self.client.get(adresse("ich")).status_code, 200)
        erneuert = self.client.post(adresse("token_erneuern"), {"refresh": rsp.data["refresh"]})
        self.assertEqual(erneuert.status_code, 200)

    def test_das_token_aus_der_sitzung_traegt_den_pruefwert(self):
        self.client.force_login(self.zaehler)
        rsp = self.client.post(adresse("token_aus_sitzung"))
        self.assertEqual(rsp.status_code, 200)
        self.client.logout()

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {rsp.data['access']}")
        self.assertEqual(self.client.get(adresse("ich")).status_code, 200)
        self.neues_passwort()
        self.assertEqual(self.client.get(adresse("ich")).status_code, 401)


class PasswortAendern(ApiGrundlagen):
    """The counters change their password in the app, the web interface is closed to them.

    Checked is above all what must not happen: a change without the old
    password, guessing without a limit, and a device that locks itself out
    with its own change.
    """

    NEU = "ganz-anders-47"

    def aendern(self, alt="geheim", neu=NEU):
        return self.client.post(
            adresse("passwort_aendern"), {"altes_passwort": alt, "neues_passwort": neu}
        )

    def test_ohne_anmeldung_geht_nichts(self):
        self.assertEqual(self.aendern().status_code, 401)

    def test_die_person_bekommt_eine_mail(self):
        self.anmelden()
        self.aendern()
        self.assertEqual(mail.outbox[0].to, ["zaehler@example.org"])
        self.assertIn("in der Zähl-App geändert", mail.outbox[0].body)

    def test_das_neue_passwort_gilt(self):
        self.anmelden()

        self.assertEqual(self.aendern().status_code, 200)

        self.client.credentials()
        for passwort, erwartet in ((self.NEU, 200), ("geheim", 401)):
            with self.subTest(passwort):
                rsp = self.client.post(
                    adresse("token_holen"), {"username": "zaehler", "password": passwort}
                )
                self.assertEqual(rsp.status_code, erwartet)

    def test_das_geraet_bleibt_angemeldet(self):
        """The old tokens end with the old password. The response brings new ones."""
        self.anmelden()

        rsp = self.aendern()

        self.assertEqual(self.client.get(adresse("ich")).status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {rsp.data['access']}")
        self.assertEqual(self.client.get(adresse("ich")).status_code, 200)
        self.client.credentials()
        erneuert = self.client.post(adresse("token_erneuern"), {"refresh": rsp.data["refresh"]})
        self.assertEqual(erneuert.status_code, 200)

    def test_jedes_andere_geraet_ist_abgemeldet(self):
        anderes = self.anmelden()
        self.anmelden()

        self.aendern()

        self.client.credentials()
        rsp = self.client.post(adresse("token_erneuern"), {"refresh": anderes})
        self.assertEqual(rsp.status_code, 401)

    def test_die_antwort_nennt_das_passwort_nicht(self):
        self.anmelden()
        self.assertEqual(set(self.aendern().data), {"access", "refresh"})

    def test_falsches_altes_passwort(self):
        """400 and not 401: the app reads 401 as "sign in again"."""
        self.anmelden()

        rsp = self.aendern(alt="daneben")

        self.assertEqual(rsp.status_code, 400)
        self.assertEqual(list(rsp.data), ["altes_passwort"])
        self.assertEqual(self.client.get(adresse("ich")).status_code, 200)
        self.zaehler.refresh_from_db()
        self.assertTrue(self.zaehler.check_password("geheim"))

    def test_das_alte_passwort_fragt_wie_jede_tuer(self):
        """Through 'passwort_haelt', so whatever guards it there guards this door too."""
        self.anmelden()

        with mock.patch("api.serializers.account.passwort_haelt", return_value=False) as gefragt:
            rsp = self.aendern()

        self.assertEqual(rsp.status_code, 400)
        self.assertEqual(list(rsp.data), ["altes_passwort"])
        gefragt.assert_called_once()

    def test_das_neue_passwort_folgt_den_regeln_der_website(self):
        self.anmelden()
        for schwach in ("kurz", "12345678901", "zaehler"):
            with self.subTest(schwach):
                rsp = self.aendern(neu=schwach)
                self.assertEqual(rsp.status_code, 400)
                self.assertEqual(list(rsp.data), ["neues_passwort"])
        self.zaehler.refresh_from_db()
        self.assertTrue(self.zaehler.check_password("geheim"))

    def test_ohne_eingabe_wird_nichts_geaendert(self):
        self.anmelden()
        rsp = self.client.post(adresse("passwort_aendern"), {})
        self.assertEqual(rsp.status_code, 400)
        self.assertEqual(set(rsp.data), {"altes_passwort", "neues_passwort"})

    def test_leerzeichen_am_rand_gehoeren_zum_passwort(self):
        """DRF trims text fields by default. A password is taken as typed."""
        self.anmelden()
        self.assertEqual(self.aendern(neu=f" {self.NEU} ").status_code, 200)
        self.zaehler.refresh_from_db()
        self.assertTrue(self.zaehler.check_password(f" {self.NEU} "))

    def test_zu_viele_fehlversuche_sperren_auch_hier(self):
        """A token on a phone left lying must not be a licence to guess.

        The rejection is the same as at the sign-in, and it holds against the
        right password too.
        """
        self.anmelden()
        for _ in range(5):
            rsp = self.aendern(alt="daneben")
        self.assertEqual(rsp.status_code, 429)
        self.assertEqual(rsp["Content-Type"], "application/json")
        self.assertTrue(rsp.json()["gesperrt"])

        self.assertEqual(self.aendern().status_code, 429)
        self.zaehler.refresh_from_db()
        self.assertTrue(self.zaehler.check_password("geheim"))

    def test_die_meldungen_kommen_in_der_sprache_des_kontos(self):
        """For Django a call with a token is anonymous and would get the server's language."""
        self.zaehler.sprache = "en"
        self.zaehler.save(update_fields=["sprache"])
        self.anmelden()

        rsp = self.aendern(alt="daneben", neu="kurz")

        self.assertEqual(rsp.data["altes_passwort"], ["The old password is wrong."])
        self.assertIn("too short", str(rsp.data["neues_passwort"]))

    def test_die_sitzung_im_selben_browser_bleibt(self):
        """Otherwise the app would sign out on its next start.

        It asks the website's session first ('token_aus_sitzung'), and if its
        sign-in came from there, a rejection means "signed out".
        """
        self.client.force_login(self.zaehler)
        self.anmelden()

        self.aendern()

        self.client.credentials()
        self.assertEqual(self.client.post(adresse("token_aus_sitzung")).status_code, 200)

    def test_die_sitzung_in_einem_anderen_browser_endet(self):
        anderer = APIClient()
        anderer.force_login(self.zaehler)
        self.assertEqual(anderer.post(adresse("token_aus_sitzung")).status_code, 200)
        self.anmelden()

        self.aendern()

        self.assertEqual(anderer.post(adresse("token_aus_sitzung")).status_code, 403)

    def test_eine_fremde_sitzung_bleibt_was_sie_war(self):
        """Someone else is signed in on the website of the same browser."""
        self.client.force_login(self.fremder)
        self.anmelden()

        self.aendern()

        self.client.credentials()
        rsp = self.client.post(adresse("token_aus_sitzung"))
        self.assertEqual(rsp.status_code, 200)
        self.assertEqual(rsp.data["ich"]["benutzername"], "fremd")


class EmailAendern(ApiGrundlagen):
    """A new address from the app: against the password, and with the link where there is mail."""

    NEU = "zoe@example.com"

    def eintragen(self, email: str = NEU, passwort: str | None = "geheim"):
        daten = {"email": email}
        if passwort is not None:
            daten["passwort"] = passwort
        return self.client.post(adresse("email_aendern_api"), daten, format="json")

    def test_ohne_token_kein_zutritt(self):
        self.assertEqual(self.eintragen().status_code, 401)

    def test_die_neue_adresse_bekommt_den_link_und_gilt_noch_nicht(self):
        self.anmelden()

        rsp = self.eintragen()

        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.assertEqual(rsp.data, {"email": self.NEU, "bestaetigung": True})
        self.zaehler.refresh_from_db()
        self.assertEqual(self.zaehler.email, "zaehler@example.org")
        nachricht = mail.outbox[0]
        self.assertEqual(nachricht.to, [self.NEU])
        self.assertIn("/accounts/email/bestaetigen/", nachricht.body)
        self.assertNotIn("zaehler@example.org", nachricht.body)

    def test_ein_falsches_passwort_steht_an_seinem_feld(self):
        self.anmelden()
        rsp = self.eintragen(passwort="daneben")
        self.assertEqual(rsp.status_code, 400)
        self.assertEqual(rsp.data["passwort"], ["Das Passwort stimmt nicht."])
        self.assertEqual(mail.outbox, [])

    def test_die_adresse_eines_anderen_kontos_steht_an_ihrem_feld(self):
        self.anmelden()
        rsp = self.eintragen(email="FREMD@example.org")
        self.assertEqual(rsp.status_code, 400)
        self.assertIn("anderen Konto", rsp.data["email"][0])

    def test_ohne_nutzbares_passwort_wird_keines_verlangt(self):
        # Signed in by passkey, say: the token is made directly, there is no password to post.
        # A confirmation with a passkey stands in for it ('test_passkey.BestaetigenOhnePasswort').
        # This account has no key left, and the refusal stands at that field.
        self.zaehler.set_unusable_password()
        self.zaehler.save()
        zugang = RefreshToken.for_user(self.zaehler).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {zugang}")
        rsp = self.eintragen(passwort=None)
        self.assertEqual(rsp.status_code, 400)
        self.assertEqual(list(rsp.data), ["bestaetigung"])
        self.assertEqual(mail.outbox, [])

    def test_die_antwort_von_ich_sagt_was_der_dialog_wissen_muss(self):
        self.anmelden()
        rsp = self.client.get(adresse("ich"))
        self.assertEqual(rsp.data["email"], "zaehler@example.org")
        self.assertTrue(rsp.data["hat_passwort"])
        self.assertTrue(rsp.data["mail"])

    @override_settings(MAILERS=NUR_LOG, DEBUG=False)
    def test_ohne_mailserver_gilt_die_adresse_sofort(self):
        self.anmelden()
        self.assertFalse(self.client.get(adresse("ich")).data["mail"])

        rsp = self.eintragen()

        self.assertEqual(rsp.data, {"email": self.NEU, "bestaetigung": False})
        self.zaehler.refresh_from_db()
        self.assertEqual(self.zaehler.email, self.NEU)

    def test_ein_stummer_mailserver_laesst_die_adresse_wie_sie_war(self):
        self.anmelden()
        with mock.patch("accounts.notification.send_mail", side_effect=SMTPException):
            rsp = self.eintragen()
        self.assertEqual(rsp.status_code, 503)
        self.assertIn("ging nicht hinaus", rsp.data["detail"])
        self.zaehler.refresh_from_db()
        self.assertEqual(self.zaehler.email, "zaehler@example.org")

    def test_die_meldungen_sprechen_die_sprache_des_kontos(self):
        CustomUser.objects.filter(pk=self.zaehler.pk).update(sprache="en")
        self.anmelden()
        rsp = self.eintragen(passwort="daneben")
        self.assertEqual(rsp.data["passwort"], ["The password is wrong."])


class Darstellung(ApiGrundlagen):
    """Light or dark hangs on the account, not on the device.

    And it is the only thing one changes about oneself through the API.
    """

    def test_ich_nennt_die_darstellung(self):
        self.anmelden()
        self.assertEqual(self.client.get(adresse("ich")).data["darstellung"], "auto")

    def test_darstellung_aendern(self):
        self.anmelden()
        rsp = self.client.patch(adresse("ich"), {"darstellung": "dark"})
        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.assertEqual(rsp.data["darstellung"], "dark")
        self.zaehler.refresh_from_db()
        self.assertEqual(self.zaehler.darstellung, "dark")

    def test_unbekannte_darstellung_wird_abgewiesen(self):
        self.anmelden()
        rsp = self.client.patch(adresse("ich"), {"darstellung": "lila"})
        self.assertEqual(rsp.status_code, 400)

    def test_rolle_laesst_sich_nicht_mitschicken(self):
        """Whoever wants to make themselves a manager only changes their appearance."""
        self.anmelden()
        self.client.patch(adresse("ich"), {"darstellung": "light", "is_staff": True})
        self.zaehler.refresh_from_db()
        self.assertFalse(self.zaehler.is_staff)

    def test_website_schreibt_per_sitzung_mit_csrf(self):
        """The website has no token. It sends its session and the CSRF value."""
        from rest_framework.test import APIClient  # noqa: PLC0415

        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.zaehler)
        ohne = client.patch(adresse("ich"), {"darstellung": "dark"})
        self.assertEqual(ohne.status_code, 403)

        client.get(reverse("login"))
        csrf = client.cookies["csrftoken"].value
        mit = client.patch(adresse("ich"), {"darstellung": "dark"}, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(mit.status_code, 200)


class AnmeldungAusDerSitzung(ApiGrundlagen):
    """Whoever is signed in on the website should not type the password twice."""

    def test_sitzung_gibt_ein_tokenpaar(self):
        self.client.force_login(self.zaehler)
        rsp = self.client.post(adresse("token_aus_sitzung"))
        self.assertEqual(rsp.status_code, 200, rsp.data)
        self.assertEqual(rsp.data["ich"]["benutzername"], "zaehler")

        self.client.logout()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {rsp.data['access']}")
        self.assertEqual(self.client.get(adresse("inventur-list")).status_code, 200)

    def test_ohne_sitzung_nichts(self):
        # 403, not 401: the session check names no scheme with which one could
        # try again. The app treats both as "not allowed".
        self.assertEqual(self.client.post(adresse("token_aus_sitzung")).status_code, 403)

    def test_ein_mitgeschicktes_token_ueberstimmt_die_sitzung_nicht(self):
        """Otherwise the app would get the old account back after a switch on the website."""
        self.anmelden()
        andere = CustomUser.objects.create_user(username="zweite", password="geheim", is_staff=True)
        self.client.force_login(andere)
        rsp = self.client.post(adresse("token_aus_sitzung"))
        self.assertEqual(rsp.data["ich"]["benutzername"], "zweite")

    def test_deaktiviertes_konto_bekommt_keins(self):
        self.client.force_login(self.zaehler)
        self.zaehler.is_active = False
        self.zaehler.save(update_fields=["is_active"])
        self.assertIn(self.client.post(adresse("token_aus_sitzung")).status_code, (401, 403))

    def test_eine_eben_beendete_sitzung_bekommt_keins(self):
        """Ended right after it was read, as a passkey removed on another device ends it.

        Until 10/2026 the pair came all the same and outlived the session.
        """
        self.client.force_login(self.zaehler)
        echt = SessionAuthentication.authenticate

        def gelesen_dann_beendet(pruefung, request):
            ergebnis = echt(pruefung, request)
            Sitzung.objects.filter(session_key=request._request.session.session_key).delete()
            return ergebnis

        with mock.patch.object(
            SessionAuthentication, "authenticate", autospec=True, side_effect=gelesen_dann_beendet
        ):
            rsp = self.client.post(adresse("token_aus_sitzung"))

        self.assertEqual(rsp.status_code, 403)
        self.assertFalse(OutstandingToken.objects.filter(user=self.zaehler).exists())


class Abmelden(ApiGrundlagen):
    def test_sperrt_das_erneuerungstoken(self):
        refresh = self.anmelden()
        self.assertEqual(
            self.client.post(adresse("abmelden"), {"refresh": refresh}).status_code, 204
        )
        self.assertEqual(
            self.client.post(adresse("token_erneuern"), {"refresh": refresh}).status_code, 401
        )

    def test_beendet_auch_die_sitzung(self):
        """A sign-out in the app must not be healed from the session right away."""
        refresh = self.anmelden()
        self.client.force_login(self.zaehler)
        self.client.post(adresse("abmelden"), {"refresh": refresh})

        self.client.credentials()
        self.assertEqual(self.client.post(adresse("token_aus_sitzung")).status_code, 403)

    def test_abmelden_ist_nachsichtig(self):
        """Signed out is signed out, whatever the app still sends along.

        Whoever signed out offline may send nothing along next time, resubmit the
        job a second time (the token is blocked by then) or carry a token that
        never was one. An error would be information about something long
        achieved, and the app would keep trying in its queue.
        """
        gesperrt = self.anmelden()
        self.client.post(adresse("abmelden"), {"refresh": gesperrt})
        for fall, koerper in (
            ("ohne Token", {}),
            ("schon gesperrtes Token", {"refresh": gesperrt}),
            ("unsinniges Token", {"refresh": "kein-echtes-token"}),
        ):
            with self.subTest(fall):
                self.anmelden()
                self.assertEqual(self.client.post(adresse("abmelden"), koerper).status_code, 204)

    def test_mit_der_sitzung_allein(self):
        """What the app sends on its next start after a sign-out the server never heard.

        No token, only the session's cookie and the CSRF header: the session
        ends. Without a session it hears 401, without the header 403, and for
        the app both mean there is nothing left to end.
        """
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.zaehler)
        client.get(reverse("login"))
        marke = client.cookies["csrftoken"].value

        self.assertEqual(client.post(adresse("abmelden")).status_code, 403)
        self.assertEqual(client.post(adresse("abmelden"), HTTP_X_CSRFTOKEN=marke).status_code, 204)
        self.assertEqual(
            client.post(adresse("token_aus_sitzung"), HTTP_X_CSRFTOKEN=marke).status_code, 403
        )
        self.assertEqual(
            APIClient(enforce_csrf_checks=True).post(adresse("abmelden")).status_code, 401
        )

    def test_ein_koerper_ohne_felder_meldet_trotzdem_ab(self):
        """A JSON array, a string or 'null': until 10/2026 a server error, and still signed in."""
        self.client.raise_request_exception = False
        for koerper in ("[]", '"x"', "null", "5"):
            with self.subTest(koerper=koerper):
                self.anmelden()
                self.client.force_login(self.zaehler)

                rsp = self.client.post(
                    adresse("abmelden"), koerper, content_type="application/json"
                )

                self.assertEqual(rsp.status_code, 204)
                self.client.credentials()
                self.assertEqual(self.client.post(adresse("token_aus_sitzung")).status_code, 403)
