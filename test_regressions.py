# -*- coding: utf-8 -*-
"""Regression tests for the two defects found in the first implementations of Transfer and Add.

The expected values are set by hand, not computed by the engine. Each test also runs the first version
(legacy flag) and requires the checks to catch it.
Run: python test_regressions.py   (a second or two; standard library only)
"""
import os
import sys
import unittest
from fractions import Fraction as Fr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reconcile_engine as e  # noqa: E402

C3 = "C3 E and T change only through confirmation, class change or target revision"


class TransferRegression(unittest.TestCase):
    """H2 of a line in Q is confirmed early at 0.9; the line moves from Q to P at H1."""

    def test_current_rule_moves_only_the_open_sub_period(self):
        out = e.regression_transfer()
        self.assertEqual(out["E"], {"P": Fr(0), "Q": Fr("0.9")})   # confirmed H2 stays with the sender
        self.assertEqual(out["R"], {"P": Fr(1), "Q": Fr(0)})       # open H1 forecast moves to the receiver
        self.assertEqual(out["failed"], [])

    def test_first_version_is_caught(self):
        out = e.regression_transfer(legacy={"transfer_closed"})
        self.assertEqual(out["E"], {"P": Fr("0.9"), "Q": Fr(0)})   # the confirmed H2 moved: the defect
        self.assertIn(C3, out["failed"])


class AddRegression(unittest.TestCase):
    """P claims an outcome with key 0.6 and H1 is confirmed at 1.0; Q adds a claim with key 0.4."""

    def test_current_rule_adds_open_sub_periods_only(self):
        out = e.regression_add()
        self.assertEqual(out["E"], {"P": Fr("0.6"), "Q": Fr(0)})   # no share of the confirmed H1 for Q
        self.assertEqual(out["R"], {"P": Fr("0.6"), "Q": Fr("0.4")})
        self.assertEqual(out["failed"], [])

    def test_first_version_is_caught(self):
        out = e.regression_add(legacy={"add_closed"})
        self.assertEqual(out["E"], {"P": Fr("0.6"), "Q": Fr("0.4")})  # Q took 0.4 of the confirmed H1: the defect
        self.assertIn(C3, out["failed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
