"""Check and close: the count state, the check list and the freezing."""

from dataclasses import dataclass
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import DetailView
from django.views.generic.detail import SingleObjectMixin

from django_project.middleware import im_hintergrund
from django_project.navigation import PfadMixin, Station, inventur_pfad
from katalog.family_tree import Familienknoten
from katalog.models import Hausartikel, menge_mit_vorzeichen

from ..closing import (
    DEM_ARTIKEL,
    DEM_HAUS,
    EINSTELLEN,
    FELDER,
    GANZE_WARE,
    INAKTIV_SETZEN,
    NUR_DIESER,
    SOLL_EIGENER_WERT,
    SOLL_NULL,
    WECHSEL_PRAEFIX,
    Entscheidungen,
    NeueWerte,
    abschliessen,
    klaeren,
    ungesehen,
)
from ..evaluation import (
    Paar,
    familiensumme,
    summenklasse,
)
from ..forms import (
    PrueflisteEingabe,
    PrueflisteFilterForm,
)
from ..models import (
    Inventur,
    Inventurstatus,
)
from ..services import (
    NOTIZ_HOECHSTLAENGE,
    STARK,
    InventurAbgeschlossen,
    NotizenVeraltet,
    bemerkungsstand,
    ergebniszeilen,
    fundorte,
    ist_bemerkungsstand,
    notizen_speichern,
    zaehlstand,
)
from .base import melde_abschluss, mit_fortschritt
from .run import Lauf, lauf_weiter

#: The header in which a background save of the check list hands back the
#: remarks' state the page carries on ('notizen_speichern', 'notes.js').
BEMERKUNGSSTAND_KOPF = "X-Bemerkungsstand"

#: The header in which a 400 that stored the other rows names the fields it
#: left as they were, separated by spaces ('notes.js' moves the rest along).
NICHT_GESPEICHERT_KOPF = "X-Nicht-Gespeichert"

#: What a background save answers with a sentence. It names articles, and as
#: HTML a name would be markup ('notes.js' shows it as text anyway).
NUR_TEXT = "text/plain; charset=utf-8"


@dataclass
class Pruefblock(Familienknoten):
    """A family of the check list, with the sum of its differences by the current state.

    The sum runs over the whole subtree, in the family's lead unit, as
    later on the sheet. The rows stand in the house's unit. The sum wants
    the product's, and each row's difference as closing freezes it.
    """

    @property
    def wert(self) -> str:
        """Under it "Refresh values" finds the sum again."""
        return f"familiensumme-{self.familie.pk if self.familie is not None else 'ohne'}"

    @property
    def paare(self) -> list[Paar]:
        return [
            (zeile.hausartikel.ware, zeile.in_wareneinheit(zeile.differenz_gerundet))
            for zeile in self.alle_eintraege()
        ]

    @property
    def differenz(self) -> str:
        return familiensumme(self.familie, self.paare, menge_mit_vorzeichen)

    @property
    def differenz_klasse(self) -> str:
        return summenklasse(self.familie, self.paare)

    @property
    def anzahl_auffaellig(self) -> int:
        return sum(1 for zeile in self.alle_eintraege() if zeile.auffaellig)


@dataclass
class _Gespeichert:
    """What saving the check list's form left for the answer ('InventurPruefenView._speichern')."""

    #: The sentences for the page, empty where everything was stored.
    fehler: list[str]
    #: The remarks' state the page carries on ('Gesichert.bemerkungen').
    getragen: str | None
    #: The fields left as they were. None where nothing was stored at all.
    liegen_geblieben: list[str] | None


