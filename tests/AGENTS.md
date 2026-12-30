# laddercodec tests

## Tests

Under `tests/`: `test_*.py` for the cross-cutting checks (public API, v4 captures, coverage goldens, layout and `check()`, operand rules, operand-guard ratchet, compat, legacy warning, refusals kept by decode), `ladder/` for encode, decode, instruction and operand rules, `csv/` for the CSV pipeline, `operands/` for `classify()`. `tests/golden_io.py` reads and writes golden CSV/BIN files; `tests/kept_refusals.py` checks the refusals a decoded instruction keeps.

`tests/test_pyclickplc_parity.py` fails when laddercodec's bank facts disagree with pyclickplc. Most of the facts are in `operands/address.py` and `operands/banks.py`. Some modules in `instructions/` keep their own copies, such as the bank sets that follow from a bank's data type or register width. pyclickplc is in the dev group. The test skips when pyclickplc is not installed or is older than 0.9.1. The test lists each kind of address text that the two libraries read differently by design.

Fixtures are in `tests/fixtures/`:

- `ladder_captures/golden/` and `coverage/golden/`: `.csv` is the source of truth, `.bin` is generated from it.
- `scr_captures/`: Scr program files and clipboard bins for `decode_program`; `time_drums.bin` is synthetic (see that directory's README), so do not use its differences from SCR as evidence of native cleanup.
- `tumbler/`: 34 real programs, each a `.scr` paired with a clipboard capture of the same program.
- `v4_captures/`: CLICK v4 copy-backs of pyrung capture stubs, and pasted/checked pairs the layout tests use.
- `layout_check/`, `pinned_or/`: inputs for `check()` and pinned-box tests.
- `program_check/`: `click/` holds CLICK v4.00's Syntax Check answers for the program rules of `check()`, with CLICK's saves, byte for byte. `make program-answers` (`devtools/gen_program_answers.py`) writes `src/laddercodec/resources/program_answers.json` from them: the table, keyed by each checked project's exact CSV, that gives a program finding its CLICK id. `tests/test_program_check.py` fails when the table is out of date. `own/` holds bundles that CLICK did not check, with laddercodec's expected findings in that test file.

## Golden Fixtures

Ladder goldens are verified through a CLICK paste round-trip. Ground truth is authoritative. It is the native captures, the `verify_progress.log` paste checks, and CLICK's own DLLs and help files. Nobody edits a ground-truth expectation to fit the code, and nobody edits CLICK's recorded answers.

- Edit the golden `.csv`, then `make golden` (or `make coverage-golden`) regenerates the `.bin` and prunes the `verify_progress.log` entries of changed goldens.
- `make test` fails if any golden lacks a `: worked` entry in `verify_progress.log`. A golden whose `.bin` changed needs a paste check in CLICK.
- Coverage goldens use kwargs style for boolean flags (`oneshot=1`).
