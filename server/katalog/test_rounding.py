"""Half up everywhere, as people round: 12.5 pieces are 13 on the sheet.

Python rounds half to even by default. Until 10/2026 the unit change and the
merge rounded half up while the sheet, the check list and the app rounded
half to even, so 12.5 read as 12 and 13.5 as 14.
"""

from decimal import Decimal

from django.test import SimpleTestCase, TestCase

from .formats.base import menge_lesen
from .models import (
    GEBINDE_STELLEN,
    MENGE_DOPPELT,
    MENGE_ZU_GROSS,
    MENGE_ZU_KLEIN,
    Basiseinheit,
    gebindemenge_gerundet,
    gebindemengen_umrechnen,
)
from .models.units import menge_kurz


class Rundung(TestCase):
    def test_einheit(self):
        stueck = Basiseinheit.objects.get(name="Stück(e)")
        self.assertEqual(stueck.runden(Decimal("12.5")), Decimal("13"))
        self.assertEqual(stueck.runden(Decimal("13.5")), Decimal("14"))
        kilogramm = Basiseinheit.objects.get(name="kg")
        self.assertEqual(kilogramm.runden(Decimal("0.0005")), Decimal("0.001"))

    def test_keine_negative_null(self):
        """A shortage that rounds to nothing is 0. "-0" would still read like a shortage."""
        stueck = Basiseinheit.objects.get(name="Stück(e)")
        kilogramm = Basiseinheit.objects.get(name="kg")
        for einheit, wert in ((stueck, "-0.4"), (kilogramm, "-0.0004")):
            with self.subTest(einheit=einheit.name):
                gerundet = einheit.runden(Decimal(wert))
                self.assertFalse(gerundet.is_signed())
                self.assertEqual(menge_kurz(gerundet), "0")
        # Half away from zero, also below it.
        self.assertEqual(stueck.runden(Decimal("-0.5")), Decimal("-1"))

    def test_menge_aus_der_datei(self):
        self.assertEqual(menge_lesen("0,0005"), Decimal("0.001"))


class GebindemengenUmrechnen(SimpleTestCase):
    """The check of converted pack quantities the import, the unit change and the merge share."""

    def test_was_die_spalte_nicht_fasst(self):
        mengen = {"Dose": Decimal("0.0004"), "Sack": Decimal("20000"), "Kasten": Decimal("24")}

        umgerechnet = gebindemengen_umrechnen(mengen, Decimal("1000"))

        self.assertEqual(
            [(menge.gebinde, menge.menge, menge.grund) for menge in umgerechnet],
            [
                ("Dose", Decimal("0.400"), None),
                ("Sack", Decimal("20000000.000"), MENGE_ZU_GROSS),
                ("Kasten", Decimal("24000.000"), None),
            ],
        )

    def test_zu_klein_und_doppelt(self):
        mengen = {"Becher": Decimal("1"), "Tüte": Decimal("1.0004"), "Prise": Decimal("0.4")}

        umgerechnet = gebindemengen_umrechnen(mengen, Decimal("0.001"))

        self.assertEqual(
            [(menge.grund, menge.wie) for menge in umgerechnet],
            [(None, None), (MENGE_DOPPELT, "Becher"), (MENGE_ZU_KLEIN, None)],
        )

    def test_halb_auf(self):
        self.assertEqual(gebindemenge_gerundet(Decimal("0.0005")), GEBINDE_STELLEN)
