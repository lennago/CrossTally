"""The rules a plan row keeps, asked by the form before any lock and by adopting under it.

The form ('forms.imports.BaseImportFormSet') marks the row and lets nothing
through. Adopting ('apply.ausfuehren') asks again once its articles are
locked, because the stock may have changed in between, and reports the row.
One function per rule, so both ask the same thing and say it in the same
words. Where the two deliberately ask with different strength, both stand
here side by side and say why.
"""

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from ..models import Artikelstatus, Ware, Warenfamilie


def nicht_zaehlbar_verwehrt(ware: Ware, nicht_zaehlbar: Warenfamilie | None = None) -> list[str]:
    """Why an ignored row cannot take this product to "Not countable". Empty if it can.

    Ignored is the product, and thus in every house: a product a house really
    carries stays where it is. Otherwise the rule of the product's button
    ('Ware.pruefe_familienwechsel'), which a product in a recipe does not pass.
    A product already in "Not countable" takes the row as it is.
    """
    if ware.ist_nicht_zaehlbar:
        return []
    if ware.hausartikel.exclude(status=Artikelstatus.IGNORIERT).exists():
        return [
            _(
                "„%(name)s“ wird als Ware geführt. Nicht zählbar wäre sie dann in jedem Haus. "
                "Für diese Zeile deshalb eine neue Ware benennen."
            )
            % {"name": ware.name}
        ]
    try:
        ware.pruefe_familienwechsel(nicht_zaehlbar or Warenfamilie.nicht_zaehlbar())
    except ValidationError as fehler:
        return [
            _("„%(name)s“ %(grund)s") % {"name": ware.name, "grund": grund}
            for grund in fehler.messages
        ]
    return []
