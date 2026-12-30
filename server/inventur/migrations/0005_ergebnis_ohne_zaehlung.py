"""What nobody counted has no actual, instead of a 0 that claims an empty shelf.

Only the column may be empty from now on. The rows of closed inventories keep
their 0: whether it was counted or not, nobody can tell any more.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("inventur", "0004_soll_zaehlt"),
    ]

    operations = [
        migrations.AlterField(
            model_name="inventurergebnis",
            name="gesamtmenge_basiseinheit",
            field=models.DecimalField(
                blank=True, decimal_places=3, max_digits=12, null=True, verbose_name="Ist"
            ),
        ),
    ]
