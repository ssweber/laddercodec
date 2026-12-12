"""Read and write a CSV bundle: a directory with ``main.csv`` and a ``subroutines/`` folder."""

from __future__ import annotations

import warnings
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Literal

from ..codes import Code
from ..decode import Rung
from ..errors import CsvReadError, CsvWriteError, LaddercodecError
from ..model import FieldError, Program, Project, check_program_name
from ..refused import warn_refused
from ..topology import CONDITION_COLUMNS
from ..undecoded import Undecoded, UndecodedRungWarning, UndecodedStop, marker_rung
from .ast import ProgramBundleAst
from .location import located_in_file
from .parser import csv_stem, parse_csv_file
from .reader import allowed_codes, read_rungs
from .strip import has_unknown_cell, marker_reason, strip_cell
from .writer import _csv_rows, write_rows

#: The name that ``read_bundle`` gives the main program. CLICK names it the same.
MAIN_PROGRAM_NAME = "Main Program"

#: The field that a refused subroutine name is reported against.
_NAME_FIELD = "Program.name"

#: Folds A-Z to a-z and leaves every other character as it is.
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _same_name_key(name: str) -> str:
    """Return the text that is equal for two subroutine names that CLICK holds as one name.

    CLICK ignores the case of A-Z in a subroutine name, and only of A-Z: ``Pump`` and
    ``pump`` are one name, and ``é1`` and ``É1`` are two.
    """
    return name.translate(_ASCII_LOWER)


def _same_file_key(name: str) -> str:
    """Return the text that is equal for two subroutine names that may be one file.

    A file system that ignores case, such as NTFS, compares names one character at a time,
    each in upper case.  So ``é1.csv`` and ``É1.csv`` are one file, and ``Straße.csv`` and
    ``STRASSE.csv`` are two.  A character whose upper case is more than one character is
    kept as it is.
    """
    return "".join(up if len(up := ch.upper()) == 1 else ch for ch in name)


def _bundle_paths(directory: Path) -> tuple[Path, list[Path]]:
    """Return the path of ``main.csv`` in *directory* and the paths of its subroutine files.

    The subroutine files are the files directly in ``subroutines/`` whose names end in
    ``.csv``, in any case, in the order of :func:`_in_bundle_order`.  Raise ``CsvReadError``
    if ``main.csv`` is missing.
    """
    main_path = directory / "main.csv"
    if not main_path.exists():
        with located_in_file(main_path):
            raise CsvReadError(f"Bundle directory {directory} is missing required main.csv")
    sub_dir = directory / "subroutines"
    if not sub_dir.is_dir():
        return main_path, []
    return main_path, _in_bundle_order(
        p for p in sub_dir.iterdir() if p.is_file() and csv_stem(p) is not None
    )


def _in_bundle_order(paths: Iterable[Path]) -> list[Path]:
    """Return the subroutine files in *paths* sorted by stem, ignoring case first.

    Two stems that are equal when case is ignored are sorted by their exact text.  The
    order is the same on every operating system.
    """

    def key(path: Path) -> tuple[str, str]:
        stem = csv_stem(path) or ""
        return stem.casefold(), stem

    return sorted(paths, key=key)


def parse_bundle(directory: Path | str) -> ProgramBundleAst:
    """Parse ``main.csv`` and ``subroutines/*.csv`` of a bundle directory.

    An exception raised for a bad file has a ``CsvLocation`` (``laddercodec.CsvLocation``)
    whose ``file`` is the file at fault.  If ``main.csv`` is missing, ``file`` is the path
    where ``main.csv`` should be.
    """
    dir_path = Path(directory)
    main_path, sub_paths = _bundle_paths(dir_path)
    main = parse_csv_file(main_path, syntax="canonical")
    subroutines = tuple(parse_csv_file(path, syntax="canonical") for path in sub_paths)
    return ProgramBundleAst(directory=dir_path, main=main, subroutines=subroutines)


