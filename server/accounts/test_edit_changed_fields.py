"""Editing an account writes what the form changed, and nothing else of the row.

Django's forms save the whole row of the account as the request read it when
it began, on the website ('UserUpdateView') and in the administration
('CustomUserAdmin.save_model'). Whatever was saved in between went back to
the state of before: a new password, a deactivation, a sign-in, another
language. An account deleted in between came back (until 10/2026). Each test
changes the account while the form checks its values: the request has read
the account by then, and nothing is saved yet. Or right after the saving
step has read the stored state, for an account deleted then.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from unittest import mock

from django.contrib.auth.hashers import make_password
from django.contrib.messages import get_messages
from django.core import mail
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from django_project.testing import administrator, formular_der_seite, fuehrungskraft
from organisation.models import Haus

from .forms import RollenbeschriftungMixin
from .notification import Kontostand
from .test_notification import PASSWORT, formular, konto_anlegen, verwaltungsformular

NEU = "ganz-anderes-Passwort-47"


@contextmanager
def dazwischen(tun: Callable[[], object]) -> Iterator[None]:
    """Runs 'tun' once while the account form checks its values."""
    echt = RollenbeschriftungMixin.clean
    getan = []

    def pruefen(form):
        if not getan:
            getan.append(tun())
        return echt(form)

    with mock.patch.object(RollenbeschriftungMixin, "clean", pruefen):
        yield


@contextmanager
def nach_dem_lesen(tun: Callable[[], object]) -> Iterator[None]:
    """Runs 'tun' once right after the saving step has read the stored state of the account."""
    echt = Kontostand.aus_der_datenbank
    getan = []

    def lesen(konto):
        stand = echt(konto)
        if not getan:
            getan.append(tun())
        return stand

    with mock.patch.object(Kontostand, "aus_der_datenbank", lesen):
        yield


def meldungen(antwort) -> list[str]:
    return [str(meldung) for meldung in get_messages(antwort.wsgi_request)]


class Grundlage(TestCase):
    """Nele counts. Someone else edits her account."""

    #: Where the form of the account is sent.
    adresse_name = ""

    def setUp(self):
        self.nele = konto_anlegen()

    def nachher(self) -> CustomUser:
        return CustomUser.objects.get(pk=self.nele.pk)

    def daten(self, **abweichend) -> dict:
        raise NotImplementedError

    def bearbeiten(self, **abweichend):
        return self.client.post(
            reverse(self.adresse_name, args=[self.nele.pk]), self.daten(**abweichend)
        )

    def von_dazwischen(self, **felder) -> Callable[[], object]:
        return lambda: CustomUser.objects.filter(pk=self.nele.pk).update(**felder)

    def geloescht(self) -> Callable[[], object]:
        return lambda: CustomUser.objects.filter(pk=self.nele.pk).delete()

    def eingefuegt(self, abfragen: CaptureQueriesContext) -> list[str]:
        """The statements that wrote the account's row anew."""
        anfang = f'INSERT INTO "{CustomUser._meta.db_table}" '
        return [
            abfrage["sql"]
            for abfrage in abfragen.captured_queries
            if abfrage["sql"].startswith(anfang)
        ]

    def pruefe_neues_passwort_bleibt(self) -> None:
        with dazwischen(self.von_dazwischen(password=make_password(NEU))):
            antwort = self.bearbeiten(first_name="Nela")

        self.assertEqual(antwort.status_code, 302)
        konto = self.nachher()
        self.assertTrue(konto.check_password(NEU))
        self.assertEqual(konto.first_name, "Nela")

    def pruefe_abschaltung_bleibt(self) -> None:
        with dazwischen(self.von_dazwischen(is_active=False)):
            antwort = self.bearbeiten(last_name="Nachtfalter")

        self.assertEqual(antwort.status_code, 302)
        konto = self.nachher()
        self.assertFalse(konto.is_active)
        self.assertEqual(konto.last_name, "Nachtfalter")

    def pruefe_anderes_bleibt(self) -> None:
        """Language, appearance and the last sign-in are no fields of the form."""
        angemeldet = timezone.now()
        anders = self.von_dazwischen(sprache="en", darstellung="dark", last_login=angemeldet)
        with dazwischen(anders):
            self.bearbeiten(first_name="Nela")

        konto = self.nachher()
        self.assertEqual((konto.sprache, konto.darstellung), ("en", "dark"))
        self.assertEqual(konto.last_login, angemeldet)
        self.assertEqual(konto.first_name, "Nela")


