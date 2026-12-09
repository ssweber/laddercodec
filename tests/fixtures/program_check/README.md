# Program check fixtures

`tests/test_program_check.py` runs `check()` on these fixtures as a `Project`.

## click/: CLICK's answers

ClickNick's runner pasted each case into a new CLICK v4.00 project, with a C2-03CPU and no PLC, and ran
Syntax Check. Each case folder holds these files, as the runner recorded them:

- `program/`: the bundle that was pasted, as `read_bundle()` reads it.
- `pasted/`, `info/`, `checked/`: CLICK's `Scr*.tmp` files from three saves, and the CSVs that laddercodec
  decoded from them. laddercodec 0.5.0 decoded the CSVs of the q cases. `pasted` is the save after the
  paste. `info` comes after Local Program Information, and `checked` after Syntax Check. Case q8c runs
  Syntax Check before Local Program Information. The e cases have no `info` save.
- `<case>_errors.txt`: the Syntax Check output, as CLICK printed it.
- `program_size.txt`: the step count in CLICK's status bar at each save.

`Scr1.tmp` is Main Program. `Scr2.tmp` is the first subroutine that was added, and so on. In q5a, Sub2 was
added before Sub1.

The `.gitattributes` in `click/` keeps every file byte for byte, line ends included. Do not edit these
files. They are CLICK's answers.

`make program-answers` reads these cases and writes `src/laddercodec/resources/program_answers.json`.
That table gives a program finding its CLICK id. Run it after you add a case.

| Case | Program |
|---|---|
| q1a | A For with no Next in Main |
| q1b | A Next with no For in Main |
| q1c | A For in Main around a Call to Sub1, and a Next in Sub1 |
| q1d | Two Fors and one Next in Main |
| q2a | Four nested loops in Main |
| q2b | Three nested loops in Main around a Call to Sub1, which holds one loop |
| q2c | Two nested loops in Main around a Call to Sub1, which holds one loop |
| q2d | Main calls Sub1 outside any loop. Sub1 holds four nested loops |
| q3a | One Shot on the inner For of two |
| q3b | One Shot on the outer For of two |
| q3c | A loop in Main around a Call to Sub1, whose own For has One Shot on |
| q4a | A Return inside a loop in Sub1 |
| q4b | An End inside a loop in Main |
| q4c | A For with no Next in Sub1, and two Returns after it |
| q5a | Sub1 calls Sub2. CLICK drops the Call at the paste |
| q5b | Sub1 calls Sub1. CLICK drops the Call at the paste |
| q6a | A Call to a name that no subroutine has |
| q6b | A Call to `sub1`, in a project whose subroutine is `Sub1` |
| q7 | A Break and a Continue outside a loop |
| q8 | A Call to Sub1, which holds a Math |
| q8c | q8, with Syntax Check run before Local Program Information |
| e1 | `X001 -> Out Y001`, then `X002 -> End`, in Main. The End is behind a contact |
| e2 | `End`, then `X001 -> Out Y001`, in Main |
| e3 | `X001 -> Out Y001`, then `End`, in Main |
| e4 | Main calls Sub1. Sub1 holds `X002 -> Out Y002` and no Return |
| e5 | Main calls Sub1. Sub1 holds `X002 -> Out Y002`, then `X003 -> Return` |
| e6 | Main calls Sub1. Sub1 holds `Return`, then `X002 -> Out Y002` |
| e7 | Main calls Sub1. Sub1 holds `X003 -> Return`, then `Return` |
| e8 | `X002 -> End`, then `End`, in Main |

`tests/test_steps.py` compares `steps()` with each case's `program_size.txt`.

## steps/: past 8,000 steps

ClickNick's runner pasted each case into a new CLICK v4.00 project in one paste, with a C2-03CPU and no
PLC. Each case is N rungs of `math(DS1 + DS2 + ... + DS20,DS100,mode=decimal)` and a rung of `end()`. The
runner then opened Local Program Information and ran Syntax Check. Each case folder holds:

- `program/`: the bundle that was pasted.
- `<case>_errors.txt`: the Syntax Check output, as CLICK printed it.
- `program_size.txt`: the step count in CLICK's status bar at each save.
- `q9n308_box.txt`: the text of the box that CLICK showed from Local Program Information and from Syntax
  Check.

| Case | N | Program Size | Box |
|---|---|---|---|
| q9n307 | 307 | 7,985 | none |
| q9n308 | 308 | 8,011 | GUI-039 |

These cases are not in `click/`, because `make program-answers` would put their rungs in the table of
answers. `tests/test_steps.py` reads them. The `.gitattributes` keeps every file byte for byte. Do not
edit these files.

`probe/program/` is pyrung's step probe project (`devtools/click_step_probe.py` in pyrung): 59 main rungs of
one instruction each, an End, and the subroutine `Probe_Sub`. pyrung wrote the bundle when this fixture was
added. CLICK read the project's steps once whole, then again after each deletion of main's rungs from the
bottom up, and then of the subroutine's rungs. `tests/test_steps.py` holds those readings.

`program_size/` holds the main program of 108 cases that ClickNick's runner pasted into a new CLICK v4.00
project, with a C2-03CPU and no PLC. Each case passed Syntax Check with no errors. `tests/test_steps.py`
holds the Program Size that CLICK showed for each case.

V1 to V62 each hold at most one rung before End. Each one measures one form: a comment, a NOP, a coil of a
range, One Shot or Immediate, a Math operator, function, sign or bank, a form of Copy, Block Copy or Search,
or a rung of two or three outputs. V37 is missing, because the runner can't type a Math formula.

W1 to W17 each hold a drum rung with a reset row, and End. W1 to W5 are event drums of 1, 3, 4, 8 and 16
steps, with U1's addresses. W6 to W11 are time drums, and W12 to W17 time and event drums, of 1, 2, 3, 4, 8
and 16 steps.

X1 to X17 each hold one rung before End, with a shape from a real program: a Math with constants or 4-digit
addresses, an OR leg in pairs with and without it, a Copy, and a Reset of a range of 3. X14 pasted the same
bytes as X15, so it has no file.

| Case | Main program | Program Size |
|---|---|---|
| U1 | the coverage golden `event_drum__basic`: an event drum of 2 steps with a reset row | 18 |
| U2 | `event_drum__jog`: U1 with a jog row | 19 |
| U3 | `event_drum__jump`: U1 with a jump row | 19 |
| U4 | `event_drum__full`: an event drum of 3 steps with reset, jump and jog rows | 21 |
| U5 | `drum__v4`: 7 time drums and time and event drums of 2 or 3 steps | 131 |
| U6 to U14 | `send__*` and `receive__*`: one Send or Receive, RTU or TCP, with or without each status bit | 11 |

## own/: laddercodec's own reading

Each folder is a bundle that `read_bundle()` reads. CLICK did not check these bundles. `OWN` in the test
holds the findings that laddercodec's rules give for them.

- `depth_3`: three nested loops in Main. No finding.
- `return_after_loop`: a Return in Sub1 after its loop's Next. No finding.
- `call_other_case`: three nested loops in Main around a Call to `sub1`, in a project whose subroutine `Sub1`
  holds one loop. The Call names Sub1, because the names match without regard to case (q6b). Sub1's For gets
  `for-nesting-depth`, as in q2b. The finding has no CLICK id, because CLICK did not check this shape.
