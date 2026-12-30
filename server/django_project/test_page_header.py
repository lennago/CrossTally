"""The header bar comes from one component, and the tag hands it what the page writes."""

import re

from django.template import Context, Engine, Template, TemplateSyntaxError
from django.test import SimpleTestCase

from django_project.testing import eigene_vorlagen

#: A bar written by a template itself.
EIGENE_KOPFLEISTE = re.compile(r'class="kopfleiste\b')


def kopf(quelltext: str, **kontext) -> str:
    return Template("{% load kopfleiste %}" + quelltext).render(Context(kontext))


class EinBaustein(SimpleTestCase):
    def test_keine_vorlage_baut_ihre_eigene_kopfleiste(self):
        """Until 12/2026 forty-one templates copied it, in six spellings of its classes."""
        eigene = [
            datei.name
            for datei in eigene_vorlagen()
            if not datei.as_posix().endswith("components/page_header.html")
            and EIGENE_KOPFLEISTE.search(datei.read_text(encoding="utf-8"))
        ]
        self.assertEqual(eigene, [], "Diese Vorlagen bauen ihre Kopfleiste selbst.")


class Kopfleiste(SimpleTestCase):
    def test_satz_mit_knoepfen(self):
        html = kopf('{% kopfleiste "satz" %}<h1>T</h1>{% knoepfe %}<a>K</a>{% endkopfleiste %}')
        self.assertInHTML(
            '<div class="kopfleiste bg-body py-2 d-flex flex-wrap gap-2 '
            'justify-content-between align-items-start mb-3">'
            '<div><h1>T</h1></div><div class="kopf-knoepfe d-flex flex-wrap gap-2"><a>K</a></div>'
            "</div>",
            html,
        )

    def test_ohne_knoepfe_kein_leerer_block(self):
        """An empty button row would still be a flex item and take its gap."""
        html = kopf('{% kopfleiste "satz" %}<h1>T</h1>{% knoepfe %} {% endkopfleiste %}')
        self.assertNotIn("kopf-knoepfe", html)

    def test_mehr_traegt_was_selten_gebraucht_wird(self):
        html = kopf(
            '{% kopfleiste "satz" %}<h1>T</h1>{% knoepfe %}<a>K</a>{% mehr %}'
            '<a class="dropdown-item">L</a>{% endkopfleiste %}'
        )
        menue = html.split('id="kopf-mehr"')[1]
        self.assertIn('<a class="dropdown-item">L</a>', menue)
        self.assertNotIn("<a>K</a>", menue)

    def test_mehr_geht_auch_ohne_knoepfe(self):
        html = kopf('{% kopfleiste "satz" %}<h1>T</h1>{% mehr %}<a>L</a>{% endkopfleiste %}')
        self.assertIn('id="kopf-mehr"', html)

    def test_ohne_eintraege_kein_mehr(self):
        """A role without a rare action would otherwise open an empty menu."""
        html = kopf(
            '{% kopfleiste "satz" %}<h1>T</h1>{% knoepfe %}<a>K</a>{% mehr %} {% endkopfleiste %}'
        )
        self.assertNotIn("kopf-mehr", html)
        self.assertIn("<a>K</a>", html)

    def test_liste_mit_abstand(self):
        html = kopf('{% kopfleiste "liste" abstand=3 %}<h1>T</h1>{% endkopfleiste %}')
        self.assertIn("align-items-center mb-3 py-2", html)
        self.assertInHTML('<div class="d-flex align-items-center gap-3"><h1>T</h1></div>', html)

    def test_schlicht_ist_der_standard(self):
        html = kopf("{% kopfleiste %}<h1>T</h1>{% endkopfleiste %}")
        self.assertInHTML('<div class="kopfleiste bg-body py-2 mb-1"><h1>T</h1></div>', html)

    def test_kuerzbarer_titel(self):
        html = kopf('{% kopfleiste "satz" kuerzbar=True %}<h1>T</h1>{% endkopfleiste %}')
        self.assertInHTML('<div class="kopf-titel"><h1>T</h1></div>', html)

    def test_der_inhalt_wird_einmal_maskiert(self):
        html = kopf("{% kopfleiste %}<h1>{{ name }}</h1>{% endkopfleiste %}", name="<b>")
        self.assertIn("<h1>&lt;b&gt;</h1>", html)

    def test_eine_option_der_seite_dringt_nicht_ein(self):
        """The component sees its own options, not a variable of the page by the same name."""
        html = kopf("{% kopfleiste %}<h1>T</h1>{% endkopfleiste %}", abstand=5)
        self.assertIn("mb-1", html)

    def test_unbekanntes_wird_abgewiesen(self):
        for quelltext in (
            '{% kopfleiste "karte" %}{% endkopfleiste %}',
            "{% kopfleiste breite=3 %}{% endkopfleiste %}",
        ):
            with self.subTest(quelltext=quelltext), self.assertRaises(TemplateSyntaxError):
                kopf(quelltext)

    def test_bloecke_eines_geruests_kommen_an(self):
        """The skeletons fill their header from blocks of the page that extends them."""
        engine = Engine.get_default()
        geruest = engine.from_string(
            '{% load kopfleiste %}{% kopfleiste "satz" %}{% block titel %}G{% endblock %}'
            "{% knoepfe %}{% block knopf %}{% endblock %}{% endkopfleiste %}"
        )
        seite = engine.from_string(
            "{% extends geruest %}{% block titel %}S{% endblock %}{% block knopf %}K{% endblock %}"
        )
        html = seite.render(Context({"geruest": geruest}))
        self.assertInHTML("<div>S</div>", html)
        self.assertInHTML('<div class="kopf-knoepfe d-flex flex-wrap gap-2">K</div>', html)
