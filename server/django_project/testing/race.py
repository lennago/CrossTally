"""Two sides in two threads, in a forced order, for the races under PostgreSQL.

The first side is held at a point where it holds its lock. The second one
starts only then, and the first goes on once the second waits for a lock or
is done because nothing made it wait. That is decided on the lock and not on
a fixed time: on a slow runner a fixed pause lets one side go on before the
other has reached the lock.

A race that never reaches its hold proves nothing. The code under test no
longer calls the held function, and both sides would simply run one after
the other, often with the same answer. The scaffold therefore fails then,
and the second side does not run at all.
"""

import threading
import time
from collections.abc import Callable
from unittest import mock

from django.db import connection

#: How long one side waits for the other, in seconds. Far more than any race
#: needs. Only a hold that is never released runs into it.
FRIST = 10.0


def jemand_wartet_auf_eine_sperre() -> bool:
    """Whether another connection to this database waits for a lock right now.

    Only this database: the CI runs the tests in parallel, each process with
    a database of its own. PostgreSQL reads 'pg_stat_activity' once per
    transaction, and the side that asks holds one open, hence the cleared
    snapshot before every look.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_stat_clear_snapshot()")
        cursor.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
        )
        zeile = cursor.fetchone()
    return bool(zeile and zeile[0])


def bis_jemand_wartet(fertig: threading.Event, frist: float = FRIST) -> bool:
    """Holds until the other side waits for a lock or is done, at most 'frist' seconds.

    True if it saw the other side wait. False if that side was done first or
    the time ran out, which 'fertig' tells apart.
    """
    ende = time.monotonic() + frist
    while time.monotonic() < ende and not fertig.is_set():
        if jemand_wartet_auf_eine_sperre():
            return True
        time.sleep(0.02)
    return False


class Lauf(dict):
    """What each side returned, under its name, and what it raised, under '<name>_fehler'.

    'gewartet' says whether the second side was seen waiting for a lock
    while the first one was held. A test that claims exactly that checks it.
    """

    gewartet: bool = False


class Wettlauf:
    """One race: the hold and the two threads.

    Most tests go through 'gleichzeitig', which holds at a patched function.
    A test that has to hold somewhere else (inside a transaction of its own,
    say) calls 'anhalten' there itself and starts the sides with 'laufen'.
    """

    def __init__(self, frist: float = FRIST):
        self.frist = frist
        # Set once the first side is held: the second one may start.
        self._los = threading.Event()
        self._danach_fertig = threading.Event()
        self.angefasst = False
        self.gehalten = False
        self.gewartet = False
        self.abgelaufen = False

    def anhalten(self) -> None:
        """Holds the calling side once, until the other one waits for a lock or is done.

        Later calls pass at once. Only the first side runs before the hold,
        so no lock is needed around the flags.
        """
        if self.gehalten:
            return
        self.angefasst = self.gehalten = True
        self._los.set()
        self.gewartet = bis_jemand_wartet(self._danach_fertig, self.frist)
        self.abgelaufen = not self.gewartet and not self._danach_fertig.is_set()

    def halt(self, echt: Callable, *, nach_dem_aufruf: bool = False) -> Callable:
        """A stand-in for 'echt' that holds at its first call.

        Before the call, or with 'nach_dem_aufruf' after it has read what it
        reads. The second side starts only then, not while 'echt' still runs.
        """

        def halten(*args, **kwargs):
            if self.angefasst:
                return echt(*args, **kwargs)
            self.angefasst = True
            if not nach_dem_aufruf:
                self.anhalten()
                return echt(*args, **kwargs)
            ergebnis = echt(*args, **kwargs)
            self.anhalten()
            return ergebnis

        return halten

    def laufen(
        self,
        zuerst: Callable,
        danach: Callable,
        *,
        namen: tuple[str, str] = ("zuerst", "danach"),
        fehler_erlaubt: tuple[str, ...] = (),
    ) -> Lauf:
        """Runs both sides and fails unless the hold was reached and released in time.

        What a side raises is kept under '<name>_fehler', not lost in its
        thread. Unless the side's name is in 'fehler_erlaubt', it fails the
        test.
        """
        ergebnis = Lauf()

        def laufen(name: str, tun: Callable, ist_zuerst: bool) -> None:
            try:
                if ist_zuerst:
                    ergebnis[name] = tun()
                # The first side may end without ever reaching the hold.
                elif self._los.wait(timeout=6 * self.frist) and self.gehalten:
                    ergebnis[name] = tun()
            except Exception as fehler:  # The test names it, the thread would hide it.
                ergebnis[f"{name}_fehler"] = fehler
            finally:
                if ist_zuerst:
                    self._los.set()
                else:
                    self._danach_fertig.set()
                connection.close()

        faeden = [
            threading.Thread(target=laufen, args=(namen[0], zuerst, True)),
            threading.Thread(target=laufen, args=(namen[1], danach, False)),
        ]
        for faden in faeden:
            faden.start()
        for faden in faeden:
            faden.join()
        ergebnis.gewartet = self.gewartet
        for name in namen:
            fehler = ergebnis.get(f"{name}_fehler")
            if fehler is not None and name not in fehler_erlaubt:
                raise AssertionError(f"{name} warf {fehler!r}") from fehler
        if not self.gehalten:
            raise AssertionError("Der Halt wurde nie erreicht. Ohne ihn prüft der Test nichts.")
        if self.abgelaufen:
            raise AssertionError(
                f"{namen[1]} hat in {self.frist:g} s weder auf eine Sperre gewartet "
                "noch ist es fertig geworden."
            )
        return ergebnis


def gleichzeitig(
    zuerst: Callable,
    danach: Callable,
    halt: tuple[object, str],
    *,
    namen: tuple[str, str] = ("zuerst", "danach"),
    nach_dem_aufruf: bool = False,
    autospec: bool = True,
    fehler_erlaubt: tuple[str, ...] = (),
    frist: float = FRIST,
) -> Lauf:
    """Runs 'zuerst' until it reaches 'halt', then 'danach' beside it.

    'halt' names the class or module and the function to stop at, before it
    is called or, with 'nach_dem_aufruf', after it ran. A classmethod is held
    without 'autospec'. 'namen' names the two sides in the result.
    """
    ziel, name = halt
    wettlauf = Wettlauf(frist)
    halten = wettlauf.halt(getattr(ziel, name), nach_dem_aufruf=nach_dem_aufruf)
    with mock.patch.object(ziel, name, autospec=autospec, side_effect=halten):
        return wettlauf.laufen(zuerst, danach, namen=namen, fehler_erlaubt=fehler_erlaubt)
