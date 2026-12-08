"""The queries a write sends, so a test can look at the order of its locks.

This runs on SQLite too. The overlap itself only PostgreSQL shows ('race').
"""

from unittest import mock

from django.db.models.sql.compiler import SQLCompiler, SQLInsertCompiler, SQLUpdateCompiler


def abfragen_waehrend(schreiben) -> list[tuple[type, bool, bool, tuple, str]]:
    """Model, lock, lock without key, order and SQL of every query compiled while 'schreiben' runs.

    Selects, updates and inserts, in their order. SQLite locks nothing, so
    the lock is read off the query: 'select_for_no_key_update' is the
    'FOR NO KEY UPDATE' PostgreSQL gets.
    """
    gesehen = []
    lesen, aendern, einfuegen = (
        SQLCompiler.as_sql,
        SQLUpdateCompiler.as_sql,
        SQLInsertCompiler.as_sql,
    )

    def aufzeichnen(echt):
        def compiliert(compiler, *args, **kwargs):
            ergebnis = echt(compiler, *args, **kwargs)
            abfrage = compiler.query
            sql = ergebnis[0][0] if isinstance(compiler, SQLInsertCompiler) else ergebnis[0]
            gesehen.append(
                (
                    abfrage.model,
                    bool(getattr(abfrage, "select_for_update", False)),
                    bool(getattr(abfrage, "select_for_no_key_update", False)),
                    tuple(getattr(abfrage, "order_by", ())),
                    sql,
                )
            )
            return ergebnis

        return compiliert

    with (
        mock.patch.object(SQLCompiler, "as_sql", aufzeichnen(lesen)),
        mock.patch.object(SQLUpdateCompiler, "as_sql", aufzeichnen(aendern)),
        mock.patch.object(SQLInsertCompiler, "as_sql", aufzeichnen(einfuegen)),
    ):
        schreiben()
    return gesehen


def erste_abfrage(abfragen, modell, *, gesperrt: bool = False, beginnt: str = "") -> int:
    """The place of the first query on 'modell', of the first that locks it, or that begins so.

    'beginnt' is the start of the SQL, such as "INSERT" or "UPDATE".
    """
    for stelle, (art, sperre, _ohne, _reihe, sql) in enumerate(abfragen):
        if art is not modell or (gesperrt and not sperre):
            continue
        if not beginnt or sql.upper().startswith(beginnt):
            return stelle
    welche = "sperrende " if gesperrt else beginnt
    raise AssertionError(f"keine {welche}Abfrage auf {modell.__name__}")
