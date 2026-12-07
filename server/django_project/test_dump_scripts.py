"""The development scripts that save a state: 'bin/dumpdata.sh' and 'bin/full-dumpdata.sh'.

Run in a copy of the folder, with a stand-in for the interpreter: 'dumpdata'
plays the dump, 'backup store' writes what comes in under the name it is
given, as the real one does after its side file. What the scripts ask of
'manage.py' is the test, not what Django does with it.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

#: The interpreter of the copy. A dump that breaks off prints its first half and fails.
STELLVERTRETER = """#!/bin/sh
if [ "$2" = dumpdata ]; then
    printf '[\\n{"model": "katalog.ware",'
    [ -f "$(dirname "$0")/../../bricht_ab" ] && exit 1
    printf ' "fields": {}}\\n]\\n'
    exit 0
fi
if [ "$2" = backup ] && [ "$3" = store ]; then
    cat > "$4.json"
    printf '%s\\n' "$4.json"
fi
"""


class Sichern(SimpleTestCase):
    """A dump that breaks off leaves no state behind that a load would take for whole.

    'backup store' cannot tell a whole dump from half a one. Piped straight
    into it, the first half got the final name, and 'bin/loaddata.sh' without
    an argument takes the last state by name, the half one.
    """

    def ausfuehren(self, skript: str, *, bricht_ab: bool) -> tuple[int, list[Path]]:
        """Runs the script in a copy. Back come its exit code and the states it left."""
        ordner = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, ordner)
        (ordner / "bin").mkdir()
        shutil.copy(settings.BASE_DIR / "bin" / skript, ordner / "bin")
        python = ordner / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(STELLVERTRETER, encoding="utf-8")
        python.chmod(0o755)
        if bricht_ab:
            (ordner / "bricht_ab").touch()

        lauf = subprocess.run(
            ["bash", str(ordner / "bin" / skript)], capture_output=True, check=False
        )

        return lauf.returncode, sorted((ordner / "data").rglob("stand_*"))

    def test_ein_ganzer_dump_wird_gesichert(self):
        for skript in ("dumpdata.sh", "full-dumpdata.sh"):
            with self.subTest(skript=skript):
                code, staende = self.ausfuehren(skript, bricht_ab=False)

                self.assertEqual(code, 0)
                self.assertEqual(len(staende), 1)

    def test_ein_abgebrochener_dump_hinterlaesst_keinen_stand(self):
        for skript in ("dumpdata.sh", "full-dumpdata.sh"):
            with self.subTest(skript=skript):
                code, staende = self.ausfuehren(skript, bricht_ab=True)

                self.assertNotEqual(code, 0)
                self.assertEqual(staende, [])