def read_bundle(
    directory: Path | str,
    *,
    strict: bool = True,
    unchecked: bool = False,
    allow: Iterable[str] = (),
    as_written: bool = False,
) -> Project:
    """Read the bundle in *directory* and return it as a ``Project``.

    A bundle is a directory that holds ``main.csv`` and, optionally, a ``subroutines/``
    folder with one ``<name>.csv`` file for each subroutine::

        project = read_bundle("my_program")
        project.main.rungs              # list[Rung], from main.csv
        project.subroutines[0].name     # the first file's name, without .csv

    The main program comes back as ``"Main Program"``, the name CLICK gives it, with
    ``prog_idx`` 1.  The subroutines are the files directly in ``subroutines/`` whose
    names end in ``.csv``, in any case.  Each subroutine is named after its file's
    name without the last four characters, ``.csv``.  ``read_bundle`` sorts the
    subroutines by name, ignoring case, and the order is the same on every operating
    system.  Their ``prog_idx`` values are 2, 3, 4 and so on, in that order.
    ``read_bundle`` ignores every other file.

    ``read_bundle`` reads each file as :func:`~laddercodec.read_csv` reads it, with the
    same *strict*, *unchecked*, *allow* and *as_written*.  When *unchecked* is ``True``, each
    ``RefusedFieldWarning`` names its program.

    *allow* lists the codes of the refusals that you accept in every file, such as
    ``allow=["bank-not-allowed"]``.  ``read_bundle`` keeps or raises each refusal as
    ``read_csv`` does.  It emits no ``RefusedFieldWarning`` for a refusal that it keeps
    because *allow* lists its code.

    Raises
    ------
    CsvReadError
        If *allow* holds an item that is not a code's name, if *allow* is a single string,
        bytes or a value that you can't iterate over, or if you pass both
        ``unchecked=True`` and a non-empty *allow*.  ``read_bundle`` checks *allow*
        before it reads any file, and this error has no location.

        ``CsvReadError`` is also raised if ``main.csv`` is missing, if a file can't be read, or
        if the names of the files in ``subroutines/`` are refused.  ``read_bundle`` checks
        the names before it reads any file.  It refuses a name that CLICK refuses as a
        subroutine name, a name that starts or ends with whitespace, and two names that are
        equal when the case of A-Z is ignored.  For a name that CLICK refuses, the
        ``CsvReadError`` copies the ``FieldError``'s ``field``, ``code``, ``reason`` and
        ``click_id``.  For two names that are equal when the case of A-Z is ignored, its
        ``code`` is
        ``duplicate-subroutine-name`` and its ``click_id`` is ``GUI-036``.
    FieldError
        If a file holds a value that CLICK's dialog refuses, as ``read_csv`` raises it.
        It is an ``AddressError`` for an address.

    Each error, except an error about *allow*, has a :class:`~laddercodec.CsvLocation` as
    its ``location``.  The location's ``file`` is the file at fault.  If ``main.csv`` is
    missing, ``file`` is the path where ``main.csv`` should be.
    """
    codes = allowed_codes(allow, unchecked=unchecked, caller="read_bundle")
    main_path, sub_paths = _bundle_paths(Path(directory))
    names = _subroutine_names(sub_paths)

    def read(path: Path) -> list[Rung]:
        return read_rungs(
            path, strict=strict, unchecked=unchecked, allow=codes, as_written=as_written
        )

    main = Program(MAIN_PROGRAM_NAME, 1, read(main_path))
    subroutines = [
        Program(name, prog_idx, read(path))
        for prog_idx, (name, path) in enumerate(zip(names, sub_paths, strict=True), start=2)
    ]
    if unchecked:
        for program in (main, *subroutines):
            warn_refused(program.rungs, program=program.name)
    return Project(main=main, subroutines=subroutines)


