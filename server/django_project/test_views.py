"""The common base of the views, without a particular app behind it.

The buttons themselves are checked by the apps on their pages. Here stands
what applies to all: the return accepts no foreign targets, and a
'ValidationError' becomes a message instead of an error page.
"""

from http import HTTPStatus
from unittest import mock

from django.contrib import messages
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.core.exceptions import ValidationError
from django.test import RequestFactory, SimpleTestCase
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from django_project.testing import (
    STICHTAG,
    AngemeldeteSeiten,
    bestand,
    gebinde_anlegen,
    hausartikel,
    inventur_anlegen,
)
from katalog.models import Erwartung

from .views import Zeilenaktion, zurueck_zu


def anfrage(**daten):
    request = RequestFactory().post("/irgendwo/", daten)
    request.session = SessionStore()
    # What the 'MessageMiddleware' otherwise attaches. The stubs do not know the attribute.
    setattr(request, "_messages", FallbackStorage(request))
    return request


class Ruecksprung(SimpleTestCase):
    def test_eigene_adresse_samt_filtern_wird_uebernommen(self):
        self.assertEqual(
            zurueck_zu(anfrage(weiter="/katalog/?q=artikel+c&page=3"), "/standard/"),
            "/katalog/?q=artikel+c&page=3",
        )

    def test_ohne_angabe_gilt_der_standard(self):
        self.assertEqual(zurueck_zu(anfrage(), "/standard/"), "/standard/")

    def test_fremde_ziele_werden_verworfen(self):
        """Otherwise every row button would be an open redirect."""
        for ziel in ("https://example.com/", "//example.com/", "javascript:alert(1)"):
            with self.subTest(ziel=ziel):
                self.assertEqual(zurueck_zu(anfrage(weiter=ziel), "/standard/"), "/standard/")

    def test_was_kein_pfad_ist_wird_verworfen(self):
        """'redirect()' takes a word without a slash for the name of a view, an error page."""
        for ziel in ("abc", "ware_list", "../waren/", "?q=artikel", "http://testserver/waren/"):
            with self.subTest(ziel=ziel):
                self.assertEqual(zurueck_zu(anfrage(weiter=ziel), "/standard/"), "/standard/")


class _Satz:
    def get_absolute_url(self):
        return "/satz/"


class _Knopf(Zeilenaktion):
    def get_object(self, queryset=None):
        return _Satz()

    def ausfuehren(self, satz):
        if self.request.POST.get("kaputt"):
            raise ValidationError(["Geht nicht.", "Und das auch nicht."])
        messages.success(self.request, "Erledigt.")


class Knopfdruck(SimpleTestCase):
    def druecken(self, **daten):
        request = anfrage(**daten)
        antwort = _Knopf.as_view()(request)
        return antwort, [str(meldung) for meldung in get_messages(request)]

    def test_zurueck_zum_satz_wenn_die_zeile_nichts_mitschickt(self):
        antwort, meldungen = self.druecken()
        self.assertEqual(antwort["Location"], "/satz/")
        self.assertEqual(meldungen, ["Erledigt."])

    def test_zurueck_in_die_liste(self):
        antwort, _ = self.druecken(weiter="/liste/?page=2")
        self.assertEqual(antwort["Location"], "/liste/?page=2")

    def test_was_nicht_geht_wird_zur_meldung(self):
        antwort, meldungen = self.druecken(kaputt="1", weiter="/liste/")
        self.assertEqual(antwort.status_code, 302)
        self.assertEqual(antwort["Location"], "/liste/")
        self.assertEqual(meldungen, ["Geht nicht.", "Und das auch nicht."])


def zeilenaktionen(resolver: URLResolver | None = None):
    """Every row button of the project along with its URL name, found through the resolver."""
    for muster in (resolver or get_resolver()).url_patterns:
        if isinstance(muster, URLResolver):
            yield from zeilenaktionen(muster)
        elif isinstance(muster, URLPattern):
            klasse = getattr(muster.callback, "view_class", None)
            if klasse is not None and issubclass(klasse, Zeilenaktion):
                yield muster.name, klasse


class JedeZeilenaktionBleibtAufDerSeite(AngemeldeteSeiten):
    """No row button follows a foreign 'weiter', on every view and not just the ones tested.

    Through the resolver, as 'test_deletion' finds the delete views: a button
    added tomorrow is included by itself. What the button does is held still,
    only where it goes is looked at.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        haus = bestand.haus("Kino Nord")
        ort = bestand.ort(haus, "Theke")
        ware = bestand.ware("Artikel A")
        gebinde_anlegen(ware, "Kasten", 20)
        artikel = hausartikel(haus, ware)
        Erwartung.objects.create(ort=ort, artikel=artikel)
        inventur_anlegen(haus, stichtag=STICHTAG)

    def test_kein_fremdes_ziel(self):
        ansichten = dict(zeilenaktionen())
        self.assertGreaterEqual(len(ansichten), 10, "Der Resolver findet die Zeilenknöpfe nicht.")
        for name, klasse in ansichten.items():
            view = klasse()
            view.request = RequestFactory().post("/")
            view.kwargs = {}
            satz = view.get_queryset().first()
            with self.subTest(ansicht=name), mock.patch.object(klasse, "ausfuehren"):
                self.assertIsNotNone(satz, "ohne Satz prüft der Test nichts")
                assert satz is not None
                for ziel in ("https://example.com/phish", "//example.com/phish"):
                    antwort = self.client.post(reverse(name, args=[satz.pk]), {"weiter": ziel})
                    self.assertEqual(antwort.status_code, HTTPStatus.FOUND)
                    self.assertNotIn("example.com", antwort["Location"])
