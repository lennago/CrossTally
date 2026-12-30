"""Read the article stock lists of WinTICKET as one article table."""

import logging
import os
from typing import IO

import pandas as pd
from django.utils.translation import gettext as _

from ..base import KERNSPALTEN, SPALTEN, Lesefehler
from ..workbook import MAX_ZEILEN
from .transform import normalisieren, transform_artikelbestandsliste

# A path or an opened file, because uploaded files are 'IO[bytes]'.
type SourceType = str | os.PathLike[str] | IO[bytes]

ROHSPALTEN = ["artikelnummer", "name"]

MIN_ROHSPALTEN = len(ROHSPALTEN)

SUPPORTED = (".xlsx", ".xls", ".csv")
ENCODINGS = ("utf-8", "cp1252")

logger = logging.getLogger(__name__)


def source_name(source: SourceType) -> str:
    """File name of a source, whether path or uploaded file object."""
    if isinstance(source, (str, os.PathLike)):
        return os.path.basename(os.fspath(source))
    return getattr(source, "name", "") or "unbenannt"


def read_dataframe(source: SourceType) -> pd.DataFrame:
    """Reads a source as a dataframe. All columns stay text.

    Text is on purpose: the article number has leading zeros that have to be
    preserved when reading back into WinTICKET.

    A CSV has at most as many rows as a workbook ('MAX_ZEILEN'), the header
    counted. Until 10/2026 a CSV had no limit: one of the upload limit carries
    a million short rows, and pandas and the transformation took them all.
    """
    name = source_name(source)
    ext = os.path.splitext(name.lower())[1]
    if ext not in SUPPORTED:
        raise Lesefehler(
            _("%(name)s: nicht unterstütztes Format. Erlaubt: %(erlaubt)s")
            % {"name": name, "erlaubt": ", ".join(SUPPORTED)}
        )

    if ext in (".xlsx", ".xls"):
        try:
            return pd.read_excel(source, dtype=str)
        except Exception as fehler:
            # Whatever the library throws, see '_zaehlblatt_lesen' in 'adapter':
            # a truncated copy, a zip without a workbook or a damaged xls raise
            # classes of their own. The reason is English and technical: to the
            # log, not to the person.
            logger.warning("Workbook %s not readable: %s", name, fehler)
            raise Lesefehler(
                _("%(name)s: keine Excel-Arbeitsmappe oder beschädigt.") % {"name": name}
            ) from fehler

    for encoding in ENCODINGS:
        _rewind(source)
        try:
            # At most one row more than allowed is read, enough to tell.
            tabelle = pd.read_csv(source, sep=";", dtype=str, encoding=encoding, nrows=MAX_ZEILEN)
        except UnicodeDecodeError:
            continue
        except (pd.errors.ParserError, pd.errors.EmptyDataError) as fehler:
            raise Lesefehler(
                _("%(name)s: CSV-Datei nicht lesbar (%(grund)s).") % {"name": name, "grund": fehler}
            ) from fehler
        # The header is a row too, as in a workbook.
        if len(tabelle) >= MAX_ZEILEN:
            raise Lesefehler(
                _("Die Datei hat mehr als %(grenze)s Zeilen.") % {"grenze": MAX_ZEILEN}
            )
        return tabelle
    raise Lesefehler(
        _("%(name)s: weder %(kodierungen)s kodiert.")
        % {"name": name, "kodierungen": " noch ".join(ENCODINGS)}
    )


def _rewind(source: SourceType) -> None:
    if not isinstance(source, (str, os.PathLike)):
        source.seek(0)


def is_transformed(df: pd.DataFrame) -> bool:
    """Whether the dataframe already brings the target columns.

    Checked against 'KERNSPALTEN', not against 'SPALTEN': a file written before
    the normalisation does not know 'einheit_roh' yet and still should not go
    through the transformation. There it lacks the 'gekauft in' rows, and four
    columns would be NaN.
    """
    return set(KERNSPALTEN).issubset(df.columns)


