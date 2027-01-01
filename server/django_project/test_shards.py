"""The split of the suite over several machines ('--shard' in 'test_runner.py').

A class missing from every shard would never run in the CI, and every run would
stay green.
"""

import argparse
import unittest
from collections import Counter

from django.test import SimpleTestCase

from django_project.test_runner import Testlauf, cases_of, shard_from_text, tests_of_shard


def test_class(name: str, size: int) -> type[unittest.TestCase]:
    return type(name, (unittest.TestCase,), {f"test_{i}": lambda self: None for i in range(size)})


def suite(*classes: type[unittest.TestCase]) -> unittest.TestSuite:
    load = unittest.defaultTestLoader.loadTestsFromTestCase
    return unittest.TestSuite(load(one) for one in classes)


def ids(tests) -> list[str]:
    return [case.id() for case in cases_of(tests)]


class Aufteilung(SimpleTestCase):
    def setUp(self):
        self.classes = [test_class(f"Klasse{i}", size) for i, size in enumerate([9, 1, 4, 4, 2, 7])]

    def test_every_test_runs_in_exactly_one_shard(self):
        for total in (1, 2, 3, 8):
            with self.subTest(total=total):
                shards = [
                    ids(tests_of_shard(suite(*self.classes), number, total))
                    for number in range(1, total + 1)
                ]
                together = Counter(one for shard in shards for one in shard)
                self.assertEqual(together, Counter(ids(suite(*self.classes))))

    def test_a_class_stays_together(self):
        for number in (1, 2):
            sizes = Counter(
                type(case).__name__
                for case in cases_of(tests_of_shard(suite(*self.classes), number, 2))
            )
            for one in self.classes:
                whole = suite(one).countTestCases()
                self.assertIn(sizes[one.__name__], (0, whole))

    def test_the_order_of_discovery_does_not_matter(self):
        """Two machines may list the files of a folder differently."""
        forwards = tests_of_shard(suite(*self.classes), 1, 2)
        backwards = tests_of_shard(suite(*reversed(self.classes)), 1, 2)
        self.assertEqual(set(ids(forwards)), set(ids(backwards)))

    def test_the_shards_are_about_the_same_size(self):
        sizes = [
            tests_of_shard(suite(*self.classes), number, 2).countTestCases() for number in (1, 2)
        ]
        self.assertLessEqual(max(sizes) - min(sizes), 1)

    def test_the_run_takes_only_its_shard(self):
        label = "django_project.test_shards"
        everything = ids(Testlauf().load_tests_for_label(label, {}))
        halves = [
            ids(Testlauf(shard=(number, 2)).load_tests_for_label(label, {})) for number in (1, 2)
        ]
        self.assertTrue(all(halves))
        self.assertEqual(sorted(halves[0] + halves[1]), sorted(everything))


class Angabe(SimpleTestCase):
    def test_reads_number_and_total(self):
        self.assertEqual(shard_from_text("2/3"), (2, 3))

    def test_rejects_what_would_run_nothing(self):
        for text in ("0/2", "3/2", "1", "1/", "/2", "a/b", "-1/2", ""):
            with self.subTest(text=text), self.assertRaises(argparse.ArgumentTypeError):
                shard_from_text(text)
