"""After "Save" the next page says so, and only if something was saved."""

from django.test import SimpleTestCase
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from django.views.generic import CreateView, UpdateView

from accounts.models import CustomUser
from django_project.testing import AngemeldeteSeiten, einheit, formular, haus, meldungen, ware

from .views import MeldetGespeichert

#: These say it in a sentence of their own, with what else happened.
EIGENER_SATZ = {"HausartikelCreateView", "UserCreateView", "UserUpdateView"}


def ansichten(muster=None):
    """Every class-based view of the website, through the URL resolver."""
    for eintrag in muster or get_resolver().url_patterns:
        if isinstance(eintrag, URLResolver):
            if not eintrag.namespace:
                yield from ansichten(eintrag.url_patterns)
        elif isinstance(eintrag, URLPattern):
            if klasse := getattr(eintrag.callback, "view_class", None):
                yield klasse


class JedesFormularMeldet(SimpleTestCase):
    def test_wer_speichert_sagt_es(self):
        stumm = {
            klasse.__name__
            for klasse in ansichten()
            if issubclass(klasse, CreateView | UpdateView)
            and not issubclass(klasse, MeldetGespeichert)
        }
        self.assertEqual(stumm, EIGENER_SATZ)


class NachDemSpeichern(AngemeldeteSeiten):
    def test_ein_haus(self):
        nord = haus("Kino Nord")
        antwort = self.client.post(reverse("haus_edit", args=[nord.pk]), {"name": "Kino Ost"})
        self.assertEqual(antwort.status_code, 302)
        self.assertEqual(meldungen(antwort), ["„Kino Ost“ ist gespeichert."])

    def test_ein_abgelehntes_formular_meldet_nichts(self):
        nord = haus("Kino Nord")
        antwort = self.client.post(reverse("haus_edit", args=[nord.pk]), {"name": ""})
        self.assertEqual(antwort.status_code, 200)
        self.assertEqual(meldungen(antwort), [])

    def test_ein_benutzer(self):
        """Its view saves on its own way, and says the same."""
        nele = CustomUser.objects.create_user("nele", "nele@example.com", "ein-langes-kennwort")
        nele.haeuser.add(haus("Kino Nord"))
        antwort = self.client.post(
            reverse("user_edit", args=[nele.pk]),
            formular(nele, first_name="Nele", last_name="Muster"),
        )
        self.assertEqual(antwort.status_code, 302)
        self.assertIn("„Nele Muster“ ist gespeichert.", meldungen(antwort))

    def test_die_ware_meldet_einmal(self):
        """Its form is saved inside a transaction of its own."""
        stueck = einheit()
        cola = ware("Cola", stueck)
        antwort = self.client.post(
            reverse("ware_edit", args=[cola.pk]),
            {
                "name": "Cola Zero",
                "basiseinheit": stueck.pk,
                "gebinde-TOTAL_FORMS": 0,
                "gebinde-INITIAL_FORMS": 0,
            },
        )
        self.assertEqual(antwort.status_code, 302)
        self.assertEqual(meldungen(antwort), ["„Cola Zero“ ist gespeichert."])
