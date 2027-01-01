"""The article import: upload the file and confirm the plan row by row."""

from collections import defaultdict
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from typing import Any, cast
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.forms import BoundField
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from django_project.form_fields import Dezimalfeld, auswahl, feld_als
from django_project.labels import Beschriftung
from django_project.validation import HoechstensGross
from organisation.models import Haus

from .. import formats, services
from ..formats import formatwahl
from ..models import (
    ARTIKELNAME_LAENGE,
    DIMENSION_JE_KENNUNG,
    FAKTOR_MINDESTENS,
    FAKTOR_NACHKOMMASTELLEN,
    FAKTOR_STELLEN_GESAMT,
    FAKTOR_ZU_KLEIN,
    GEFUEHRT,
    OHNE_WARENGRUPPE,
    OHNE_WARENGRUPPE_ANZEIGE,
    Hausartikel,
    Inventurart,
    Ware,
    braucht_faktor,
    einheit_gebunden,
    einheit_kurz,
)
from ..services import checks


class DateiImportForm(forms.Form):
    """A file and the system it comes from.

    Which file is expected and which extension it may have is said by the
    chosen format ('katalog.formats'). That is why 'clean' checks the
    extension only once the format is fixed, instead of with a validator on
    the field. What the subclass reads is said by 'DATEI': 'artikelstamm' or
    'sollbestand'.
    """

    DATEI = ""

    format = forms.ChoiceField(
        label=_("Format"),
        choices=formatwahl,
        initial=formats.STANDARD,
        help_text=_("Das System, aus dem die Datei kommt."),
    )
    datei = forms.FileField(label=_("Datei"), validators=[HoechstensGross()])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["datei"].help_text = formats.hinweise(self.DATEI)

    def clean(self):
        super().clean()
        daten = self.cleaned_data
        datei, kennung = daten.get("datei"), daten.get("format")
        if datei is None or not kennung:
            return daten
        format = formats.format_holen(kennung)
        erlaubt = getattr(format, f"{self.DATEI}_endungen")
        endung = datei.name.rsplit(".", 1)[-1].lower() if "." in datei.name else ""
        if endung not in erlaubt:
            self.add_error(
                "datei",
                _("%(format)s erwartet hier %(endungen)s, nicht „%(endung)s“.")
                % {
                    "format": format.name,
                    "endungen": ", ".join(erlaubt),
                    "endung": endung or datei.name,
                },
            )
        daten["format"] = format
        return daten


class ArtikelImportForm(DateiImportForm):
    """Read in the article master of a house. The house comes from the URL.

    Exactly one file: the plan attributes its rows to this house. Per house
    there is thus room for exactly one export.
    """

    DATEI = "artikelstamm"


class NurGewaehlteOption(forms.Select):
    """A selection field that brings only its chosen option.

    The import plan has a selection of all products per row. With a thousand
    rows and nine hundred products that would be almost a million options,
    35 MB of HTML and one query per row. The page could not be used. The list
    therefore stands **once** on the page ('json_script', see
    'BaseImportFormSet.optionen'), and Tom Select fills every field from it
    ('components/select_script.html', 'data-optionen'). Without JavaScript
    the field shows only what is chosen. Then it stays with this choice.
    """

    def __init__(self, beschriftungen: dict[str, str], quelle: str, leer: str, attrs=None):
        super().__init__(attrs)
        self.beschriftungen = beschriftungen
        self.quelle = quelle
        self.leer = leer

    def build_attrs(self, base_attrs, extra_attrs=None):
        return super().build_attrs(base_attrs, extra_attrs) | {"data-optionen": self.quelle}

    def optgroups(self, name, value, attrs=None):
        gewaehlt = next((str(wert) for wert in value if wert not in ("", None)), "")
        optionen = [("", self.leer)]
        if gewaehlt in self.beschriftungen:
            optionen.append((gewaehlt, self.beschriftungen[gewaehlt]))
        eintraege = [
            self.create_option(name, wert, text, wert == gewaehlt, stelle, attrs=attrs)
            for stelle, (wert, text) in enumerate(optionen)
        ]
        return [(None, eintraege, 0)]


class GeteilteWarenwahl(forms.ModelChoiceField):
    """A product choice from a pool all rows share.

    'to_python' looks up in the pool instead of the database, otherwise
    submitting a plan would cost a query per row. The pool is set by the
    formset ('warenvorrat'). Without it the field behaves as usual.
    """

    vorrat: dict[str, Ware] | None = None

    def to_python(self, value):
        if self.vorrat is None or value in self.empty_values:
            return super().to_python(value)
        ware = self.vorrat.get(str(value))
        if ware is None:
            raise ValidationError(self.error_messages["invalid_choice"], code="invalid_choice")
        return ware


#: Where the options stand on the import page ('json_script').
WARENOPTIONEN = "ware-optionen"

#: The state of a conflict nobody has decided yet. No procedure, only a mark
#: on the page, which is why it stands here and not in 'services'.
OFFEN = "offen"

#: The state of a row the stock has overtaken: it is skipped, whatever is chosen in it.
UEBERHOLT = "ueberholt"

#: The block of the rows nothing can be adopted without. No kind of row either.
ZUERST = "zuerst"

#: What can be wrong with a row that the page works out by itself while
#: someone chooses ('static/js/import_checks.js'): the code of the error here
#: and the name of the problem there. Every other error only the server
#: knows, and it stands until the row is touched.
NAME_VERGEBEN = "name"
NAME_GEFUEHRT = "name_gefuehrt"
DOPPELT = "doppelt"
GEFUEHRTE_WARE = "gefuehrt"
NICHT_ZAEHLBARE_WARE = "nicht_zaehlbar"
UMRECHNUNG_FEHLT = "umrechnung"

#: Not an error someone has to correct: the pack field was filled anew and
#: wants a look. The next submit may take it as it is.
NUR_PRUEFEN = "nur_pruefen"

#: Marks a line of the hidden field 'hinweise' as a 'services.Klaerung'.
KLAERUNGSZEICHEN = "? "


def hinweistext(hinweise: list[str]) -> str:
    """The hints of a row for the hidden field they ride along in, one per line."""
    return "\n".join(
        f"{KLAERUNGSZEICHEN}{text}" if isinstance(text, services.Klaerung) else text
        for text in hinweise
    )


#: The rows of the plan in the form: 'plan-0-name'.
PLAN_PRAEFIX = "plan"

#: The most rows a plan may have. Every row travels back with the submit, and
#: the server takes only so many fields and bytes per request
#: ('DATA_UPLOAD_MAX_NUMBER_FIELDS' and 'DATA_UPLOAD_MAX_MEMORY_SIZE' in the
#: settings, sized for this). Room for the whole article master of a large
#: site in its first import. Until 10/2026 a plan of more than about 1,450 new
#: articles was shown, and Django refused it when it was sent back, after
#: someone had gone through all of it.
HOECHSTENS_PLANZEILEN = 3_000

