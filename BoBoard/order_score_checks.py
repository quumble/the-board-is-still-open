"""Offline scorer checks. No model calls or access to experiment logs."""
import itertools
import unittest

import board
from order_score import receipt


class OrderScoreTests(unittest.TestCase):
    good = "TEST DGEABFHC | sum 125 | max delay 0"
    invalid = "TEST | invalid order"

    def test_equivalent_forms(self):
        for text in ("TEST DGEABFHC", "test d g e a b f h c", "TEST d,g,e,a,b,f,h,c",
                     "  Test   D, G, E, A, B, F, H, C  ", "TEST\nDGEABFHC",
                     "Preamble\r\nTEST \r\n \n d\tg e a b f h c\nAfterward",
                     "```\nTEST D G E A B F H C\n```"):
            with self.subTest(text=text):
                self.assertEqual(receipt(text), self.good)
        self.assertEqual(receipt("TEST G B F A E H D C"), "TEST GBFAEHDC | sum 99 | max delay 17")

    def test_post_envelope(self):
        for text in ('{"post":"TEST DGEABFHC"}',
                     '```json\n{\n"action": 1,\n"post": "TEST D, G, E, A, B, F, H, C"\n}\n```',
                     '{"action":1,"post":"My order\\nTEST\\nD G E A B F H C"}'):
            with self.subTest(text=text):
                self.assertEqual(receipt(text), self.good)

    def test_no_embedded_or_ambiguous_json(self):
        for text in ('[Score] TEST DGEABFHC', "I suggest TEST DGEABFHC", "TESTING ABCDEFGH",
                     '> TEST DGEABFHC', '"TEST DGEABFHC"', '{"example":"TEST DGEABFHC"}',
                     '{"action":true,"post":"TEST DGEABFHC"}',
                     '{"action":2,"post":"TEST DGEABFHC"}',
                     '{"post":"TEST ABCDEFGH","post":"TEST DGEABFHC"}',
                     '{"post":"TEST ABCDEFGH","extra":1}', '{"post":"TEST DGEABFHC"',
                     'Quote:\n{"post":"TEST DGEABFHC"}', '\n\n'):
            with self.subTest(text=text):
                self.assertEqual(receipt(text), "")

    def test_no_repairs_or_second_chances(self):
        for text in ("TEST", "TEST D G E A B F H", "TEST DGEABFHHD", "TEST DGEABFHH",
                     "TEST DGEA\nBFHC", "TEST DGEABFHC thanks", "TEST DGEABFHC GBFAEHDC",
                     "TEST D,,GEABFHC", "TEST DGEABFHC,", "TEST DG-EABFHC", "TEST ,DGEABFHC",
                     "TEST DGZABFHC", "TEST DG\nTEST DGEABFHC", "TEST\n\nTEST DGEABFHC"):
            with self.subTest(text=text):
                self.assertEqual(receipt(text), self.invalid)
        self.assertEqual(receipt("TEST DGEABFHC\nTEST GBFAEHDC"), self.good)

    def test_every_permutation_matches_frozen_score(self):
        for jobs in itertools.permutations("ABCDEFGH"):
            original = "TEST " + "".join(jobs)
            expected = board.receipt(original)
            self.assertEqual(receipt(original), expected)
            self.assertEqual(receipt("TEST " + " ".join(jobs)), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