def _subroutine_names(paths: Sequence[Path]) -> list[str]:
    """Return the subroutine name of each file in *paths*: its name without ``.csv``.

    Raise ``CsvReadError`` if CLICK refuses a name as a subroutine name, if a name starts or
    ends with whitespace, or if two names are equal when the case of A-Z is ignored.  Read
    no file.
    """
    names: list[str] = []
    seen: dict[str, Path] = {}
    for path in paths:
        name = csv_stem(path) or ""
        with located_in_file(path):
            try:
                check_program_name(name, _NAME_FIELD)
            except FieldError as exc:
                raise CsvReadError(
                    f"The file name {path.name!r} is not a subroutine name that CLICK "
                    f"accepts. {exc}. Rename the file.",
                    refusal=exc,
                ) from exc
            if name != name.strip():
                # write_bundle strips the name, so this file could not come back from a
                # write.
                raise CsvReadError(
                    f"The subroutine name in {path.name!r} starts or ends with whitespace. "
                    "Remove the whitespace from the start and end of the file name."
                )
            first = seen.setdefault(_same_name_key(name), path)
            if first is not path:
                raise CsvReadError(
                    f"Subroutine files {first.name!r} and {path.name!r} have the same name "
                    "when the case of A-Z is ignored (GUI-036). Rename one of them.",
                    code=Code.DUPLICATE_SUBROUTINE_NAME,
                    click_id="GUI-036",
                )
        names.append(name)
    return names


def _stripped(project: Project, *, mark: bool) -> tuple[Project, list[UndecodedRungWarning]]:
    """Return *project* without the text that a caller typed, and a warning for each rung
    that became a marker.

    Rung comments go.  The subroutines become ``Sub1``, ``Sub2`` and so on, in list order,
    and each Call gets the new name of the subroutine that it names.  A Call to a subroutine
    that is not in *project* gets the next unused number.  Names are compared as CLICK
    compares them.  :func:`~laddercodec.csv.strip.strip_cell` removes the text in the cells,
    and raises ``CsvWriteError`` for a cell that it can't classify.  With *mark*, a marker
    rung replaces the rung of that cell instead.
    """
    names: dict[str, str] = {}
    marked: list[UndecodedRungWarning] = []

    def new_name(name: object) -> str:
        return names.setdefault(_same_name_key(str(name).strip()), f"Sub{len(names) + 1}")

    def new_program(program: Program, name: str, label: str, stop: UndecodedStop) -> Program:
        rungs = []
        for number, rung in enumerate(program.rungs, 1):
            where = f"{label}, rung {number}"
            if has_unknown_cell(rung):
                # The writer puts a marker rung in its place and writes none of its cells.
                rungs.append(Rung(rung.conditions, rung.instructions, None))
                continue
            known = dict(names)
            at: tuple[int, int | None] = (0, None)
            cell: Any = None
            conditions: list[list[Any]] = []
            instructions: list[Any] = []
            try:
                for row, cells in enumerate(rung.conditions):
                    conditions.append([])
                    for column, cell in enumerate(cells):
                        at = (row, column if column < CONDITION_COLUMNS else None)
                        conditions[-1].append(strip_cell(cell, where, new_name, af=False))
                for row, cell in enumerate(rung.instructions):
                    at = (row, CONDITION_COLUMNS)
                    instructions.append(strip_cell(cell, where, new_name, af=True))
            except CsvWriteError:
                if not mark:
                    raise
                # The rung is not written, so its Calls use up no number.
                names.clear()
                names.update(known)
                marker = Undecoded(marker_reason(cell), number - 1, *at, stop)
                text = f"{where} is written as an undecoded marker: {marker.error}"
                marked.append(UndecodedRungWarning(marker, text=text))
                rungs.append(marker_rung(marker))
                continue
            rungs.append(Rung(conditions, instructions, None))
        return Program(name, program.prog_idx, rungs)

    # Name every subroutine first, so that Calls do not change the order of the numbers.
    sub_names = [new_name(program.name) for program in project.subroutines]
    new = Project(
        main=new_program(project.main, project.main.name, "Main program", "end"),
        subroutines=[
            new_program(program, name, f"Subroutine {program.name.strip()!r}", "return")
            for program, name in zip(project.subroutines, sub_names, strict=True)
        ],
    )
    return new, marked


