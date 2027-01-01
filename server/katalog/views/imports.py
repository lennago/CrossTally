"""The two-step article import per house: read file, show plan, adopt."""

from http import HTTPStatus

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View
from django.views.generic import (
    FormView,
)

from django_project.navigation import PfadMixin, Station, haus_pfad
from django_project.views import (
    IMPORT_FERTIG,
    MAX_FEHLERMELDUNGEN,
    gekuerzt,
    meldungen_gekuerzt,
)
from organisation.models import Haus

from ..formats import FORMATE, STANDARD, Lesefehler
from ..forms import (
    HOECHSTENS_PLANZEILEN,
    PLAN_PRAEFIX,
    ArtikelImportForm,
    GebindefeldForm,
    ImportFormSet,
    hinweistext,
    plan_zu_gross,
)
from ..services import KONFLIKT, Randnotiz, ausfuehren, planen


def importmeldung(bericht) -> str:
    """What the import did, without what it did not do.

    The sentence once named every count. After a small file it was a row of
    zeros with two numbers in it.
    """
    neu = len(bericht.artikel_neu)
    davon = [
        text % {"anzahl": anzahl}
        for anzahl, text in (
            (len(bericht.artikel_inaktiv), _("%(anzahl)s inaktiv")),
            (len(bericht.artikel_eingestellt), _("%(anzahl)s eingestellt")),
            (len(bericht.artikel_ignoriert), _("%(anzahl)s nicht zählbar")),
        )
        if anzahl
    ]
    waren, gruppen = len(bericht.ware_neu), len(bericht.warengruppen_neu)
    teile = [
        (
            neu,
            _("%(anzahl)s Artikel neu (davon %(davon)s)") if davon else _("%(anzahl)s Artikel neu"),
        ),
        (len(bericht.artikel_geaendert), _("%(anzahl)s geändert")),
        (len(bericht.artikel_ersetzt), _("%(anzahl)s ersetzt")),
        (len(bericht.artikel_zurueckgeholt), _("%(anzahl)s zurückgeholt")),
        (bericht.uebergangen, _("%(anzahl)s gelassen")),
        (len(bericht.artikel_fehlend_inaktiv), _("%(anzahl)s fehlende auf inaktiv")),
        (len(bericht.artikel_fehlend_eingestellt), _("%(anzahl)s fehlende auf eingestellt")),
        (waren, ngettext("%(anzahl)s Ware neu", "%(anzahl)s Waren neu", waren)),
        (
            gruppen,
            ngettext("%(anzahl)s Warengruppe neu", "%(anzahl)s Warengruppen neu", gruppen),
        ),
        (bericht.gebinde_neu, _("%(anzahl)s Gebinde neu")),
        (bericht.gebinde_umbenannt, _("%(anzahl)s Gebinde umbenannt")),
        (bericht.gebinde_stillgelegt, _("%(anzahl)s Gebinde auf inaktiv")),
        (bericht.gebinde_reaktiviert, _("%(anzahl)s Gebinde wieder aktiv")),
    ]
    getan = [
        text % {"anzahl": anzahl, "davon": ", ".join(davon)} for anzahl, text in teile if anzahl
    ]
    if not getan:
        return _("Der Import hat nichts geändert.")
    return _("Import übernommen: %(getan)s.") % {"getan": ", ".join(getan)}


def zeilen_nennen(zeilen) -> str:
    """Rows of the plan by number and name in one sentence, the first ones of many."""
    namen = ", ".join(zeile.nummer_und_name for zeile in zeilen[:MAX_FEHLERMELDUNGEN])
    rest = len(zeilen) - MAX_FEHLERMELDUNGEN
    if rest <= 0:
        return namen
    return _("%(namen)s und %(anzahl)s weitere") % {"namen": namen, "anzahl": rest}


