"""What the views of all apps share.

The return after an action, the frame of the row buttons, lists with a
filter form, forms with inline formsets, and views a script calls
('NurAngemeldet'). The module lies in the project
package because catalog and inventory both build on it. The inventory should
not reach into the catalog's views for that.
"""

from http import HTTPStatus
from typing import Any

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import TemplateView
from django.views.generic.detail import SingleObjectMixin

from organisation.models import Erscheinungsbild

from .list_filters import ListenFilterForm
from .middleware import im_hintergrund
from .mixin_bases import AnsichtBasis, ModellformularAnsichtBasis
from .textformat import als_html

#: This many hints of a report are reported individually, the rest as a number.
MAX_FEHLERMELDUNGEN = 10


def meldungen_gekuerzt(request, texte, rest_vorlage, stufe: int = messages.WARNING) -> None:
    """The first hints of a report as messages, the rest as one sentence with their number.

    'rest_vorlage' is the caller's sentence with '%(anzahl)s': what the rest
    consists of (skipped rows, hints, unreadable rows) differs per report.
    """
    for text in gekuerzt(texte, rest_vorlage):
        messages.add_message(request, stufe, text)


#: In the session after an import: the house whose draft in the browser is done
#: with ('static/js/import_draft.js'). The page of the house takes it out.
IMPORT_FERTIG = "import_fertig"


def gekuerzt(texte, rest_vorlage) -> list[str]:
    """The same as a list, for a page that shows the hints in their place ('import_plan.html')."""
    texte = [str(text) for text in texte]
    rest = len(texte) - MAX_FEHLERMELDUNGEN
    if rest <= 0:
        return texte
    return [*texte[:MAX_FEHLERMELDUNGEN], str(rest_vorlage % {"anzahl": rest})]


def zurueck_zu(request, standard: str) -> str:
    """Where to go after an action triggered from within a list.

    The row sends the address of its list along as 'weiter', including filters
    and page number. Without that one would land on page one without filters
    after every button press, and a pass through two hundred articles would be
    impossible.

    'weiter' is user input: foreign targets are discarded, otherwise the button
    would be an open redirect.
    """
    return sicheres_ziel(request, request.POST.get("weiter") or "") or standard