def write_bundle(
    directory: Path | str,
    project: Project,
    *,
    index: bool = False,
    strip: bool | Literal["mark"] = False,
) -> None:
    """Write *project* to *directory* as a bundle that :func:`read_bundle` reads.

    ``write_bundle`` writes these files and creates the directories that are missing::

        <directory>/
          main.csv              the main program
          subroutines/
            <name>.csv          one file for each subroutine

    ``<name>`` is the subroutine's ``Program.name`` with the whitespace stripped from
    both ends.  ``write_bundle`` does not write ``project.main.name``.  ``read_bundle``
    names the main program ``"Main Program"``.  ``write_bundle`` creates
    ``subroutines/`` even when the project has no subroutines.  It replaces a file that
    has the same name.  It does not delete or change any other file in *directory*.  A
    file in ``subroutines/`` from an earlier write stays there when *project* has no
    subroutine of that name, and ``read_bundle`` reads it.

    Each file holds what :func:`~laddercodec.write_csv` writes for the program's rungs.
    ``main.csv`` is written with ``stop="end"`` and each subroutine with
    ``stop="return"``.  With ``index=True``, each file numbers its rungs from ``R1``.

    With ``strip=True``, ``write_bundle`` removes the text that laddercodec can find, or it
    raises ``CsvWriteError`` and writes nothing.  ``$hh`` codes stay, so check them before
    you share the files.  It does not change *project*.  It writes no rung comment.  It
    renames the subroutines ``Sub1``, ``Sub2`` and so on, in the order of
    ``project.subroutines``, in the file names and in each Call.  A Call to a subroutine
    that is not in *project* gets the next unused number.  Quoted text in a Copy, Fill,
    Search or compare contact becomes ``x`` of the same length.  The name of a Send or
    Receive target becomes ``x``, and its IP address becomes ``0.0.0.0``.  The text of an
    Email becomes ``x``, if the Email's fields allow it.  The reason of an undecoded marker
    becomes fixed text.  Ports, Slave IDs, addresses and numbers stay.  It raises for a
    ``RawInstruction`` (which includes an Email read from CSV), a Home, a PositionMove, a
    VelocityMove, an instruction or condition that holds a value that laddercodec's checks
    refuse, and a cell that holds a string other than a wire token, ``NOP`` or blank.  A
    rung with an unknown condition or instruction is not checked, because the writer puts a
    marker rung in its place and writes none of its cells.  The message names the program
    and the rung, counted from 1.  A file from an earlier write can still hold comments and
    old names, so write to a new directory.

    ``strip="mark"`` does the same, but it does not raise for a cell that it can't strip.
    It writes an undecoded marker in place of the whole rung, and issues an
    ``UndecodedRungWarning`` for each one.  The marker names the instruction's class, or
    says ``A cell`` for a string or a class that laddercodec does not have.  It holds no
    value from the cell.  The marker rung has a comment with the same text.  The marker
    acts as an End in the main program and as a Return in a subroutine.  The warning holds
    the original name of the subroutine.  ``encode()`` refuses the marker, so remove it
    before you encode the rungs.

    ``write_bundle`` does not write ``prog_idx``, and the files have no order.  When you
    read the bundle back, ``read_bundle`` returns the subroutines sorted by name,
    ignoring case, with ``prog_idx`` 2, 3, 4 and so on.

    Raises
    ------
    FieldError
        If CLICK refuses a subroutine's name.  The ``field`` is ``Program.name``.
    CsvWriteError
        If two subroutines have names that are equal when the case of A-Z is ignored.
        The error's ``code`` is then ``duplicate-subroutine-name``, and its ``click_id``
        is ``GUI-036``.  It is also raised, with no ``code`` and no ``click_id``, for two
        names whose files would be one file on a file system that ignores case, such as
        ``é1`` and ``É1``.  It is raised for a name that holds a control character,
        U+0000 to U+001F or U+007F, anywhere in the name.  It is raised when
        *directory*, ``subroutines/``, ``main.csv`` or a subroutine's file exists and is
        of the wrong kind, such as a directory named ``main.csv``.  ``write_bundle``
        also raises it for a rung that the CSV can't hold, as ``write_csv`` does.  With
        ``strip=True``, it raises it for a cell that holds text that it can't replace.
        ``write_bundle`` also raises ``CsvWriteError`` when *strip* is not True, False or
        ``"mark"``.

    ``write_bundle`` checks the names and the paths, and builds the rows of every file,
    before it writes any file.  If it raises ``FieldError`` or ``CsvWriteError``, it has
    not created or changed any file.  The message of an error from a program's rungs
    starts with the program: ``Main program:`` or ``Subroutine 'Pump':``.  An
    ``OSError`` while it writes, such as a full disk, can leave some files written and
    others not.
    """
    if not (strip is True or strip is False or strip == "mark"):
        raise CsvWriteError(f"write_bundle: strip={strip!r} must be True, False or 'mark'")
    directory = Path(directory)
    names: dict[str, str] = {}
    file_names: dict[str, str] = {}
    for program in project.subroutines:
        check_program_name(program.name, _NAME_FIELD)
        # Check the name before it is stripped, so that a control character at either end,
        # which strip() would remove, is refused too.  A file name can't hold U+0000, and
        # Windows refuses U+0001 to U+001F.  U+007F is refused with them.
        control = next((ch for ch in program.name if ch < " " or ch == "\x7f"), None)
        if control is not None:
            raise CsvWriteError(
                f"Subroutine {program.name!r} holds the control character "
                f"U+{ord(control):04X}. Remove the character from the name."
            )
        name = program.name.strip()
        key = _same_name_key(name)
        if key in names:
            raise CsvWriteError(
                f"Subroutines {names[key]!r} and {name!r} have the same name when the case "
                "of A-Z is ignored (GUI-036). Rename one of them.",
                code=Code.DUPLICATE_SUBROUTINE_NAME,
                click_id="GUI-036",
            )
        file_key = _same_file_key(name)
        if file_key in file_names:
            raise CsvWriteError(
                f"The files of subroutines {file_names[file_key]!r} and {name!r} would be one file "
                "on a file system that ignores case, such as NTFS. Rename one of them."
            )
        names[key] = name
        file_names[file_key] = name

    labels = [f"Subroutine {name!r}" for name in names.values()]
    marked: list[UndecodedRungWarning] = []
    if strip:
        project, marked = _stripped(project, mark=strip == "mark")
        names = {program.name: program.name for program in project.subroutines}

    sub_dir = directory / "subroutines"
    programs: list[tuple[Path, Program, UndecodedStop, str]] = [
        (directory / "main.csv", project.main, "end", "Main program")
    ]
    for name, program, label in zip(names.values(), project.subroutines, labels, strict=True):
        programs.append((sub_dir / f"{name}.csv", program, "return", label))

    for folder in (directory, sub_dir):
        if folder.exists() and not folder.is_dir():
            raise CsvWriteError(
                f"{folder} exists and is not a directory. Move it or remove it, then write "
                "the bundle again."
            )
    for path, *_ in programs:
        if path.exists() and not path.is_file():
            raise CsvWriteError(
                f"{path} exists and is not a file. Move it or remove it, then write the "
                "bundle again."
            )

    files: list[tuple[Path, list[list[str]]]] = []
    for path, program, stop, label in programs:
        try:
            # Called here, not in a helper, so that an UndecodedRungWarning names the line
            # that called write_bundle.
            rows = _csv_rows(program.rungs, index=index, stop=stop, caller="write_bundle")
        except LaddercodecError as exc:
            _start_message(exc, label)
            raise
        files.append((path, rows))

    # Every row is built, and a warning that is turned into an error still writes nothing.
    for warning in marked:
        warnings.warn(warning, stacklevel=2)
    sub_dir.mkdir(parents=True, exist_ok=True)
    for path, rows in files:
        write_rows(path, rows)


def _start_message(exc: BaseException, label: str) -> None:
    """Start the message of *exc* with ``<label>:`` if its only argument is its message."""
    if len(exc.args) == 1 and isinstance(exc.args[0], str):
        exc.args = (f"{label}: {exc.args[0]}",)