class HausartikelImportView(PfadMixin, FormView):
    """Read in the article master of a house, in two steps.

    The first step reads the file and shows the plan. Nothing is written. The
    second takes the filled-in form and creates what is there. Both hang on
    the same address, distinguished by the hidden field 'schritt'. That way
    the way back on an error stays short.
    """

    form_class = ArtikelImportForm
    template_name = "katalog/import.html"
    plan_template = "katalog/import_plan.html"

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.haus = get_object_or_404(Haus, pk=kwargs["haus_pk"])

    def standard_pfad(self):
        return haus_pfad(self.haus)

    def get_context_data(self, **kwargs):
        # The help names the limit of a plan ('templates/help/<sprache>/import.html').
        return super().get_context_data(**kwargs) | {
            "haus": self.haus,
            "hoechstens_planzeilen": HOECHSTENS_PLANZEILEN,
        }

    def post(self, request, *args, **kwargs):
        if request.POST.get("schritt") in ("uebernehmen", "entwurf"):
            return self.uebernehmen(request)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        """Step 1: read and show the plan."""
        try:
            tabelle = form.cleaned_data["format"].artikelstamm_lesen(
                form.cleaned_data["datei"], self.haus.name
            )
        except Lesefehler as fehler:
            form.add_error("datei", str(fehler))
            return self.form_invalid(form)

        format = form.cleaned_data["format"]
        plan, uebergangen = planen(tabelle, self.haus, format)
        initial = self._initial(plan)
        if grund := plan_zu_gross(initial):
            # Before the plan is shown: sent back, the server would refuse it
            # whole ('plan_zu_gross'). The messages about skipped rows come
            # again with the smaller files.
            form.add_error("datei", grund)
            return self.form_invalid(form)
        rest = _("… und %(anzahl)s weitere übergangene Zeilen.")
        if not plan:
            meldungen_gekuerzt(self.request, uebergangen, rest)
            # Either the file was empty, or the house already carries everything
            # exactly so. The message above says that then.
            messages.info(self.request, _("In der Datei steht nichts, was zu entscheiden wäre."))
            return self.form_invalid(form)

        formset = ImportFormSet(prefix=PLAN_PRAEFIX, initial=initial)
        formset.haus = self.haus
        return self.plan_zeigen(
            formset,
            format.kennung,
            hinweise=gekuerzt([t for t in uebergangen if not isinstance(t, Randnotiz)], rest),
            randnotizen=[text for text in uebergangen if isinstance(text, Randnotiz)],
        )

    @staticmethod
    def _initial(plan) -> list[dict]:
        return [
            {
                "artikelnummer": satz.artikelnummer,
                "warengruppe": satz.warengruppe,
                "einheit": satz.einheit,
                "art": satz.art,
                "vorhanden_pk": satz.vorhanden_pk,
                "name": satz.name,
                "ware": satz.ware_pk,
                "inventurart": satz.inventurart,
                "gebinde": satz.gebindetext,
                "gebinde_von": satz.gebinde_von,
                "gebinde_faktor": satz.gebinde_faktor,
                "gebinde_datei": satz.gebinde_dateitext,
                # What the house's row already carries, as the hint says
                # ('_umrechnung_anmerken'). The field's packs were converted with it.
                "faktor_zur_ware": satz.faktor_zur_ware,
                # On a conflict nothing is preselected: "Leave" would look like
                # decided, and the row would be there again on the next import.
                "vorgehen": "" if satz.art == KONFLIKT else satz.vorgehen,
                "status_neu": satz.status_neu,
                "hinweise": hinweistext(satz.hinweise),
                "abweichungen": ",".join(satz.abweichungen),
                # For the first look only, neither rides along: on submit the
                # checks say it anew ('BaseImportFormSet').
                "zu_klaeren": satz.zu_klaeren,
                "vorschlag_ware": satz.vorschlag_ware,
                # With "Change" everything is meant at first. Deselected is what should stay.
                "uebernehmen": list(satz.abweichungen),
            }
            for satz in plan
        ]

    def plan_zeigen(
        self, formset, kennung: str, *, hinweise=(), randnotizen=(), ablehnung=(), entwurf=False
    ):
        """The plan, including the format's id: it rides along as a hidden field.

        Between the two steps lies no server state, and the new rows should know
        which system they came from.

        'hinweise' (what is not in the plan) and 'ablehnung' (why it came back)
        stand on the page above the rows. As messages they floated over the
        middle of the plan and covered what one came for (until 01/2027).
        'randnotizen' are the hints nobody has to act on. Rows the stock has
        overtaken are named as well, they are skipped. If nothing is left to
        adopt ('BaseImportFormSet.erledigt'), only that is said: reading the
        file in anew is all that helps, and the page takes the draft out of
        the browser.
        """
        kontext = self.get_context_data(
            formset=formset,
            format=kennung,
            hinweise=hinweise,
            randnotizen=randnotizen,
            ablehnung=ablehnung,
            entwurf=entwurf,
            ueberholt=self._ueberholt(formset.ueberholte),
        )
        # The plan is the second step, below the page for choosing the file.
        kontext["pfad"] = [
            *haus_pfad(self.haus),
            Station(_("Import"), reverse("hausartikel_import", args=[self.haus.pk])),
        ]
        return self.response_class(
            request=self.request,
            template=[self.plan_template],
            context=kontext,
            using=self.template_engine,
        )

    def uebernehmen(self, request):
        """Step 2: write what is in the form.

        Or only look at it ('schritt' = 'entwurf'): the browser brings back
        what it had put aside ('import_draft.js'). Nothing of it is
        believed, it goes through the same checks, and nothing is written even
        if all of them pass.
        """
        formset = ImportFormSet(request.POST, prefix=PLAN_PRAEFIX)
        formset.haus = self.haus
        # Not believed but looked up: a foreign id would otherwise fall as
        # source into every new row.
        kennung = request.POST.get("format", "")
        if kennung not in FORMATE:
            kennung = STANDARD
        gueltig = formset.is_valid()
        if request.POST.get("schritt") == "entwurf":
            return self.plan_zeigen(formset, kennung, entwurf=True)
        if formset.erledigt:
            return self.plan_zeigen(formset, kennung)
        if not gueltig:
            ablehnung = [self._abgelehnt(formset)]
            if offen := formset.offene_konflikte:
                ablehnung.append(
                    _(
                        "Offene Konflikte: %(offen)s. Übernommen wird erst, wenn über jeden "
                        "entschieden ist."
                    )
                    % {"offen": offen}
                )
            return self.plan_zeigen(formset, kennung, ablehnung=ablehnung)

        # Only the rows that fit: one overtaken row that writes would refuse the
        # whole import under the locks ('_bestand_unter_der_sperre').
        bericht = ausfuehren([form.cleaned_data for form in formset.geltende], self.haus, kennung)
        if bericht.abgelehnt:
            # The stock changed since the check just above. Checked anew, the
            # plan shows which rows that concerns. Until 01/2027 this counted as
            # adopted, and the browser threw the draft away.
            neu = ImportFormSet(request.POST, prefix=PLAN_PRAEFIX)
            neu.haus = self.haus
            neu.is_valid()
            return self.plan_zeigen(
                neu,
                kennung,
                ablehnung=[
                    _(
                        "Übernommen wurde nichts. Der Bestand hat sich in diesem Moment geändert. "
                        "Der Plan ist neu geprüft. Sieh ihn durch und übernimm ihn noch einmal."
                    )
                ],
            )
        self._melden(bericht)
        if uebersprungen := formset.uebersprungene:
            messages.warning(request, self._uebersprungen(uebersprungen))
        request.session[IMPORT_FERTIG] = self.haus.pk
        return redirect(self.haus.get_absolute_url())

    @staticmethod
    def _ueberholt(zeilen) -> str:
        """What the plan says about its overtaken rows before it is adopted. Empty without one."""
        if not zeilen:
            return ""
        return ngettext(
            "%(anzahl)s Zeile passt nicht mehr zum Bestand und wird übersprungen: %(zeilen)s. "
            "Vermutlich wurde inzwischen importiert oder etwas geändert. Die übrigen "
            "Zeilen betrifft das nicht.",
            "%(anzahl)s Zeilen passen nicht mehr zum Bestand und werden übersprungen: "
            "%(zeilen)s. Vermutlich wurde inzwischen importiert oder etwas geändert. Die "
            "übrigen betrifft das nicht.",
            len(zeilen),
        ) % {"anzahl": len(zeilen), "zeilen": zeilen_nennen(zeilen)}

    @staticmethod
    def _uebersprungen(zeilen) -> str:
        """What was not adopted, by name, apart from the message about what was."""
        return ngettext(
            "%(anzahl)s Zeile wurde übersprungen, weil sich der Bestand dort seit dem Einlesen "
            "geändert hat: %(zeilen)s. Was davon noch offen ist, zeigt der Plan, wenn du die "
            "Datei neu einliest.",
            "%(anzahl)s Zeilen wurden übersprungen, weil sich der Bestand dort seit dem "
            "Einlesen geändert hat: %(zeilen)s. Was davon noch offen ist, zeigt der Plan, wenn "
            "du die Datei neu einliest.",
            len(zeilen),
        ) % {"anzahl": len(zeilen), "zeilen": zeilen_nennen(zeilen)}

    @staticmethod
    def _abgelehnt(formset) -> str:
        """How many rows hold the plan up, and where they are. Open conflicts are counted apart."""
        anzahl = len(formset.zu_klaeren)
        if not anzahl:
            return _("Es wurde nichts angelegt.")
        return ngettext(
            "%(anzahl)s Zeile ist noch zu klären. Sie steht jetzt ganz oben. Es wurde nichts "
            "angelegt.",
            "%(anzahl)s Zeilen sind noch zu klären. Sie stehen jetzt ganz oben. Es wurde nichts "
            "angelegt.",
            anzahl,
        ) % {"anzahl": anzahl}

    def _melden(self, bericht) -> None:
        messages.success(self.request, importmeldung(bericht))
        meldungen_gekuerzt(self.request, bericht.fehler, _("… und %(anzahl)s weitere Hinweise."))


class ImportGebindeView(View):
    """The pack field for a product chosen in the plan, for the script of the page.

    Without it every product chosen by hand cost a round: adopting sent the
    row back with the product's packs, and only the next one wrote
    ('BaseImportFormSet._gebinde_nachfuellen'). Now they stand in the field at
    once and are checked there. The server keeps that check for whoever
    submits before the answer is here. Writes nothing.

    Asked by POST, because the packs of the file go along and can be long.
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        get_object_or_404(Haus, pk=kwargs["haus_pk"])
        form = GebindefeldForm(request.POST)
        if not form.is_valid():
            return JsonResponse({}, status=HTTPStatus.BAD_REQUEST)
        return JsonResponse(form.feld())