class AufDerWebsite(Grundlage):
    adresse_name = "user_edit"

    def setUp(self):
        super().setUp()
        self.client.force_login(fuehrungskraft(email="leitung@example.com"))

    def daten(self, **abweichend) -> dict:
        return formular(self.nele, **abweichend)

    def test_ein_neues_passwort_von_dazwischen_bleibt(self):
        self.pruefe_neues_passwort_bleibt()

    def test_eine_abschaltung_von_dazwischen_bleibt(self):
        self.pruefe_abschaltung_bleibt()

    def test_was_sonst_dazwischen_kam_bleibt(self):
        self.pruefe_anderes_bleibt()

    def test_was_das_formular_aendert_wird_geschrieben(self):
        haus = Haus.objects.create(name="Kino Nord")

        antwort = self.bearbeiten(
            username="nela",
            first_name="Nela",
            last_name="Nachtfalter",
            is_staff=True,
            is_active=False,
            haeuser=[haus.pk],
        )

        self.assertRedirects(antwort, self.nele.get_absolute_url())
        konto = self.nachher()
        self.assertEqual(
            (konto.username, konto.first_name, konto.last_name, konto.is_staff, konto.is_active),
            ("nela", "Nela", "Nachtfalter", True, False),
        )
        self.assertEqual(list(konto.haeuser.all()), [haus])
        self.assertTrue(konto.check_password(PASSWORT))

    def pruefe_geloescht(self, antwort) -> None:
        """The list says it, instead of the error page or the account back with its password."""
        self.assertRedirects(antwort, reverse("user_list"), fetch_redirect_response=False)
        self.assertEqual(
            meldungen(antwort),
            [
                "Das Konto „Nele Nachtigall“ gibt es nicht mehr. Deine Änderung ist nicht "
                "gespeichert."
            ],
        )
        self.assertFalse(CustomUser.objects.filter(pk=self.nele.pk).exists())

    def test_ein_geloeschtes_konto_kommt_nicht_wieder(self):
        with dazwischen(self.geloescht()):
            antwort = self.bearbeiten(first_name="Nela")

        self.pruefe_geloescht(antwort)

    def test_auch_nicht_wenn_es_nach_dem_lesen_geht(self):
        """Saved whole, the row would be inserted anew: Django's 'save' falls back to that."""
        with nach_dem_lesen(self.geloescht()), CaptureQueriesContext(connection) as abfragen:
            antwort = self.bearbeiten(first_name="Nela")

        self.pruefe_geloescht(antwort)
        self.assertEqual(self.eingefuegt(abfragen), [])


