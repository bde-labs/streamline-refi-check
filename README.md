# streamline-refi-check

Recompute FHA and VA streamline refinance tests (seasoning, net tangible benefit, VA recoupment, FHA maximum base) with exact fractions.

[![Checks](https://github.com/bde-labs/streamline-refi-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/streamline-refi-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/streamline-refi-check streamline-refi-check package.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/streamline-refi-check
streamline-refi-check package.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/streamline-refi-check.git && cd streamline-refi-check
python3 -B -m streamline_refi_check samples/clean_va.json
python3 -B -m streamline_refi_check samples/bad_fha.json
bash check
```

Output of `python3 -B -m streamline_refi_check samples/bad_fha.json` (exit code 1):

```text
samples/bad_fha.json seasoning info: 6 payments counted, need 6
samples/bad_fha.json seasoning info: six full months after the first payment due 2026-05-01 end on 2026-11-01 (case number 2026-10-31)
samples/bad_fha.json seasoning info: 237 days since closing 2026-03-08, need 210
samples/bad_fha.json seasoning error: seasoned: expected false, stated true
samples/bad_fha.json ntb-rate info: term reduction of 24 months (under 3 years table): fixed to fixed, combined 6.55% to 5.80%, needs at most 50 bps below the prior combined rate
samples/bad_fha.json fha-max-base info: maximum base amount 199760.00 = lesser of 201650.00 and 230000.00, less UFMIP refund 1890.00 (54% of 3500.00)
samples/bad_fha.json fha-max-base info: base amount 205000.00, term 276 months against a maximum of 360
samples/bad_fha.json fha-max-base warn: cash back 3350.00 is over 500
samples/bad_fha.json fha-max-base error: base amount 205000.00 is above the maximum 199760.00
samples/bad_fha.json fha-max-base error: max_base_amount: expected 199760.00, stated 201650.00
samples/bad_fha.json verdict info: fha streamline is not eligible
samples/bad_fha.json verdict error: verdict: expected false, stated true
files: 1, errors: 4, warnings: 1
```

An offline engineering checker and teaching aid for **made-up** FHA and VA streamline refinance packages. It recomputes the seasoning, net tangible benefit, VA recoupment and FHA maximum base amount tests with exact fractions and flags a package whose stated results are wrong. It is not VA, HUD or lender approval and not lending or legal advice, and it paraphrases the rules rather than quoting them. It uses only the Python 3 standard library, reads no network and writes no files.

## Use

    python3 -B -m streamline_refi_check PACKAGE [PACKAGE ...]
    bash check

Each file holds one package (see `samples/clean_va.json` and `samples/bad_fha.json`). Money is a decimal string with at most 2 decimals, a rate is a percentage string such as "4.10" held as whole basis points, counts are JSON whole numbers, and a float literal exits 2. All ratios are exact fractions; months are printed rounded to 2 decimals but compared exactly.

Output is one line per finding, `<file> <check-id> <severity>: <message>`, then `files: N, errors: X, warnings: W`. Exit 0 with no `error`, 1 with at least one `error`, 2 for bad input or usage.

## Checks

- `seasoning`: FHA needs 6 payments counted, six full months after the first payment due date and 210 days since closing (all three, on the case number date). VA needs 6 consecutive monthly payments made in or before their due month and 210 days from the first payment due date (excluded) to the note date (included). The older "first payment made" anchor is only used to explain a stated value.
- `ntb-rate`: FHA compares the combined rate (note rate plus annual MIP) with the prior combined rate using the table for a term reduction under or over 3 years; a cell marked N/A can never pass, and a term reduction of 3 years or more also needs the payment to rise by at most 50. VA needs a fixed loan to drop at least 50 bps (200 bps into an ARM, with at most 2 financed points and an LTV limit); a loan refinancing an ARM is exempt.
- `va-recoupment`: included fees (allowable, credit report, appraisal, discount points) less lender credits, divided by the P&I reduction, must be at most 36 months. The financed funding fee and EEM are left out in the 2022 circular mode and kept in the 2024 proposed-rule mode (`rule_mode`: `snprm_2024`, which also adds refinance-caused taxes). The exact ratio is tested, never a rounded one. Example 1 of the circular prints a new P&I of $2,902.68, but 4.00% over 360 months on $608,025 is $2,902.80; the code uses the recomputed figure and the result (34.27 months) is unchanged.
- `fha-max-base`: the lesser of the payoff (unpaid balance, interest, late charges, shortage and MIP due; balance only for an investment property) and the original principal, less the UFMIP refund (80% in month 1, down 2 points a month), with a term of at most 144 months over the remaining term and never above 360. A cash back above 500 is a `warn`.
- `verdict`: the stated seasoned, ntb_pass, recoup_pass, max_base_amount and verdict values are compared with the recomputed ones.

The optional `new_loan.financed_eem` is a small addition this checker makes so the circular's EEM example can be reproduced.

## Contributing

Bug reports, new made-up samples and rule fixes are welcome. Open an issue at https://github.com/bde-labs/streamline-refi-check/issues or start a thread at https://github.com/bde-labs/streamline-refi-check/discussions. Run `bash check` before you send a pull request.
