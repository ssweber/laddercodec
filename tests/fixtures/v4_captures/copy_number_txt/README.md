# Copy and Fill of a number constant into TXT, captured from CLICK v4

Each case is one rung built in CLICK Programming Software v4.00's own dialogs and confirmed
with OK. A script set the text of each field. `caseNN.bin` is the rung copied with Edit > Copy
(clipboard format 522).
`caseNN.scr` is CLICK's `Scr1.tmp` after saving a project that holds the rung. Cases 04 to 08
have no `.scr`. The PLC ran the rungs of cases 04 to 08 without a fault.

Two parts of each `.bin` are zeros, because CLICK's clipboard held a local folder path and
leftover memory there: from offset 0x0C to the program header at 0x254, and from the end of
the address list after the grid to the end of the file. Every other byte is as CLICK wrote it.

| Case | Mode | Source | Destination | Option |
|---|---|---|---|---|
| case01 | single | `Fh` | `TXT1` | Copy Binary |
| case02 | single | `000Fh` | `TXT1` | Copy Binary |
| case03 | single | `15` | `TXT1` | Copy Binary |
| case04 | single | `FFFFh` | `TXT625` | Copy Binary |
| case05 | single | `65535` | `TXT657` | Copy Binary |
| case06 | single | `Fh` | `TXT545` | Suppress zero, Termination Code `$0D` |
| case07 | single | `Fh` | `TXT561` | Do not suppress zero, Termination Code `$0D` |
| case08 | fill | `Fh` | `TXT577..TXT580` | none |
| case09 | single | `Fh` | `TXT1` | Copy Binary, Termination Code `$0D` |
| case10 | single | `15` | `TXT1` | Copy Binary, Termination Code `$0D` |
| case11 | fill | entered as `fh`, saved as `Fh` | `TXT1..TXT4` | none |
| case12 | fill | entered as `Eh`, saved as `0.0` | `TXT1..TXT4` | none |

CLICK refuses a Fill of `000Fh` or `15` into TXT with OBJ-023. It refuses a Copy Binary of
`10h` into `TXT1000` with OBJ-003, and shows the end `TXT1002`.
CLICK 3.92 refuses a Fill of `Fh` into `TXT1..TXT4` with OBJ-024.
