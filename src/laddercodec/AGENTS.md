# laddercodec source

## Package Structure

```
src/laddercodec/
├── __init__.py           # Public API: encode(), decode(), decode_program(), read_csv(), write_csv(), read_bundle(), write_bundle(), check(), Rung, ...
├── encode.py             # encode() + internal encode_rung(), constants, RTF helpers
├── _comment.py           # Comment Markdown: rtf_body() reads it for encode, write_runs() writes it for decode; backslash escapes
├── _rtf.py               # Comment RTF text bytes for decode and recover_text: font table, charsets 0 (cp1252) and 134 (GBK), surrogate pairs
├── encode_multi.py       # Internal encode_rungs(): N rungs in one buffer
├── _grid.py              # Shared grid building: _validate_rung, _compute_rung_metadata, _build_rung_grid
├── binary_helpers.py     # UTF-16LE, tagged-field read/write primitives
├── errors.py             # LaddercodecError(ValueError) and the tree under it: DecodeError, EncodeError, CsvReadError, CsvWriteError, LayoutError
├── codes.py              # Code: the kebab-case name of each refusal, finding and layout error rule; CLICK_IDS
├── decode.py             # decode() (always a list[Rung]) + internal decode_rung(), decode_rungs()
├── decode_program.py     # decode_program(): Scr*.tmp to Program
├── legacy.py             # LegacyEncodingWarning: saved forms an older laddercodec wrote that CLICK runs differently
├── undecoded.py          # UndecodedRungWarning, marker_rung(): the rung decoders and write_csv put in place of one they can't read
├── refused.py            # RefusedFieldWarning, warn_refused(): a decoded instruction that holds a value its checks refuse
├── compat.py             # find_v4_only() / is_v4_only(): instructions an older CLICK would change or refuse
├── paste.py              # addresses(): the addresses that a CLICK project must hold before a paste
├── layout_check.py       # check(): a Finding (.code, .click_id such as C0001) per shape CLICK's syntax check cannot lay out
├── _program_check.py     # The For/Next, Call, End and Return rules that check() reports on a Program or a
│                         #   Project (missing End or Return: Project only);
│                         #   answers(): the findings CLICK reported for a project of the same shape
├── _steps.py             # steps(), StepCount, STEP_LIMIT: the program steps of a project as CLICK's Program Size counts them
├── circuit.py            # lay_out(), circuits() and the circuit types: Series, Parallel, Box, Branch, Circuit
├── _layout/              # Lays a rung out as CLICK's syntax check draws it: network.py (nets, contact edges),
│                         #   tree.py (series-parallel tree), render.py (packed layout), build.py (network
│                         #   from a Circuit, for lay_out), read.py (Circuit from a rung, for circuits).
│                         #   Used by csv/, layout_check.py, _program_check.py, _steps.py and circuit.py
├── cell.py               # ClickCell, preamble, terminal and row builders
├── topology.py           # Program header, rung preamble, cell offset math, wire flags
├── empty_multirow.py     # Deterministic empty multi-row payload synthesis
├── model.py              # InstructionType enum, Condition / Instruction bases; re-exports operands/
├── operands/             # Shared operand rules (private; model.py re-exports the public names)
│   ├── address.py        # ADDRESS_BANKS, Address, check_address, require_text (refuses a value that is
│   │                     #   not text), normalize_address, normalize_fields, normalize_items, display form,
│   │                     #   read_as_typed, X/Y slots, xy_points, xy_room;
│   │                     #   address_above, range_then (the end a range refusal suggests);
│   │                     #   readers that never raise: parse_address, split_pointer, is_pointer, bank_prefix, address_shape;
│   │                     #   too_long and digits_value (read a number that int() can't convert)
│   ├── banks.py          # Bank flags in CLICK's type order (bit 0 = X), banks(mask), mask(*names);
│   │                     #   BIT_BANKS, REGISTER_BANKS, XY_BANKS, WORD_IO_BANKS, bits_per_register
│   ├── checks.py         # Shared field checks: check_operand, check_constant,
│   │                     #   check_out_target with per-field Constants; check_kept_text (Copy, Compare, Search);
│   │                     #   check_flag (re-exported by model.py); check_csv_flag (a CSV 0/1 keyword:
│   │                     #   Coil, Copy family); refuse_unknown_keywords (a CSV keyword
│   │                     #   that its call does not accept); refuse_arguments (a positional
│   │                     #   argument in a call of keywords only); bank_of (the bank that check_operand accepts, or None);
│   │                     #   is_choice (whether a value, hashable or not, is one of a set) and
│   │                     #   choice_operand (the value as a refusal of a choice names it);
│   │                     #   Refusals: collects every refusal of one construction (Timer, Coil)
│   ├── constants.py      # classify(): constant kinds as CLICK's shared input check reads them;
│   │                     #   FLOAT32_MAX (Math), hex_display() (Math, Send/Receive)
│   ├── errors.py         # FieldError (LaddercodecError), AddressError; .errors, .field(s), .code (Code), .reason (Reason), .click_id, .obj
│   ├── math_real.py      # MathReal: a real in a decimal Math formula. CLICK's save rule is stated once, in .saves.
│   │                     #   .in_range states the range rule. .stored states the text written for an integral real.
│   │                     #   The other forms (refusal, stored type, held text) are derived from these three
│   ├── message.py        # Parts of a refusal message: Op, says(), make_refusal(), parts_of(), with_click_id();
│   │                     #   shown(): a short repr of a caller's value that never raises;
│   │                     #   wrong_type(): the rule for a value of the wrong type, such as "5 is an int, not text";
│   │                     #   str(err) and LaddercodecError.message()/short()/detail() render them
│   └── unchecked.py      # unchecked(): build an instruction from what is stored, keeping its refusals; refusals(), rebuilt(); the stored blob an unchanged decoded instruction writes; checked(); AllowsRefusals, the base class that adds the keyword-only `allow=` to each instruction constructor
├── instructions/         # Instruction dataclasses: build_blob(), cell_params(), blob parser, CSV token parser
│   ├── __init__.py       # Registry: INSTRUCTION_MODULES, parse_condition/af_blob()
│   ├── family.py         # Family SPEC (csv names, parse_csv_call) used by the registry and CSV dispatch
│   ├── contact.py, comparison.py, coil.py, out_variant.py
│   ├── timer.py, counter.py, shift.py, drum.py, forloop.py
│   ├── copy.py           # Copy, BlockCopy, Fill, Pack, Unpack
│   ├── search.py, math.py, math_formula.py   # math_formula.parse(): the formula as CLICK's Math dialog reads it
│   ├── call.py, return_.py, end.py
│   ├── send_receive.py, email.py, home.py, position.py, velocity.py
│   ├── raw.py            # RawInstruction: opaque blob passthrough with row span, sub-rows and pin rows
│   └── undecoded.py      # Undecoded: the marker for a rung that did not decode; no blob, encode() refuses it
├── csv/                  # ast.py, contract.py, parser.py, token_parser.py, converter.py (RungAst to Rung, uses _layout),
│                         #   writer.py (Rung to CSV), reader.py (one file to rungs, for read_csv and read_bundle),
│                         #   bundle.py (read_bundle, write_bundle: main.csv + subroutines/*.csv),
│                         #   strip.py (write_bundle(strip=True): the rule for each instruction class),
│                         #   location.py (CsvLocation: the file, line, rung, row and column a read error names)
└── resources/
    ├── empty_multirow_rule_minimal.scaffold.bin  # Template for multi-row synthesis
    └── program_answers.json  # The exact CSV of each project CLICK checked, with its errors (make program-answers)
```

