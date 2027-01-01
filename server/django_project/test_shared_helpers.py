"""No test module imports from another one.

What several test modules need lives in 'django_project.testing'. A helper in
a test module that others import breaks them unseen once the test is moved,
renamed or deleted, and whoever looks for it does not know where to look.
"""

import ast
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


def ist_testmodul(name: str) -> bool:
    """Tell test modules by their name, which 'test_runner' only happens to share."""
    letzter = name.rsplit(".", 1)[-1]
    return letzter == "tests" or (letzter.startswith("test_") and letzter != "test_runner")


def fremde_testimporte(text: str, modul: str) -> list[str]:
    """The test modules 'modul' imports from, as written."""
    paket = modul.rsplit(".", 1)[0]
    treffer = []
    for knoten in ast.walk(ast.parse(text)):
        if isinstance(knoten, ast.ImportFrom):
            quelle = knoten.module or ""
            if knoten.level:
                basis = paket.split(".")[: len(paket.split(".")) - knoten.level + 1]
                quelle = ".".join([*basis, quelle] if quelle else basis)
            namen = [quelle] if quelle else []
            if not knoten.module:
                namen = [f"{quelle}.{alias.name}" for alias in knoten.names]
        elif isinstance(knoten, ast.Import):
            namen = [alias.name for alias in knoten.names]
        else:
            continue
        treffer += [name for name in namen if ist_testmodul(name)]
    return treffer


def eigene_testmodule() -> list[Path]:
    return [
        pfad
        for pfad in settings.BASE_DIR.rglob("*.py")
        if ist_testmodul(pfad.stem)
        and not {".venv", "node_modules", "migrations"} & set(pfad.parts)
    ]


class KeineImporteZwischenTests(SimpleTestCase):
    def test_kein_testmodul_importiert_aus_einem_anderen(self):
        module = eigene_testmodule()
        self.assertGreater(len(module), 100, "die Suche findet die Tests nicht mehr")
        for pfad in module:
            name = ".".join(pfad.relative_to(settings.BASE_DIR).with_suffix("").parts)
            with self.subTest(modul=name):
                self.assertEqual(fremde_testimporte(pfad.read_text(encoding="utf-8"), name), [])

    def test_die_pruefung_erkennt_jede_form(self):
        """Absolute, relative and plain imports of a test module, but not 'django.test'."""
        faelle = {
            "from api.tests import adresse": ["api.tests"],
            "from .test_views import datei": ["inventur.test_views"],
            "from . import test_views": ["inventur.test_views"],
            "import katalog.test_models": ["katalog.test_models"],
            "from django.test import TestCase": [],
            "from rest_framework.test import APIClient": [],
            "from django_project.testing import STICHTAG": [],
            "from django_project.test_runner import Testlauf": [],
        }
        for text, erwartet in faelle.items():
            with self.subTest(text):
                self.assertEqual(fremde_testimporte(text, "inventur.test_lauf"), erwartet)