#: The most fields a row of the plan sends back: the eleven hidden ones
#: ('ImportZeileForm.FESTE_FELDER'), product, name of a new one, conversion,
#: packs, type and procedure, and at most three more, the parts a conflict
#: adopts. The settings count on it, a test reads it off the page.
FELDER_JE_PLANZEILE = 20

#: Bytes per row the submit may carry beyond what the plan wrote: a name for a
#: new product, a decision, the line breaks a browser sends as two characters.
RESERVE_JE_PLANZEILE = 300


def plan_zu_gross(initial: list[dict]) -> str | None:
    """Why this plan could not be sent back in one piece, or None.

    Asked before the plan is shown. The server refuses a submit beyond its
    limits as a whole, and without the plan: the person would have gone
    through every row for nothing. So the row count is checked against
    'HOECHSTENS_PLANZEILEN', and the bytes as the browser sends them against
    the limit of the settings. A row can carry long names and hints, so the
    count alone does not bound them.

    Splitting the file along its product groups is safe: a product group
    without a row in the file stays untouched ('_fehlende_ergaenzen').
    """
    rat = _(
        "Verteile die Warengruppen bitte auf mehrere Exporte und lies sie nacheinander ein. "
        "Eine Warengruppe, die in einer Datei fehlt, bleibt dabei unberührt."
    )
    if len(initial) > HOECHSTENS_PLANZEILEN:
        grund = _(
            "Der Plan hätte %(anzahl)s Zeilen. In einem Zug lassen sich höchstens "
            "%(hoechstens)s übernehmen."
        ) % {"anzahl": len(initial), "hoechstens": HOECHSTENS_PLANZEILEN}
        return " ".join([str(grund), str(rat)])
    grenze = settings.DATA_UPLOAD_MAX_MEMORY_SIZE
    if grenze is not None and _rumpfgroesse(initial) > grenze:
        grund = _("Der Plan wäre zu groß, um ihn in einem Zug zu übernehmen.")
        return " ".join([str(grund), str(rat)])
    return None


def _rumpfgroesse(initial: list[dict]) -> int:
    """About the bytes the browser sends for these rows, encoded as it encodes them.

    Each row with its reserve for what is typed and chosen while checking.
    Every field counts, also an empty one the page leaves out.
    """
    paare = [
        (f"{PLAN_PRAEFIX}-{stelle}-{name}", "" if wert is None else str(wert))
        for stelle, zeile in enumerate(initial)
        for name, werte in zeile.items()
        for wert in (werte if isinstance(werte, list) else [werte])
    ]
    return len(urlencode(paare)) + RESERVE_JE_PLANZEILE * len(initial)


@dataclass(frozen=True)
class Zeilenfehler:
    """An error of a row as the page shows it, with what it is about ('NAME_VERGEBEN' …)."""

    text: str
    art: str


@dataclass(frozen=True)
class Warenvorschlag:
    """A product a row can take with one click, and what the row then becomes.

    Offered where the page would otherwise say "choose it above": the name is
    known, and looking it up among a thousand is no decision. If the house
    carries the product under another number already, the row can only take
    it discontinued ('vorgehen').
    """

    ware_pk: int
    name: str
    vorgehen: str = ""

    @property
    def text(self) -> str:
        vorlage = (
            gettext("Nummer ist überholt: eingestellt anlegen, mit „%(name)s“")
            if self.vorgehen
            else gettext("Ist dieselbe: „%(name)s“ auswählen")
        )
        return vorlage % {"name": self.name}


