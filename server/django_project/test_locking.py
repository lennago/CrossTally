"""Locking by number: no join comes in, through the ordering or the columns."""

from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from inventur.models import Inventur, Zaehlposition
from organisation.models import Haus

from .locking import nach_nummer_sperren
from .testing import inventur_anlegen


class NachNummerSperren(TestCase):
    def sql(self, queryset, *, ohne_schluessel: bool) -> tuple[list[int], str]:
        with transaction.atomic(), CaptureQueriesContext(connection) as abfragen:
            nummern = nach_nummer_sperren(queryset, ohne_schluessel=ohne_schluessel)
        (abfrage,) = abfragen.captured_queries
        return nummern, abfrage["sql"].upper()

    def test_die_inventur_ohne_ihr_haus(self):
        """'Meta.ordering' sorts by the house's name. Joined, the house would be locked along."""
        zweite = inventur_anlegen(Haus.objects.create(name="Kino Süd"))
        erste = inventur_anlegen(Haus.objects.create(name="Kino Nord"))

        nummern, sql = self.sql(Inventur.objects.all(), ohne_schluessel=True)

        self.assertEqual(nummern, sorted([erste.pk, zweite.pk]))
        self.assertNotIn("JOIN", sql)

    def test_die_zeilen_ohne_ihr_gebinde(self):
        """The pack is nullable. PostgreSQL refuses to lock the nullable side of an outer join."""
        _nummern, sql = self.sql(Zaehlposition.objects.all(), ohne_schluessel=False)
        self.assertNotIn("JOIN", sql)
        self.assertIn("ORDER BY", sql)