def _im_hintergrund_antworten(gespeichert: _Gespeichert) -> HttpResponse:
    """The answer to a save in the background: a status, and in headers what the page moves.

    Also with a 400 for a difference that is no number: the other rows are
    written, and the page carries them on as its own. Where nothing was
    written, the state is the one the page sent, so only one of the form the
    server gives. With a line break in it the answer ended in a server error
    (until 10/2026).

    Told the fields left as they were, the page moves along what the stored
    ones show. Until 10/2026 every field kept what it showed at loading after
    a 400, and changing a stored one again heard that someone else had
    written there. Without the header nothing was stored, and nothing moves.
    """
    fehler = gespeichert.fehler
    antwort = (
        HttpResponse(" ".join(fehler), status=400, content_type=NUR_TEXT)
        if fehler
        else HttpResponse(status=204)
    )
    if gespeichert.getragen and ist_bemerkungsstand(gespeichert.getragen):
        antwort[BEMERKUNGSSTAND_KOPF] = gespeichert.getragen
    if fehler and gespeichert.liegen_geblieben is not None:
        antwort[NICHT_GESPEICHERT_KOPF] = " ".join(dict.fromkeys(gespeichert.liegen_geblieben))
    return antwort


def abschliessen_oder_zurueck(
    request,
    inventur,
    entscheidungen: Entscheidungen,
    *,
    gesehen: str | None,
    bemerkungen: str | None,
    zurueck: str,
) -> HttpResponse | None:
    """Freezes an inventory with the answers of the page before the closing.

    New values or remarks send back to 'zurueck' with their sentence, for
    someone has to look again. None means closed and reported, the caller
    decides where to go next. Every other refusal is the caller's, who shows
    it beside the answers.
    """
    try:
        bericht = abschliessen(inventur, entscheidungen, gesehen=gesehen, bemerkungen=bemerkungen)
    except NeueWerte as neu:
        messages.warning(request, " ".join(neu.messages))
        return redirect(zurueck)
    melde_abschluss(request, inventur, bericht)
    return None


class InventurZaehlstandView(View):
    """The id of the stored count state and of the remarks, for the check view.

    It regularly asks here instead of fetching the whole page, and highlights
    "Refresh values" as soon as the count state differs from its own
    ('services.zaehlstand', 'static/js/refresh.js'). The remarks come in by
    themselves: when their id differs, the page fetches itself and takes over
    the notes, ticks and differences of others ('notes.js'). Two people typing
    differences from the inventory management system into the same list
    otherwise each worked on an old state, and every second entry ended in a
    conflict.
    """

    def get(self, request, pk):
        inventur = get_object_or_404(Inventur, pk=pk)
        return JsonResponse(
            {"stand": zaehlstand(inventur), "bemerkungen": bemerkungsstand(inventur)}
        )


class InventurFundorteView(View):
    """Where an article of the check list was counted, for the row that opens below it.

    Only this piece of the page, fetched when someone asks
    ('static/js/count_places.js'). With the whole list it would be every count
    position of the inventory once more, for the two or three rows someone
    has a question about. The way into the counting app stands beside a
    location only for those who can count there now.
    """

    def get(self, request, pk, artikel):
        inventur = get_object_or_404(Inventur, pk=pk)
        hausartikel = get_object_or_404(
            Hausartikel.objects.select_related("basiseinheit", "ware__basiseinheit"),
            pk=artikel,
            haus_id=inventur.haus_id,
        )
        zaehlbar = (
            Inventur.zaehlbare_fuer(request.user).filter(pk=inventur.pk, gesperrt=False).exists()
        )
        return render(
            request,
            "inventur/components/count_places.html",
            {
                "inventur": inventur,
                "hausartikel": hausartikel,
                "fundorte": fundorte(inventur, hausartikel),
                "zaehlbar": zaehlbar,
            },
        )


