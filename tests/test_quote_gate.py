#!/usr/bin/env python3
"""Tests for quote-gate.py against fixture quotes.

The headline fixture is a real conversion, anonymised only in that the
token names are omitted: 100,000,000 in, spot-implied ~32,000,000 out,
executable quote 16,142,363 out, plan required 26,250,000. Spot said the
plan worked. The executable quote said it was 10,107,637 short.
"""
import importlib.util
import io
import json
import os
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location(
    "quote_gate", os.path.join(HERE, "..", "quote-gate.py")
)
quote_gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(quote_gate)


class TestEvaluate(unittest.TestCase):
    def test_the_fixture_that_motivated_the_tool_blocks(self):
        verdict = quote_gate.evaluate(
            spot_out="32000000",
            executable_out="16142363",
            min_out="26250000",
            amount_in="100000000",
        )
        self.assertEqual(verdict["verdict"], "BLOCK")
        self.assertEqual(verdict["shortfall"], "10107637")
        self.assertTrue(verdict["reasons"])

    def test_healthy_quote_passes(self):
        verdict = quote_gate.evaluate(
            spot_out="1000000", executable_out="997000",
            min_out="900000", max_slippage_bps=100,
        )
        self.assertEqual(verdict["verdict"], "PASS")
        self.assertEqual(verdict["slippage_bps"], 30)
        self.assertIsNone(verdict["shortfall"])

    def test_exact_minimum_passes(self):
        verdict = quote_gate.evaluate(
            spot_out="500", executable_out="500", min_out="500")
        self.assertEqual(verdict["verdict"], "PASS")

    def test_min_out_met_but_slippage_breach_blocks(self):
        verdict = quote_gate.evaluate(
            spot_out="1000000", executable_out="900000",
            min_out="800000", max_slippage_bps=500,
        )
        self.assertEqual(verdict["verdict"], "BLOCK")
        self.assertIsNone(verdict["shortfall"])  # min-out was met...
        self.assertIn("slippage", verdict["reasons"][0])  # ...slippage was not

    def test_no_thresholds_still_reports_ratio(self):
        verdict = quote_gate.evaluate(spot_out="200", executable_out="100")
        self.assertEqual(verdict["verdict"], "PASS")
        self.assertEqual(verdict["quote_to_spot_ratio"], "0.5")
        self.assertEqual(verdict["slippage_bps"], 5000)

    def test_zero_spot_is_an_error_not_a_pass(self):
        with self.assertRaises(quote_gate.QuoteError):
            quote_gate.evaluate(spot_out="0", executable_out="0")

    def test_garbage_numbers_are_errors(self):
        with self.assertRaises(quote_gate.QuoteError):
            quote_gate.evaluate(spot_out="soon", executable_out="100")
        with self.assertRaises(quote_gate.QuoteError):
            quote_gate.evaluate(spot_out="100", executable_out="-5")


class TestSourcesAndCli(unittest.TestCase):
    def test_quotes_from_stdin(self):
        data = json.dumps({"spot_out": "10", "executable_out": "9"})
        with mock.patch("sys.stdin", io.StringIO(data)):
            self.assertEqual(quote_gate.quotes_from_file("-"), ("10", "9"))

    def test_quotes_file_missing_keys(self):
        with mock.patch("sys.stdin", io.StringIO('{"spot_out": 1}')):
            with self.assertRaises(quote_gate.QuoteError):
                quote_gate.quotes_from_file("-")

    def test_extract_path(self):
        payload = {"result": {"data": {"out": "12345"}}}
        self.assertEqual(
            quote_gate._extract_path(payload, "result.data.out"), "12345")
        self.assertEqual(
            quote_gate._extract_path({"a": [{"b": 7}]}, "a.0.b"), 7)
        with self.assertRaises(quote_gate.QuoteError):
            quote_gate._extract_path(payload, "result.nope")

    def test_cli_block_exit_code_and_json(self):
        data = json.dumps({"spot_out": "32000000", "executable_out": "16142363"})
        with mock.patch("sys.stdin", io.StringIO(data)), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = quote_gate.main([
                "--quote-file", "-", "--amount-in", "100000000",
                "--min-out", "26250000",
            ])
        self.assertEqual(code, 1)
        printed = json.loads(out.getvalue())
        self.assertEqual(printed["verdict"], "BLOCK")
        self.assertEqual(printed["shortfall"], "10107637")

    def test_cli_pass_exit_code(self):
        data = json.dumps({"spot_out": "100", "executable_out": "100"})
        with mock.patch("sys.stdin", io.StringIO(data)), \
             mock.patch("sys.stdout", new_callable=io.StringIO):
            code = quote_gate.main([
                "--quote-file", "-", "--amount-in", "5", "--min-out", "100",
            ])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
