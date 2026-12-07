"""Saving the change of an account, the same way on the website and in the administration.

The website ('UserUpdateView') and the administration ('CustomUserAdmin')
check their form each in their own way. What they write, and under which
locks, stands here once: a rule added here holds at both doors. The doors
turn a refusal into their answer and send the mails once the lock is let go.
"""

from collections.abc import Callable
from dataclasses import dataclass

from django.db import transaction

from django_project.roles import bleibt_administrator, letzter_administrator_geht

from .email_change import sofort
from .forms import NurGeaendertesMixin
from .invitation import einladungen_entwerten
from .models import Adresswechsel, CustomUser
from .notification import Kontostand
from .sign_out import ueberall_abmelden


class LetzterAdministratorBleibt(Exception):
    """The change takes the last administrator. Nothing of it is written."""


class KontoWeg(Exception):
    """The account was deleted while its form was checked. Carries the name the page showed."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


class Geschuetzt(Exception):
    """Whoever changes the account may not change this one (an administrator, on the website)."""


@dataclass(frozen=True)
class Gespeichert:
    """What the doors need after saving: the state before, for the change mail.

    'neue_adresse' is an address that waits for the person's confirmation,
    empty where none does. The mail with the link goes out after the commit.
    """

    vorher: Kontostand
    neue_adresse: str


def konto_speichern(
    form: NurGeaendertesMixin,
    konto: CustomUser,
    geschuetzt: Callable[[CustomUser], bool] | None = None,
) -> Gespeichert:
    """Writes the change of 'konto', which the form has filled, under the account's lock.

    Called inside 'transaction.atomic()', which a refusal rolls back.

    **The last administrator** is asked under the lock of the administrators,
    in the transaction that saves ('letzter_administrator_geht'). The form
    asked before and without a lock. Then the account's row is locked and
    read ('gesperrt_gelesen'), so one deleted meanwhile is seen and not
    brought back ('KontoWeg'), and 'geschuetzt' is asked about the stored
    account ('Geschuetzt').

    **Written are the columns the person changed** ('geaenderte_spalten').
    Saved whole, the row as the request read it undid what came in between.
    A new address does not land in the account yet where the person has to
    confirm it first ('accounts/email_change.py'). An address written at
    once takes a waiting one back.

    **Switched off, the account is signed out everywhere** ('ueberall_abmelden'),
    and without a password its invitation links die ('einladungen_entwerten'):
    switched on again, it brings back none of the old sign-ins.

    The relations to many are the door's: the website sets them here, the
    administration in 'save_related' ('beziehungen_angleichen').
    """
    if not bleibt_administrator(konto) and letzter_administrator_geht(
        CustomUser.objects.filter(pk=konto.pk)
    ):
        raise LetzterAdministratorBleibt
    gespeichert = form.gesperrt_gelesen()
    if gespeichert is None:
        raise KontoWeg(form.angezeigter_name)
    if geschuetzt is not None and geschuetzt(gespeichert):
        raise Geschuetzt
    vorher = Kontostand.aus_der_datenbank(gespeichert)
    spalten = form.geaenderte_spalten()
    neue_adresse = ""
    if "email" in spalten and konto.email != vorher.email and not sofort(gespeichert):
        neue_adresse = konto.email
        spalten.remove("email")
        konto.email = vorher.email
    try:
        # Its own savepoint: the refused write must not spoil the enclosing transaction.
        with transaction.atomic():
            konto.save(update_fields=spalten)
    except CustomUser.NotUpdated as fehler:
        raise KontoWeg(form.angezeigter_name) from fehler
    if "email" in spalten:
        Adresswechsel.zuruecknehmen(konto)
    if vorher.is_active and "is_active" in spalten and not konto.is_active:
        ueberall_abmelden(konto)
        einladungen_entwerten(gespeichert)
    return Gespeichert(vorher=vorher, neue_adresse=neue_adresse)