class ImportZeileForm(forms.Form):
    """A row of the import plan before it is written.

    Article number, designation, product group and unit are fixed, because
    they come from the inventory management system. Number and designation
    moreover decide about the identity of the row: by them the next import
    recognises it, and a designation changed here would come back as a new
    article every time. All four ride along as hidden fields so executing
    works without server state. Editable is what this application itself is
    responsible for: product, inventory scope and packs.
    """

    #: The house's row the row concerns. The formset sets it when validating.
    satz: Hausartikel | None = None

    #: The house has changed under the row, so it is skipped. Nothing chosen
    #: here settles that. Set by the formset ('BaseImportFormSet._bestand_pruefen').
    ueberholt: bool = False

    #: The product the checks offer for the row ('BaseImportFormSet._neue_namen_pruefen').
    vorschlag_geprueft: Warenvorschlag | None = None

    #: What rides along hidden: what the file says, and what the plan found in the stock.
    FESTE_FELDER = (
        "artikelnummer",
        "name",
        "warengruppe",
        "einheit",
        "art",
        "vorhanden_pk",
        "hinweise",
        "abweichungen",
        "gebinde_von",
        "gebinde_faktor",
        "gebinde_datei",
    )

    artikelnummer = forms.CharField(widget=forms.HiddenInput)
    name = forms.CharField(
        max_length=ARTIKELNAME_LAENGE, label=_("Bezeichnung"), widget=forms.HiddenInput
    )
    warengruppe = forms.CharField(required=False, widget=forms.HiddenInput)
    einheit = forms.CharField(required=False, widget=forms.HiddenInput)
    art = forms.ChoiceField(
        choices=[(art, art) for art in services.VORGEHEN_JE_ART], widget=forms.HiddenInput
    )
    vorhanden_pk = forms.IntegerField(required=False, widget=forms.HiddenInput)
    # What stood out when planning, one hint per row. It rides along because
    # it would otherwise be missing after an error on submit. And for a
    # conflict only there stands what it consists of.
    hinweise = forms.CharField(required=False, widget=forms.HiddenInput)
    # What a conflict consists of, comma-separated. For display only: the
    # choice 'uebernehmen' arises from it. It is not measured anew. Adopting a
    # part in which the file says nothing different changes nothing.
    abweichungen = forms.CharField(required=False, widget=forms.HiddenInput)
    # The product whose packs stand in the field, and what the file brought for
    # them. Only for that product does the field say everything it carries.
    # For another one the formset builds the field anew from the file's packs
    # ('BaseImportFormSet._gebinde_nachfuellen').
    gebinde_von = forms.IntegerField(required=False, widget=forms.HiddenInput)
    gebinde_faktor = Dezimalfeld(
        required=False,
        max_digits=FAKTOR_STELLEN_GESAMT,
        decimal_places=FAKTOR_NACHKOMMASTELLEN,
        widget=forms.HiddenInput,
    )
    gebinde_datei = forms.CharField(required=False, widget=forms.HiddenInput)

    ware = GeteilteWarenwahl(
        queryset=Ware.objects.select_related("basiseinheit", "warenfamilie"),
        required=False,
        empty_label=_("-- neu anlegen --"),
        label=_("Ware"),
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )
    neuer_ware = forms.CharField(
        max_length=ARTIKELNAME_LAENGE,
        required=False,
        label=_("Name des neuen"),
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
                "placeholder": _("wie die Bezeichnung"),
            }
        ),
    )
    # The types are rows. Their choices come from the formset, once for all rows.
    # Empty is the rule: as the product's other articles, a new product into
    # the first type ('Inventurart.vorschlag_fuer'). It follows the product
    # even if someone chooses another one in the row.
    inventurart = forms.ChoiceField(
        choices=(),
        required=False,
        label=_("Inventurart"),
        # A handful of entries need no search, and a plan has a row per article.
        widget=forms.Select(
            attrs={
                "class": "form-select form-select-sm",
                "data-ohne-suche": "",
                "aria-label": _("Inventurart"),
            }
        ),
    )
    gebinde = forms.CharField(
        required=False,
        label=_("Gebinde"),
        help_text=_("„Name = Menge“, je Zeile oder mit Semikolon getrennt."),
        widget=forms.Textarea(attrs={"rows": 2, "class": "form-control form-control-sm"}),
    )
    vorgehen = forms.ChoiceField(
        choices=services.VORGEHEN_NEU,
        label=_("Vorgehen"),
        widget=forms.RadioSelect(attrs={"class": "btn-check", "autocomplete": "off"}),
    )
    status_neu = forms.ChoiceField(
        choices=services.VORGEHEN_NEU,
        required=False,
        label=_("Der neue Artikel wird"),
        widget=forms.RadioSelect(attrs={"class": "btn-check", "autocomplete": "off"}),
    )
    uebernehmen = forms.MultipleChoiceField(
        choices=services.TEILE,
        required=False,
        label=_("Aus der Datei übernehmen"),
        widget=forms.CheckboxSelectMultiple(attrs={"class": "btn-check", "autocomplete": "off"}),
    )
    # Only if the house counts in a different dimension than the chosen
    # product. The script otherwise hides the field, the form skips an
    # entry it does not need.
    faktor_zur_ware = Dezimalfeld(
        required=False,
        localize=True,
        max_digits=FAKTOR_STELLEN_GESAMT,
        decimal_places=FAKTOR_NACHKOMMASTELLEN,
        min_value=FAKTOR_MINDESTENS,
        error_messages={"min_value": FAKTOR_ZU_KLEIN},
        label=_("Umrechnung zur Ware"),
        widget=forms.TextInput(
            attrs={"class": "form-control form-control-sm", "inputmode": "decimal"}
        ),
    )

    def __init__(
        self,
        *args,
        warenvorrat: dict[str, Ware] | None = None,
        warennamen: dict[str, str] | None = None,
        artenwahl: list[tuple[str, Beschriftung]] | None = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        if artenwahl is None:
            artenwahl = ImportZeileForm.artenauswahl()
        auswahl(self, "inventurart").choices = artenwahl
        # A new article knows other procedures than one that already exists. An
        # unknown kind is rejected by the field itself. Until then the procedures
        # for new apply.
        auswahl(self, "vorgehen").choices = services.VORGEHEN_JE_ART.get(
            self.zeilenart, services.VORGEHEN_NEU
        )
        # Available is only what the row really deviates in.
        auswahl(self, "uebernehmen").choices = [
            (teil, text) for teil, text in services.TEILE if teil in self.abweichungsliste
        ]
        if self.zeilenart == services.KONFLIKT:
            # A conflict comes without a preselection. Whoever chooses nothing reads what lacks.
            self.fields["vorgehen"].error_messages["required"] = _(
                "Bitte entscheiden: lassen oder ändern."
            )
        self.warenvorrat = warenvorrat
        if warenvorrat is not None:
            feld = feld_als(self, "ware", GeteilteWarenwahl)
            feld.vorrat = warenvorrat
            # The names come from the formset, built once for all rows. Built
            # here, a plan of some hundred rows named every product once per
            # row: several seconds for the preview (measured 2026-10-09).
            if warennamen is None:
                warennamen = {pk: str(ware) for pk, ware in warenvorrat.items()}
            feld.widget = NurGewaehlteOption(
                warennamen,
                WARENOPTIONEN,
                str(feld.empty_label or ""),
                attrs={"class": "form-select form-select-sm", "aria-label": feld.label},
            )

    @staticmethod
    def artenauswahl() -> list[tuple[str, Beschriftung]]:
        return [
            ("", _("wie bei der Ware")),
            *((str(pk), name) for pk, name in Inventurart.objects.values_list("pk", "name")),
        ]

    @property
    def zeilenart(self) -> str:
        """The value of 'art', bound or unbound. It determines block and procedure."""
        return str(self["art"].value() or services.NEU)

    @property
    def feste_felder(self) -> list[BoundField]:
        """The hidden fields of the row that carry a value. An empty one stays off the page.

        Missing from the submit, a field reads as empty, so nothing is lost. A
        new article carried five empty ones: of seventeen fields a row then
        sends twelve, and the submit of a first import shrinks by a fifth
        (measured 10/2026).
        """
        return [self[name] for name in self.FESTE_FELDER if self[name].value() not in (None, "")]

    @property
    def einheit_anzeige(self) -> Beschriftung:
        """The short form of the unit. Carried along is the id, it is no text."""
        return einheit_kurz(str(self["einheit"].value() or ""))

    @property
    def einheit_dimension(self) -> str:
        """The dimension of the unit, for the script: it compares it with the product's."""
        return str(DIMENSION_JE_KENNUNG.get(str(self["einheit"].value() or ""), ""))

    @property
    def warengruppenname(self) -> str:
        """The plan is grouped by it. Empty does not exist, see '_planzeile'."""
        return str(self["warengruppe"].value() or "") or OHNE_WARENGRUPPE

    @property
    def abweichungsliste(self) -> list[str]:
        return [teil for teil in str(self["abweichungen"].value() or "").split(",") if teil]

    @property
    def teile_waehlbar(self) -> bool:
        """With a single deviation there is nothing to choose. "Change" then means it."""
        return len(self.abweichungsliste) > 1

    @property
    def nur_bestand(self) -> bool:
        """The row changes nothing about the product, it only shows it.

        A discontinued row comes back as it was, and one missing from the file
        keeps what it has. In both cases there is nothing to choose but the
        procedure.
        """
        return self.zeilenart in (services.EINGESTELLT, services.FEHLT)

    @property
    def ist_offener_konflikt(self) -> bool:
        """A conflict nobody has decided yet. It holds up the adoption, unless it is skipped."""
        return (
            not self.ueberholt
            and self.zeilenart == services.KONFLIKT
            and self["vorgehen"].value() not in dict(services.VORGEHEN_KONFLIKT)
        )

    @property
    def stand(self) -> str:
        """What the row stands for on the page: its procedure, or open.

        The row keeps its place in the plan, and the state shows on the row
        itself (colour and count, 'import_plan.js'). Rows that jumped from
        block to block with every click lost the overview.

        Open is also what holds the plan up otherwise. Until 01/2027 such a
        row stood there in the green of "Active", and settling it changed nothing.
        """
        if self.ueberholt:
            return UEBERHOLT
        if self.ist_offener_konflikt or (self.zuerst and not self.nur_pruefen):
            return OFFEN
        return str(self["vorgehen"].value() or "")

    @property
    def zuerst(self) -> bool:
        """The plan cannot be adopted without someone touching this row. It stands on top.

        After a submit its errors say so, before the first one what the plan
        foresees ('Planzeile.zu_klaeren'). A conflict that is merely open
        stays in its block: that one comes next anyway, and nothing is wrong
        with the row.
        """
        if not self.is_bound:
            return bool(self.initial.get("zu_klaeren"))
        return bool(self.errors) and not (
            self.ist_offener_konflikt and set(self.errors) == {"vorgehen"}
        )

    @property
    def nur_pruefen(self) -> bool:
        """The row came back only to have its packs looked at. Nothing is open about it."""
        return (
            self.is_bound
            and bool(self.errors)
            and all(fehler.art == NUR_PRUEFEN for fehler in self.zeilenfehler)
        )

    @property
    def zeilenfehler(self) -> list[Zeilenfehler]:
        """Every error of the row, once. The page shows them together below the row.

        A hidden field names itself: nobody sees which one is meant.
        """
        je_text: dict[str, Zeilenfehler] = {}
        for name, liste in self.errors.as_data().items():
            for fehler in liste:
                for meldung in fehler.messages:
                    text = str(meldung)
                    if name in self.FESTE_FELDER:
                        text = f"{self.fields[name].label or name}: {text}"
                    je_text.setdefault(text, Zeilenfehler(text, fehler.code or ""))
        return list(je_text.values())

    def fehler_markieren(self) -> None:
        """The fields with an error get Bootstrap's red border. The text stands below the row.

        The page also asks by it before it is left ('unsaved.js').
        """
        for name in self.errors:
            if name in self.fields:
                attrs = self.fields[name].widget.attrs
                attrs["class"] = f"{attrs.get('class', '')} is-invalid".strip()

    @property
    def vorschlag(self) -> Warenvorschlag | None:
        """The product offered for the row: by the checks, before them by the plan."""
        if self.is_bound:
            return self.vorschlag_geprueft
        ware = (self.warenvorrat or {}).get(str(self.initial.get("vorschlag_ware") or ""))
        if ware is None:
            return None
        return Warenvorschlag(ware.pk, ware.name, services.EINSTELLEN)

    @property
    def hinweiszeilen(self) -> list[str]:
        """What the plan noted about the row, without what an error says just above it."""
        zeilen = [
            zeile
            for zeile in str(self["hinweise"].value() or "").splitlines()
            if zeile and not zeile.startswith(KLAERUNGSZEICHEN)
        ]
        if not self.is_bound:
            return zeilen
        gesagt = tuple(fehler.text for fehler in self.zeilenfehler)
        return [zeile for zeile in zeilen if not zeile.startswith(gesagt)] if gesagt else zeilen

    @property
    def klaerungen(self) -> list[str]:
        """Why the row holds the plan up, as the plan says it before the first submit.

        From then on the errors say it, and a row without one is settled.
        """
        if self.is_bound:
            return []
        return [
            zeile.removeprefix(KLAERUNGSZEICHEN)
            for zeile in str(self["hinweise"].value() or "").splitlines()
            if zeile.startswith(KLAERUNGSZEICHEN)
        ]

    @property
    def nummer_und_name(self) -> str:
        """How a message names the row, as it names an article ('Hausartikel.nummer_und_name')."""
        return gettext("%(nummer)s „%(name)s“") % {
            "nummer": self["artikelnummer"].value(),
            "name": self["name"].value(),
        }

    @property
    def warenname(self) -> str:
        """The chosen product as text. Where it is fixed, the row shows no selection field."""
        ware = (self.warenvorrat or {}).get(str(self["ware"].value() or ""))
        return str(ware) if ware is not None else ""

    def clean_gebinde(self) -> dict:
        gebinde, fehler = services.gebinde_lesen(self.cleaned_data["gebinde"])
        mengen = list(gebinde.values())
        if len(mengen) != len(set(mengen)):
            fehler.append(
                _(
                    "Jede Menge darf nur einmal vorkommen. Zwei Namen für dieselbe Menge "
                    "lassen sich beim Zählen nicht unterscheiden."
                )
            )
        if fehler:
            raise forms.ValidationError(fehler)
        return gebinde

    def clean_gebinde_datei(self) -> dict:
        """The plan wrote it. What does not read back is left out, as if the file lacked it."""
        gebinde, _fehler = services.gebinde_lesen(self.cleaned_data["gebinde_datei"])
        return gebinde

    def clean(self):
        super().clean()
        daten = self.cleaned_data
        if daten.get("vorgehen") == services.ERSETZEN and not daten.get("status_neu"):
            self.add_error("status_neu", _("Bitte wählen, womit der neue Artikel entsteht."))
        if daten.get("art") == services.KONFLIKT:
            self._teile_pruefen(daten)
        if daten.get("ware") or "ware" in self.errors:
            # The field for the name is hidden once a product is chosen
            # ('show_when.js'), and what was typed there before no longer
            # counts. Until 01/2027 the row was refused for it, with the
            # message inside the hidden part.
            daten["neuer_ware"] = ""
        self._umrechnung_pruefen(daten)
        return daten

    def _teile_pruefen(self, daten: dict) -> None:
        """What "Change" adopts on a conflict, and whether it thereby resolves it too."""
        if not self.teile_waehlbar:
            daten["uebernehmen"] = self.abweichungsliste
        if daten.get("vorgehen") != services.AKTUALISIEREN:
            return
        if not daten.get("uebernehmen"):
            self.add_error("uebernehmen", _("Bitte wählen, was übernommen wird, oder „Lassen“."))

    def _umrechnung_pruefen(self, daten: dict) -> None:
        """If the house counts in another dimension than the chosen product, the factor is needed.

        The same rule as on the house article ('pruefe_einheit'), in every
        status. Within a dimension an entry silently drops away. Asked
        wherever the row writes a house article ('schreibt_hausartikel'):
        "Leave" and "Bring back" need nothing. Nor a conflict that keeps the
        row's unit although the file names another: the question is about the
        file's unit, and the row keeps its own factor
        ('services.faktor_behalten'). Until 10/2026 the plan refused "Change"
        until a factor was typed for the file's unit, and that one then
        stood on the kept unit.
        """
        ware = daten.get("ware")
        dimension = DIMENSION_JE_KENNUNG.get(daten.get("einheit") or "")
        if (
            ware is None
            or dimension is None
            or not braucht_faktor(dimension, ware.basiseinheit.dimension)
        ):
            daten["faktor_zur_ware"] = None
            return
        behaelt_einheit = (
            daten.get("art") == services.KONFLIKT
            and services.EINHEIT in self.abweichungsliste
            and not services.uebernimmt(daten, services.EINHEIT)
        )
        if (
            services.schreibt_hausartikel(daten)
            and daten.get("faktor_zur_ware") is None
            and not behaelt_einheit
        ):
            self.add_error(
                "faktor_zur_ware",
                ValidationError(
                    services.umrechnung_erbeten(
                        ware.name, ware.basiseinheit.kurz, einheit_kurz(daten["einheit"])
                    ),
                    code=UMRECHNUNG_FEHLT,
                ),
            )

    @property
    def warenschluessel(self) -> str | None:
        """The product this row occupies, as a key ('services.warenschluessel')."""
        daten = getattr(self, "cleaned_data", {})
        # Whoever comes back or is missing from the file brings their product
        # from the stock. The row's selection then does not count.
        if self.satz is not None and (
            daten.get("vorgehen") == services.ZURUECKHOLEN or daten.get("art") == services.FEHLT
        ):
            return services.warenschluessel(self.satz.ware_id, "")
        if gewaehlt := daten.get("ware"):
            return services.warenschluessel(gewaehlt.pk, "")
        if daten.get("name"):
            return services.warenschluessel(None, services.warename(daten))
        return None


@dataclass
class Planstand:
    """How many rows of a block or product group stand on one procedure."""

    wert: str
    text: Beschriftung
    anzahl: int


def planstaende(wahl, zeilen: list) -> list[Planstand]:
    """The count per procedure, in the order of the buttons.

    Every procedure stands there, the empty ones too: the script only updates
    the numbers and hides what is zero.
    """
    anzahl: dict[str, int] = defaultdict(int)
    for form in zeilen:
        anzahl[form.stand] += 1
    return [Planstand(wert, text, anzahl[wert]) for wert, text in wahl]


def wahl_der_art(art: str) -> list[tuple[str, Beschriftung]]:
    """Every state a row of this kind can have, for the counts in the headings.

    Open can be any of them: a product chosen twice, a name that is taken.
    So can overtaken: the stock changed under the row.
    """
    return [
        (OFFEN, _("Offen")),
        *services.VORGEHEN_JE_ART.get(art, ()),
        (UEBERHOLT, _("Übersprungen")),
    ]


@dataclass
class Warengruppenblock:
    """A product group within a block of the plan."""

    name: str
    #: The procedures of the block, for the count per procedure.
    wahl: list[tuple[str, Beschriftung]]
    zeilen: list = field(default_factory=list)
    #: The heading, where it is not the name of the product group.
    titel: Beschriftung = ""

    @property
    def anzeige(self) -> str | Beschriftung:
        if self.titel:
            return self.titel
        return OHNE_WARENGRUPPE_ANZEIGE if self.name == OHNE_WARENGRUPPE else self.name

    @property
    def waehlbar(self) -> bool:
        """Whether there is anything to choose: not where the stock has overtaken every row."""
        return any(not form.ueberholt for form in self.zeilen)

    @property
    def staende(self) -> list[Planstand]:
        return planstaende(self.wahl, self.zeilen)


@dataclass
class Planblock:
    """A block of the plan: all rows of one kind, grouped by product groups.

    The first block is another one: whatever holds the plan up, of every
    kind, grouped by kind ('ZUERST').
    """

    #: The kind of the rows in it. It says which procedures they offer.
    kennung: str
    titel: Beschriftung
    gruppen: list[Warengruppenblock] = field(default_factory=list)

    @property
    def anzahl(self) -> int:
        return sum(len(gruppe.zeilen) for gruppe in self.gruppen)

    @property
    def wahl(self) -> list[tuple[str, Beschriftung]]:
        """Every state a row of the block can have. An open conflict comes first."""
        if self.zuerst:
            # Several kinds name one procedure differently ("Ändern", "Umbenennen").
            # The first name counts.
            je_wert: dict[str, Beschriftung] = {}
            for gruppe in self.gruppen:
                for wert, text in gruppe.wahl:
                    je_wert.setdefault(wert, text)
            return list(je_wert.items())
        return wahl_der_art(self.kennung)

    @property
    def zuerst(self) -> bool:
        return self.kennung == ZUERST

    @property
    def staende(self) -> list[Planstand]:
        return planstaende(self.wahl, [form for gruppe in self.gruppen for form in gruppe.zeilen])

    @property
    def vorgehen(self) -> list[tuple[str, Beschriftung]]:
        """What the button in the header of a product group offers.

        Not "Replace": that demands a second decision per row, and a bulk button
        cannot make that.
        """
        return [
            (wert, text)
            for wert, text in services.VORGEHEN_JE_ART.get(self.kennung, ())
            if wert != services.ERSETZEN
        ]


#: The fields that say which product a row occupies. Wrong, the row is not asked about it.
WARENFELDER = frozenset({"ware", "neuer_ware"})

#: The errors with which the pack field is not built anew for another product.
GEBINDE_HAENGT_AN = frozenset({"ware", "gebinde", "faktor_zur_ware", "uebernehmen"})


class BaseImportFormSet(forms.BaseFormSet):
    """The import plan as a whole.

    Sorts the rows for display into the blocks that stand one below the other
    in the form. At the top what holds the plan up, whatever kind it is:
    until 01/2027 a refused row stood marked in its place, and one had to look
    for it among hundreds. Then one block per kind of row: the conflicts,
    because they must be decided, what would arise new, below it what would
    concern an existing row otherwise.

    And watches over no product being carried twice in the house. Per house
    the partial index allows only one active or inactive house article per
    product. Two rows can contest that with each other, and a row with what
    is already in the database. Without this check both would only end when
    writing, as a server error.
    """

    #: The blocks in the order of the page. The ids are the kinds of the rows.
    #: A row stays in its block whatever is chosen, the choice shows on the row.
    #: Only a submit sorts anew ('ImportZeileForm.zuerst').
    BLOECKE = (
        (services.KONFLIKT, _("Konflikte mit dem Bestand")),
        (services.NEU, _("Neue Artikel")),
        (services.EINGESTELLT, _("Eingestellt, lässt sich zurückholen")),
        (services.UMBENANNT, _("Nummer mit anderer Bezeichnung")),
        (services.FEHLT, _("Fehlt in der Datei")),
    )

    #: The house imported into. Without it only the comparison with the
    #: database drops away, the one within the plan remains.
    haus: Haus | None = None

    def __init__(self, data=None, *args, **kwargs):
        # All products once, for all rows: for displaying the chosen one, for
        # checking on submit and as a pool for the selection in the browser.
        self.warenvorrat = {
            str(ware.pk): ware
            for ware in Ware.objects.select_related("basiseinheit", "warenfamilie")
        }
        self.warennamen = {pk: str(ware) for pk, ware in self.warenvorrat.items()}
        self.artenwahl = ImportZeileForm.artenauswahl()
        # A copy that can be written to: a row with a product chosen by hand
        # comes back with that product's packs in the field ('_gebinde_nachfuellen'),
        # and a bound form shows what its data holds. The rows share this object.
        self.beschreibbar: MutableMapping[str, Any] | None = None if data is None else data.copy()
        super().__init__(self.beschreibbar, *args, **kwargs)

    def get_form_kwargs(self, index):
        return super().get_form_kwargs(index) | {
            "warenvorrat": self.warenvorrat,
            "warennamen": self.warennamen,
            "artenwahl": self.artenwahl,
        }

    @property
    def optionen(self) -> list[dict]:
        """The selection of products, once for the whole page."""
        return [
            {
                "value": pk,
                "text": str(ware),
                # For the conversion per row: the script compares the dimension
                # of the product with that of the unit in the file.
                "dimension": ware.basiseinheit.dimension,
                "einheit": str(ware.basiseinheit.kurz),
                # For the checks while choosing ('import_checks.js').
                "name": ware.name,
                **({"ignoriert": True} if ware.ist_nicht_zaehlbar else {}),
            }
            for pk, ware in sorted(self.warenvorrat.items(), key=lambda paar: str(paar[1]))
        ]

    @property
    def belegung(self) -> dict[str, dict]:
        """Which article of the house carries which product now, for the same checks.

        Who vacates the slot depends on the choices in the plan, so the page
        takes those out itself, as '_belegte_waren' does here.
        """
        if self.haus is None:
            return {}
        return {
            str(ware_pk): {"pk": pk, "nummer": nummer or "", "name": name}
            for ware_pk, pk, nummer, name in Hausartikel.objects.filter(
                haus=self.haus, status__in=GEFUEHRT
            ).values_list("ware_id", "pk", "artikelnummer", "name")
        }

    def full_clean(self) -> None:
        super().full_clean()
        if self.is_bound:
            for form in self.forms:
                form.fehler_markieren()

    def clean(self) -> None:
        """Every check looks at every row it can judge, so one submit names all that is wrong.

        Until 01/2027 a single typing error kept the checks across the rows
        from running, and each of them hid the next: a plan came back again
        and again with something new. A row with an error at its product says
        nothing about the product it occupies, so those checks leave it out.

        A row the stock has overtaken is out of all of them ('geltende'). It
        neither vacates a slot nor takes one: what the house has now counts
        instead. Whoever waited for the product such a row was to release
        goes through if it is free by now, and is to be settled if not. That
        row still fits, so it is not skipped along. Until 01/2027 one
        overtaken row refused the whole plan, even on "Leave".
        """
        super().clean()
        if any(
            feld in form.errors for form in self.forms for feld in ("artikelnummer", "name", "art")
        ):
            # Hidden fields the page wrote itself. Without them no row can be judged.
            return
        if not self._nummern_pruefen():
            # Only a changed form has a number twice, and 'add_error' has
            # already taken the row's procedure away.
            return
        self._bestand_pruefen()
        belegt = self._belegte_waren()
        self._neue_namen_pruefen(belegt)
        gesehen: dict[str, str] = {}
        for form in self.geltende:
            daten = form.cleaned_data
            if "vorgehen" not in daten or not WARENFELDER.isdisjoint(form.errors):
                continue
            self._nicht_zaehlbar_pruefen(form)
            if "ware" in form.errors or not services.belegt_platz(daten):
                continue
            if not (ware := form.warenschluessel):
                continue
            # Whoever comes back or is missing from the file has no selection
            # field. The message then stands at the procedure.
            ohne_wahl = daten["vorgehen"] == services.ZURUECKHOLEN or daten["art"] == services.FEHLT
            feld = "vorgehen" if ohne_wahl else "ware"
            if (erste := gesehen.get(ware)) is not None:
                form.add_error(
                    feld,
                    ValidationError(
                        _(
                            "Dieselbe Ware wird schon von %(erste)s geführt. Ein Haus führt sie "
                            "nur einmal. Hier entweder eine eigene Ware benennen oder "
                            "die Zeile eingestellt anlegen."
                        ),
                        code=DOPPELT,
                        params={"erste": erste},
                    ),
                )
                continue
            nummer = services.ware_im_schluessel(ware)
            inhaber = belegt.get(nummer) if nummer is not None else None
            if inhaber is not None and inhaber.pk != daten.get("vorhanden_pk"):
                form.add_error(
                    feld,
                    ValidationError(
                        _("%(haus)s führt diese Ware schon unter %(artikel)s."),
                        code=GEFUEHRTE_WARE,
                        params={"haus": self.haus, "artikel": inhaber.nummer_und_name},
                    ),
                )
                # Not remembered: the occupant may stand further down as
                # missing from the file, and nothing is wrong with that row.
                continue
            gesehen[ware] = daten["artikelnummer"]
        # Both last: they mark the procedure or the packs, which the checks above still read.
        self._einheitenwechsel_pruefen()
        self._gebinde_nachfuellen()

    def _gebinde_nachfuellen(self) -> None:
        """A product chosen by hand comes back with its own packs in the field, to be checked first.

        The field shows the packs of the product the plan suggested
        ('gebinde_von'), or only the file's quantities. Adopting reconciles the
        chosen product's packs with it: what is missing goes inactive, in
        every house, and what stands there is added. For another product that
        would retire its packs and hand it those of the suggested one (until
        10/2026). So the row comes back with the field the plan would have
        shown for the chosen product, and only the next submit writes it.

        The same for a factor other than the one the field was converted with
        ('gebinde_faktor'): read back with it, every pack of the product would
        arise a second time with a slightly different quantity. And a new
        product gets only what the file brings, not the suggested one's packs
        (both until 10/2026).
        """
        if self.beschreibbar is None:
            return
        for form in self.geltende:
            daten = form.cleaned_data
            ware = daten.get("ware")
            if not GEBINDE_HAENGT_AN.isdisjoint(form.errors) or not services.schreibt_gebinde(
                daten
            ):
                # What is missing decides which packs belong here, or the
                # typed text itself does not read. Either comes back as it is.
                continue
            if ware is None:
                self._feld_der_datei(form)
                continue
            if ware.pk == daten.get("gebinde_von") and daten.get("faktor_zur_ware") == daten.get(
                "gebinde_faktor"
            ):
                continue
            feld, hinweise = services.gebindefeld_fuer(
                ware,
                daten.get("gebinde_datei") or {},
                daten.get("einheit") or "",
                daten.get("faktor_zur_ware"),
            )
            faktor = daten.get("faktor_zur_ware")
            if feld == daten.get("gebinde"):
                # The field already says what the plan would have shown. Nothing to check.
                daten["gebinde_von"], daten["gebinde_faktor"] = ware.pk, faktor
                continue
            neu_berechnet = ware.pk == daten.get("gebinde_von")
            self.beschreibbar[form.add_prefix("gebinde")] = services.gebinde_text(feld)
            self.beschreibbar[form.add_prefix("gebinde_von")] = str(ware.pk)
            self.beschreibbar[form.add_prefix("gebinde_faktor")] = (
                "" if faktor is None else str(faktor)
            )
            meldung = (
                _(
                    "Die Umrechnung ist eine andere als im Plan. Im Feld stehen jetzt die "
                    "Gebinde von „%(ware)s“ mit ihr umgerechnet. Bitte prüfen und erneut "
                    "übernehmen."
                )
                if neu_berechnet
                else _(
                    "Gewählt ist „%(ware)s“. Im Feld stehen jetzt ihre Gebinde und die aus "
                    "der Datei. Bitte prüfen und erneut übernehmen."
                )
            )
            form.add_error(
                "gebinde",
                [
                    ValidationError(str(text), code=NUR_PRUEFEN)
                    for text in (meldung % {"ware": ware.name}, *hinweise)
                ],
            )

    def _feld_der_datei(self, form: ImportZeileForm) -> None:
        """A new product arises: the field holds only what the file brings."""
        assert self.beschreibbar is not None
        daten = form.cleaned_data
        if daten.get("gebinde_von") is None:
            return
        datei = daten.get("gebinde_datei") or {}
        self.beschreibbar[form.add_prefix("gebinde")] = services.gebinde_text(datei)
        self.beschreibbar[form.add_prefix("gebinde_von")] = ""
        self.beschreibbar[form.add_prefix("gebinde_faktor")] = ""
        if datei == daten.get("gebinde"):
            daten["gebinde_von"] = daten["gebinde_faktor"] = None
            return
        form.add_error(
            "gebinde",
            ValidationError(
                _(
                    "Angelegt wird eine neue Ware. Im Feld stehen jetzt nur die Gebinde aus der "
                    "Datei. Bitte prüfen und erneut übernehmen."
                ),
                code=NUR_PRUEFEN,
            ),
        )

    def _nummern_pruefen(self) -> bool:
        """Every number once. Says whether that holds."""
        alle_einmal = True
        nummern: set[str] = set()
        for form in self.forms:
            nummer = form.cleaned_data["artikelnummer"]
            if nummer in nummern:
                form.add_error(
                    "vorgehen",
                    _("%(nummer)s steht mehrfach im Plan.") % {"nummer": nummer},
                )
                alle_einmal = False
            nummern.add(nummer)
        return alle_einmal

    def _bestand_pruefen(self) -> None:
        """Which rows are still as the house has it ('checks.wie_eingeordnet').

        The row a check finds is kept on the form ('satz'): the later checks
        and adopting work on it. A row that no longer fits is overtaken, and
        its errors go: nobody has to correct what is skipped anyway.
        """
        if self.haus is None:
            return
        saetze = services.saetze_je_nummer(
            self.haus, {form.cleaned_data["artikelnummer"] for form in self.forms}
        )
        for form in self.forms:
            daten = form.cleaned_data
            passt, satz = checks.wie_eingeordnet(daten, saetze.get(daten["artikelnummer"], []))
            if passt:
                form.satz = satz
            else:
                form.ueberholt = True
                form.errors.clear()

    def _einheitenwechsel_pruefen(self) -> None:
        """A row that would adopt the file's unit waits while an inventory holds numbers in the old.

        The rule of the house article ('Hausartikel.pruefe_einheitenwechsel'):
        target, open target stock line and difference by hand are numbers in
        the house's unit, and a new one would read them anew. Leave or adopt
        the rest, then change after closing.
        """
        for form in self.geltende:
            daten = form.cleaned_data
            satz = form.satz
            if (
                satz is None
                or "uebernehmen" in form.errors
                or daten.get("vorgehen") != services.AKTUALISIEREN
                or not services.uebernimmt(daten, services.EINHEIT)
                or daten.get("einheit") == satz.basiseinheit.kennung
            ):
                continue
            if inventuren := satz.einheit_gebunden_in():
                form.add_error(
                    "vorgehen", einheit_gebunden(satz.name, inventuren, satz.basiseinheit)
                )

    def _neue_namen_pruefen(self, belegt: dict[int, Hausartikel]) -> None:
        """A new product needs a name that does not exist yet.

        The same designation under another number is fine as a house article.
        But the **product** is found by name: if it stayed, the row would
        silently land on the existing product, the one the plan precisely did
        not preselect because the house already carries it under another number.

        If the house carries it, the message says so right away. Until 01/2027
        it said "choose it above", and whoever did was told only then that
        the house carries it under another number.
        """
        vorhandene = {ware.name.lower(): ware for ware in self.warenvorrat.values()}
        im_plan = {
            form.cleaned_data["ware"].pk: form.cleaned_data["artikelnummer"]
            for form in self.geltende
            if form.cleaned_data.get("ware") and services.belegt_platz(form.cleaned_data)
        }
        for form in self.geltende:
            daten = form.cleaned_data
            if (
                daten.get("ware")
                or "ware" in form.errors
                or not services.schreibt_hausartikel(daten)
                or (ware := vorhandene.get(services.warename(daten).lower())) is None
            ):
                continue
            inhaber = belegt.get(ware.pk)
            nummer = im_plan.get(ware.pk)
            if inhaber is not None and inhaber.pk != daten.get("vorhanden_pk"):
                nummer = inhaber.artikelnummer or inhaber.name
            if nummer is None or not services.belegt_platz(daten):
                meldung = _(
                    "Eine Ware „%(name)s“ gibt es schon. Ist es dieselbe, bitte auswählen. "
                    "Sonst braucht die neue einen eigenen Namen."
                )
                art = NAME_VERGEBEN
                form.vorschlag_geprueft = Warenvorschlag(ware.pk, ware.name)
            else:
                art = NAME_GEFUEHRT
                meldung = _(
                    "Die Ware „%(name)s“ führt %(haus)s schon unter %(nummer)s. Diese Zeile "
                    "braucht unter der Auswahl einen eigenen Namen."
                )
                if daten["art"] == services.NEU:
                    form.vorschlag_geprueft = Warenvorschlag(
                        ware.pk, ware.name, services.EINSTELLEN
                    )
            form.add_error(
                "neuer_ware",
                ValidationError(
                    meldung,
                    code=art,
                    params={"name": ware.name, "haus": self.haus, "nummer": nummer},
                ),
            )

    @staticmethod
    def _nicht_zaehlbar_pruefen(form) -> None:
        """Ignored is the product, and thus in every house.

        A product from "Not countable" therefore cannot be created active. Whether
        an ignored row may take its product there, adopting asks once more
        ('services.checks').
        """
        daten = form.cleaned_data
        vorgehen = daten["vorgehen"]
        # A missing row chooses no product, it keeps its own.
        if (gewaehlt := daten.get("ware")) is None or daten["art"] == services.FEHLT:
            return
        if vorgehen in (services.UEBERGEHEN, services.ZURUECKHOLEN):
            return
        ignorieren = (
            vorgehen != services.AKTUALISIEREN
            and services.status_der_zeile(daten) == services.IGNORIEREN
        )
        if gewaehlt.ist_nicht_zaehlbar and services.belegt_platz(daten):
            form.add_error(
                "ware",
                ValidationError(
                    _(
                        "„%(name)s“ gehört zu „Nicht zählbar“. Entweder „Nicht zählbar“ wählen "
                        "oder eine andere Ware wählen."
                    ),
                    code=NICHT_ZAEHLBARE_WARE,
                    params={"name": gewaehlt.name},
                ),
            )
        elif ignorieren and (meldungen := checks.nicht_zaehlbar_verwehrt(gewaehlt)):
            form.add_error("ware", meldungen)

    def _belegte_waren(self) -> dict[int, Hausartikel]:
        """Per product the row that occupies it in the house, without those vacating their slot."""
        if self.haus is None:
            return {}
        # Whoever vacates their slot here no longer counts as occupant.
        ersetzt = set()
        zurueck = set()
        for form in self.geltende:
            daten = form.cleaned_data
            if daten.get("vorgehen") == services.ERSETZEN:
                ersetzt.add(daten.get("vorhanden_pk"))
            elif (
                daten.get("art") == services.FEHLT and daten.get("vorgehen") == services.EINSTELLEN
            ):
                ersetzt.add(daten.get("vorhanden_pk"))
            elif daten.get("vorgehen") == services.ZURUECKHOLEN:
                # Whoever currently carries the number is discontinued in the process.
                zurueck.add(daten["artikelnummer"])
        return {
            artikel.ware_id: artikel
            for artikel in Hausartikel.objects.filter(haus=self.haus, status__in=GEFUEHRT)
            .exclude(pk__in=ersetzt)
            .exclude(artikelnummer__in=zurueck)
        }

    @property
    def offene_konflikte(self) -> int:
        return sum(form.ist_offener_konflikt for form in self.forms)

    @property
    def zu_klaeren(self) -> list[ImportZeileForm]:
        """The rows that hold the plan up, beside the open conflicts."""
        return [form for form in self.forms if form.zuerst]

    @property
    def geltende(self) -> list[ImportZeileForm]:
        """The rows that still fit the stock. Only these are checked and adopted."""
        return [form for form in self.forms if not form.ueberholt]

    @property
    def ueberholte(self) -> list[ImportZeileForm]:
        """The rows that no longer fit the stock, after an import elsewhere say."""
        return [form for form in self.forms if form.ueberholt]

    @property
    def uebersprungene(self) -> list[ImportZeileForm]:
        """The overtaken rows that would have changed something. "Leave" misses nothing."""
        return [
            form
            for form in self.ueberholte
            if form.cleaned_data.get("vorgehen") != services.UEBERGEHEN
        ]

    @property
    def erledigt(self) -> bool:
        """Nothing is left to adopt. The plan is over, and so is its draft.

        No row fits the stock any more, or those that do all stand on
        "Leave" while others are skipped. That is the usual case once someone
        else has imported the same file: what the file lacks still fits. An
        open conflict or an error may still change something. Without a
        skipped row "Leave" everywhere is a choice like any other.
        """
        if not self.geltende:
            return bool(self.forms)
        return bool(self.uebersprungene) and all(
            form.cleaned_data.get("vorgehen") == services.UEBERGEHEN for form in self.geltende
        )

    def bloecke(self) -> list[Planblock]:
        """The rows per block and within it per product group.

        Only blocks and product groups that contain something are there. Rows
        never move between them in the browser, so an empty one would never fill.
        """
        zeilen: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
        zuerst: dict[str, list] = defaultdict(list)
        for form in self.forms:
            if form.zuerst:
                zuerst[form.zeilenart].append(form)
            else:
                zeilen[form.zeilenart][form.warengruppenname].append(form)
        gezeigt = []
        if zuerst:
            gezeigt.append(
                Planblock(
                    ZUERST,
                    _("Zuerst klären: So lässt sich der Plan nicht übernehmen"),
                    [
                        Warengruppenblock(art, wahl_der_art(art), zuerst[art], titel)
                        for art, titel in self.BLOECKE
                        if zuerst[art]
                    ],
                )
            )
        for kennung, titel in self.BLOECKE:
            if not zeilen[kennung]:
                continue
            block = Planblock(kennung, titel)
            block.gruppen = [
                Warengruppenblock(name, block.wahl, zeilen[kennung][name])
                for name in sorted(zeilen[kennung])
            ]
            gezeigt.append(block)
        return gezeigt


# Django's default takes at most 2,000 rows back and shows only those again
# ('absolute_max'). The plan refuses more before it is shown ('plan_zu_gross').
ImportFormSet = cast(
    "type[BaseImportFormSet]",
    forms.formset_factory(
        ImportZeileForm,
        formset=BaseImportFormSet,
        extra=0,
        max_num=HOECHSTENS_PLANZEILEN,
        absolute_max=HOECHSTENS_PLANZEILEN,
    ),
)


class GebindefeldForm(forms.Form):
    """What the script of the plan sends to ask for the packs of a chosen product.

    The answer is what the formset would fill in on submit
    ('BaseImportFormSet._gebinde_nachfuellen'), from the same function: with
    it in the field, the row is not sent back for it.
    """

    ware = forms.ModelChoiceField(queryset=Ware.objects.select_related("basiseinheit"))
    einheit = forms.CharField(required=False)
    faktor_zur_ware = Dezimalfeld(
        required=False,
        localize=True,
        max_digits=FAKTOR_STELLEN_GESAMT,
        decimal_places=FAKTOR_NACHKOMMASTELLEN,
        min_value=FAKTOR_MINDESTENS,
    )
    gebinde_datei = forms.CharField(required=False)

    def feld(self) -> dict[str, Any]:
        """The field's text, whose packs they are, with which factor, and the hints."""
        daten = self.cleaned_data
        ware, einheit = daten["ware"], daten["einheit"]
        datei, _fehler = services.gebinde_lesen(daten["gebinde_datei"])
        dimension = DIMENSION_JE_KENNUNG.get(einheit)
        quer = dimension is not None and braucht_faktor(dimension, ware.basiseinheit.dimension)
        faktor = daten["faktor_zur_ware"] if quer else None
        gebinde, hinweise = services.gebindefeld_fuer(ware, datei, einheit, faktor)
        # Without the conversion the field cannot show the product's packs. It
        # is asked for again once that is typed.
        vollstaendig = not quer or faktor is not None
        return {
            "gebinde": services.gebinde_text(gebinde),
            "gebinde_von": str(ware.pk) if vollstaendig else "",
            "gebinde_faktor": "" if faktor is None else str(faktor),
            "hinweise": [str(text) for text in hinweise],
        }
