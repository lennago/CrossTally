"""Operation: backups, encryption, the operator, the settings as a new process loads them."""

import importlib.util
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase, override_settings
from environs import Env

from accounts.models import CustomUser
from organisation.models import Erscheinungsbild

#: In operation a key is always set. The tests of the backups run with one
#: too, so they go the way operation goes.
SCHLUESSEL = "nur-fuer-den-test-und-lang-genug-dafuer"


def benutzer(**abweichend):
    vorgaben = {
        "username": "ada",
        "email": "ada@example.org",
        "password": "geheim-genug-2026",
        "first_name": "Ada",
        "last_name": "Admin",
    }
    return CustomUser.objects.create_user(**(vorgaben | abweichend))


class ImBackupOrdner(TestCase):
    """Backups land in the test folder, not next to the real states.

    Also for tests that only open the start page: it reads the folder, and what
    lies there should be decided by the test.
    """

    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        umgebung = override_settings(BACKUP_DIR=self.ordner.name, BACKUP_KEY=SCHLUESSEL)
        umgebung.enable()
        self.addCleanup(umgebung.disable)


class Strom:
    """Stands in for the standard input and output of a command: text outside, bytes inside."""

    def __init__(self, datei):
        self.buffer = datei

    def flush(self) -> None:
        self.buffer.flush()


def betreiber(**felder) -> Erscheinungsbild:
    """An own, active version with what the business entered.

    The default cannot be changed. The way is that of the administration:
    copy, change, choose.
    """
    fassung = Erscheinungsbild.objects.filter(name="Eigenes").first()
    if fassung is None:
        fassung = Erscheinungsbild.standard().kopie("Eigenes")
    for name, wert in felder.items():
        setattr(fassung, name, wert)
    fassung.save()
    fassung.aktivieren()
    return fassung


EINSTELLUNGEN = settings.BASE_DIR / "django_project" / "settings.py"


#: What the probe keeps from the real environment: what Python itself needs.
GEERBT = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "VIRTUAL_ENV", "PYTHONPATH", "SYSTEMROOT")


def geladen(testlauf: str = "", datei: str | Path = EINSTELLUNGEN, **umgebung):
    """'settings.py' freshly executed, with this environment on top.

    'environs' reads the '.env' only for names missing from the environment.
    What is set here therefore wins. 'testlauf' simulates a test run: "argv"
    like 'manage.py test', "pipe" like the panel of VS Code. 'datei' is
    another copy of the file, and with it another 'BASE_DIR'. It also takes
    a 'str' because callers unpack dictionaries of strings, and pyright
    checks those against every keyword.
    """
    vorgaben = {
        "SECRET_KEY": "nur-fuer-den-test",
        "BACKUP_KEY": "nur-fuer-den-test-und-lang-genug-dafuer",
        "ADMIN_URL": "verwaltung/",
        "DATABASE_URL": "sqlite:///test.sqlite3",
    }
    # From a fixed base, not from the developer's shell, and without the local
    # '.env': both would decide what the settings of operation look like, and
    # the test would pass or fail with them (until 10/2026 it did). Without the
    # markers of a test run ('settings.TESTLAUF'): here the values of operation
    # count, not the deviations of the suite.
    basis = {name: os.environ[name] for name in GEERBT if name in os.environ}
    if testlauf == "pipe":
        basis["TEST_RUN_PIPE"] = "/run/probe"
    argv = ["manage.py", "test"] if testlauf == "argv" else ["manage.py"]
    with (
        patch.dict(os.environ, basis | vorgaben | umgebung, clear=True),
        patch.object(sys, "argv", argv),
        patch.object(Env, "read_env", lambda *args, **kwargs: None),
    ):
        spec = importlib.util.spec_from_file_location("einstellungen_probe", datei)
        assert spec is not None and spec.loader is not None
        modul = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modul)
    return modul