## Key Modules

- **Encoding.** `encode()` accepts a `Rung` or `list[Rung]`. `encode_rung()` runs these steps: validate, compute metadata, build the grid, insert the comment, pad to a page. `encode()` writes the grid it is given. It does not lay out.
- **Decoding.** `decode()` returns a `list[Rung]`, a list of one for a single-rung buffer. It walks the variable-length cell grid, parses instruction blobs into domain objects, and decodes RTF comments to markdown.
  - A blob that no parser accepts becomes `RawInstruction` (AF) or an unknown condition, and its bytes are kept. That covers an unknown type, and a value that no stored instruction holds, such as an address that is not in display form.
  - A stored value that the field checks refuse decodes as the instruction, which holds the refusal, with a `RefusedFieldWarning`. While you leave it unchanged, it encodes as the blob it was decoded from and the cell rows. For an instruction from a program file, that blob is CLICK's clipboard form of the entry's tags. If you change it, it is checked again. If it was read from CSV, `encode()` refuses it.
  - CLICK saves some fields as typed: a Copy, Block Copy or Pack destination, the addresses in a Math formula, a hex Math result, Compare's Data B, and a Search's table start and result (`DS001`, `ds1`, `YD0U`). `read_as_typed` reads these in display form, except an X or Y number typed short (`Y1`). The instruction keeps the blob it was decoded from in the same way. A Send or Receive that reads a TCP address with leading zeros (`010.2.3.4`) holds it without them (`10.2.3.4`) and keeps the blob in the same way. A Fill into TXT that reads `fh` holds `Fh` and keeps the blob in the same way. A Copy into TXT that reads `02` holds `2` and keeps the blob in the same way. CLICK saves some reals in a decimal Math formula in a text that laddercodec does not write, such as `3.0E+38` and `1.50`. The decoded Math holds laddercodec's text (`3E+38`, `1.5`) and keeps the blob in the same way. A Math with a legacy `H` constant (`H70000`) keeps no blob, so encoding it writes `W70000`. Typed text in any other field stays raw.
  - A rung that can't be decoded becomes one undecoded marker rung with an `UndecodedRungWarning`. That covers a down wire in the AF column, a cell that doesn't decode, a row the walk can't read, and broken framing.
  - A comment that doesn't decode keeps the rung's logic and gives an `UndecodedCommentWarning`.
  - Only a bad envelope (magic, size, SCR header) raises.
  - `decode_program()` reads Click's `Scr*.tmp` program files, which are about 17x smaller than the clipboard form. It parses instructions the same way and uses different framing.
