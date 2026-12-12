# swap-quote-gate

**A spot price is not a price you can trade at. Size your plan off the executable quote, or don't size it at all.**

In December 2026, a token conversion was planned off spot prices: the two
pools' spot rates implied a conversion ratio of ~0.32, so 100M old tokens
looked like ~32M new ones — comfortably more than the 26.25M the plan
needed. Then the executable quote for the real size came back: **16,142,363
new tokens, a ratio of 0.1614 — almost exactly half the spot-implied
amount, and 10,107,637 short of the requirement.**

Nothing was swapped. The plan was retargeted at the size the *quote* could
actually fund, with a new hard minimum. That is the whole lesson, and it is
the whole tool:

> On a thin pool, the spot-implied output is a story. The executable quote
> is the fact. Gate on the fact.

## What it does

`quote-gate.py` takes a spot-implied output and an executable quote for the
same swap, and emits a verdict:

- **PASS** — executable output ≥ `--min-out`, and quote-vs-spot slippage
  ≤ `--max-slippage-bps`.
- **BLOCK** — otherwise. The verdict JSON names the exact shortfall and the
  reasons. The gate then *stops*: it never rescales the plan to a smaller
  size, never retries, never "proceeds anyway at market".

The verdict is always printed as JSON, and the exit code carries the
decision (0 PASS / 1 BLOCK / 2 source error), so a pipeline can wire it in
as a hard gate before any execution step:

```json
{
  "verdict": "BLOCK",
  "amount_in": "100000000",
  "spot_out": "32000000",
  "executable_out": "16142363",
  "quote_to_spot_ratio": "0.50444821875",
  "slippage_bps": 4955,
  "min_out": "26250000",
  "shortfall": "10107637",
  "reasons": ["executable output 16142363 is below the required minimum 26250000 (shortfall 10107637)"]
}
```

Amounts are compared with `Decimal` arithmetic — quote strings never pass
through floats, so a shortfall is exact to the atomic unit.

## Usage

Quotes from a file (or stdin) — handy when your own code already fetched
them:

```bash
python3 quote-gate.py --quote-file quote.json \
    --amount-in 100000000 --min-out 26250000 --max-slippage-bps 500
# quote.json: {"spot_out": "32000000", "executable_out": "16142363"}
```

Or let the gate fetch both numbers through the generic HTTP-JSON quoter
adapter — `{amount}` in the URL is replaced by `--amount-in`, and the
dotted path picks the output amount out of the JSON response. It works
with any DEX quoter or aggregator API that answers JSON; no specific
provider is baked in:

```bash
python3 quote-gate.py \
  --spot-url  'https://quoter.example/spot?amount_in={amount}'  --spot-path  result.amount_out \
  --quote-url 'https://quoter.example/quote?amount_in={amount}' --quote-path result.amount_out \
  --amount-in 100000000 --min-out 26250000
```

## What it deliberately does not do

- **No execution.** There is no wallet code, no signing, and no swap call
  in this repository. The gate reads quotes and renders a verdict;
  execution is a separate step, taken separately, with the verdict
  attached.
- **No silent downgrade.** A gate that quietly shrinks your order until it
  fits is not a gate. BLOCK means the plan, as sized, does not proceed.
- **No guarantee.** Quotes on thin pools are fresh for seconds. A PASS is
  a point-in-time verdict about the quote you fetched — re-run the gate at
  execution time, as close to the swap as your flow allows.

## Tests

```bash
python3 -m unittest discover -s tests
```

Fixture-driven: the motivating conversion above (BLOCK, shortfall exactly
10,107,637), a healthy quote (PASS), a min-out pass that still BLOCKs on
slippage, exact-minimum PASS, and the CLI exit codes.

## Related

`base-tx-simulator` (same author) simulates a specific transaction before
broadcast. This gate sits one step earlier: it decides whether the plan
should exist at that size at all, before any transaction is built.

## License

MIT — see `LICENSE`.
