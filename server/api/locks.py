"""The locks the app's writes take, each read again only after it holds.

In the order every path keeps: inventory, location, article, row, container
('inventur.models.orte_und_artikel_sperren'). What the request loaded before
a lock may be stale, so each helper reads its object anew under it, and what
can change until then is checked there once more ('api/checks.py'). Called
inside 'transaction.atomic()'.
"""

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import NotFound

from django_project.locking import nach_nummer_sperren
from inventur.models import Inventur, Zaehlposition
from katalog.models import Artikel, Behaelter, Gebinde, artikel_sperren
from organisation.models import Ort

from .checks import (
    ARTIKEL_WEG,
    BEHAELTER_WEG,
    GEBINDE_WEG,
    ORT_WEG,
    NichtInDerZaehlung,
    pruefe_zaehlbar,
)
from .rows import positionen_geladen


def zaehlbar_unter_sperre(inventur: Inventur) -> Inventur:
    """The inventory read fresh under a lock, and only then checked as countable.

    For every write that creates or revives a row. The check in
    'validate' ran before any lock, and a closing may commit in between:
    it locks the inventory's row and holds it until the frozen result is
    written ('Inventur.abschliessen'). A write that arrives meanwhile waits
    here and then sees the closed state, instead of landing in an inventory
    whose rows are gone. Until 10/2026 a new row from the app got a 201
    during the closing and was missing from the result. A quantity, a
    weighing or a removal needs no such lock: it locks its row, and the
    closing locks every row before it reads ('Inventur.zum_abschluss_sperren'). Called
    inside 'transaction.atomic()'. The lock is a no-op under SQLite, as in
    'vermerk_aendern'. Without the key ('Inventur.gesperrt_lesen'): under
    'FOR UPDATE' a new row that waited for a merge's article
    ('katalog.models.artikel_sperren') held the inventory against the
    merge's check of its keys (until 10/2026, a server error in the app).
    """
    frisch = Inventur.gesperrt_lesen(inventur.pk)
    pruefe_zaehlbar(frisch)
    return frisch


def aktuelle_inventur(position: Zaehlposition) -> Inventur:
    """The inventory of a row as it stands in the database now, not as the request saw it.

    After a closing the status has changed, and a row may even be gone. The
    object in memory would still say "counting".
    """
    inventur = Inventur.objects.filter(pk=position.inventur_id).first()
    if inventur is None:
        raise NotFound(_("Diese Inventur gibt es nicht mehr."))
    return inventur


def gesperrte_zeile(position: Zaehlposition) -> Zaehlposition:
    """The row locked until the transaction ends, and read only after that, completely.

    What the view loaded before the lock may be stale. Merging or splitting
    a product hangs a row on another pack ('katalog.ware_merge',
    'katalog.ware_split'), another device removes it, a closing clears it
    away. Until 10/2026 a quantity or a weighing saved the row it had loaded
    before, whole: after merging it wrote back a pack that no longer existed
    (an error), after splitting the pack of the old product, which no longer
    fit the row's article. Locked by number alone, then read with what a
    complete row needs: PostgreSQL refuses to lock the nullable side of an
    outer join, and the pack is nullable. The weighings are not fetched
    along: they change in the same transaction, and a prefetch would go on
    showing them as they were. Called inside 'transaction.atomic()'.

    The state of the inventory is asked once more under the lock, and the
    row carries the inventory read there. The check in 'validate' ran
    before it. Locking the count locks every row first
    ('Inventur.sperre_setzen'): a write that gets its row after that reads
    the lock here and hears 409, as on a locked count, and one that held
    its row was waited for. Until 10/2026 a quantity checked a moment
    before the lock landed after it.
    """
    if not nach_nummer_sperren(Zaehlposition.objects.filter(pk=position.pk), ohne_schluessel=False):
        # The closing committed between the check and the lock and cleared
        # the rows away. It may also have held this row while it froze: it
        # locks every row before it reads ('zum_abschluss_sperren'). The
        # answer is the one the check would have given a moment later, not
        # a server error.
        raise NichtInDerZaehlung(aktuelle_inventur(position))
    inventur = aktuelle_inventur(position)
    pruefe_zaehlbar(inventur)
    zeile = Zaehlposition.objects.filter(pk=position.pk)
    gelesen = positionen_geladen(zeile).prefetch_related(None).get()
    gelesen.inventur = inventur
    return gelesen