class InDerVerwaltung(Grundlage):
    adresse_name = "admin:accounts_customuser_change"

    def setUp(self):
        super().setUp()
        self.client.force_login(administrator(email="chef@example.com"))

    def daten(self, **abweichend) -> dict:
        return verwaltungsformular(self.nele, **abweichend)

    def test_ein_neues_passwort_von_dazwischen_bleibt(self):
        self.pruefe_neues_passwort_bleibt()

    def test_eine_abschaltung_von_dazwischen_bleibt(self):
        self.pruefe_abschaltung_bleibt()

    def test_was_sonst_dazwischen_kam_bleibt(self):
        self.pruefe_anderes_bleibt()

    def test_der_administrator_bringt_die_fuehrungskraft_mit(self):
        """Derived in the form ('RollenbeschriftungMixin'): written though the box stayed empty."""
        antwort = self.bearbeiten(is_superuser=True, is_staff=False)

        self.assertEqual(antwort.status_code, 302)
        konto = self.nachher()
        self.assertTrue(konto.is_superuser)
        self.assertTrue(konto.is_staff)

    def pruefe_geloescht(self, antwort, abfragen: CaptureQueriesContext) -> None:
        """The list says it, as on the site.

        The deletion here runs in the request's own transaction, and refusing
        the change rolls it back with it. In operation another request deletes
        and commits. What counts is that the row was not written anew.
        """
        self.assertRedirects(
            antwort,
            reverse("admin:accounts_customuser_changelist"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            meldungen(antwort),
            [
                "Das Konto „Nele Nachtigall“ gibt es nicht mehr. Deine Änderung ist nicht "
                "gespeichert."
            ],
        )
        self.assertEqual(self.eingefuegt(abfragen), [])
        self.assertFalse(CustomUser.objects.filter(first_name="Nela").exists())

    def test_ein_geloeschtes_konto_kommt_nicht_wieder(self):
        with dazwischen(self.geloescht()), CaptureQueriesContext(connection) as abfragen:
            antwort = self.bearbeiten(first_name="Nela")

        self.pruefe_geloescht(antwort, abfragen)

    def test_auch_nicht_wenn_es_nach_dem_lesen_geht(self):
        with nach_dem_lesen(self.geloescht()), CaptureQueriesContext(connection) as abfragen:
            antwort = self.bearbeiten(first_name="Nela")

        self.pruefe_geloescht(antwort, abfragen)


class SeiteVonVorher(TestCase):
    """A page opened before someone else saved the account, and sent afterwards.

    The page shows what stood in the account when it was opened. Another
    request deactivates, promotes or assigns a house meanwhile. Sent later
    with only a new name, the old page wrote back what it showed, because the
    form compared with the row as it stood when the page came back, and the
    deactivated account was active again, with the mail "activated".
    """

    #: The page that edits the account, and the id of its form (None: the only one).
    adresse_name = "user_edit"
    kennung: str | None = None

    def setUp(self):
        self.nele = konto_anlegen()
        self.kino_nord = Haus.objects.create(name="Kino Nord")
        self.kino_sued = Haus.objects.create(name="Kino Süd")
        self.nele.haeuser.add(self.kino_nord)
        self.chef = administrator(email="chef@example.com")
        self.client.force_login(self.chef)
        self.anderer = Client()
        self.anderer.force_login(administrator("zweite", email="zweite@example.com"))

    def adresse(self) -> str:
        return reverse(self.adresse_name, args=[self.nele.pk])

    def seite_oeffnen(self) -> dict:
        antwort = self.client.get(self.adresse())
        self.assertEqual(antwort.status_code, 200)
        return formular_der_seite(antwort, self.kennung)

    def dazwischen_speichern(self, **abweichend) -> None:
        """Another administrator saves the account on the site."""
        konto = CustomUser.objects.get(pk=self.nele.pk)
        adresse = reverse("user_edit", args=[konto.pk])
        antwort = self.anderer.post(adresse, formular(konto, **abweichend))
        self.assertEqual(antwort.status_code, 302)

    def absenden(self, daten: dict, **abweichend):
        mail.outbox.clear()
        return self.client.post(self.adresse(), daten | abweichend)

    def nachher(self) -> CustomUser:
        return CustomUser.objects.get(pk=self.nele.pk)

    def test_eine_abschaltung_bleibt(self):
        daten = self.seite_oeffnen()
        self.dazwischen_speichern(is_active=False)

        antwort = self.absenden(daten, first_name=["Nela"])

        self.assertEqual(antwort.status_code, 302)
        konto = self.nachher()
        self.assertFalse(konto.is_active)
        self.assertEqual(konto.first_name, "Nela")
        self.assertNotIn("aktiviert", "".join(str(nachricht.body) for nachricht in mail.outbox))

    def test_eine_befoerderung_bleibt(self):
        daten = self.seite_oeffnen()
        self.dazwischen_speichern(is_staff=True)

        self.absenden(daten, first_name=["Nela"])

        konto = self.nachher()
        self.assertTrue(konto.is_staff)
        self.assertEqual(konto.first_name, "Nela")

    def test_ein_haus_von_dazwischen_bleibt(self):
        daten = self.seite_oeffnen()
        self.dazwischen_speichern(haeuser=[self.kino_nord.pk, self.kino_sued.pk])

        self.absenden(daten, first_name=["Nela"])

        self.assertEqual(set(self.nachher().haeuser.all()), {self.kino_nord, self.kino_sued})

    def test_was_die_seite_aendert_wird_geschrieben(self):
        """Unticked on the old page, the house goes. Ticked, the other one comes."""
        daten = self.seite_oeffnen()

        self.absenden(daten, haeuser=[str(self.kino_sued.pk)], is_active=[])

        konto = self.nachher()
        self.assertEqual(list(konto.haeuser.all()), [self.kino_sued])
        self.assertFalse(konto.is_active)


class SeiteVonVorherInDerVerwaltung(SeiteVonVorher):
    adresse_name = "admin:accounts_customuser_change"
    kennung = "customuser_form"

    def absenden(self, daten: dict, **abweichend):
        return super().absenden(daten | {"_save": ["Sichern"]}, **abweichend)

    def test_ein_administrator_von_dazwischen_bleibt(self):
        daten = self.seite_oeffnen()
        CustomUser.objects.filter(pk=self.nele.pk).update(is_staff=True, is_superuser=True)

        self.absenden(daten, first_name=["Nela"])

        konto = self.nachher()
        self.assertTrue(konto.is_superuser)
        self.assertEqual(konto.first_name, "Nela")