class InventurPruefenView(PfadMixin, DetailView):
    """Check and close: per house article target, actual, difference and a note.

    The last look before freezing, and therefore the **only** place where an
    inventory can be closed: whoever closes should have seen beforehand what
    is being frozen. Listed is the whole scope, including articles for which
    there is a count position but where nothing has arrived yet.

    The notes lie next to it as 'Inventurnotiz' until then and migrate into
    the frozen row at closing. Counting does not happen here either. The
    quantities come from the PWA, the button "Refresh values" fetches them.
    """

    model = Inventur
    template_name = "inventur/inventur_review.html"
    context_object_name = "inventur"

    def standard_pfad(self):
        return inventur_pfad(self.object)

    def get_queryset(self):
        return mit_fortschritt(super().get_queryset())

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        if not self.object.laeuft:
            messages.info(
                request,
                _("Diese Inventur ist abgeschlossen. Das eingefrorene Ergebnis steht hier."),
            )
            return redirect(self.object.get_absolute_url())
        if (umleitung := self._ansicht(request)) is not None:
            return umleitung
        return self.render_to_response(self.get_context_data())

    def _ansicht(self, request):
        """The check list comes back as one last had it.

        Unlike the other lists, which remember their view only per tab and for
        the breadcrumbs: here work goes on over days, often in several attempts
        and via the "Check" button instead of the breadcrumbs. Remembered in the
        session, per inventory: filter, sort and grouping, i.e. the query. Scroll
        position and expanded groups are remembered by the browser
        ('data-ansicht-dauerhaft').

        Without a query it goes to the remembered one. With a query it is
        remembered, an empty one too, when the search emptied everything while
        filtering (it queries in the background). "Reset filter" forgets it
        ('?zuruecksetzen=1').
        """
        schluessel = f"pruefansicht:{self.object.pk}"
        if "zuruecksetzen" in request.GET:
            request.session.pop(schluessel, None)
            return redirect(request.path)
        abfrage = request.META.get("QUERY_STRING", "")
        if abfrage or request.headers.get("X-Requested-With") == "fetch":
            request.session[schluessel] = abfrage
            return None
        if gemerkt := request.session.get(schluessel):
            return redirect(f"{request.path}?{gemerkt}")
        return None

    def get_context_data(self, **kwargs):
        # The count state before the numbers: what arrives in between then
        # counts as unseen and stops the closing, and not the other way round
        # (until 10/2026 it was taken after them). The remarks' state likewise.
        gesehen = zaehlstand(self.object)
        bemerkungen = bemerkungsstand(self.object)
        alle = ergebniszeilen(self.object)
        filterform = PrueflisteFilterForm(self.request.GET)
        gezeigt = filterform.anwenden(alle)
        return super().get_context_data(**kwargs) | {
            "filterform": filterform,
            "spalten": filterform.spalten.kopf(),
            "zeilen": gezeigt,
            # Headers only sort where the view leaves the order to them.
            "kopf_fest": filterform.gegliedert or filterform.nach_groesse,
            "gruppen": self.gruppen(filterform, gezeigt) if filterform.gegliedert else None,
            # All rows, not only the filtered ones: the snapshot from which the
            # script reinserts the numbers after filtering ('refresh.js').
            "alle": alle,
            "anzahl_gesamt": len(alle),
            "anzahl_auffaellig": sum(1 for zeile in alle if zeile.auffaellig),
            "anzahl_stark": sum(1 for zeile in alle if zeile.stufe == STARK),
            "anzahl_offen": sum(1 for zeile in alle if not zeile.gezaehlt),
            "anzahl_notizen": sum(1 for zeile in alle if zeile.notiz),
            "stand": timezone.localtime(),
            "zaehlstand": gesehen,
            "bemerkungsstand": bemerkungen,
            "notiz_hoechstlaenge": NOTIZ_HOECHSTLAENGE,
            "kann_abschliessen": self.object.status == Inventurstatus.ZAEHLUNG,
            # The switch above the list, as in the counting app: only where the
            # difference does not compute itself ('differenz_von_hand_setzen').
            "von_hand_umschaltbar": (
                self.object.differenz_von_hand or not self.object.hat_sollbestand
            ),
        }

    @staticmethod
    def gruppen(filterform: PrueflisteFilterForm, zeilen) -> list:
        """The rows bundled, one expander per group.

        By product family the groups form the tree of the families
        ('Pruefblock'), and every family carries what it is missing or has
        in excess in total by the current state, in its lead unit, as later
        on the sheet. Over a product group nothing is summed: it mixes units
        that have no common lead unit.
        """
        if filterform.gliederung is not None and filterform.gliederung[0] == "familie":
            return filterform.familienbaum(zeilen, Pruefblock)
        bloecke = filterform.gruppen(zeilen) or []
        for block in bloecke:
            block["anzahl_auffaellig"] = sum(1 for zeile in block["eintraege"] if zeile.auffaellig)
        return bloecke

    def post(self, request, *args, **kwargs):
        """Save notes and close in the same go on request.

        Both in one form, so a note just typed does not get lost because someone
        presses "Close" right away.
        """
        self.object = self.get_object()
        nebenbei = self._nebenbei(request)
        if not self.object.laeuft:
            return self._abgeschlossen(request, nebenbei=nebenbei)
        # Without it the remarks are saved all the same, but nothing closes
        # ('_abschliessen').
        bemerkungen = request.POST.get("bemerkungsstand") or None
        try:
            gespeichert = self._speichern(PrueflisteEingabe.aus_post(request.POST), bemerkungen)
        except InventurAbgeschlossen:
            return self._abgeschlossen(request, nebenbei=nebenbei)
        if nebenbei:
            return _im_hintergrund_antworten(gespeichert)

        # A difference that is no number is not stored. Closing without it would
        # freeze the row as if nobody had typed anything.
        if gespeichert.fehler:
            messages.error(request, " ".join(gespeichert.fehler))
            return redirect(request.get_full_path())

        if "abschliessen" not in request.POST:
            messages.success(request, _("Notizen gespeichert."))
            return redirect(request.get_full_path())

        return self._abschliessen(request, gespeichert.getragen)

    def _speichern(self, eingabe: PrueflisteEingabe, bemerkungen: str | None) -> _Gespeichert:
        """Saves what the page sent. Back come the sentences, the state and what stayed."""
        fehler = []
        getragen = None
        # The fields the save left as they were. None where nothing was
        # stored at all, the save being one transaction.
        liegen_geblieben: list[str] | None = None
        # A page from before someone switched the difference by hand off: the
        # notes are saved, its differences are not. The service decides it
        # under the lock, the view only says it ('Gesichert.verworfen').
        verworfen: list[int] = []
        try:
            gesichert = notizen_speichern(
                self.object,
                eingabe.eingaben,
                eingabe.uebernahmen,
                eingabe.vorher,
                eingabe.differenzen,
                bemerkungen=bemerkungen,
            )
            getragen, verworfen = gesichert.bemerkungen, gesichert.verworfen
            liegen_geblieben = []
        except NotizenVeraltet as veraltet:
            # Raised once the other rows are written ('notizen_speichern'). A row
            # someone else wrote in stays whole, its tick goes with its note.
            fehler.extend(veraltet.messages)
            verworfen = veraltet.verworfen
            liegen_geblieben = [
                f"{feld}{pk}"
                for pk in veraltet.hausartikel_ids
                for feld in (PrueflisteEingabe.NOTIZFELD, PrueflisteEingabe.DIFFERENZFELD)
            ]
        except InventurAbgeschlossen:
            # Closed in between: 'post' answers that, not with a sentence here.
            raise
        except ValidationError as abgewiesen:
            fehler.extend(abgewiesen.messages)
        if verworfen:
            fehler.append(
                str(
                    _(
                        "Bei dieser Inventur wird die Differenz nicht mehr von Hand eingetragen. "
                        "Die Notizen sind gespeichert, die eingetragenen Differenzen nicht."
                    )
                )
            )
        if eingabe.keine_zahl:
            fehler.append(self._keine_zahl(eingabe.keine_zahl))
        if liegen_geblieben is not None:
            # Of these rows only the difference stays as it was.
            liegen_geblieben += [
                f"{PrueflisteEingabe.DIFFERENZFELD}{pk}" for pk in [*verworfen, *eingabe.keine_zahl]
            ]
        return _Gespeichert(fehler, getragen, liegen_geblieben)

    @staticmethod
    def _nebenbei(request) -> bool:
        """Whether the script saves in the background, when a field or the page is left.

        It only needs the confirmation of that. Sending the whole page back
        would be several hundred kilobytes for a "yes, arrived" with two
        hundred rows. When leaving the page it goes out via 'sendBeacon',
        which cannot set headers. Hence the field in addition.
        """
        return im_hintergrund(request) or bool(request.POST.get("nebenbei"))

    def _abgeschlossen(self, request, *, nebenbei: bool):
        """Closed meanwhile, seen before saving or under the lock of the notes.

        The script hears a status with the sentence it shows. Until 10/2026
        it got the redirect, 'fetch' followed it to the inventory's page, and
        the check list said "Notes saved" although nothing was stored. The
        message meant for that page was used up on the way. A form sent the
        ordinary way goes to the frozen result.
        """
        if nebenbei:
            return HttpResponse(
                _("Notizen nicht gesichert, denn die Inventur ist inzwischen abgeschlossen."),
                status=409,
                content_type=NUR_TEXT,
            )
        messages.error(request, _("Diese Inventur ist abgeschlossen."))
        return redirect(self.object.get_absolute_url())

    def _abschliessen(self, request, bemerkungen: str | None):
        """On to the page before the closing: the numbers, the questions and the last button.

        Until 12/2026 an inventory without questions closed right here, after
        a dialog of sixty words that did not say how much was uncounted.

        **Closed is only what was seen.** The form carries the count state with
        which the numbers on the page were fetched. If something came in from the
        counting app in the meantime, the inventory stays open, and the page
        shows the new numbers. The notes are saved by then. The script disables
        the button in this case anyway. Here it applies even without the script.
        The same goes for the remarks someone else changed ('bemerkungen', as
        'notizen_speichern' left it after the page's own).

        Both states are needed ('ungesehen'). A request without one does not
        say what was seen and goes back to look again.
        """
        if self.object.status != Inventurstatus.ZAEHLUNG:
            messages.error(
                request, _("Abgeschlossen wird aus der Zählung heraus. Sie läuft noch nicht.")
            )
            return redirect(request.get_full_path())
        gesehen = request.POST.get("zaehlstand") or None
        # Asked early, before the way to the questions. Final is the same
        # question under the lock.
        if (warum := ungesehen(self.object, gesehen, bemerkungen)) is not None:
            messages.warning(request, " ".join(warum.messages))
            return redirect(request.get_full_path())
        # The seen states go along, they are checked once more when freezing.
        ziel = reverse("inventur_abschluss", args=[self.object.pk])
        abfrage = {"stand": gesehen, "bemerkungen": bemerkungen}
        return redirect(f"{ziel}?{urlencode(abfrage)}")

    def _keine_zahl(self, nummern: list[int]) -> str:
        """Which differences stayed unsaved, by the article's name."""
        namen = Hausartikel.objects.filter(pk__in=nummern, haus_id=self.object.haus_id).values_list(
            "name", flat=True
        )
        return _(
            "Nicht gespeichert, weil die Differenz keine Zahl ist (höchstens drei "
            "Nachkommastellen): %(namen)s."
        ) % {"namen": ", ".join(sorted(namen))}


