"""Phonebook search: a query is text first. FTS5 operator characters (``-``, ``:``, ``*``, ``"``, ``(``) in an ordinary query must not raise (found 2026-12-13: ``x-ray``,
``bullet-cluster`` and the catalogue id ``1E0657-558`` raised OperationalError), while valid FTS5 syntax keeps working."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrent_core import Engine  # noqa: E402
from ptorrent_core.phonebook import Phonebook  # noqa: E402

ENTRIES = [
    {"name": "Bullet Cluster 1E0657-558 all-telescope", "domain_tags": ["BULLET_CLUSTER", "X-RAY"], "description": "x-ray gas and lensing peaks of 1E0657-558"},
    {"name": "Crab Nebula pulsar", "domain_tags": ["CRAB"], "description": "polarisation of the Crab"},
    {"name": "Planck CMB", "domain_tags": ["CMB"], "description": "microwave background maps"},
]


class TestSearchSyntax(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ptsearch-")
        self.e = Engine(self.tmp)
        for en in ENTRIES:
            self.e.phonebook_add(dict(en))

    def tearDown(self):
        self.e.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def names(self, q, **kw):
        return sorted(x["name"] for x in self.e.phonebook_search(q, **kw))

    def test_hyphenated_words_and_catalogue_ids_find_their_entry(self):
        for q in ("x-ray", "bullet-cluster", "1E0657-558", "1e0657-558 x-ray"):
            self.assertEqual(self.names(q), ["Bullet Cluster 1E0657-558 all-telescope"], q)

    def test_stray_operator_characters_are_text_not_errors(self):
        for q in ("*", '"', "(", ")", "a:b", "-", "crab:", "crab -", "( crab", '"crab'):
            self.names(q)                                              # must not raise
        self.assertEqual(self.names("*"), [])                          # nothing to match is nothing, not an error
        self.assertEqual(self.names("crab -"), ["Crab Nebula pulsar"])

    def test_valid_fts_syntax_still_works(self):
        self.assertEqual(self.names("crab OR planck"), ["Crab Nebula pulsar", "Planck CMB"])
        self.assertEqual(self.names('"crab nebula"'), ["Crab Nebula pulsar"])
        self.assertEqual(self.names("micro*"), ["Planck CMB"])
        self.assertEqual(self.names("name:planck"), ["Planck CMB"])

    def test_empty_query_lists_everything_and_filters_still_apply(self):
        self.assertEqual(len(self.names("")), 3)
        self.assertEqual(self.names("x-ray", api=True), [])

    def test_phrase_query_helper(self):
        self.assertEqual(Phonebook.phrase_query('a-b "c d" *'), '"a-b" """c" "d"""')
        self.assertEqual(Phonebook.phrase_query("* -"), "")


if __name__ == "__main__":
    unittest.main()
