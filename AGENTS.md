# laddercodec Agent Guidance

**IMPORTANT: Don't use `cd` before commands. The working directory is already set to the project root.**
**IMPORTANT: Where there is a `make` command, use it, not the `uv run` command behind it.**

GitHub issues track current work. Read the issue with `gh issue view N`. The pull request that finishes it says `Closes #N`. Treat `scratchpad/roadmap.md` as historical notes.

## Project Overview

**laddercodec** is a pure-Python binary codec for AutomationDirect CLICK PLC ladder clipboard format. It encodes and decodes the native clipboard binary used by CLICK Programming Software (v2.60–v4), reads and writes the CSV form of a rung, and checks a rung against CLICK's syntax check. Zero runtime dependencies. Licensed MPL-2.0.

Extracted from [clicknick](https://github.com/ssweber/clicknick) as a standalone library.

## Build & Development Commands

```bash
make                # install + lint + test (default)
make install        # uv sync --locked --all-extras --dev
make lint           # devtools/lint.py: ruff (check + format) + ty
make test           # pytest (src + tests) — fails if any ladder or coverage golden is unverified
make golden         # regenerate ladder .bin from .csv + prune verify log + clean debris
make coverage-golden  # the same for the coverage goldens
make build          # uv build
make docs-serve     # local docs dev server (auto-reload)
make docs-build     # build docs site (strict mode)
```

## Writing

Prose in this repo follows the `writing` skill in the bob plugin (`/bob:writing`, or `skills/writing/SKILL.md` in https://github.com/ssweber/bob). Read it before you write a commit message, a changelog entry, docs, a docstring, a comment or a message. The rules below are only the ones specific to this repo.

- Everything you write says what a CLICK rule is. It never says where the rule came from.
- A CHANGELOG entry is stated against the last release, v0.12.0. It never describes a state that no release had.
- When a change revises behaviour that an Unreleased entry already describes, rewrite that entry. Do not add one that contradicts it.
- An entry says when the exception class that a caller catches changes.
- Docs follow `docs/AGENTS.md`.

## Shell Hygiene

Never inline multi-line content in bash commands (echo, printf, python -c, cat <<EOF).
This triggers Claude Code's quoted-newline security check and stalls the workflow.
Instead:
- Use the Write/Edit tool to create .py scripts, then run them with `uv run`.
- For quick Python one-liners, keep them truly single-line.

## Code and tests

- Package structure and key modules: `src/laddercodec/AGENTS.md`.
- Tests and golden fixtures: `tests/AGENTS.md`.

## Binary Format

Full spec: [`docs/internals/binary-format.md`](docs/internals/binary-format.md) — buffer layout, program header, rung preamble, payload push model, cell grid, multi-rung format, SCR row-topology blocks.

Quick reference: three regions — program header (0x0254), payload region (0x0298, comment RTF), cell grid (0x0A60+, 32 cells/row × 0x40 bytes/cell). Comment payloads push the grid forward.

Other specs: [wire rendering](docs/internals/wire-rendering.md) (flag bytes, left-edge rendering, segment flag boundaries), [instruction blobs](docs/internals/instruction-blobs.md) (blob structure, class names, field layouts), [layout](docs/internals/layout.md).

## Validation Rules

- T/| tokens are rejected on the last row, because a vertical-down wire has nowhere to go.
- T/| tokens are rejected on column A.
- A rung has at most one NOP. Several NOPs render as tiny dots in Click.
- Wire tokens are classified by (right, down) only. Decode ignores the segment flag. The encoder exempts row 0 from segment-flag computation.

## Important Patterns

- **Rung preamble model.** Every rung has a 0x40-byte preamble at a fixed offset. Rung 0's is at 0x0260. For rung N>0, the preamble is cell 0 of the preamble row before its data rows. The comment flag (+0x30), length (+0x34) and body (+0x38) are at the same offsets in every preamble.
- **Payload push model.** In a no-payload buffer the cell grid always lives at 0x0A60. A comment payload that you insert into a preamble pushes everything after it forward. Wire flags that you write to cell grid positions before the insertion land at the right absolute addresses after it. No special stride encoding is needed.
- **Buffer sizing for comments.** Truncate the base buffer to `GRID_FIRST_ROW_START + rows * GRID_ROW_STRIDE` before you insert the payload. That keeps the page-aligned final size consistent: `pad_to_page(minimal_end + payload_len)`.
- **Comment max depends on row count.** Inserting a body of more than 1400 bytes is rejected outright. The practical limit for each row count is where `minimal_end + payload_len` crosses the next page boundary. For 2 rows, a body of up to 1324 bytes stays at 0x2000, and 1325 bytes or more bumps it to 0x3000.
- **Empty multi-row payload length** is `0x1000 * (ceil((rows+1)/2) + 1)` for 1–32 rows.
- **Native captures are the ground truth.** When something doesn't work, capture a native rung with the same shape and diff it against the synthetic one.
- **RE-first.** Understand the format through native captures and byte-level diffing before you build a decode layer. The encoder writes bytes directly from verified formulas. It puts no abstraction over structure that is not understood.
- **Cross-version CLICK.** Each CLICK version accepts the other's blob form and copies back its own. Keep the v3 encoding for instructions that both versions share.

## Adding Instruction Support

When the user provides a `.bin` + `.csv` from a Click capture:

1. **Inspect the capture:** `uv run devtools/inspect_bin.py <file.bin>`. A RawInstruction means the class name is recognized but the func code or a field value is not; the breakdown shows what differs.
2. **Update the code:** add func codes, fields or instruction modules; CSV parsing goes through the family `SPEC`'s `parse_csv_call`.
3. **Update the coverage CSV:** `tests/fixtures/coverage/golden/<name>.csv`.
4. **Verify:** `make test` + `make lint`.

For CLICK v4 instructions captured from pyrung stubs (`tests/fixtures/v4_captures/`, `tests/test_v4_captures.py`), see "Capturing from CLICK v4" in the guide.

Full guide: [`docs/contributing/adding-instructions.md`](docs/contributing/adding-instructions.md). Encode failures that crash CLICK on paste: [`docs/contributing/troubleshooting.md`](docs/contributing/troubleshooting.md).