- **Instructions.** Each dataclass knows how to serialize itself. The grid loop calls `token.build_blob()` and `token.cell_params()`. Isinstance dispatch recognizes `Condition` and `Instruction` subclasses.
- **Operand rules.**
  - A refused field raises `FieldError` at construction (`AddressError` for an address).
  - A decoder builds the instruction anyway and keeps the refusal (`operands/unchecked.py`).
  - A constructor called with `allow=[codes]` keeps each refusal whose codes are all listed, as `read_csv(path, allow=...)` does. Each instruction class lists `AllowsRefusals` among its bases. `Condition` and `Instruction` do not, so a caller's own subclass of them need not be frozen. `tests/test_instruction_allow.py` fails if an instruction class lacks `allow`.
  - Each refusal site passes `code=Code.<MEMBER>` (`codes.py`). `tests/test_code_guard.py` fails on a call without one.
  - `docs/gen_codes.py` writes the error codes page (`docs/guides/codes.md`) from `Code`. `tests/test_codes.py` fails when the page is out of date.
  - `tests/test_operand_guards.py` counts three things in `instructions/` and compares the counts with an allowlist. They are each `re` function call, each set, tuple, list or dict literal of bank names, and each raise of `ValueError` or a `laddercodec.errors` class outside blob parsing.
  - A new one fails the test. Remove an allowlist entry when the code no longer has it.
  - `devtools/classify_dryrun.py` calls the shared checks in `operands/checks.py` with each field's parameters. It reports where they disagree with today's checks.
- **Layout.** `read_csv` and `write_csv` lay a rung out as CLICK's syntax check draws it. A rung that CLICK would split reads as several rungs. `check()` reports the shapes CLICK refuses. `lay_out()` lays a rung out from a `Circuit` instead of a grid, and `circuits()` reads the `Circuit` of a rung back. See [`docs/internals/layout.md`](../../docs/internals/layout.md).
- **csv/.** `read_csv` takes a canonical CSV (33 columns: marker + A..AE + AF; wire tokens `T`, `-`, `|`, blank). `converter.py` handles pin rows (`.reset()` → retentive timers) and tall-instruction padding.
- **Devtools.**
  - `devtools/inspect_bin.py <file.bin>` shows instructions with `to_csv()` and the tagged-field breakdown of raw blobs.
  - `devtools/compare_csv.py <dir>` compares an scr decode with its clipboard CSV.
  - `make editor-grids` writes `tests/fixtures/editor_grids/` and checks the files. They hold the cases that ClickNick's runner types into CLICK's dialogs, with laddercodec's verdict on each.
  - `make field-sweep` records what odd field values do to a golden instruction that is new to `tests/fixtures/field_sweep/` (keyed by class name and CSV text). `tests/test_field_sweep.py` lets a crash there become a refusal and nothing else.
  - Agent tooling (BOB, the test-run guard) comes from the `bob` plugin. This repo's settings are in `.claude/bob/`.