def ort_sperren(ort: Ort) -> Ort:
    """Locks the location of a new row until the transaction ends, or says that it is gone.

    Merging two locations deletes the one that goes, and it locks that one
    first ('katalog.ort_split_merge.zusammenfuehren'). A row that comes first
    is seen there: the merge stops at PROTECT and names the inventory on its
    form. One that comes later finds the location gone and says so in the
    app's words. Until 10/2026 such a row was written onto the location the
    merge was deleting, and its commit ended in a server error. By number
    ('django_project.locking.nach_nummer_sperren'). Called inside
    'transaction.atomic()'.

    Back comes the location read after the lock, with its area: a new name
    of either locks it first as well ('organisation.models.haus.zeilen_der_orte_sperren').
    Until 10/2026 the row went out with the location as the request had
    loaded it, under the old name.
    """
    if not nach_nummer_sperren(Ort.objects.filter(pk=ort.pk), ohne_schluessel=True):
        raise serializers.ValidationError({"ort": [ORT_WEG]})
    return Ort.objects.select_related("bereich").get(pk=ort.pk)


def behaelter_sperren(behaelter: Behaelter) -> None:
    """Locks the container of a weighing until the transaction ends, or says that it is gone.

    Deleting a container locks it first, on the website and in the
    administration ('django_project.deletion.zum_loeschen_sperren'). A
    weighing that comes first is seen there and holds the container
    (PROTECT). One that comes later finds it gone and says so in the app's
    words. Until 10/2026 such a weighing was written onto a container being
    deleted, and one of the two commits ended in a server error. After the
    row, the last in the order every path locks in. Without the key, so the
    foreign keys of other weighings go on checking against it meanwhile
    ('django_project.locking.nach_nummer_sperren'). Called inside
    'transaction.atomic()'.
    """
    if not nach_nummer_sperren(Behaelter.objects.filter(pk=behaelter.pk), ohne_schluessel=True):
        raise serializers.ValidationError({"behaelter": [BEHAELTER_WEG]})


def gesperrter_artikel(artikel: Artikel) -> Artikel:
    """The article of a new row locked until the transaction ends, and read only after that.

    What the request loaded before may be stale: merging a product hangs the
    article on the product that stays and deletes the packs that merge,
    splitting hangs it on the new product. Both lock the article first
    ('katalog.models.artikel_sperren'). A row that comes first is re-hung
    along with the others, one that comes later reads the article as it ends
    up. The concrete form with its product, fresh. Called inside
    'transaction.atomic()'.
    """
    if not artikel_sperren([artikel.pk]):
        raise serializers.ValidationError({"artikel": [ARTIKEL_WEG]})
    return (
        Artikel.objects.select_related("hausartikel__ware", "rezepturartikel")
        .get(pk=artikel.pk)
        .konkret()
    )


def aktuelles_gebinde(gebinde: Gebinde | None) -> Gebinde | None:
    """The pack of a new row as it stands now, read after its article was locked.

    Merging deletes the packs that merge only after it locked the article
    ('gesperrter_artikel'). Gone here means: merged or deleted, and no row
    may point to it. 400 in the app's words, the app then fetches its master
    data anew. An inactive pack counts as gone: the product is no longer
    carried in it, no row arises on it when an inventory is created
    ('Inventur.zaehlpositionen_anlegen'), and the app does not offer it
    ('api/master_data.py'). Until 10/2026 a job from a dead spot created a
    row on a pack set inactive meanwhile.
    """
    if gebinde is None:
        return None
    if (aktuell := Gebinde.objects.filter(pk=gebinde.pk, aktiv=True).first()) is None:
        raise serializers.ValidationError({"gebinde": [GEBINDE_WEG]})
    return aktuell
