"""The look of buttons and states: filled means act, a dot and a word means state.

The rule stands in 'static/site.css'. It holds only as long as every template
keeps to it, and one more yellow button is quickly written. Until 12/2026 the
main action was green on one page and blue on the next, and the status of an
article was a row of coloured buttons in every line, louder than its name.
"""

import re

from django.conf import settings
from django.test import SimpleTestCase

from django_project.testing import eigene_vorlagen

#: Blue is for links and the focus, yellow for what needs a look. Neither acts.
KEINE_KNOPFFARBE = re.compile(r"\bbtn-(?:outline-)?(?:primary|warning|info)\b")
#: Red and filled is the last step before something is gone.
ROT_GEFUELLT = re.compile(r"\bbtn-danger\b")
ENDGUELTIG = {
    "templates/components/delete_page.html",
    "templates/components/merge_page.html",
    "templates/inventur/inventur_delete.html",
    "templates/inventur/run_delete.html",
    "templates/katalog/ware_merge.html",
}
#: The black links with a pale line, as every list had them until 12/2026.
ALTER_LINK = re.compile(r"\blink-(?:underline-opacity-\d+|body-emphasis)\b")
#: The column headers sort, they lead nowhere, so they stay black.
SORTIERT = "templates/components/column_header.html"
STAND = re.compile(r"\bstand-([a-z]+)\b")


def seiten():
    """The templates of the pages. The PDF has a look of its own."""
    for vorlage in eigene_vorlagen():
        if "pdf" not in vorlage.parts:
            name = str(vorlage.relative_to(settings.BASE_DIR))
            yield name, vorlage.read_text(encoding="utf-8")


class Schema(SimpleTestCase):
    def test_knoepfe_sind_gruen_umrandet_oder_rot(self):
        for name, quelle in seiten():
            with self.subTest(vorlage=name):
                self.assertEqual(KEINE_KNOPFFARBE.findall(quelle), [])

    def test_rot_gefuellt_ist_nur_der_letzte_schritt(self):
        gefunden = {name for name, quelle in seiten() if ROT_GEFUELLT.search(quelle)}
        self.assertEqual(gefunden, ENDGUELTIG)

    def test_was_wohin_fuehrt_ist_blau(self):
        """A black name looks like text, and the name is the click a list is there for."""
        for name, quelle in seiten():
            if name != SORTIERT:
                with self.subTest(vorlage=name):
                    self.assertEqual(ALTER_LINK.findall(quelle), [])

    def test_ein_gestreckter_link_hat_eine_zeile(self):
        """Without the row that holds it the link would cover the whole table."""
        for name, quelle in seiten():
            if "stretched-link" in quelle:
                with self.subTest(vorlage=name):
                    self.assertIn("zeile-ziel", quelle)

    def test_jeder_genannte_stand_hat_eine_farbe(self):
        """A misspelt state would show the grey dot of "discontinued" and look right."""
        stylesheet = (settings.BASE_DIR / "static" / "site.css").read_text(encoding="utf-8")
        #: Grey is the default of '.stand' and needs no rule.
        bekannt = {*STAND.findall(stylesheet), "eingestellt", "ignoriert"}
        for name, quelle in seiten():
            if 'class="stand' in quelle:
                with self.subTest(vorlage=name):
                    genannt = set(re.findall(r'class="stand stand-([a-z]+)', quelle))
                    self.assertLessEqual(genannt, bekannt)
