"""The structure of the houses: house, area, location.

The appearance of the operator lives next door ('appearance'). The two halves
do not call each other.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from django.contrib.auth import get_user_model
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from django_project.deletion import zum_loeschen_sperren
from django_project.renaming import umbenennen

if TYPE_CHECKING:
    # Only for pyright: without the mypy plugin of the django-stubs, reverse
    # relations, '_id' columns and 'get_…_display' are unknown. Nothing of this
    # is loaded at runtime. The dependency direction of the apps stays as it is.
    from django.contrib.auth.models import AbstractUser
    from django.db.models.fields.related_descriptors import ManyRelatedManager, RelatedManager

    from inventur.models import Zaehlposition
    from katalog.models import Erwartung


class Haus(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name=_("Name"))

    # Created by Django at runtime. Only named here so pyright knows them.
    bereiche: RelatedManager[Bereich]
    mitarbeitende: ManyRelatedManager[AbstractUser, models.Model]

    class Meta:
        verbose_name = _("Haus")
        verbose_name_plural = _("Häuser")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self):
        return reverse("haus_detail", kwargs={"pk": self.pk})

    def alle_orte(self):
        """The locations of this house across all areas.

        Deliberately a method and no 'orte' reference: 'Ort' hangs on the area,
        and a name that looks like a relation could not be prefetched. The silent
        N+1 would only show up in operation.
        """
        return Ort.objects.filter(bereich__haus=self)

    def zugehoerige_benutzer(self):
        """The staff of the house plus all managers and admins.

        Assigned, or as manager or admin everywhere anyway
        ('CustomUser.gilt_fuer_alle_haeuser'). **Not** the answer to who may
        count. That is decided by the assignment on the individual inventory
        ('Inventur.darf_zaehlen'), into which managers are also entered
        explicitly. That is why the method is no longer called
        'zaehlberechtigte': whoever stands here is at most suggested there.
        """

        return (
            get_user_model()
            .objects.filter(
                models.Q(haeuser=self) | models.Q(is_staff=True) | models.Q(is_superuser=True)
            )
            .distinct()
            .order_by("last_name", "first_name")
        )


class Bereich(models.Model):
    """Group of locations within a house: counter, storage, cooling.

    Purely for structure: counting happens at the location, the expectations
    hang there too. The level makes the counting list readable: a counter
    consists of front, back and freezer, and when counting one wants those
    together instead of scattered in an alphabetical list of locations.
    """

    name = models.CharField(max_length=100, verbose_name=_("Name"))
    haus = models.ForeignKey(
        Haus, on_delete=models.CASCADE, related_name="bereiche", verbose_name=_("Haus")
    )

    # Created by Django at runtime. Only named here so pyright knows them.
    haus_id: int
    orte: RelatedManager[Ort]

    class Meta:
        verbose_name = _("Bereich")
        verbose_name_plural = _("Bereiche")
        ordering = ["haus__name", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["haus", "name"],
                name="bereichsname_je_haus_eindeutig",
                violation_error_message=_("Diesen Bereich gibt es in dem Haus schon."),
            )
        ]

    def __str__(self) -> str:
        return f"{self.haus.name} - {self.name}"

    def save(self, *args, **kwargs):
        """A new name reaches the rows at its locations, the app groups its areas by it.

        Until 10/2026 a renamed area stood twice in the app until a full sync
        ('django_project.renaming').
        """
        with umbenennen(
            self,
            kwargs.get("update_fields"),
            lambda: zeilen_der_orte_sperren(self.orte.values_list("pk", flat=True)),
        ):
            super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("bereich_detail", kwargs={"pk": self.pk})


class Ort(models.Model):
    name = models.CharField(max_length=100, verbose_name=_("Name"))
    bereich = models.ForeignKey(
        Bereich, on_delete=models.CASCADE, related_name="orte", verbose_name=_("Bereich")
    )

    # Created by Django at runtime. Only named here so pyright knows them.
    bereich_id: int
    erwartungen: RelatedManager[Erwartung]

    class Meta:
        verbose_name = _("Ort")
        verbose_name_plural = _("Orte")
        ordering = ["bereich__haus__name", "bereich__name", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["bereich", "name"],
                name="ortsname_je_bereich_eindeutig",
                violation_error_message=_("Diesen Ort gibt es in dem Bereich schon."),
            )
        ]

    def __str__(self) -> str:
        return f"{self.bereich.haus.name} - {self.bereich.name} - {self.name}"

    def save(self, *args, **kwargs):
        """A new name reaches the rows at the location ('django_project.renaming')."""
        with umbenennen(
            self, kwargs.get("update_fields"), lambda: zeilen_der_orte_sperren([self.pk])
        ):
            super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("ort_detail", kwargs={"pk": self.pk})

    @property
    def anzeigename(self) -> str:
        """The own name, without house and area in front.

        A location is called what the house named it and is not translated. The
        property exists nonetheless: the shared pages for splitting and merging
        show locations and product families with the same row, and for the family
        the translation of "Not countable" hangs on it.
        """
        return self.name

    @property
    def haus(self) -> Haus:
        """The house of the location, through the area, not as a second field.

        In queries the path is accordingly 'bereich__haus', not 'haus'.
        """
        return self.bereich.haus


def zeilen_der_orte_sperren(orte: Iterable[int]) -> models.QuerySet[Zaehlposition] | None:
    """For a new name of these locations or of their area: the locations, then the rows at them.

    A new row of the app locks its location before it reads it
    ('api.locks.ort_sperren'). It then waits for the rename
    and reads the new name. Without the key, as there: the locations stay.
    Each by number and without 'Meta.ordering', which would lock area and
    house along.

    This is the one place where the models reach up to the inventory: 'Ort.save'
    needs it. Imported late, because 'inventur.models' imports this module.
    """
    from inventur.models import Zaehlposition  # noqa: PLC0415  (imports this module)

    gesperrt = list(
        Ort.objects.select_for_update(no_key=True)
        .filter(pk__in=list(orte))
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    zeilen = list(
        Zaehlposition.objects.select_for_update()
        .filter(ort_id__in=gesperrt)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    return Zaehlposition.objects.filter(pk__in=zeilen) if zeilen else None


def orte_der_bereiche_sperren(bereiche: Iterable[int]) -> None:
    """To delete these areas: their locations, for the area's page and the administration.

    With an area its locations go, and a new row of the app locks its
    location, not the area ('api.locks.ort_sperren').
    """
    zum_loeschen_sperren(
        Ort, Ort.objects.filter(bereich_id__in=list(bereiche)).values_list("pk", flat=True)
    )