def sicheres_ziel(request, ziel: str) -> str:
    """'ziel' if it stays on this site, otherwise empty.

    Also for a 'weiter' that comes with a link and ends up in a form and its
    "Cancel" (the creating of a house article, 'HausartikelCreateView').
    Only a path from the root, as 'get_full_path' gives it: a word without a
    slash is for 'redirect()' the name of a view, and an unknown one a server
    error.
    """
    if ziel.startswith("/") and url_has_allowed_host_and_scheme(
        ziel, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return ziel
    return ""


class NurAngemeldet(LoginRequiredMixin, AnsichtBasis):
    """'LoginRequiredMixin', but a script hears 401 and not the sign-in page.

    For every view under '/accounts/' that a script calls ('im_hintergrund').
    'fetch' follows the redirect by itself, and the sign-in page answers 200:
    the script would take that page for its answer. The text for the 401
    stands in the page, in its language ('components/passkey_script.html'),
    because without a session the server no longer knows the account's.
    """

    def handle_no_permission(self):
        if im_hintergrund(self.request) and not self.request.user.is_authenticated:
            return HttpResponse(status=HTTPStatus.UNAUTHORIZED)
        return super().handle_no_permission()


def fehler_melden(request, fehler: ValidationError) -> None:
    """Every text of a 'ValidationError' as an error message of its own."""
    for text in fehler.messages:
        messages.error(request, text)


class Zeilenaktion(SingleObjectMixin, View):
    """A button on a row: execute, report, back to the list.

    The buttons in the lists (status, scope, weighing …) are all built the
    same: a POST on the row, then back to where the button was ('zurueck_zu').
    The models watch themselves over what is allowed. A 'ValidationError'
    becomes a message here instead of an error page.

    Subclasses write 'ausfuehren' and report in it themselves what happened.
    """

    def standardziel(self, satz) -> str:
        """Where to go when the row sends no 'weiter'."""
        return satz.get_absolute_url()

    def ausfuehren(self, satz) -> None:
        raise NotImplementedError

    def post(self, request, *args, **kwargs):
        satz = self.get_object()
        ziel = zurueck_zu(request, self.standardziel(satz))
        try:
            self.ausfuehren(satz)
        except ValidationError as fehler:
            fehler_melden(request, fehler)
        return redirect(ziel)


class MeldetGespeichert(ModellformularAnsichtBasis):
    """A form that says so once it has saved.

    Until 12/2026 only the buttons in the lists reported, and after "Save" one
    stood on another page and had to look whether the change was there. It
    hangs on 'post' and not on 'form_valid': several forms save in a
    transaction of their own, and what is taken back must not be reported.
    """

    object: Any

    def post(self, request, *args, **kwargs):
        antwort = super().post(request, *args, **kwargs)
        if antwort.status_code == HTTPStatus.FOUND:
            gespeichert_melden(request, self.object)
        return antwort


class NeuAnlegen(ModellformularAnsichtBasis):
    """For the pages that create a record: typing starts at once, and the next one is a button away.

    The cursor stands in the first text field, or in the first one the server
    refused. "Create and next" comes back to an empty page of the same kind.
    """

    #: What the second button sends ('components/form_page.html').
    NOCH_EINS = "noch_eins"

    def get_context_data(self, **kwargs):
        kontext = super().get_context_data(**kwargs)
        kontext["noch_eins"] = self.NOCH_EINS
        form = kontext["form"]
        texte = [feld for feld in form.visible_fields() if wird_getippt(feld)]
        abgelehnt = [feld for feld in texte if form.is_bound and feld.errors]
        for feld in (abgelehnt or texte)[:1]:
            feld.field.widget.attrs["autofocus"] = True
        return kontext

    def get_success_url(self):
        if self.NOCH_EINS in self.request.POST:
            return self.request.path
        return super().get_success_url()


def wird_getippt(feld) -> bool:
    """Whether a form field is one to type in: no selection, no tick."""
    return isinstance(feld.field.widget, (forms.TextInput, forms.Textarea))


def gespeichert_melden(request, satz) -> None:
    """The sentence after "Save", the same for every record."""
    name = getattr(satz, "anzeigename", None) or getattr(satz, "name", None) or satz
    messages.success(request, _("„%(name)s“ ist gespeichert.") % {"name": name})


class _FormsetUngueltig(Exception):
    def __init__(self, formsets):
        self.formsets = formsets
        super().__init__("Formset ungültig")


class InlineFormsetMixin(ModellformularAnsichtBasis):
    """CreateView/UpdateView with one or more inline formsets.

    The parent row is saved first so the formsets can validate against a real
    instance: 'Gebinde.clean()' and 'ErwartungGebinde.clean()' bail out early
    without a set foreign key. If a formset is invalid, the transaction takes
    the parent row back.
    """

    #: Name in the template -> formset class
    formset_classes: dict = {}

    def get_formsets(self, instance=None, **kwargs) -> dict:
        if instance is None:
            instance = self.object
        return {
            name: klasse(instance=instance, prefix=name, **kwargs)
            for name, klasse in self.formset_classes.items()
        }

    def get_context_data(self, **kwargs):
        kontext = super().get_context_data(**kwargs)
        kontext.setdefault("formsets", self.get_formsets())
        return kontext

    def form_valid(self, form):
        vorher = self.object
        try:
            with transaction.atomic():
                self.object = form.save()
                formsets = self.get_formsets(instance=self.object, data=self.request.POST)
                if not all(formset.is_valid() for formset in formsets.values()):
                    raise _FormsetUngueltig(formsets)
                for formset in formsets.values():
                    formset.save()
        except _FormsetUngueltig as fehler:
            self.object = vorher
            return self.render_to_response(
                self.get_context_data(form=form, formsets=fehler.formsets)
            )
        return redirect(self.get_success_url())


class GegliedertOhneSeiten(AnsichtBasis):
    """Grouped means no paging. A group over two pages would be none.

    For lists with a filter form that knows 'gegliedert'. Until 10/2026 the
    product and the house article list carried this themselves, word for word.
    """

    #: Both Django's ('MultipleObjectMixin') and the list's own. Named here so
    #: pyright knows them on the mixin.
    filterform: Any
    paginate_by: int | None

    def get_paginate_by(self, queryset):
        return None if self.filterform.gegliedert else self.paginate_by


class GefilterteListe(AnsichtBasis):
    """A 'ListView' with a search field and column headers from a 'ListenFilterForm'.

    For the short lists without paging (product groups, recipe articles,
    containers). The view builds its query in 'basis()' with all counts.
    Filtering and sorting happen afterwards, because a column like "of which
    active" would not exist before.
    """

    filterform_klasse: type[ListenFilterForm]

    def filterform_kwargs(self) -> dict[str, Any]:
        return {}

    def basis(self):
        raise NotImplementedError

    def get_queryset(self):
        self.filterform = self.filterform_klasse(self.request.GET, **self.filterform_kwargs())
        return self.filterform.anwenden(self.basis())

    def get_context_data(self, **kwargs) -> dict[str, Any]:
        return super().get_context_data(**kwargs) | {
            "filterform": self.filterform,
            "spalten": self.filterform.spalten.kopf(),
        }


class DatenschutzView(TemplateView):
    """The information under Art. 13 GDPR, as it stands on the appearance.

    The text is prefilled with the bundled one and is extended, changed or
    replaced in the administration, one per language. Whoever empties it takes
    the page out: then it does not exist, and the footer no longer links to it.
    It is rendered as text with five rules ('textformat.als_html'), not as a
    template. That way no HTML from outside reaches the page, and the
    Content-Security-Policy stays as it is. Controller and contact come from
    the fields next to it, as in the footer.
    """

    template_name = "privacy.html"

    def get_context_data(self, **kwargs):
        text = Erscheinungsbild.aktuell_fuer(self.request).datenschutztext_fuer(
            get_language() or "de"
        )
        if not text:
            raise Http404
        return super().get_context_data(**kwargs) | {"datenschutztext": als_html(text)}


class ImpressumView(TemplateView):
    """The legal notice, written whole in the administration.

    Unlike the privacy page there is no frame around it: what a legal notice
    has to say depends on the business, and the application cannot know it.
    Empty, there is no page, as for an internal tool usually ('DEPLOYMENT.md').
    The same five rules as the privacy text, no HTML from outside.
    """

    template_name = "legal_notice.html"

    def get_context_data(self, **kwargs):
        text = Erscheinungsbild.aktuell_fuer(self.request).impressum_fuer(get_language() or "de")
        if not text:
            raise Http404
        return super().get_context_data(**kwargs) | {"impressum": als_html(text)}
