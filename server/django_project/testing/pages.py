"""Pages: an account that gets everywhere, signed in, and what a page or script shows.

Almost every page test starts the same: create an account that gets
everywhere and sign it in. That stands here once, so the test classes start
with what distinguishes them.

Accounts are created through 'CustomUser.objects', not through
'get_user_model()'. That would only give the type checker 'AbstractBaseUser'.
"""

import re
from html.parser import HTMLParser
from http import HTTPStatus
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.messages import get_messages
from django.http import HttpResponseBase
from django.test import Client, TestCase

from accounts.models import CustomUser


def administrator(username: str = "chef", **abweichend) -> CustomUser:
    """Manager and administrator at once, gets onto every page."""
    angaben = {"password": "geheim", "is_staff": True, "is_superuser": True} | abweichend
    return CustomUser.objects.create_user(username=username, **angaben)


def fuehrungskraft(username: str = "leitung", **abweichend) -> CustomUser:
    """May use the web interface, but not the administration."""
    return administrator(username, is_superuser=False, **abweichend)


def ware_zusammenfuehren(client: Client, adresse: str, daten: dict) -> HttpResponseBase:
    """Merges two products the way the page does: the preview, then its button.

    The product's merge always shows a preview first and writes only for the
    choice the preview showed ('WareZusammenfuehrenView', 'gezeigt'). A test
    that only wants the result sends both steps through here. An objection
    of the form ends after the first one, and that answer comes back.
    """
    vorschau = client.post(adresse, daten)
    if vorschau.status_code != HTTPStatus.OK or "signatur" not in vorschau.context:
        return vorschau
    return client.post(
        adresse, daten | {"bestaetigt": "1", "gezeigt": vorschau.context["signatur"]}
    )


def skript(name: str) -> str:
    """The text of one of our scripts from 'static/js/'.

    The scripts are no longer in the page. A test that checks whether page and
    script fit together therefore looks in two places: the page includes
    'js/<name>.js', and the script looks for what the page offers.
    """
    return (settings.BASE_DIR / "static" / "js" / f"{name}.js").read_text(encoding="utf-8")


def stylesheet(name: str) -> str:
    """The text of a stylesheet from 'static/'.

    The web interface and the administration have separate files because the
    admin loads no Bootstrap. Whoever needs a class in both checks here that it
    is in both.
    """
    return (settings.BASE_DIR / "static" / name).read_text(encoding="utf-8")


def oeffnet_neuen_tab(antwort: HttpResponseBase, href: str) -> bool:
    """Whether the link to 'href' on the page carries 'target="_blank"'.

    The counting app and the PDFs open beside the page, not in its place.
    The attributes of an anchor may be spread over several lines, so the
    check goes over the tag and not over an exact string.
    """
    seite = getattr(antwort, "content", b"").decode()
    return re.search(rf'<a\s[^>]*href="{re.escape(href)}"[^>]*target="_blank"', seite) is not None


class _Formular(HTMLParser):
    """What a browser sends from one form of a page: every value of every name.

    Hidden fields too, ticked boxes only, the chosen options of a selection or
    its first one, the text of a text area. Nothing of what is disabled. No
    buttons: the test names the one it presses. The form is the one with the
    id 'kennung', without one the first that is sent by POST to the page
    itself (no 'action'). The forms of the header name where they go.
    """

    def __init__(self, kennung: str | None):
        super().__init__()
        self.kennung = kennung
        self.drin = False
        self.gefunden = False
        self.daten: dict[str, list[str]] = {}
        # The open selection: its name, whether it takes several, its options.
        self.auswahl: str | None = None
        self.mehrere = False
        self.optionen: list[tuple[str, bool]] = []
        # The open text area and its text.
        self.textfeld: str | None = None
        self.text: list[str] = []

    def dazu(self, name: str, wert: str) -> None:
        self.daten.setdefault(name, []).append(wert)

    def gemeint(self, werte: dict) -> bool:
        """Whether the form with these attributes is the one asked for."""
        if self.kennung is not None:
            return werte.get("id") == self.kennung
        return (werte.get("method") or "").lower() == "post" and not werte.get("action")

    def handle_starttag(self, tag, attrs):
        werte = dict(attrs)
        if tag == "form":
            self.drin = self.gemeint(werte) and not self.gefunden
            self.gefunden = self.gefunden or self.drin
            return
        if not self.drin:
            return
        if tag == "option":
            if self.auswahl and "disabled" not in werte:
                self.optionen.append((werte.get("value") or "", "selected" in werte))
            return
        if not (name := werte.get("name")) or "disabled" in werte:
            return
        if tag == "select":
            self.auswahl, self.mehrere, self.optionen = name, "multiple" in werte, []
        elif tag == "textarea":
            self.textfeld, self.text = name, []
        elif tag == "input":
            art = werte.get("type") or "text"
            if art in ("checkbox", "radio"):
                if "checked" in werte:
                    self.dazu(name, werte.get("value") or "on")
            elif art not in ("submit", "button", "reset", "image", "file"):
                self.dazu(name, werte.get("value") or "")

    def handle_data(self, data):
        if self.textfeld is not None:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "select" and self.auswahl is not None:
            gewaehlt = [wert for wert, ja in self.optionen if ja]
            # A single selection without a chosen option sends its first one.
            if not gewaehlt and not self.mehrere and self.optionen:
                gewaehlt = [self.optionen[0][0]]
            for wert in gewaehlt:
                self.dazu(self.auswahl, wert)
            self.auswahl = None
        elif tag == "textarea" and self.textfeld is not None:
            # The browser drops the line break right after the opening tag.
            text = "".join(self.text)
            text = text[2:] if text.startswith("\r\n") else text.removeprefix("\n")
            self.dazu(self.textfeld, text)
            self.textfeld = None
        elif tag == "form":
            self.drin = False


def formular_der_seite(antwort: HttpResponseBase, kennung: str | None = None) -> dict:
    """The fields of a form on this page, as the browser would send them.

    A test that opens a page and sends it later, after something else was
    saved, sends what the page showed and not what stands in the database by then.
    """
    leser = _Formular(kennung)
    leser.feed(getattr(antwort, "content", b"").decode())
    assert leser.daten, f"kein Formular {kennung or ''} auf der Seite"
    return leser.daten


class AngemeldeteSeiten(TestCase):
    """Base for page tests: 'cls.user' is administrator and signed in in every test.

    Subclasses call 'super().setUpTestData()' first in 'setUpTestData'.
    """

    user: CustomUser

    @classmethod
    def setUpTestData(cls):
        cls.user = administrator()

    def setUp(self):
        self.client.force_login(self.user)


def meldungen(antwort) -> list[str]:
    """The messages the page queued for the next one, as text."""
    return [str(meldung) for meldung in get_messages(antwort.wsgi_request)]


def eigene_vorlagen() -> list[Path]:
    """All templates of the project, the shared ones and those of our own apps."""
    ordner = [Path(pfad) for pfad in settings.TEMPLATES[0]["DIRS"]]
    ordner += [
        Path(app.path) / "templates"
        for app in apps.get_app_configs()
        if Path(app.path).is_relative_to(settings.BASE_DIR) and ".venv" not in Path(app.path).parts
    ]
    return sorted(datei for pfad in ordner if pfad.is_dir() for datei in pfad.rglob("*.html"))
