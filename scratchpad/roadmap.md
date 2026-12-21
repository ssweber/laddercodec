# laddercodec roadmap archive

[GitHub issues](https://github.com/ssweber/laddercodec/issues) track current work. Read the issue and
check the current code before picking up an old report. Keep decisions, examples and shelved
cases here for reference. The priorities, status reports and instructions below describe the
earlier workflow. Follow `AGENTS.md` and `.claude/bob/profile.md` for new work.

References to the plan use the [December snapshot](https://github.com/ssweber/ssweber.github.io/tree/6bc9539708bc930dd5705e2df980a7413eefeb7f/plan).

## Reading the old entries

Each item says what it needs. **nothing** means code only. **CLICK** means the CLICK software, through the
sandbox runner or Sam. **PLC** means a real PLC. **Sam** means his judgment. **another repo** means a change
in a sibling repo. Work that needs nothing is never queued behind work that needs Sam.


Written 2026-11-15, after 0.4.0, from the post-release plan and Sam's rulings on it. Updated 2026-12-10.

## How work runs here

- **Branches.** Feature and refactor branches go into an always-releasable `main`, only through PRs. There is no
  `dev` trunk. A session pushes its branch and opens the PR. It squash-merges the PR once CI is green on the
  head commit and a fresh reviewer has passed that commit. A PR that needs Sam, CLICK or a PLC (a golden paste
  check, say) waits for that. Every PR carries its CHANGELOG line, so `main` can be released at any commit.
- **Releases are Sam's.** Nobody tags, releases or publishes without him. Publishing a GitHub release sends the
  package to PyPI. Unless it is a pre-release, `publish.yml` then starts a docs deploy of that tag. You can
  redeploy by hand with `gh workflow run docs.yml --ref main` (the latest release, or `-f ref=<tag>`). That is
  a deploy, so it is Sam's call too.
- **Builds.** Multi-branch jobs run as BOB arcs. Each branch gets a worktree and a builder, a fresh reviewer
  checks it, and CI is the gate. BOB comes from the shared `bob` plugin (`ssweber/bob`). This repo's settings
  are in `.claude/bob/`.
- **Arc folders stay out of git** (`../laddercodec-wt/buildbot/jobs/`). Preserve every folder this file
  cites with a `KEEP` file.
- **No provenance.** Code, tests and user docs say what a rule is, never where it came from. CLICK's own error
  ids in messages, such as "(OBJ-023)", stay, because CLICK shows them to the user.
- **Less code first.** Deletion and consolidation come before new features. Line count is not a target. Do
  what is prudent.
- **Scope.** laddercodec refuses what CLICK's editor refuses. It also refuses what breaks the encoding or
  crashes CLICK on a paste. A rule that rests on what a PLC does stays in pyrung.

## Next steps

**0.12.0 is out.** It was released on 2026-12-12. CHANGELOG entries are stated against it. It adds
`circuits()` and `read_csv(as_written=True)`, reads and checks pins that tee off their box's main input, and
refuses every part of a cell that it would drop. pyrung's branch `bob/lc-reader` reads every rung through `circuits()`. It merges on a pin to a laddercodec commit, and moves to `laddercodec>=0.12.0` once 0.12.0 is on PyPI.

**First after 0.12.0: a CSV location on `LayoutError`.** Sam approved the public field on 2026-12-12 and
deferred it to after this release. pyrung quotes the message of a `LayoutError` from `circuits()` and can't
tell whether its numbers are CSV places or places in the drawing of the rung. Give the error the CSV file,
line, row and column of an `as_written` rung, as `CsvLocation` does for read errors. A box taller than its
rows makes the drawing's rows differ from the CSV's.

**0.11.0 is out.** It was released on 2026-12-09. It adds
`steps()` and the `too-many-steps` finding, and the constructors refuse values that their CSV text or blob
would drop. pyrung moved its own step count onto `steps()`.

**0.10.0 is out.** It was released on 2026-12-06. Every
message counts rungs and rows from 1. pyrung asked for this so that it can show the messages as
they are. The number attributes, such as `Finding.rung`, still count from 0.

**0.9.0 is out.** It was released on 2026-12-06. A `Fill`
writes a real in the short form that CLICK saves. `LayoutError` has `rows` and `term`, which pyrung
asked for. The refusal of a Windows device name as a subroutine name
reads as two plain sentences.

**0.8.1 is out.** It was released on 2026-12-05. It writes
`oneshot=1` last in a `copy`, `blockcopy` and `pack_text`, so that pyrung's export can use `to_csv()`.

**0.8.0 is out.** It was released on 2026-12-04. It adds
`shown_function_code` on Send and Receive, which ClickNick asked for to draw the code that CLICK shows on the box.

**0.7.1 is out.** It was released on 2026-12-03.

**0.7.0 is out.** It was released on 2026-12-02. ClickNick's stripped export waited for this release. Sam said on 2026-12-02 that ClickNick will use `strip="mark"`.

**Next.** Start with the CSV location on `LayoutError` above.

**Alongside these steps, and not steps of their own:**
- pyrung's reports from adopting the API.
- The field rules, when the runner answers a new grid (see Settled).

The question for Sam about a rung of wires alone (`read_csv` returns it as drawn, with no `NOP`) is on the shelf.

**Settled by Sam (2026-12-03): local paths in the fixtures.** Folder paths, the name Sam and any `sswe*` name
may stay in the fixtures, and in new captures. They are already public. Nobody scrubs the old files, and nobody
asks Sam about this again. The PLC's IP address and Sam's work programs still stay out of the repo.

## Ready to build (nothing)

Small fixes that need no CLICK run and no ruling.

- **A real typed with a lowercase `e` (nothing).** CLICK saves it by the rule for a real typed without an `E`.
  `operands/math_real.py` still calls CLICK's form for it unknown, in its module docstring and in
  `MathReal.saves`. `MathReal.saves` returns two texts for it. Make it return the one text, so that the refusal
  of `1.2345e-04` names `0.000123`. That closes the first sentence of the Shelved item "Math real form, the open
  parts".
- **The hex Math message (nothing).** A word shaped like an address (`C0`, `DD0`, `DF0`, `DH0`, `DH501`) in a hex
  Math is refused as outside its bank's range. The message is to name the `h` form instead. The reason `HEX_WORD`
  in `tests/test_editor_answers.py` records it as to do.
- **A quote inside a Fill text (nothing).** CLICK accepts a quote inside the text of a Fill value. A Fill reads
  `""""` as one quote, and laddercodec refuses a quote inside a Fill text until it reads it that way. The reason
  `TEXT_QUOTE` in `tests/test_editor_answers.py` records it.
- **A rung comment that is not text (nothing).** `encode()` raises `AttributeError` for a comment of
  `5`, and `TypeError` for a comment of bytes. It should raise a `LaddercodecError` with a short message.
  `check()` skips such a comment.
- **The `for_limit_*` names (nothing).** `devtools/classify_dryrun.py` uses `for_limit_banks` and
  `for_limit_rule` for the For count. They follow `FOR_LIMIT_BANKS` in `instructions/forloop.py`. The
  field is `ForLoop.count`. Rename the names in both files, or in neither.
- **Math precedence in `scratchpad/validation/math-grammar/README.md` (nothing).** The README does not record
  CLICK's precedence. A CLICK PLC was observed to bind `*` tighter than `+`, and to read `^` from the left. It
  reads `-2^2` as 4. AND and OR share one level and read from the left. XOR binds at least as tightly as AND
  and OR.
- **The step field in the docs (nothing).** `docs/internals/binary-format.md` ("Clipboard vs SCR framing") calls
  the u16 in the third and fourth bytes after an SCR blob's type code opaque. In compare contacts, Copy, Math,
  Call, timers, Out, Return and End it holds a step address, and a plain contact's reads 0. Syntax Check writes
  it, up to the first End or Return that always runs. After a failed check, it stays 0. Check whether the
  address counts across the project and whether each program opens with a 1-step header, then document it.
- **One token grammar (nothing).** Each instruction's `_read_token` reads its arguments with regular
  expressions, not from `AfCall.args`. Moving it onto `AfCall.args` removes a parsing layer. It also changes what
  the grammar accepts, so it needs its own tests.
- **A raw part count over 65535 (nothing).** A `raw(...)` token with one raises `CsvReadError`
  (`invalid-token`), and `RawInstruction(part_count=65536)` raises `FieldError` (`invalid-raw`). Pick one class
  for both.
- **The long-comment message (nothing).** `encode()` refuses a comment of more than 1400 bytes with a message that
  explains how CLICK counts bytes (`encode.py`, `_comment_body`). An error message says what happened and what to
  do, and does not explain CLICK. Cut the explanation.
- **An empty flag in a Receive save (nothing).** `tests/test_editor_answers.py` (near line 1595) treats an empty
  flag in a saved case as set. For a Receive, a program file's empty flag means clear. Write
  `_set_flag(class_name) if flag_set(saved, tag, class_name) else "0"`. No Receive save reaches the line yet.
- **The message of `Contact.from_csv_token` (nothing).** `Contact.from_csv_token("XABC")` and
  `CompareContact.from_csv_token` raise the generic "Could not read ... as a condition cell" message. Each
  instruction class gives a message that names its own form, such as "Could not read 'copy(DS1' as a copy".
  Give the condition classes the same.
- **The per-token read-back in `write_csv` (nothing).** `_passed_checks` and `_reads_back_alone`
  (`csv/writer.py`) read each token back from its CSV text. They were to go once the constructors refused every
  value that the text drops, and that landed in #228. Measure the read-back. Remove it if every token that the
  checks built reads back alone. `tests/csv/test_trusted_read_back.py` holds the guard, and it bypasses the checks
  with `setattr`.
- **A `decode_program` test for a kept real (nothing).** The tests that decode a real saved in CLICK's text
  (`3.0E+38`, `1.50`) read clipboard captures (`_CLICK_REAL_TEXTS` in `tests/ladder/test_math_grammar.py`). No
  test decodes a program file that holds one. Add one that decodes it and encodes it back unchanged.
- **A guard that `check()` leaves its layout inputs alone (nothing).** `check()` hands a network and its circuits
  to the layout (`layout_check.py`). No test shows that they are the same after the call. Add one.
- **A refused Math with a legacy `H` constant (nothing).** A decoded Math that holds a refusal, such as the range
  `DS9 : DS5`, and a legacy `H70000` keeps its blob. `decode()` gives a `LegacyEncodingWarning` and a
  `RefusedFieldWarning`, and `encode()` writes `H70000` back, where a Math with no refusal writes `W70000`. So
  the legacy warning's advice to encode the rung again does not fix it.
- **A `Circuit` in a `Program` under `strip=True` (nothing).** `write_bundle` writes a `Circuit` placed in a
  `Program`. With `strip=True`, it raises `AttributeError: 'Circuit' object has no attribute 'conditions'`.
  Strip the circuit as it strips a rung.

## Sam decides

- **One rule for what `allow=` may keep (Sam).** Sam sorts a broken form into three kinds (2026-12-05):
  - CLICK's dialog accepts it and Syntax Check flags it. laddercodec may write it, and `check()` reports it.
  - It passes Syntax Check, but the PLC can't run it. laddercodec never writes it.
  - CLICK's dialog refuses it, with an OBJ-xxx error. laddercodec refuses it.

  `allow=` breaks the third rule, because the codes it keeps are dialog refusals. Today it keeps a refusal
  when the caller lists its code, the refusal is not one that is always raised (a choice or flag value, a
  value not in display form, pin rows), and the instruction encodes and decodes back the same. So it keeps
  `bank-not-allowed` in most fields. It can't keep a Math formula refusal, or a Send whose source is in a bit
  bank, because `build_blob` raises for both. pyrung asked for those two for its own tests and probes, and
  Sam said no on 2026-12-05. Sam decides later whether `allow=` keeps only Syntax Check findings, stays as
  it is, or applies the same limits to every instruction class. One case to put to him: `Contact("ABC",
  allow=["not-an-address"])` raises `AddressError`, so a contact keeps no address refusal under `allow=`.
- **`replace(inst, ..., allow=codes)` (Sam).** It would return a changed copy of an instruction that keeps
  each refusal that `allow` lists. Today `replace` raises `TypeError` for `allow`, and a caller builds the
  copy with the constructor and `allow=`. It waits on Sam's approval of the parameter.
- **A formula refusal's place in the CSV cell (Sam).** When `read_csv` refuses a Math formula,
  `FieldError.span` gives the place within the formula argument, without the spaces at its ends. It does not
  give a character offset within the CSV cell. The token parser strips the cell and its arguments, and it can
  rewrite a token that has blank arguments, so it does not know where the formula sits in the cell. Also,
  `CsvLocation` has no field for an offset. Adding one is new public API, and Sam approves it.
- **Copy `convert=` (Sam).** Decide whether a blank or unknown value is a field error or a token error, as was
  ruled for Math `mode=`.
- **A raw instruction with `rows=None` (Sam).** A `RawInstruction` with `rows=None`, whose blob parses as a typed
  class, takes that class's height. `decode(encode(...))` then returns the typed instruction. Decide whether
  that is right, or whether a raw box should stay raw.
- **Syntax Check rules `check()` doesn't report (Sam).** It reports C0001, C0002, C0003, C000A, C0202, C0205 and
  C0212. On a `Program` or a `Project`, it also reports C0101, C0102, C010C, C010D, C010F, C0110, C0111
  and C0115. On a `Project`, it also reports C0105 and C0201. It does not report these:
  - Next alone on its rung (C0009);
  - a timer inside For/Next (C1004);
  - Break or Continue without a contact (C000B, C000C);
  - the other timer, counter, shift and drum input-contact rules;
  - duplicate Timer or Counter addresses, and Out or Drum on a used timer address;
  - an unused timer or counter bit;
  - a Math function not followed by an operator;
  - a motion instruction that names an axis that does not exist.

  Decide which are worth a Finding. Sam decides which of them join the program rules.
- **A rung number on an encode error (Sam).** A `Finding` has `rung`, counted from 0. `EncodeError` has no
  `rung`, and the number is only in its message. Decide whether it gets a public attribute (`rung: int | None`,
  from 0), which is new API and a name that pyrung would read.
- **A span for a Math mode conflict (Sam).** `FieldError.span` is `None` when a decimal Math holds a hex-only
  key such as `AND`, though the message names it. Decide whether the span marks the key, and whether the same
  holds for the other mode conflicts.
- **The tag-id field names (Sam).** `Email`, `Home`, `PositionMove` and `VelocityMove` name some fields by tag
  id (`tag_60a5`, and so on). Renaming them changes public API.

## Needs CLICK

Each is a dialog check or a capture. Until CLICK answers, the code keeps the behaviour named.

- **Pin tees that no CLICK has run (CLICK).** A CLICK ran a count_up and an event drum whose pins tee off the box's main input. `check()` also accepts a tee after an OR block, a timer's reset, a shift, a count_down, pin terms with OR legs, and a tee in a rung with another output above it. A Syntax Check of each would confirm them.
- **A drum's jump step with the jump off (CLICK).** The constructor refuses a jump step that isn't blank while
  the jump is off. No capture shows whether CLICK keeps one. If it does, the CSV needs a form that holds it.
- **Captures for motion and Email (CLICK):** native Home, Velocity and Position, one per mode, and an Email with To,
  Cc, Bcc, Subject and both body modes filled, each field a distinct value. Their field maps are inferred and
  stay `raw(...)`. Include an Email with an address in its message, an ON/OFF message, a dynamic subject and a
  dynamic body. No capture has a filled array (0x68B0 or 0x68B1), and the tests use Emails built by hand.
- **Paste a stripped program into CLICK (CLICK).** Nobody has pasted the output of `write_bundle(strip=True)`.
- **ASCII Send and Receive (CLICK)** (static, dynamic, fixed, variable), and Home, Velocity, Position and Email
  with every status field set to a distinct address: native blobs to model later.
- **Other non-pinned boxes in a compact OR layout (CLICK).** `read_csv` lays them out as it does stacked 2-row
  Copies, and CLICK's post-check layout confirmed that. Capture one more shape (Math, Search or a timer under
  an OR).
- **The length form of a long string in a program file (CLICK).** CLICK saves a string of up to 63 characters
  with a one-byte count, and one of 130 characters as `ff`, then a u16 count. `decode_program()` reads a
  one-byte count up to 0xFE. If CLICK saves 64 to 126 characters in another form, `decode_program()` reads them
  wrong. Save a Compare whose text is 64, 126 and 127 characters long, and a Math formula of 500 characters to
  see that Math uses the same form.

### The step estimate's open questions (notes, not work)

Sam ruled on 2026-12-09 that these get no runner round. They record what `steps()` assumes.

`steps()` counts each form by the rule that CLICK v4's measurements show, with no padding (Sam, 2026-12-09).
`StepCount.unmeasured` names the guesses and the forms that reach past the data. It does not name a contact
outside X and C, or a number constant longer than measured. The measured cases are fixtures in
`tests/fixtures/program_check/`: `steps/program_size/`, `steps/probe/` (CLICK's count for one project, whole and
after each deletion), `steps/q9n307`, `steps/q9n308` and the `click/` cases with a Program Size. CLICK's
answers, with the step field of each instruction, are a results file in the sibling ClickNick work folder,
`../clicknick-wt/buildbot/jobs/math-steps-1209/RESULTS.md`.

- **Contact banks (CLICK).** Bit contacts were measured on X and C only, each at 1. Every bit contact counts 1.
  One runner round, a contact rung for each bank, would confirm it.
- **Text length (CLICK).** A Copy of 1 character costs 4 and of 3 costs 5. The rule adds `ceil((L-1)/2)`. A Copy
  of 2 characters would settle the slope.
- **Number length outside a Math (CLICK).** The length of a Copy, Fill or Search constant, or of a timer or
  counter preset, is assumed to add nothing. Copy, Fill and Search constants were measured at 1 digit, counter
  presets at 2 and timer presets at 4. A Copy of `123456789` and a counter preset of `2147483647` would confirm it.
- **The long-address drum.** A drum costs 1 more when its step has 4 or more digits, its accumulator 3 or more,
  or its flag 4 or more. In every measured drum those three were long together. A case with one of them long
  would show which one counts.
- **Break and Continue** were measured only as a pair, at 2, outside a loop. Each counts 1 there. Inside a For
  loop, where one normally sits, each counts 1 and is named in `unmeasured`.
- **Guesses:** Email, Home, Position and Velocity (8, plus 1 for every 2 characters of each field), a raw or
  undecoded instruction (8), an unknown condition (3), a NOP beside other logic (0), and the OR blocks of a
  laid-out rung that has no series-parallel tree (1 for each contact after the first).
- **Rules applied past the data:** a Math typed with leading zeros counts the text that CLICK saved. An OR shape
  or an output shape outside the measured ones counts by its rule. A pin row with no contact counts 1.
- **The unmeasured list.** `StepCount.unmeasured` names more forms than this list does. The docstring of
  `_steps.py` is the full list: a text constant of an unmeasured length, a `$hh` code, a Math token outside
  `MEASURED_MATH_TOKENS`, a Math that keeps the text CLICK saved in another form, and a formula that does not
  parse.
- **Ambiguous Math weights.** Two weights fit every measured formula for a colon (3 or 4) and for an X or Y
  address (1 or 2). The code takes the larger, and `unmeasured` does not name them.
- **The tumbler programs** (`tests/fixtures/tumbler/`) were last checked in CLICK v3.92, Sam said on
  2026-12-09. For four of their Math formulas, the step addresses differ from what CLICK v4 measured for the same
  formulas (`RESULTS.md`, Round 11, X1, X2, X4 and X5). So they are not v4 truth.

## Ideas (nobody has asked)

- **A Hypothesis property test.**
- **Home, Velocity, Position and Email status bits:** read-only `outputs` with busy, complete, success,
  error and error code (Email: sending, success, error, error code). The `raw(...)` token stays as it is.
- **Pin rows that don't match the box.** A rung whose pin rows disagree with its box's flags fails only when it
  is written.
- **The Home `11f5` flag.** `home.py`, `position.py` and `velocity.py` read tag 0x11F5 as set when its value is
  `-1`, `1` or blank, and write `1` or `0`. So a blob that stores `-1` or a blank there is encoded again as `1`.
  The item dates from #31 and does not say which blob failed. Whether CLICK writes such a blob is not recorded.
- **Speed: `write_csv` reads each rung back from `lay_out()`.** `csv_rows` and `write_csv` do not trust the
  layout (`csv/writer.py`). To trust it, `canonical(lay_out(c)) == lay_out(c)` has to hold.
- **Speed: `check()` rebuilds work on each call.** It builds the comment RTF each time (`layout_check.py`,
  `encode.py`) and a network of its own apart from the one that `canonical` builds.
- **A program file's typed entries encode from fields (design).** A Call's subroutine index (tag 3219) and a Math
  with a nickname formula encode from their fields, not from the stored value. Call 48 and 54 and Math 78 and 96
  differ from the clipboard, on the clipboard round trip too (`_ENCODER_FORM` in
  `tests/ladder/test_scr_clipboard_form.py`).
- **Cell header bytes in a program file.** `decode_program()` does not check the bytes at +0x0B, +0x0C, +0x0D and
  +0x19 of a cell. The cell rows of a typed Math, Tmr, Drum, Search and Shift Register differ from the clipboard.
- **The SCR blob dataclass** (Sam's idea). #154 builds each kept or raw blob from a form of its class, and every
  kept and raw cell in the program-file captures equals CLICK's clipboard cell. What is left: the typed entries
  in "A program file's typed entries encode from fields", a Copy 1201 (on the CLICK 3.92 list in Shelved), and
  the empty array entries of a Receive (688F) and a Send (6889, 688F). Of the 1674 instruction cells in the
  captures, 137 still differ from the clipboard. One frozen dataclass per class (ordered tags, defaults, array
  sizes, func code) would build all of them.
- **Two program-file fallbacks (unverified).** A job note reports that a Tmr with a blank preset and an SD tab in
  tag 607C fall back to a form that no test checks. It reports that the arrays a program file leaves out fall
  back the same way. No probe has checked this.
- **A rule-description API.** pyrung learns what a field takes by building the object and reading the error.
  That is on `main`. An API such as `field_rules(Copy)["source"]` is not built.
- **The `.python-version` pin.** It sets Python 3.13 for a fresh venv, because pyyaml has no wheel for
  3.15 and `make docs-build` fails without it. Delete the file when pyyaml ships a 3.15 wheel.

## Other repos

**For pyrung's export.** pyrung's export runs `check()` on the project it writes (pyrung #196). Two parts are
left. pyrung PR #201 moves pyrung's step count (`click/ladder/steps.py`) onto `steps()`, and merges once 0.11.0
is on PyPI. pyrung's own For/Next check (`click/validation/portability.py`) reports two findings at a different
place from CLICK. It reports `CLK_FORLOOP_NESTING_DEPTH` at the outermost For of a nest. CLICK reports C010D
(`for-nesting-depth`) at the 4th For. It reports `CLK_FORLOOP_RETURN_INSIDE` at the loop's For. CLICK reports
C0115 (`return-inside-loop`) at the Return or End inside the loop. laddercodec's `check()` matches CLICK in
both. The pyrung session changes its check to match.

**Waits on another repo, for pyrung:**
- pyrung checks every instruction family through laddercodec.
- `raw()` stays a no-op, and its status tags (once laddercodec exposes them) count as written outside the
  ladder.
- A slave ID out of range at run time: pyrung assumes an error bit and no send. Only a PLC shows what
  happens. This applies only to a slave ID given as a DS tag.
- `fill("AB", txt[1:5])` builds, and only the simulator objects. Validation and the export refuse it through
  laddercodec.

**For ClickNick:** two private imports remain: `laddercodec.operands.unchecked.unchecked` in a
test, and `decode_program._parse_header` and `_walk_until_framing_error` in `devtools/click_runner.py`. Either
laddercodec makes them public, or ClickNick stops using them.

## Stable public API

The public API is the names in `__all__`, which a test pins. Everything else is internal. Message text is not
part of the API. The open API work is in the queue: the tag-id field names under Sam decides, and ClickNick's
private imports under Other repos.

## Settled (don't reopen)

- **Blank arguments:** a blank argument of an AF token reads as its field `missing`. An absent keyword is a
  `CsvReadError`, and so is a Math `mode=` that is neither `decimal` nor `hex`. Every blank in a token is tried
  in the same form. The blanks that are still a syntax error are on the shelf.
- **Math real form:** CLICK's Math saves a real in positional form for an exponent from -4 to 6, and in
  exponent form otherwise. Typed without an `E`, a real keeps 6 digits after the point (`0.00012345` is saved as
  `0.000123`, `12345678.9` as `1.234568E+07`). Typed with an `E`, it keeps 7 significant digits (`1.2345E-04`
  as `0.00012345`, `1.2345678E+15` as `1.234568E+15`). The rules refuse each real that CLICK saves as another
  value and name the saved text. A real typed with a lowercase `e` follows the rule for a real typed without an
  `E`: CLICK saves `1.2345e-04` as `0.000123` and `1.2345678e15` as `1.234568E+15`. The rules refuse both. The
  refusal does not name CLICK's saved text yet (Ready to build).
- **The program rules of `check()`:** CLICK v4.00's Syntax Check answers are in
  `tests/fixtures/program_check/click/`. `devtools/gen_program_answers.py` builds a table of the project
  shapes from them. A finding gets CLICK's id, with `captured` True, only when the whole project has one of
  those shapes and CLICK reported that finding there. The shapes that CLICK has not answered are on the shelf.
  Sam ruled on 2026-11-26 that an End in a subroutine and a Return in Main are not allowed. pyrung's builder
  refuses them, and laddercodec adds no finding and no refusal. `check()` counts neither, so a program that
  holds one gets `missing-return` or `missing-end`. CLICK v4.00 pastes an empty rung in place of such a rung.
  Its Syntax Check then reports C0201 or C0105 for the saved program, which no longer holds the rung. In the
  cases `click/f3` and `click/f4`, CLICK's save is an answered shape. Their `program/` is a shape that CLICK
  never checked, so it gets no CLICK id (`CHANGED_ON_PASTE`).
- **A real in a Math formula (Sam, 2026-12-05):** CLICK 4.00's Math dialog saved `DF1 * 3.0E+38` as
  `DF1 * 3E+38`, which is the form that laddercodec writes. CLICK's Copy dialog saved `3.0E+38`, `1.0E-20`
  and `16777220.0` as `3E+38`, `1E-20` and `1.677722E+07`. The clipboard copy `math_real_point_zero.bin`
  keeps `3.0E+38`, probably because a pasted rung keeps its text. Sam ruled that the dialog save is enough,
  and no further check is needed. Decode still reads both forms.

- **The path in the scaffold resource (Sam):** `resources/empty_multirow_rule_minimal.scaffold.bin` holds a
  `C:\Users\<name>\Desktop\...` project path at offset 0x0C. `encode()` copies it into every buffer that it
  writes. Sam ruled that it is not sensitive and stays as it is. A branch may replace it with a neutral path
  when the goldens are regenerated for another reason.

- **A box after a box with pins (CLICK v4.00, 2026-11-25):** CLICK can't hold the two in one rung. A pin
  row runs from the rail to its pin, and a `T` or `|` can't go in column A. So any wire down to a later
  output crosses every pin row. CLICK joins the wires where they cross, and its Syntax Check refuses the
  rung: C0208 for a Counter's Reset, C0210 for a Shift Register's Clock, C0205 for a Timer's Reset.
  `lay_out` keeps refusing the shape. pyrung refuses the shape when a program is built. The user writes the
  next output as a rung of its own with `.continued()`.
- **Email, Home, Position and Velocity have no pin rows (CLICK v4.00, 2026-11-25):** Each box is three rows
  tall. A contact wired to row 2 or 3 is C0202 "Missing line connection". Their inputs, such as Home's limit
  switches, are dialog fields. pyrung wires nothing to them, so `lay_out` needs nothing for them.
- **Refusal strings (Sam, 2026-11-19):** the `.code` names and the `.field` and `.fields` strings
  (`Copy.src`, `Send.ip`, `Class.field[i]`) are frozen for the release. pyrung is the consumer, so a later
  change goes to both repos together.
- **Same address at both ends (Sam, 2026-11-19):** a range with the same address at both ends (`C1..C1`) is
  `duplicate-address` in every field, with OBJ-012 where CLICK answered it. `range-not-ascending` means only
  an end below the start (`C5..C1`).
- **OBJ-028 and OBJ-023 (Sam, 2026-11-19):** a Send of TXT that starts at an even address, such as TXT1000, is
  refused with the new code `txt-start-not-odd` and OBJ-028. A Fill into TXT of a number of more than one
  character keeps its code and reports OBJ-023 for the shapes CLICK answered.
- **An empty flag field (Sam, 2026-11-19):** `decode()` reads it as set, and issues a `LegacyEncodingWarning`.
- **Command limit (Sam, 2026-11-19):** a `make` or `pytest` command run through the bob wrapper stops after
  900 s.
- **Public class names (Sam, 2026-11-18):** `Instruction`, `InstructionToken`, `Condition`, `CsvReadError`,
  `CsvWriteError`, `PositionMove` and `VelocityMove` are the names, with no alias for the names that they
  replaced. The CSV tokens, the binary class names and the `Code` names do not change. `laddercodec` exports
  `Term`. Every other public name stays.
  `addresses()` is a public name too (Sam, 2026-11-20).

- **The CLICK grids are answered.** The runner tried whole grids, not samples: every bank and constant kind in
  each dialog field. `make editor-grids` writes the cases to `tests/fixtures/editor_grids/`, with laddercodec's
  verdict beside each, and the answers are committed there. `tests/test_editor_answers.py` compares the answers
  with the rules and lists each difference in `DISAGREEMENTS`, grouped by what is to be done. That test is the one
  place where CLICK's field rules are recorded. No rule is written from the 17 sampled rows in
  `ssweber.github.io/plan/rule-decisions.md`. Some answers are in another grid's file: the `preflight_<dialog>`
  cases are in the full grid's answers for that dialog, such as `counter.answers.json`; `receive_click_count1` is
  in `receive_click.answers.json`; and `drum_events_padded2` is in `drum_events_padded.answers.json`. A new grid
  is new runner work, and a field's rule is tightened when its answers arrive.
- **No `decode_project()` (BOB, 2026-12-10, after Sam asked whether laddercodec already has one).**
  `decode_program()` reads one `Scr*.tmp` and `Project(main, subs)`
  takes the programs, so laddercodec adds no function. The guide ("Decode a program file") shows the three lines.

- **Hex Math constants:** keep refusing `DH1 + 7` and `DH1 + 7H7`. Never rewrite them as CLICK's dialog does
  (`7h`, `77h`). The error names the fix.
- **Canonical constants (Sam, 2026-11-16):** the encoder writes the form that CLICK's dialog stores, wherever
  that correction keeps the meaning. That includes a typed `+` and a hex Copy source's leading zeros. Where the
  correction would change what the CSV says (hex Math digits without `h`, a Copy `EH` or `1Eh`), the encoder
  refuses the text, and the message names the fix. Addresses are written canonical everywhere, and tested.
  Modbus hex addresses are already canonical.
- **Hex Math words without `h` (Sam):** CLICK reads a word of hex digits typed without `h` as a hex constant:
  `abc`, `5`, `-5`, `005`, `C0`, `DD0`, `DF0`, `1E5`, `1-2`, `RAND(5,Ah)`, and `DH0` as `D0h`. laddercodec
  keeps refusing them. A CSV says what it means, so laddercodec refuses `DH0` meaning `D0h` and `10` meaning
  16. `DISAGREEMENTS` keeps them as kept differences.
- **Copy into DS of text that isn't a number (Sam):** CLICK accepts `1E`, `E5`, `"HELLO"`, `"E"`, `"e"` and
  `"1E5"` as a Copy source into DS1. It stores the real that it parses them to (0.0, or 1.0 for `1E`).
  laddercodec keeps refusing these six. DS is an integer, so a real such as 0.0 or 1.0 is no source for a
  Copy into DS1. Typing a valid constant can't make that rung either, because 0.0 into DS becomes 0.
  `DISAGREEMENTS` keeps them as kept differences.
- **A bare number copied into TXT (Sam):** `copy(5,TXT1)` is refused. It needs `to_text`.
- **Rule codes (Sam):** the codes are kebab-case names in `.code`, with CLICK's id in `.click_id`, and `allow=`
  takes the name, never the id.
- **A real constant that CLICK saves as another value** (more than 7 significant digits in a single Copy
  source or a Fill value; in a Math, the rule in **Math real form**) is refused, and the refusal names
  CLICK's form. It is never rewritten.
- **Text past TXT1000** stays refused (OBJ-003), though CLICK accepts a pasted one.
- **Search keeps `op` and Call keeps `subroutine`** as field names.
- **`feat/productivity-codec`** stays as a branch for now.
- **A last rung of only wires in an SCR save.** It can't be told from CLICK's own trailing empty rungs. Both
  are records with no instruction and no comment, byte-identical, and CLICK keeps 1 to 4 trailing empties. So
  `decode_program` drops it. Nothing to do unless CLICK's save differs somewhere not yet seen.
- **A padded TCP address (Sam, 2026-11-20):** laddercodec accepts `010.2.3.4` and writes `10.2.3.4`. Each
  part is read as decimal.
- **A space in an address (Sam, 2026-11-17):** an edge space, or a space inside an address (`DS 1`), stays
  refused on purpose, though CLICK's dialog accepts it. An instruction holds the address in display form. Decode
  reads CLICK's saves of such an address, and a decoded Compare whose Data B holds `DS 1` keeps the refusal.
- **What CLICK saves for a space in an address (CLICK):** the rules refuse each of these, as **A space in
  an address** says.
  - CLICK removes the space in a Fill source (`DS 1`), a Counter's done bit (`CT 1`), a For count (`DS 1`),
    a Shift Register's start bit (`C 1`), a Timer's done bit (`T 1`) and a Time Drum's jump step (`DS 1`).
  - CLICK saves the text with the space in a Counter preset (`DS 1`), an Event Drum event (`X 001`), a Time
    Drum output (`Y 001`) and preset (`DS 1`), and a Send's source, exception response, Sending bit and
    CLICK-addressing slave address (`C 1`, `DS 1`). `decode_program` reads each of these saves with a
    `RefusedFieldWarning`.
  - CLICK saves a Timer preset of `DS 1` as no preset at all.
  - A preset with a space at one end: CLICK saves a Counter preset ` DS1` and a Timer preset `DS1 ` with
    the space, and `decode_program` reads these two saves as `raw(...)`. CLICK saves a Counter preset
    `DS1 ` and a Timer preset ` DS1` as no preset.
  - A Shift Register from `C1` to `C 1`: with a PLC connected, CLICK accepted it. On an offline C2-03CPU
    project, CLICK exited after OK with no error box and no save, in two runs. Why it exits is not known.
    CLICK refuses `C1..C1` with OBJ-012.
- **Text that isn't a number, saved as typed (CLICK):** CLICK saves the Counter presets `1-2` and `--5`
  and the For counts `1 0` and `1 2` as typed. The rules refuse each, because none is a number.
- **Quoted text with an E into TXT (Sam, 2026-11-17):** the rules keep accepting it, and the encoder keeps
  writing it as text, though CLICK stores it as its float value. A Copy `"HELLO"` into TXT1 saves the source
  `0.0`, ends in TXT3 and has conversion type 3. Decode reads that save as
  `copy(0.0,TXT1,convert=to_text(...))`. A Fill of `"HELLO"` into TXT1..TXT2 or TXT999..TXT1000 saves
  `0.0` too. The rules refuse it as text of more than one character.
- **A pointer in a single Copy (CLICK):** CLICK saves a plain Copy with a pointer on one side or both as
  conversion type 7: `DF[DS1]` into `DD[DS1]`, `DF1` into `DD[DS1]`, `DD1` into `DF[DS1]`, `DF[DS1]` into
  CTD1 and CTD1 into `DF[DS1]`. It also saves type 7 for `DF[DS1]` into DD1, for `DD[DS1]` and `CTD[DS1]`
  into DF1, and for DF1 into `CTD[DS1]`. Its dialog offers Copy Binary for `DF[DS1]` into `DD[DS1]`, and
  saves it as type 8 with 0x2206 `1`. The encoder writes these tags, and 0x2206 `0` in a plain copy, which
  CLICK's save leaves out. It writes 0x1201 in the older form (see Open (CLICK v3.92)). Decode reads either
  form.
- **A Fill into TXT (CLICK):** CLICK saves `fill(5,TXT1..TXT2)` as `5` and `fill(1.5,TXT1..TXT2)` as
  `1.5`, with no conversion option. The encoder writes the same tags, except 0x1201, which it writes in the
  older form (see Open (CLICK v3.92)). A PLC ran laddercodec's `fill(0.0,TXT...)` with 0x1201 `0` and wrote the
  same text as CLICK's own rung with `-1`. Sam ruled on 2026-12-04 that the encoder keeps writing `0`.
- **A long real in a Fill (CLICK):** CLICK keeps 7 significant digits of a Fill's value, the same as in a
  single Copy's source. It saves `fill(1234567.8,TXT1..TXT2)` as `1234568.0`. Into DF1..DF2 it saves
  `1234567.8` as `1234568.0`, `1.2345678` as `1.234568`, `0.33333334` as `0.3333333` and `3.4028235E+38`
  as `3.402823E+38`. The rules refuse such a real in every bank and name the real that CLICK saves. No save
  into another bank is recorded. A Fill's value is typed into the single Copy source field, and CLICK cuts a
  real in that field in every bank where its save is recorded.
- **Fill text that isn't a number, into DS (CLICK):** CLICK accepts `1E` and `E5` as a Fill into DS10..DS11,
  and saves them as the reals `1.0` and `0.0`. The rules refuse both, as they refuse the same text in a
  Copy into DS1.
- **Math reals in exponent form (CLICK):** a decimal Math saves a real positionally from 1E-04 to below
  1E+07, and in exponent form otherwise, as the code writes. It saves `9999999` as typed, `1e7` to `1e9` as
  `1E+07` to `1E+09`, `1.5e10` as `1.5E+10`, `1e-5` as `1E-05` and `1.0E-10` as `1E-10`. It keeps the `+` of
  a real and drops its trailing zeros, so it saves `+2.50` as `+2.5`. CLICK saves `1e6` as the integer
  `1000000` (`W1000000`), and the code writes the real `1000000.0` (see Math real stored type).

## Shelved

Sam ruled on 2026-11-28: fix now only wrong output, or a crash, in a form that people write. Every other CLICK
edge case waits here, with no fix, PLC round, runner case or question to Sam until the rest of the roadmap is done.

- **A numeric tag that CLICK never writes.** A Copy blob whose tag 0x2223 holds `" 1"`, `"+1"`, `"1_0"` or `"١"`
  decodes as a Copy, because `tag_int` reads the tag through `int()`. With only ASCII digits, the blob stays raw.
- **A blank that a CSV token reads as syntax.** `pack_bits(,)`, `unpack_to_bits(,)`, `toggle(C1,on_acc=)`,
  `rise()`, `DS1==` and `~` raise a `CsvReadError` with no field. The coil parser accepts `out(C1,)`, and it reads
  `out(,oneshot=)` as an `address` refusal of `oneshot=`.
- **A large array count in `raw(...)`.** `raw(Home,0x2734,1,2237[100000000]=0)` builds one field per entry, 10^8
  in all, and can hang.
- **Refusals that could name CLICK's save.** `fill(1E,DS1..DS2)` and `copy(E5,DS1)` are refused as addresses.
  CLICK saves them as `1.0` and `0.0`. The refusal of `fill(DS 1,DS2..DS3)` could name `DS1`. The refusals of
  the same space in a done bit, a For count, a Shift Register's start bit and a Time Drum's jump step could name
  the address without the space too.
- **The order of checks in a Math range.** `math(MAX ( DH2 : DH1 ),DS1,mode=decimal)` and
  `math(DH1 + SUM ( DS5 : DS2 ),DS1,mode=decimal)` report the range's OBJ-1014 or OBJ-1015 first. A median over a
  refused bank past 1024 bytes reports OBJ-1002 before OBJ-1013. CLICK has answered none of these.
- **Copy-family ids.** `copy(DS2,XD0)`, `copy(DS2,X[DS1])` and `copy(-$41,DS1)` get no id, and CLICK answers
  each with one. `copy(C1,X017)`, `copy(99999999999,X001)` and a bit, text or `10000h` into SD43 have no answer.
  In Math and Fill, an empty text, a signed hex constant and a hex constant of more than 8 digits get no id.
- **Copy Binary of a real into TXT.** `copy(DF[DS1],TXT[DS1],convert=to_binary)` is refused, and CLICK has not
  answered it. No save shows what CLICK writes for a real into TXT when you press OK.
- **The writable-SD list in a Block Copy.** CLICK answers `blockcopy(DS1..DS2,SD42..SD43)` and
  `blockcopy(DS1..DS2,SD147..SD148)` with OBJ-018, and `blockcopy(DS1..DS2,SD215..SD216)` with OBJ-004. The code
  reports the same. A read-only start that ends on a writable SD, such as `blockcopy(DS1..DS2,SD28..SD29)`, has
  no answer, and the code refuses it with no id. An unlisted SD below SD29 in other fields has no answer either.
- **RAND bounds.** `math(RAND(1h,01h),DH1,mode=hex)` is refused as equal bounds, and
  `math(RAND(1,+1),DS1,mode=decimal)` is accepted.
  No answer shows the order of ids in `RAND(DF1,DF1)` or `RAND(-5,Ah)`, or whether `LSH ( XD0 , 1h )` takes XD.
- **Pack and Unpack shapes with no answer.** `pack_text(TXT1..TXT7,DS1)` is accepted at any length.
  `pack_text(TXT1..TXT5,DH1)` is refused. `pack_words(DH1..DH3,DS1)` and `pack_bits(C1..C33,TD1)` report the
  count first. `unpack_to_bits(DH1,Y016..Y021)` is refused, and `unpack_to_bits(DH1,Y021..Y036)` is accepted.
- **Addresses saved as typed.** Decode reads each of these typed forms in display form, though no answer shows
  it: `dh1` as a hex Math result, `X0001`, `y021`, `XD01`, `SD[sd1]`. These stay raw: `Y1` as a Copy
  destination, a typed Fill or Unpack destination and a typed Math's operand slots.
- **A set flag in a program file.** An entry that no family reads writes a set flag as `1`, or `-1` in a Copy,
  Drum, Math or Search. For a class that no capture shows, `1` is a guess.
- **A Fill into SD that does not end above its start.** `fill(0,SD31..SD31)` and `fill(0,SD32..SD31)` are
  refused with no id, and CLICK has not answered them.
- **A Fill range in two banks.** `fill(0,DS1..TXT1)` and `fill(0,DS1..C1)` get no id. CLICK answers OBJ-008, or
  OBJ-004 for a range from SD and OBJ-024 for one from TXT.
- **A Fill into TXT of a number of more than one character.** `fill(+5,TXT1..TXT2)`, a decimal with a leading
  zero, `-0` and a hex constant of only zeros (`00h`) get no id, and have no answer. Quoted text of several
  characters gets no id either, and CLICK answers it with OBJ-023.
- **A Receive into TXT from an even start.** `receive(..., dest=TXT2..TXT3)` is accepted. A Send refuses such a
  start with OBJ-028.
- **A Block Copy source across two X/Y modules.** `blockcopy(X015..X102,C1..C4)` gets no id. CLICK answers a Pack
  with OBJ-033. What OBJ-035 is for is not known.
- **One C bit for two Receive status fields.** `receive(..., receiving=C1, success=C1)` gets no id. A Send's id is
  OBJ-014.
- **A Modbus remote hex address past FFFEh.** `receive(..., remote_start=ModbusAddress("FFFFh"))` is refused with
  no id. A Send's hex start past FFFDh gets OBJ-010.
- **OBJ-010 elsewhere.** Is it CLICK's id for a Send or Receive that runs past C2000, and for the room left in a
  DD hex start?
- **The Out variant's refusals.** `toggle(SC1)` and an Out variant in a bank that it refuses get no id.
- **A blank field.** `count_up(CT1,CTD1,preset=)` is refused with no id. CLICK answers OBJ-001 for a blank
  address, OBJ-006 for a blank Copy source and OBJ-1001 for a blank Math formula.
- **OBJ-002 and OBJ-003.** Which dialogs report them for an address that is not one, such as `for(x)`, and for a
  number outside its bank, such as `out(C0)`?
- **A coil range with two refusals.** `out(C1..SC1)`, `out(immediate(Y001..C2))` and `out(C1..DS0)` report OBJ-008
  or the end's OBJ-004 first, and no answer covers them. `out(Y001..X[DS1])` gets no id, and CLICK reports OBJ-005.
- **The example in a refusal.** Helpers such as `example_address` pick the example from tables, and the
  instruction is not rebuilt with it, so the example can be one that the instruction refuses. No form that
  shows it is recorded. `_source_span` rebuilds a Send with its example.
- **An even TXT count that FFFEh refuses.** `Send(..., source="TXT1", remote_start=ModbusAddress("FFFEh"),
  function_code=16, quantity=1)` says to send an even count, and FFFEh refuses every even count.
- **A one-digit `$` code in a Fill.** `fill($1,TXT1..TXT2)` is refused, and `copy($1,TXT1)` is accepted as `$01`.
  CLICK's Fill dialog has not answered `$1`.
- **Open (CLICK v3.92).** CLICK v4 writes -1 in tag 0x1201 of a single Copy with a numeric source and no
  termination code, such as `copy(DS1,DS2)`, and the encoder writes 0. If v3.92 reads a pasted -1 as it reads 0,
  the encoder could write -1 in every Copy and Block Copy. Then 19 goldens need paste checks.
- **Constants in other dialogs.** The code writes `fill(0ffh,DS1..DS2)`, `fill(005,DS1..DS2)`, `DS1==+5`,
  `DS1==005`, `DF1==1.50`, a timer `preset=0050` and a Search `005` as typed. CLICK has not answered what its
  Fill, Compare, Search, Timer, Counter, Out variant, drum and For dialogs store for them.
- **`-00` in a Copy.** `copy(-00,DS1)` writes `0`. CLICK stores `-0` as `0`, and has not answered `-00`.
- **`$0d` as a Copy source.** `copy($0d,TXT1)` keeps the lower case. CLICK has not answered whether it stores
  `$0d` or `$0D`.
- **Hex Copy sources with `E` (Sam).** Sam has ruled that `Eh` and `1Eh` as Copy sources into TXT are
  accepted, and stay refused elsewhere. The code does this. CLICK has not answered a paste into CLICK 3.92, a
  Copy Binary of either, or a pointer destination. Every answer here is from CLICK 4.00.
  - In the Copy dialog, with TXT as the destination, OK changed each of these to a real. CLICK saved `0.0` for
    `Eh`, `0Eh`, `00Eh`, `000Eh`, `E0h`, `AEh`, `00AEh`, `FEh`, `FFFEh`, `CAFEh` and `BE5h`. It saved `1.0` for
    `1Eh`, `001Eh` and `1AEh`, `2.0` for `2E0h` and `100000.0` for `1E5h`. The runner set the text of the field,
    and nobody typed it. A run that sent `Eh` and `AEh` one character at a time also saved `0.0`.
  - Pasted, `Eh`, `1Eh`, `0Eh`, `AEh` and `00AEh` stayed hex. CLICK saved the text unchanged, and the PLC wrote
    the hex digits. `000Eh`, `001Eh`, `01Eh`, `1E5h`, `01E5h`, `E0h`, `00E0h`, `2E0h`, `02E0h`, `1AEh`, `CAFEh`
    and `FFFEh` stayed hex when pasted from laddercodec's encoding.
  - Pasted `Eh`, `0Eh`, `AEh` and `00AEh` also stayed hex after their dialog was reopened and OK was pressed
    with no edit.
  - In a Fill into TXT, CLICK saves `Eh` as `0.0`, and the code refuses `Eh`. CLICK has not answered
    `fill(AEh,TXT1..TXT2)`, which the code refuses with OBJ-023, or `fill(0Eh,TXT1..TXT2)`, which it refuses
    with no id. CLICK has not answered `fill(Eh,DS1..DS2)`, which the code accepts.
- **Two Copy forms never run in CLICK.** A Fill into TXT with a termination code, and a Copy Binary of a
  one-character constant such as `5`. The code assumes that the second has no end.
- **A Math typed in the nickname view.** CLICK refused `DS1 + DS2` typed in the nickname view. In the hex
  nickname view, it read `DH1 AND DH3` as `D1h AND D3h`. One test (`test_nickname_display_wraps_each_operand_once`
  in `tests/ladder/test_math.py`) covers `show_nicknames`. What each nickname view saves is not known.
- **Speed on a large project.** These timings are from before #224-#227 and were not repeated after them. On a
  made-up project of 1,200 rungs on a busy machine, decode took 0.8 s,
  `csv_rows` one rung at a time 1.7 s, `write_csv` 1.8 s and `read_csv` 0.9 s. 42% of the profiled time was the
  check that rebuilds each rung from its rows (`_validate_roundtrip`). Keep that check. ClickNick first removes
  its own repeated calls.
- **Constants that CLICK 4.00 accepts and CLICK 3.92 refuses (Sam, 2026-12-03).** laddercodec reads and writes
  them, and `find_v4_only()` reports them. A Fill of a hex digit into TXT is the only one known. Sam entered it
  by hand: 4.00 accepts it, and 3.92 refuses it with OBJ-024. By hand, a Copy of `Fh` as text with `$0D`, and a
  Copy Binary of `Fh` and of `15` with `$0D`, work the same in both. CLICK 3.92 has not answered these three:
  - a Copy Binary of a number constant into TXT with no termination code
  - a Copy Binary whose end is past TXT1000, which 4.00 refuses with OBJ-003
  - a paste of a Fill of a hex digit into TXT
- **Typed `1E3h` in a hex Math.** `math(1E3h,DH1,mode=hex)` is accepted. CLICK's dialog has not answered it.
- **The id of `MAX ( DS1 , DS2 )`.** `math(MAX ( DS1 , DS2 ),DS3,mode=decimal)` is refused with no id.
- **Reals that the Copy and Math grids answered.** CLICK has answered these forms. `math(1E5,DF1,mode=decimal)`
  writes `100000.0`, and CLICK stores `100000`. `1.5E+3` and `1.5E3` write `1500.0`, and CLICK stores `1500`. The
  code stays unchanged until a branch adopts CLICK's forms. The other forms in the `copy_single` and
  `math_decimal` answers match the code.
- **A Receive into Y101 or later from C, T, CT or SC.** The count room there may be 0. Check
  `receive(..., remote_start="C1", dest=Y101..Y117)`, the same with 102 elements, and Y101 from T1 with 1 element.
  The code allows the slot run (16 from T1) and, from C, the C room.
- **The 17th element from X001.** Which X point `receive(..., remote_start="X001", dest=C1..C17)` reads last
  needs a PLC.
- **Text in Compare's Data A.** `"A"==TXT1` is accepted. The dialog offers = and !=, and no save shows which one
  it stores.
- **A one-digit `$` code in Compare's Data A.** `$1==TXT1` is refused. Data B and a Search value keep `$1`.
- **Text outside printable ASCII in Compare's Data A.** `"é"==TXT1` and a tab are refused. Data B keeps them.
- **The character that a code from `$80` to `$9F` names.** `fill($80,TXT1..TXT2)` is accepted. cp1252 and
  latin-1 differ for these codes. On a PLC, fill TXT1 with `$80` and read TXT1 in the Data View.
- **`DH` as a hex constant.** `copy(DH,DS1)` is accepted as the constant D, and so is `DH` in a Search value,
  Compare's Data A, a Fill, a Math and a hex remote address. CLICK saves Compare's Data B empty for `DH`.
  `DH1==0DH` is accepted and `DH1==dh` is refused.
- **Search value pairs and Compare's real bound.** `search(DS1..DS10 == DH1,result=DS11,found=C1)` is refused
  with OBJ-004 by the group rule, and no answer shows the pairs of other groups. `3.5E+38==DF1` is refused with
  OBJ-005.
- **A coil range over SC.** `out(SC50..SC60)` is accepted. Does Compile refuse an SC range with read-only bits
  between its ends?
- **A pasted Math result into SD9, YD1 or YD0u.** No one has pasted `math(DS1 + 1,SD9,mode=decimal)` or the
  same into YD1 or YD0u and copied it back. The code refuses all three.
- **Math X/Y range members.** No answer shows `math(SUM ( X101 : X401 ),DS1,mode=decimal)`, a Y range from the
  option slot, or the lists that CLICK stores on a CPU with I/O modules. The code refuses a range with an end in
  021-036, with three exceptions.
- **Math real form, the open parts.** The refusal of `math(1.2345e-04,DF1,mode=decimal)` says "may have more
  digits", and could name CLICK's save, `0.000123` (Ready to build). Which forms CLICK cuts and which it only
  normalizes (`1e5`, `1.`, `0.0015`) is not known.
- **Math real stored type.** CLICK stores `1E5` as `W100000`, `1.5E+3` as `H1500`, `1234567.0` as `W1234567` and
  `1e6` as `W1000000`, and the encoder writes reals. The code stays unchanged until a branch adopts CLICK's
  forms. Whether the stored type changes what the Math computes is open. CLICK has not answered `5e5`, `2.5e6`
  and `1.5e3`.
- **Send Word Swap after a change of function code.** The runner case `send fc16 984 400001 <- DS1 x2
  word_swap=ON`, switched to FC06 and saved, answers whether CLICK keeps Word Swap. The code refuses it.
- **Remote address `h`.** `send(..., remote_start=ModbusAddress("h"))` and `1HH` pass the dialogs' span check.
  The code refuses both, and no save shows what CLICK stores.
- **A termination code with other options.**
  `copy(5,TXT1,convert=to_text(suppress_zero=0,termination_code=$0D))` and
  `copy(1.5,TXT1,convert=to_text(exponential=1,termination_code=$0D))` are accepted. CLICK has saved neither.
- **A line break inside a text constant.** `copy("A`, a line break, `B",TXT1)` is accepted, and so is LF or CR in
  a Compare Data B or a Search value. A Fill into TXT accepts both too: `Fill('"\n"', "TXT1", "TXT3")` and the same
  with `"\r"` round-trip through CSV. CLICK has not answered any of them, in a Fill or elsewhere.
- **A Fill into SD from a read-only start, with the end at or below it.** `fill(0,SD28..SD1)` and
  `fill(0,SD148..SD147)` are refused with OBJ-004. CLICK refuses `SD1..SD1` and `SD2..SD1` with OBJ-004.
- **A character above U+FFFF.** `copy("😀",TXT1)` and `fill("😀",TXT1..TXT2)` are refused. CLICK has not answered
  them.
- **A Fill into TXT of a character outside ASCII that CLICK has not answered.** `fill("Ā",TXT1..TXT2)` (U+0100)
  and `fill("٣",TXT1..TXT2)` (U+0663) are refused. CLICK's editor has answered neither.
- **A box past the last row.** A `Rung` built in Python with a Copy on row 32 of a 32-row rung encodes.
  `check()` reports it as `layout-too-tall`, and `read_csv` refuses it. No one has tested what CLICK does with it.
- **An address number of six or more digits.** `C000001` is refused. CLICK's editor has not answered it.
- **Comment text that no capture shows.** The decoder reads a comment of `a`, U+0081, `b` with a C1 control, and
  each non-ASCII byte in a font whose charset is not 0 or 134 as U+FFFD. A comment typed with an IME is untested.
- **Unanswered shapes for the program rules of `check()`.** `check()` gives each finding below no CLICK id. To
  answer a shape, paste it into a new CLICK v4.00 project, run Syntax Check, record the output and the saves in
  `tests/fixtures/program_check/click/`, and run `make program-answers`.
  - A For with no Next and no Return or End after it: `for-without-next` at the For.
  - Two loops open at the last End: one `for-without-next` at the End, after its `return-inside-loop`.
  - A stray Next in a subroutine that Main calls outside any loop: `next-without-for`. Inside a loop, the Next
    closes the loop around the Call, and CLICK reports nothing there (q1c).
  - In a subroutine that Main calls inside a loop: a Return in its own loop, more Nexts than loops around the
    Call, a 4th loop and One Shot on its 2nd For. Why q2b's Sub1 gets no `next-without-for` is not known.
  - A subroutine that Main calls from inside 1 loop and from inside 2: `check()` counts the deeper Call.
  - A subroutine that Main does not call: `check()` reads it as called outside any loop.
  - One Shot on the 3rd For of three nested loops in Main.
  - Five nested loops and five Nexts in Main: `for-nesting-depth` at the 4th and 5th Fors, and
    `next-without-for` at the 4th and 5th Nexts.
  - Three loops in Main around a Call to `sub1`, with one loop in `Sub1` (`own/call_other_case/`):
    `for-nesting-depth` at Sub1's For.
  - A Call to `sub1` on a PLC. Syntax Check matches it to `Sub1` (q6b). Whether the PLC runs Sub1 is untested.
  - A Call in a subroutine, typed in CLICK's editor. A paste drops it (q5a, q5b). A Call there that names a
    missing subroutine gets only `nested-call`.
  - A Break or a Continue in a subroutine that Main calls inside a loop: nothing, or `break-outside-loop` or
    `continue-outside-loop` after a stray Next.
  - A Break or a Continue in a subroutine that Main calls outside any loop, or does not call: reported as in
    Main (q7).
  - A Break or a Continue after the last Next of a loop: reported.
  - A Break or a Continue after a For that gets `for-nesting-depth`: nothing, because 3 loops are still open.
  - A Break or a Continue after an undecoded marker: nothing.
  - A Next, a Break or a Continue in a subroutine, when the reading of Main stops at a marker or at a raw For,
    Next, Return, End or Call: nothing outside the subroutine's own loops.
  - A Call to a missing subroutine inside a loop, or in a project with other subroutines:
    `call-without-subroutine` (q6a). Main's Calls after a marker get nothing.
  - A Call to a missing subroutine in a `Program` checked alone: nothing.
  - A Call in Main whose `subroutine` is not text: no `call-without-subroutine`.
  - An End behind a `T` in a later column than B, such as F, that only wires join to the rail: counted, with no
    `missing-end`. CLICK counted the `T` in column B (f2), and did not count an End behind SC1 (f6).
  - A Main with no rungs: `missing-end` at rung 0. CLICK reported C0105 at rung 1 for an empty subroutine (f5).
  - A program whose reading stops at a marker, or at a raw For, Next, Return, End or Call, before an End or a
    Return that always runs: neither `missing-end` nor `missing-return`.
  - `missing-end` or `missing-return` in a program of another length: at the rung after the last rung. CLICK
    answered a 2-rung and a 3-rung Main, and an empty, a 1-rung and a 2-rung Sub1.
  - The shapes in `UNANSWERED` in `tests/test_program_check.py`, such as `For, For, X2 -> End, Next, Next, End`
    and e3 with a Return in place of the End (`X1 -> Out, Return`).
- **CLICK ids for Compare and Search refusals.** `TXT1==$100` and
  `search(DS1..DS10 == $G1,result=DS11,found=C1)` get no id, and CLICK answers OBJ-005. So do `$` and `$ 41`. A
  Search table in a bank that Search refuses (`C1..C10`) gets no id, and CLICK answers OBJ-004, or OBJ-005 for an
  XD0u or YD0u start. `DH1..DS1` gets OBJ-008 and `TXT1..TXT1` gets OBJ-012, and CLICK answers OBJ-004.
- **Unicode line separators.** U+2028, U+0085, VT, FF and x1C-x1E outside quotes read as whitespace in a CSV
  token, such as `copy(DS1,` U+2028 `DS2)`.
- **Copy Binary decode.** A type 8 Copy decodes without a check of tag 0x2206.
- **An RTU Send or Receive whose tag 0x622B holds anything but `...`.** The decoded instruction does not keep its
  stored blob, so `encode()` writes `...` there.
- **Three RTF forms that the comment readers disagree on.** `_decode_rtf` and `undecoded.recover_text` read a
  `\ucN` before `\fsN`, a `\uN` above 0xFFFF, and a brace as the fallback character of a `\uN` differently.
  CLICK writes none of them.
- **Code page 936 text that Python's `gbk` codec cannot read.** A comment with the byte 0x80, or with a
  user-defined code that Windows reads as U+E000 to U+E864, decodes as U+FFFD with `partial`. A table like the
  code page 1252 one in `_rtf.py` would let the decoder read them.
- **A hex Math refusal without an OBJ id.** "A hex constant above FFFFh has at most 8 digits" has no id in a Math.
  `math(DH1 + 0000000001h,DH2,mode=hex)` is refused with OBJ-1009 instead, so a Math never shows that message.
  Find the id that CLICK shows there.
- **The refusal of junk input.** `count_up(CT1,CTD1,preset=#)` says that `Counter.preset` takes a decimal
  integer. It does not say what is wrong with `#`.
- **The operand probe recheck.** Recheck each operand field that `devtools/operand_probe.py` finds surprising,
  and fix or delete it.
- **A down wire in the output column.** A clipboard rung with one decodes as an undecoded marker. Sam punted it,
  because no one draws one.
- **An unpowered `NOP` on a first row.** `layout_check._blank_rows` counts a first row that holds only an
  unpowered `NOP` as content, so the C0202 row numbers can be off by one.
- **A clipboard row count that is too low.** When the program header counts fewer rows than the grid holds, the
  last rung loses its later rows with no marker (`_walk_grid`'s bound and `_decode_single`'s slice).
- **An argument on a pin that takes none.** `.reset(DS9)` reads as `.reset()` with no error. A CSV states the
  circuit, so the reader should refuse it.
- **Layout captures.** Each needs a CLICK capture:
  - an unpowered real box (coil, timer);
  - a reset wired from the rail;
  - shared pins;
  - C000A through a branch: an output behind a contact of its own above a pinned box on one net;
  - a box on the net of a reset with no contact of its own (`instr-copy-multirow-2af-T`). `check()` reports
    C000A with `captured=False`. CLICK may report C0212 too, or accept it;
  - a bridge whose timer reset tees off its own main input. `check()` reports C0001, and CLICK may add C0205;
  - a `NOP`, or a box with a used pin, above a pinned box on its main input's net. C000A is expected, as for an
    output;
  - a pin's net shared with another pin, or with a main input above the pin. `check()` reports C000A;
  - an unwired shift clock, drum jog or counter down. C0202 is expected, as for a reset;
  - a pin row of wires that no rail or contact reaches. C0202 at AF is expected, as for an empty row;
  - two groups of boxes that share nets in one rung: one C000A line or two;
  - C0206-C0214;
  - a `NOP` behind a contact in a rung that is split at the rail. `read_csv` keeps the rung as drawn, and
    `lay_out()` refuses it with `layout-nop-split`;
  - two separate legs that hold only a `NOP` each, to show whether C0003 is reported once per rung or once
    per net.
- **A rung of wires alone.** CLICK's check wires it through AF into a `NOP` (`tests/test_check_shapes.py`, rung
  14), and `read_csv` returns it as drawn. Should `read_csv` return the post-check form? A `NOP` in a rung of
  wires is a token that the CSV does not hold. What does CLICK's check do with a rail-fed `NOP` beside a counter
  with `.reset()`, beside a Copy, and beside `end()`?
- **SCR decode of a Math whose range is refused.** Before #154 it kept only 6 of Math's 5510 fields. #154 builds
  the blob from the class's clipboard form, but `_COMPOSED_FORM` in `tests/ladder/test_scr_clipboard_form.py` still
  lists tag 688C (the reserved slots) as different from CLICK's. No program file in the fixtures holds a refused
  range, so no probe can show whether the blob now holds all 5510 fields. It is unverified.
- **Send and Receive padding slots.** CLICK writes the slot index, and the encoder writes another form. A change
  touches all 19 Send/Receive goldens and needs paste checks. Check against the current encoder before starting.
- **Three pointer readers.** `split_pointer` (`operands/address.py`), `_LOOSE_POINTER_RE` in `normalize_address`
  and the partition in `check_box_operand` (`copy.py`) disagree on a line break in the index, on nested brackets
  and on lower case. A Pack destination `DS[DS1\n]` is refused as `pointer-outside-copy`, and `split_pointer`
  would make it `not-an-address`. Making them one reader is a rule change.
- **Drum wording.** A time-event drum with events only is refused as `Drum.presets: 0 steps`. The guide does not
  say that a time drum's blank `accumulator=` is a `FieldError`.
- **`constant_text()` and a refused form.** It can return `0.33333334`, which a Math or a Copy refuses. A public
  helper would return CLICK's form for a value.
- **RawInstruction's hex fallback.** It breaks when the hex contains `,` or `)`.
- **A keyword given twice in a CSV token.** `copy(DS1,DS2,oneshot=1,oneshot=0)` reads as `oneshot=0`, because
  `csv/token_parser.py` keeps the last value. Send and Receive refuse a repeated keyword. The other families
  do not.
- **The text of `RefusedFieldWarning`.** It says that the instruction "holds a value CLICK's dialog refuses". For
  some refusals, CLICK's dialog accepts the value and only laddercodec refuses it: an X/Y range, hex without
  `h`, a Copy source such as `E5` or `1E` that CLICK saves as a real, and a space inside an address.
- **Tag 0x6068 of a time drum.** `test_time_event_drum_blobs_match_native` skips every time drum. For
  `drum__time_ds_mixed`, CLICK v4's copy-back holds 0x6068 empty, and the encoder writes `T107`. The golden
  `drum__v4` passed its paste check.
- **A decoded Math range with a padded end.** CLICK refuses `SUM(DS1:DS005)` with OBJ-1014. It accepts
  `SUM(DS001:DS005)`, where both ends are padded. CLICK saves the high-to-low ranges `SUM(DS005:DS002)` and
  `SUM(DS009:DS1)` as typed. `read_csv` refuses a high-to-low range, so such a rung does not survive a CSV round
  trip. A decoded one keeps its refusal and its stored blob, so `encode(decode(...))` writes the same bytes. No
  test pins that decode. CLICK's saves are in `../laddercodec-wt/buildbot/jobs/math-tail/math_round/`, which
  holds a `KEEP` file.
- **A program name that is not text.** If a subroutine's name is not text, `check()` of the Project raises
  `AttributeError` at `sub.name.casefold()` in `_program_check.py`. If Main's name is bytes, `check()` of the
  Program or the Project raises `TypeError` at `json.dumps` when it reports a finding.
- **`constant_text("€")`.** It raises "above $FF", and a Fill accepts `"€"`.
- **A Block Copy blob with tag 0x3216 set and no tag 0x1221.** It decodes with no termination code, and the
  code in 0x3216 is lost. No one knows whether CLICK writes that form.
- **The errors that `write_csv` wraps.** `csv/writer.py` wraps an error in a `CsvWriteError` in three places.
  Each keeps the message text, and the wrapped error is its `__cause__`.
  - A `FieldError` loses its code and its parts.
  - A layout error keeps its code and loses its other parts.
  - A `LayoutError` from `circuit()` loses its code.
- **The `clip_error` text in `risky_compare.answers.json`.** It came from a laddercodec older than #128, for the
  rows `compare TXT1 == "\t"` and `compare TXT1 == "é"`. No test or devtool reads it. A runner rerun with the
  current laddercodec would replace it.
- **A compare that becomes a marker under `strip=True`.** `write_csv` writes a marker rung for a compare that
  does not read back. The `strip=True` list in `docs/guides/csv-format.md` does not say that this can also
  happen after the compare's text becomes `x`. The review of #199 found no such compare.
- **The Email field in a strip error.** The message names a tag, such as `tag_2237`, that a CLICK user does not
  know. Nobody has decided to name the fields.
- **CLICK's saves of hand-built Copy and Search rungs with quoted text.** `Scr1.tmp`, `quote_rungs2.bin` and
  `quote_rungs2.csv` in `../laddercodec-wt/buildbot/jobs/scr-clipboard/sam_save/` are Sam's save, and no fixture
  holds them. The folder holds a `KEEP` file. Sam decides whether they become a fixture.

