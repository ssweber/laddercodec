"""The exceptions that laddercodec raises. Each one is a subclass of :class:`LaddercodecError`.

``decode()``, ``decode_program()``, ``encode()``, ``read_csv()``, ``write_csv()``,
``csv_rows()``, ``read_bundle()``, ``write_bundle()`` and ``check()`` raise a
``LaddercodecError`` for input they can't read or write.  Each class is a ``ValueError``,
so ``except ValueError`` catches every one of them.
``FieldError`` and ``AddressError`` are defined in :mod:`laddercodec.operands.errors`, and
they are subclasses of :class:`LaddercodecError` too.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .codes import Code

if TYPE_CHECKING:
    from .circuit import Term
    from .operands.errors import FieldError, Reason
    from .operands.message import Parts


class LaddercodecError(ValueError):
    """The base class of every error that laddercodec raises for input it can't read or write.

    ``except LaddercodecError`` catches all of them, and so does ``except ValueError``.

    :meth:`message`, :meth:`short` and :meth:`detail` return the error's text with your
    names for the addresses in it.  A ``FieldError`` from any instruction, Modbus target
    or ``ModbusAddress`` shows your name for each address it names, except in a ``Math``
    refusal that quotes the whole formula.  The refusals of ``Call``, ``Tee``,
    ``RawInstruction``, ``Undecoded``, ``Series``, ``Parallel``, ``Box``, ``Branch`` and
    ``Circuit`` name no address, but they still split into :meth:`short` and
    :meth:`detail`.  A
    ``CsvReadError`` about the shape of a token shows no names.  If its code is
    ``invalid-token``, it still splits into :meth:`short` and :meth:`detail`.  For example,
    ``read_csv`` refuses ``blockcopy(DS1,DS10..DS20)`` with ``'DS1' is not a range``, and
    :meth:`message` returns that text with no name in it.  A ``CsvReadError`` that wraps a
    box's refusal shows names as that refusal does.  Any other error ignores the names.
    """

    # The parts of the message (operands.message.Parts), for an error that keeps them.
    _parts: Any = None
    # The text added to the end of the message after it was built, such as a CSV location.
    _suffix: str = ""

    def message(self, names: Mapping[str, str] | None = None) -> str:
        """Return the error's text, with each address in ``names`` shown by its name.

        With ``names`` None or empty, return ``str(err)``.  Otherwise each address that
        ``names`` maps is replaced by its name.  CLICK's form of the value follows in
        parentheses when the two differ.  A name that is another form of the same address,
        such as ``X1`` for ``X001``, gets no parentheses.  A value that holds an address is
        shown without quotes, even if no key of ``names`` is a CLICK address.  When a
        ``Math`` refusal quotes the whole formula, names do not replace the addresses in it,
        and the formula stays in quotes.  For the refusal ``err``
        that ``Copy(source="DS1", dest="C1")`` raises::

            str(err)
            # Copy.dest: 'C1' can't take 'DS1'; a numeric register copies to DS, DD, ...
            err.message({"C1": "Valve"})
            # Copy.dest: Valve (C1) can't take DS1; a numeric register copies to DS, DD, ...

        A range and a pointer are shown in the same way:

        - ``Valve1..Valve2 (C1..C2)`` when both ends have names.
        - ``Valve1..C2 (C1..C2)`` when only the start has a name.
        - ``DS[Ptr] (DS[DD1])`` when the pointer's index register has a name.

        A key of ``names`` may be in any form that CLICK reads, such as ``ds1`` or
        ``DS001``.  It matches the address in CLICK's display form.  A key that is not a
        CLICK address is ignored.  If two keys are the same address, the later key is used.
        A constant, a bank list and a limit are never replaced.  A CSV location stays at
        the end of the text.
        """
        named = self._named(names)
        parts = None if named is None else self._kept_parts()
        if parts is None:
            return str(self)
        return parts.text(named) + self._suffix

    def short(self, names: Mapping[str, str] | None = None) -> str:
        """Return the refused value and its rule, such as ``'C1' can't take 'DS1'``.

        The text has no ``Class.field:`` prefix, no explanation, no CLICK id, no CSV
        location and no rung.  Where the rule names the field, it says ``this field`` instead, so
        ``outside the range of Copy.dest`` becomes ``outside the range of this field``.
        ``names`` works as it does for :meth:`message`.  For an error that does
        not show names, return ``str(err)`` without its ``Class.field:`` prefix and without
        its CSV location.
        """
        parts = self._kept_parts()
        if parts is not None:
            return parts.short_text(self._named(names))
        text = str(self)
        if self._suffix and text.endswith(self._suffix):
            text = text[: -len(self._suffix)]
        field = getattr(self, "field", None)
        if isinstance(field, str) and text.startswith(f"{field}: "):
            text = text[len(field) + 2 :]
        return text

    def detail(self, names: Mapping[str, str] | None = None) -> str:
        """Return the explanation alone, such as ``a numeric register copies to DS, DD, ...``.

        If the error also tells you what to do, that sentence follows the explanation.
        Where the explanation names the field, it says ``this field`` instead, so
        ``Fill.value takes one character`` becomes ``this field takes one character``.
        ``names`` works as it does for :meth:`message`.  Return an empty string for a
        refusal that has no explanation, and for an error that does not show names.
        """
        parts = self._kept_parts()
        return "" if parts is None else parts.detail_text(self._named(names))

    def _kept_parts(self) -> Parts | None:
        from .operands.message import parts_of

        return parts_of(self)

    @staticmethod
    def _named(names: Mapping[str, str] | None) -> dict[str, str] | None:
        from .operands.message import named_addresses

        # Non-empty names drop the quotes, even if none of the keys is an address.
        return named_addresses(names) if names else None


class DecodeError(LaddercodecError):
    """Raised when a clipboard binary or a program file cannot be decoded.

    For example, ``decode()`` raises it when the binary does not start with the expected
    magic bytes or is too short.  ``decode_program()`` raises it when it can't read
    the file header.
    """


class EncodeError(LaddercodecError):
    """Raised when ``encode()`` is given a rung it can't write.

    Examples are a grid of the wrong size, a vertical wire token in a cell where CLICK
    can't draw one, more than one ``NOP``, an undecoded marker, and a comment that is too
    long once it is written as RTF.  A value that CLICK's dialog refuses raises
    :class:`~laddercodec.FieldError` instead.

    ``check()`` raises it for a rung with no rows, for a rung with a row that does not have
    31 condition cells, and for a rung that does not have one AF token for each row.
    """


class CsvReadError(LaddercodecError):
    """Raised when ``read_csv`` or ``read_bundle`` cannot read a CSV.

    ``read_csv`` raises it for a file that isn't UTF-8 text, and for a row, a token or a
    rung that it can't read.  Like every error that ``read_csv`` raises for a bad CSV, it
    has a :class:`~laddercodec.CsvLocation` as its ``location`` attribute.

    ``read_bundle`` raises it for the same reasons in any file of the bundle.  It also
    raises it when ``main.csv`` is missing, when CLICK refuses the name of a file in
    ``subroutines/`` as a subroutine name, when one of those names starts or ends with
    whitespace, and when two of them are equal with the case of A-Z ignored.  For a name
    that CLICK refuses, the ``CsvReadError`` copies the refusal's data in the same way as for a
    pin row, described next.

    Both functions raise it for a bad ``allow=``, before they read any file.  A bad
    ``allow=`` is an item that is not a code's name, a single string or bytes in place of a
    list, a value that you can't iterate over, or a non-empty ``allow=`` with
    ``unchecked=True``.  This ``CsvReadError`` has no ``location``.

    Some boxes, such as a counter, take inputs from pin rows below the box's own row.
    ``read_csv`` builds such a box from all of its rows.  If the box refuses a value at that
    step, the ``FieldError`` reaches you wrapped in a ``CsvReadError``, and ``except FieldError``
    does not catch it.  The ``CsvReadError`` copies the refusal's data.  ``field``, ``fields``,
    ``reason``, ``code`` and ``click_id`` are those of the first refusal, with the meanings
    they have on ``FieldError``.  ``errors`` holds every refusal for the box, and each is a
    ``FieldError`` with its own ``location``.  ``errors[0]`` is the wrapped ``FieldError``,
    which is also ``__cause__``.  It is not this exception.  A refusal of a value that a pin
    row sets is located at that pin's row.  Any other refusal is located at the box's own row.

    A ``CsvReadError`` that is not about a refused field has ``field`` and ``reason`` set to
    ``None``, an empty ``fields``, and ``errors == (self,)``.  A pin token that does not
    parse and a rung with no rows are two examples.  Such a ``CsvReadError`` has ``code`` and
    ``click_id`` set to ``None``, except in these cases:

    - ``read_csv``, ``read_bundle`` and each ``from_csv_token()`` raise it for a ``raw(...)``
      or ``undecoded(...)`` token that does not follow its syntax.  Its ``code`` is then
      ``invalid-token``, and its ``click_id`` is ``None``.  ``RawInstruction.from_csv_token()``
      raises it with this code for a token that is not a ``raw(...)`` call, such as
      ``hello`` or ``out(Y1)``, unless ``read_csv`` refuses that token.  The
      ``from_csv_token()`` of ``Email``, ``Home``, ``PositionMove`` and ``VelocityMove``
      raises it with this code for a ``raw(...)`` token whose ``rows=`` and ``sub=`` state a
      height other than the box's.
    - ``read_csv``, ``read_bundle`` and each ``from_csv_token()`` raise it for an AF token
      with a keyword that its call does not accept, such as ``count_up(...,unit=Tms)``, or
      with a keyword written twice.  They also raise it for a drum call with a positional
      argument, such as ``event_drum(X1,...)``.  ``read_csv`` and ``read_bundle`` also raise
      it for a pin row with an argument that no box reads, such as ``.reset(C1)``.  Its
      ``code`` is then ``invalid-token``.
    - ``read_csv`` and ``read_bundle`` raise it for a rung that needs more than the 32 rows
      of a CLICK rung, in strict and in relaxed mode.  Its ``code`` is then
      ``layout-too-tall``, its ``click_id`` is ``None``, and its location is the rung's
      ``R`` row.
    - ``read_bundle`` raises it for two files in ``subroutines/`` whose names are equal when
      the case of A-Z is ignored.  Its ``code`` is then ``duplicate-subroutine-name``, and its
      ``click_id`` is ``GUI-036``.

    If you build a ``CsvReadError`` with ``refusal``, it copies its attributes from the refusal
    and ignores ``field``, ``code`` and ``click_id``.
    """

    field: str | None
    fields: tuple[str, ...]
    reason: Reason | None
    code: Code | None
    click_id: str | None
    errors: tuple[FieldError, ...] | tuple[CsvReadError]

    def __init__(
        self,
        *args: object,
        field: str | None = None,
        refusal: FieldError | None = None,
        code: Code | None = None,
        click_id: str | None = None,
    ) -> None:
        super().__init__(*args)
        if refusal is None:
            self.field = field
            self.fields = () if field is None else (field,)
            self.reason = None
            self.code = code
            self.click_id = click_id
            self.errors = (self,)
        else:
            self.field = refusal.field
            self.fields = refusal.fields
            self.reason = refusal.reason
            self.code = refusal.code
            self.click_id = refusal.click_id
            self.errors = refusal.errors
            # message(), short() and detail() render the refusal's parts.  They use them only
            # while this error's text is the refusal's text.
            self._parts = refusal._parts
            self._suffix = refusal._suffix


class CsvWriteError(LaddercodecError):
    """Raised when ``write_csv`` or ``csv_rows`` is given a rung that the CSV can't hold, or
    a bad ``stop=``.

    ``stop=`` must be ``"end"`` or ``"return"``.  ``write_csv`` builds every row before it
    opens the file.  If it raises ``CsvWriteError``, it has not created or changed the file.

    ``write_bundle`` raises it for a rung that the CSV can't hold, for two subroutines whose
    names are equal when the case of A-Z is ignored, for two subroutines whose files would be
    one file on a file system that ignores case, for a subroutine name that holds a control
    character, and for a path that it would write that exists and is of the wrong kind.  It
    raises before it writes any file.

    ``write_csv``, ``csv_rows`` and ``write_bundle`` raise it for a rung that needs more than
    the 32 rows of a CLICK rung.  The ``__cause__`` is then a :class:`LayoutError` with the
    code ``layout-too-tall``.  ``write_csv`` and ``csv_rows`` also raise it for a
    :class:`~laddercodec.Circuit` that :func:`~laddercodec.lay_out` refuses.  The
    ``__cause__`` is then the ``LayoutError`` that ``lay_out`` raised.

    ``code`` and ``click_id`` are ``None``, except in these cases:

    - For a rung that needs more than 32 rows, ``code`` is ``layout-too-tall`` and
      ``click_id`` is ``None``.
    - For a circuit that ``lay_out`` refuses, ``code`` and ``click_id`` are those of the
      ``LayoutError``.
    - For two subroutines whose names are equal when the case of A-Z is ignored, ``code`` is
      ``duplicate-subroutine-name`` and ``click_id`` is ``GUI-036``.
    """

    code: Code | None
    click_id: str | None

    def __init__(
        self, *args: object, code: Code | None = None, click_id: str | None = None
    ) -> None:
        super().__init__(*args)
        self.code = code
        self.click_id = click_id


class LayoutError(LaddercodecError):
    """Raised by :func:`~laddercodec.lay_out` for a circuit that CLICK can't hold or that
    laddercodec can't draw.

    ``code`` is a :class:`~laddercodec.Code` that says why:

    - ``layout-too-tall``: a rung needs more than 32 rows.
    - ``layout-too-wide``: a rung needs more than the 31 condition columns.
    - ``layout-cannot-draw``: two wires or two cells of the drawing would fall on one place.
    - ``layout-nop-split``: outputs meet only at the rail, and one of them is a NOP behind a
      contact, or all of them are NOPs.
    - ``output-above-box-inputs``: an output comes before a box whose pin is used, on that
      box's main input circuit.  Its ``click_id`` is ``C000A``.
    - ``shared-input-net``: an output comes after a box whose pin is used, on that box's
      main input circuit.  Its ``click_id`` is ``C000A``.

    ``click_id`` is ``None`` for the four ``layout-`` codes.  When ``write_csv`` can't lay
    out a rung, it raises :class:`~laddercodec.CsvWriteError`.  The ``__cause__`` of that error
    can be a ``LayoutError`` with one of these codes, or with the code of a ``check()``
    finding such as ``not-series-parallel``.  Its ``click_id`` is then CLICK's id when CLICK
    has one, such as ``C0001``.

    :func:`~laddercodec.circuits` raises it for a rung whose circuit it can't read.  Its
    docstring lists the codes.

    Two more attributes say where the circuit does not fit.  Both are ``None`` for every
    other code.

    - ``rows``: for ``layout-too-tall``, the number of rows that the rung needs.  It is the
      number that the message states, and it is more than 32.
    - ``term``: for ``layout-too-wide`` from ``lay_out()``, the contact of your ``Circuit``
      that does not fit.  It is the object that you passed in, so ``error.term is contact``
      holds.  It is the first contact, in the order drawn, that falls past column AE.  If no
      contact falls past AE, only a line down in column AF does.  ``term`` is then the last
      contact, in the order drawn, that sits in column AE and ends on that line.  The
      contacts of a pin count their columns from the rail.  When CLICK would split the
      circuit into several rungs, ``term`` is in the first rung that does not fit.

    The ``LayoutError`` that is the ``__cause__`` of a ``CsvWriteError`` has ``rows`` set
    for ``layout-too-tall``, and its ``term`` is always ``None``.
    """

    rows: int | None
    term: Term | None
    # The contact that render() names when a drawing runs past column AE.  lay_out() copies
    # it to ``term``.  The grid paths leave ``term`` None, because a rung read from a grid
    # has no Circuit.
    _past_ae: object = None

    def __init__(
        self,
        message: str,
        click_id: str | None = None,
        *,
        code: Code,
        rows: int | None = None,
        term: Term | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.click_id = click_id
        self.rows = rows
        self.term = term

    def __reduce__(self) -> tuple[Any, ...]:
        # Unpickling calls the class with args alone. LayoutError requires code, so pass it too.
        return (
            _rebuild_layout,
            (type(self), self.args[0], self.click_id, self.code),
            self.__dict__,
        )


def _rebuild_layout(
    cls: type[LayoutError], message: str, click_id: str | None, code: Code
) -> LayoutError:
    """Rebuild a pickled :class:`LayoutError` from its message, CLICK id and code.

    Pickle then restores the error's other attributes from its saved ``__dict__``.
    """
    return cls(message, click_id=click_id, code=code)
