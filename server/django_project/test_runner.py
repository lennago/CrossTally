"""The project's test run: Django's own, with a deviation.

In operation WhiteNoise serves the static files with a checksum in the name
('CompressedManifestStaticFilesStorage'). But this storage only knows a file
once 'collectstatic' has written it into the manifest. And until then every
page with '{% static %}' dies of a 'ValueError'.

In the CI 'collectstatic' never runs, locally only occasionally. The tests
thus hung on a build state that does not exist in the CI at all: there every
rendered page failed on the logo already, and locally every one as soon as a
new file was added. What should be checked are the pages, not the collecting
of files. The image checks that when building.

Therefore the ordinary storage applies in the tests, which builds addresses
without a manifest.

Second deviation: **no redirect to https**. Without 'DEBUG', 'settings.py'
switches it on, and the test client speaks http. Every page would come back
as a 301. The CI sets 'DEBUG=0' so the tests run against the settings of
operation. Without this exception it would never have turned green. That the
redirect is in place in operation is checked separately by 'test_settings.py'.

Third deviation: **a fast password hasher**. PBKDF2 is slow on purpose
(measured 133 ms per account), and almost every test class creates one. The
tests check *that* a password matches, not how expensive it is to guess:
measured, the suite runs in 12 instead of 76 seconds with it. In operation
Django's default remains. 'settings.py' therefore names no hasher at all.

Fourth deviation: **German and Berlin time**, whatever the '.env' says. A new
account takes the server's language, and the suite asserts German texts and
the comma. On a machine with 'LANGUAGE_CODE=en' in its '.env' everything
would turn red without anything being broken (noticed on 2026-10-09). Tests
that want English say so with 'override_settings'.

**In parallel** ('--parallel auto') the same applies in every worker. Under
Python 3.14 they start via 'forkserver' as fresh processes and inherit
nothing from 'setup_test_environment'. Without 'process_setup' they would
search the manifest again.

**In shards** ('--shard 1/2') a run takes only its share of the test classes.
The CI spreads the suite over several machines that way. The split is made here
and not by naming apps in the workflow: an app nobody added to the list there
would never be tested, and nothing would say so.
"""

import argparse
import unittest
from collections import Counter
from collections.abc import Iterator

from django.conf import settings
from django.test.runner import DiscoverRunner, ParallelTestSuite
from django.test.utils import override_settings


def abweichungen() -> override_settings:
    return override_settings(
        STORAGES=settings.STORAGES
        | {"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
        SECURE_SSL_REDIRECT=False,
        PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
        LANGUAGE_CODE="de",
        TIME_ZONE="Europe/Berlin",
    )


def shard_from_text(text: str) -> tuple[int, int]:
    """Read '1/2' as the first of two shards.

    A number outside the range would run no test at all and be green.
    """
    number, _, total = text.partition("/")
    if not (number.isdecimal() and total.isdecimal() and 1 <= int(number) <= int(total)):
        raise argparse.ArgumentTypeError(f"„{text}“ ist kein Anteil wie 1/2.")
    return int(number), int(total)


def cases_of(tests) -> Iterator[unittest.TestCase]:
    """Walk through the nested suites that discovery returns."""
    for one in tests:
        if isinstance(one, unittest.TestSuite):
            yield from cases_of(one)
        else:
            yield one


def tests_of_shard(tests, number: int, total: int) -> unittest.TestSuite:
    """Pick the classes of one shard, the big ones spread first.

    Whole classes, because 'setUpTestData' serves all tests of a class. The
    order depends on size and name only, so every machine works out the same
    split on its own and each class lands in exactly one shard.
    """
    cases = list(cases_of(tests))

    def name(case) -> str:
        return f"{type(case).__module__}.{type(case).__qualname__}"

    load = [0] * total
    shard_of = {}
    sizes = Counter(name(case) for case in cases)
    for class_name, size in sorted(sizes.items(), key=lambda item: (-item[1], item[0])):
        lightest = load.index(min(load))
        load[lightest] += size
        shard_of[class_name] = lightest + 1
    return unittest.TestSuite(case for case in cases if shard_of[name(case)] == number)


class ParallelerTestlauf(ParallelTestSuite):
    # A plain function, not a 'staticmethod': Django passes
    # 'process_setup.__func__' on to the worker. It runs there before
    # 'django.setup()', and stays switched on until the end of the worker.
    def process_setup(*args):
        abweichungen().enable()


class Testlauf(DiscoverRunner):
    parallel_test_suite = ParallelerTestlauf

    def __init__(self, *args, shard: tuple[int, int] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.shard = shard

    @classmethod
    def add_arguments(cls, parser):
        super().add_arguments(parser)
        parser.add_argument(
            "--shard",
            type=shard_from_text,
            metavar="N/M",
            help="Nur den N-ten von M Anteilen der Testklassen laufen lassen, etwa 1/2.",
        )

    def load_tests_for_label(self, label, discover_kwargs):
        tests = super().load_tests_for_label(label, discover_kwargs)
        return tests if self.shard is None else tests_of_shard(tests, *self.shard)

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._ohne_manifest = abweichungen()
        self._ohne_manifest.enable()

    def teardown_test_environment(self, **kwargs):
        self._ohne_manifest.disable()
        super().teardown_test_environment(**kwargs)