class InventurAbschlussView(SingleObjectMixin, View):
    """The last step before freezing: how far the count is and what it shows about the master data.

    The page is reached only via "Close inventory" in the check list or via
    "Close all" in the run ('?lauf=1'). Nothing is frozen here yet. That only
    happens with the button at the bottom, together with the answers and in one
    transaction. What is listed and what it causes is in 'inventur/closing/'.
    In the run it goes on to the next house afterwards ('lauf_weiter').
    """

    model = Inventur
    template_name = "inventur/inventur_closing.html"

    def get_queryset(self):
        return super().get_queryset().select_related("haus")

    def _im_lauf(self) -> bool:
        return self.request.GET.get("lauf") == "1"

    def _zurueck(self, request, inventur):
        """Away from an inventory that is not in the count, without closing anything.

        In the run back to the run: whoever comes from a second window or
        from the history finds the houses there and "Close all". Until 10/2026
        a GET with '?lauf=1' went on with the run and closed every other house
        without questions, without a button, a confirmation or a house in
        preparation stopping it.
        """
        if self._im_lauf() and inventur.status == Inventurstatus.ABGESCHLOSSEN:
            messages.info(
                request,
                _(
                    "„%(inventur)s“ ist schon abgeschlossen. Die übrigen Häuser schließt "
                    "„Alle abschließen“ hier im Lauf ab."
                )
                % {"inventur": inventur.kurzname},
            )
        else:
            messages.error(
                request,
                _("„%(inventur)s“ steht nicht in der Zählung. Abgeschlossen wird nur von dort.")
                % {"inventur": inventur.kurzname},
            )
        if self._im_lauf():
            return redirect(Lauf.von(inventur).get_absolute_url())
        return redirect(inventur.get_absolute_url())

    def get(self, request, *args, **kwargs):
        """Shows the questions. A GET never closes, also not in the run."""
        inventur = self.get_object()
        if inventur.status != Inventurstatus.ZAEHLUNG:
            return self._zurueck(request, inventur)
        return self._zeigen(inventur, Entscheidungen())

    def _weiter(self, request, inventur):
        """After the button: in the run on to the next house, otherwise to the inventory.

        Also when a second window closed this house meanwhile. In the run that
        goes on only as far as "Close all" would ('lauf_weiter').
        """
        if self._im_lauf():
            return lauf_weiter(request, Lauf.von(inventur))
        return redirect(inventur.get_absolute_url())

    def post(self, request, *args, **kwargs):
        inventur = self.get_object()
        if inventur.status != Inventurstatus.ZAEHLUNG:
            if self._im_lauf():
                return self._weiter(request, inventur)
            return self._zurueck(request, inventur)
        # From the check list the states came along whose numbers and remarks
        # were visible there. If either moved since, or one is missing, it
        # goes back there ('ungesehen').
        gesehen = request.POST.get("zaehlstand") or None
        bemerkungen = request.POST.get("bemerkungsstand") or None
        entscheidungen = Entscheidungen.aus_formular(request.POST)
        try:
            zurueck = abschliessen_oder_zurueck(
                request,
                inventur,
                entscheidungen,
                gesehen=gesehen,
                bemerkungen=bemerkungen,
                zurueck=reverse("inventur_pruefen", args=[inventur.pk]),
            )
        except ValidationError as fehler:
            return self._zeigen(inventur, entscheidungen, fehler.messages)
        return zurueck or self._weiter(request, inventur)

    def _zeigen(self, inventur, entscheidungen, fehler=()):
        klaerung = klaeren(inventur)
        lauf = Lauf.von(inventur) if self._im_lauf() else None
        # The template cannot read a dictionary through a variable key.
        # The previous answer therefore stands right on the row.
        for eintrag in klaerung.ungezaehlte_artikel:
            eintrag.antwort = entscheidungen.ungezaehlt.get(eintrag.schluessel, "")
            eintrag.geltung = entscheidungen.geltung.get(eintrag.schluessel, "")
        for eintrag in klaerung.ausserhalb:
            eintrag.antwort = entscheidungen.in_art.get(eintrag.schluessel, "")
            eintrag.geltung = entscheidungen.geltung.get(eintrag.schluessel, "")
        for eintrag in klaerung.ohne_soll:
            eintrag.antwort = entscheidungen.soll.get(eintrag.schluessel, "")
            eintrag.wert = entscheidungen.sollwerte.get(eintrag.schluessel, "")
        for eintrag in klaerung.fremde_behaelter:
            eintrag.antwort = entscheidungen.behaelter.get(eintrag.schluessel, "")
        return render(
            self.request,
            self.template_name,
            {
                "inventur": inventur,
                "klaerung": klaerung,
                "entscheidungen": entscheidungen,
                "fehler": fehler,
                "lauf": lauf,
                "pfad": [
                    *inventur_pfad(inventur, lauf),
                    Station(_("Prüfen"), reverse("inventur_pruefen", args=[inventur.pk])),
                ],
                "zaehlstand": self.request.GET.get("stand")
                or self.request.POST.get("zaehlstand", ""),
                "bemerkungsstand": self.request.GET.get("bemerkungen")
                or self.request.POST.get("bemerkungsstand", ""),
                "INAKTIV_SETZEN": INAKTIV_SETZEN,
                "EINSTELLEN": EINSTELLEN,
                "WECHSEL_PRAEFIX": WECHSEL_PRAEFIX,
                "FELDER": FELDER,
                "NUR_DIESER": NUR_DIESER,
                "GANZE_WARE": GANZE_WARE,
                "SOLL_NULL": SOLL_NULL,
                "SOLL_EIGENER_WERT": SOLL_EIGENER_WERT,
                "DEM_ARTIKEL": DEM_ARTIKEL,
                "DEM_HAUS": DEM_HAUS,
            },
        )
