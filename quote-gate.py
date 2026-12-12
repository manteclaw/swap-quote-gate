#!/usr/bin/env python3
"""quote-gate.py — never size a swap plan off a spot price.

A spot price tells you what the last trade (or a mid-market read) implies
you *should* get. An executable quote tells you what a real swap of your
real size *will* get right now. On thin pools — launches, microcaps, locker
tokens — the executable quote is routinely half the spot-implied amount.

This gate fetches both numbers, compares them, and emits a verdict:

  PASS   executable output >= --min-out AND quote-vs-spot slippage
         <= --max-slippage-bps
  BLOCK  otherwise. The verdict names the exact shortfall. The gate stops
         there: it never rescales the plan, never retries at a smaller
         size, and never swaps anyway.

THE GATE ONLY READS QUOTES. There is no wallet code, no signing, and no
swap execution in this file — execution is a separate step a human or a
pipeline takes *after* a PASS, with the verdict attached.

Quote sources (pick one):

  --quote-file PATH   JSON file (or "-" for stdin):
                      {"spot_out": "32000000", "executable_out": "16142363"}
  --spot-url URL --spot-path a.b.c --quote-url URL --quote-path a.b.c
                      Generic HTTP-JSON quoter adapter: GET the URL with
                      {amount} replaced by --amount-in, extract the dotted
                      JSON path as the output amount. Works with any DEX
                      quoter / aggregator API that answers JSON.

Usage:
  python3 quote-gate.py --quote-file quote.json \\
      --amount-in 100000000 --min-out 26250000 --max-slippage-bps 500
  python3 quote-gate.py --spot-url 'https://quoter.example/spot?in={amount}' \\
      --spot-path result.out --quote-url 'https://quoter.example/quote?in={amount}' \\
      --quote-path result.out --amount-in 100000000 --min-out 26250000

The verdict is always printed as JSON. Exit codes: 0 = PASS, 1 = BLOCK,
2 = input/source error. Amounts are compared with Decimal arithmetic —
quote strings are never rounded through floats.
"""

import argparse
import json
import sys
import urllib.request
from decimal import Decimal, InvalidOperation

USER_AGENT = "swap-quote-gate/1.0"


class QuoteError(Exception):
    """A quote could not be obtained or parsed."""


def _to_decimal(value, field):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise QuoteError(f"{field} is not a number: {value!r}")
    if number < 0:
        raise QuoteError(f"{field} is negative: {value!r}")
    return number


def evaluate(spot_out, executable_out, min_out=None, max_slippage_bps=None,
             amount_in=None):
    """The gate itself: pure comparison, no I/O.

    Returns the verdict dict. `verdict` is "PASS" or "BLOCK"; every BLOCK
    carries its reasons and, when a minimum was set, the exact shortfall.
    """
    spot = _to_decimal(spot_out, "spot_out")
    executable = _to_decimal(executable_out, "executable_out")
    reasons = []

    if spot == 0:
        raise QuoteError("spot_out is 0 — no spot reference to compare against")
    ratio = executable / spot
    slippage_bps = int(((Decimal(1) - ratio) * Decimal(10000)).to_integral_value())

    shortfall = None
    if min_out is not None:
        minimum = _to_decimal(min_out, "min_out")
        if executable < minimum:
            shortfall = minimum - executable
            reasons.append(
                f"executable output {executable} is below the required "
                f"minimum {minimum} (shortfall {shortfall})"
            )
    if max_slippage_bps is not None:
        if slippage_bps > int(max_slippage_bps):
            reasons.append(
                f"quote-vs-spot slippage {slippage_bps} bps exceeds the "
                f"allowed {int(max_slippage_bps)} bps"
            )

    verdict = {
        "verdict": "BLOCK" if reasons else "PASS",
        "amount_in": None if amount_in is None else str(amount_in),
        "spot_out": str(spot),
        "executable_out": str(executable),
        "quote_to_spot_ratio": str(ratio),
        "slippage_bps": slippage_bps,
        "min_out": None if min_out is None else str(min_out),
        "shortfall": None if shortfall is None else str(shortfall),
        "reasons": reasons,
    }
    return verdict


# --------------------------------------------------------------------------
# Quote sources
# --------------------------------------------------------------------------

def quotes_from_file(path):
    """Read {"spot_out": ..., "executable_out": ...} from a file or stdin."""
    try:
        raw = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
        data = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise QuoteError(f"cannot read quote file: {exc}")
    if not isinstance(data, dict) or "spot_out" not in data or "executable_out" not in data:
        raise QuoteError("quote file must be a JSON object with spot_out and executable_out")
    return data["spot_out"], data["executable_out"]


def _extract_path(payload, dotted_path):
    node = payload
    for part in dotted_path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            raise QuoteError(f"path {dotted_path!r} not found in quoter response")
    return node


def http_json_quote(url_template, dotted_path, amount_in, timeout=30):
    """Generic DEX-quoter adapter: GET a JSON API, extract one number."""
    url = url_template.replace("{amount}", str(amount_in))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:
        raise QuoteError(f"quoter request failed for {url_template!r}: {exc}")
    return _extract_path(payload, dotted_path)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Gate a swap plan on its executable quote, never its spot price."
    )
    parser.add_argument("--quote-file", help="JSON file (or - for stdin) with spot_out + executable_out")
    parser.add_argument("--spot-url", help="quoter URL template for the spot-implied output; {amount} is substituted")
    parser.add_argument("--spot-path", help="dotted JSON path of the output amount in the spot response")
    parser.add_argument("--quote-url", help="quoter URL template for the executable quote; {amount} is substituted")
    parser.add_argument("--quote-path", help="dotted JSON path of the output amount in the quote response")
    parser.add_argument("--amount-in", required=True, help="input amount being sized (atomic units)")
    parser.add_argument("--min-out", help="required minimum executable output; BLOCK below it")
    parser.add_argument("--max-slippage-bps", type=int,
                        help="maximum tolerated quote-vs-spot slippage, in basis points")
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args(argv)

    try:
        amount_in = _to_decimal(args.amount_in, "amount_in")
        if args.quote_file:
            spot_out, executable_out = quotes_from_file(args.quote_file)
        elif args.spot_url and args.quote_url and args.spot_path and args.quote_path:
            spot_out = http_json_quote(args.spot_url, args.spot_path,
                                       args.amount_in, args.timeout)
            executable_out = http_json_quote(args.quote_url, args.quote_path,
                                             args.amount_in, args.timeout)
        else:
            parser.error("give either --quote-file or all of "
                         "--spot-url/--spot-path/--quote-url/--quote-path")
        verdict = evaluate(spot_out, executable_out,
                           min_out=args.min_out,
                           max_slippage_bps=args.max_slippage_bps,
                           amount_in=amount_in)
    except QuoteError as exc:
        print(json.dumps({"verdict": "ERROR", "error": str(exc)}))
        return 2

    print(json.dumps(verdict, indent=2))
    if verdict["verdict"] == "BLOCK":
        print("BLOCKED — the plan does not proceed at this size. "
              "Nothing was rescaled and nothing was swapped.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