def ist_artikelbestandsliste(roh: pd.DataFrame) -> bool:
    """Whether the rows look like the export: a product group or an info row among them.

    Any table with a number and a word per row once passed as one, and the
    plan offered its rows as new articles. One of the two suffices, for a
    house without product groups and for a list without packs.
    """
    nummern = roh["artikelnummer"].fillna("").astype(str).str.strip()
    namen = roh["name"].fillna("").astype(str).str.strip()
    gruppe = nummern.str.match("^[0123456789]") & (namen == "")
    info = (nummern == "") & namen.str.match("^gekauft in")
    return bool((gruppe | info).any())


def rename_rohspalten(df: pd.DataFrame, name: str = "") -> pd.DataFrame:
    """Renames the first two columns to 'artikelnummer' and 'name'.

    The Compeso export brings its own headings ('Artikel', 'Lieferant', ...),
    but 'transform_artikelbestandsliste' works with the target names.
    """
    if set(ROHSPALTEN).issubset(df.columns):
        return df[ROHSPALTEN]
    if df.shape[1] < MIN_ROHSPALTEN:
        raise Lesefehler(
            _("%(name)s: erwartet werden mindestens zwei Spalten (Artikelnummer und Bezeichnung).")
            % {"name": name or "Datei"}
        )
    roh = df.iloc[:, :2].copy()
    roh.columns = ROHSPALTEN
    return roh


def read_artikelbestandsliste(source: SourceType, haus: str) -> pd.DataFrame:
    """Turn a source into the article table.

    Sources that already bring the target columns bypass the transformation:
    their rows are numeric throughout and the 'gekauft in' rows are missing,
    'transform_artikelbestandsliste' would set four columns to NaN. Such a
    file came from the former command line.
    """
    name = source_name(source)
    df = read_dataframe(source)
    if df.empty:
        raise Lesefehler(_("%(name)s: enthält keine Zeilen.") % {"name": name})
    if is_transformed(df):
        # A finished file goes through the mapping too. It is repeatable, and a
        # state from before the change still carries "Stück(e)" instead of STUECK.
        return normalisieren(df.reindex(columns=SPALTEN))
    roh = rename_rohspalten(df, name)
    if not ist_artikelbestandsliste(roh):
        raise Lesefehler(
            _(
                "%(name)s: Das ist keine Artikelbestandsliste. Es fehlen die Warengruppen und die "
                "Zeilen „gekauft in … zu …“."
            )
            % {"name": name}
        )
    try:
        return transform_artikelbestandsliste(roh, haus)
    except Lesefehler:
        raise
    except (KeyError, ValueError, AttributeError, IndexError) as fehler:
        # The reason is English and technical: to the log, as for the
        # workbooks. Until 10/2026 it stood in the German sentence.
        logger.warning("Article master %s not convertible: %s", name, fehler)
        raise Lesefehler(
            _("%(name)s: Die Umwandlung ist gescheitert. Der Grund steht im Protokoll.")
            % {"name": name}
        ) from fehler


def artikel_lesen(sources: dict[str, SourceType]) -> pd.DataFrame:
    """Reads all sources together into an article table, the key the house of each.

    An article then stands several times in the table if several houses carry
    it with different packs. Identical rows drop away.
    """
    if not sources:
        raise Lesefehler(_("Keine Datei übergeben."))

    tabellen = [read_artikelbestandsliste(source, haus) for haus, source in sources.items()]
    artikel = pd.concat(tabellen, ignore_index=True).reindex(columns=SPALTEN)
    artikel = artikel.drop_duplicates().dropna(subset=ROHSPALTEN)
    return drop_leere_gebinde(artikel).reset_index(drop=True)


def drop_leere_gebinde(artikel: pd.DataFrame) -> pd.DataFrame:
    """Throws away 'anzahl = 0' as soon as the same article has a real count elsewhere."""
    hat_wert = pd.to_numeric(artikel["anzahl"], errors="coerce").fillna(0) > 0
    gruppe_hat_wert = hat_wert.groupby(
        [artikel[spalte] for spalte in ROHSPALTEN], dropna=False
    ).transform("max")
    return artikel[hat_wert | ~gruppe_hat_wert]
