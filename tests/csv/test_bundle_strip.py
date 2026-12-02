"""Tests for ``write_bundle(strip=True)``: no text that a caller typed is written, or the write
raises and writes nothing."""

from __future__ import annotations

import dataclasses
import warnings
from pathlib import Path
from typing import Literal

import pytest

from laddercodec import (
    Call,
    Code,
    Coil,
    CompareContact,
    Contact,
    Copy,
    CsvWriteError,
    FieldError,
    Fill,
    Program,
    Project,
    Receive,
    Rung,
    Search,
    Send,
    Tee,
    Undecoded,
    UndecodedRungWarning,
    UnknownCondition,
    UnknownInstruction,
    decode,
    encode,
    read_bundle,
    read_csv,
    write_bundle,
)
from laddercodec.csv import strip as strip_module
from laddercodec.instructions import (
    Email,
    Home,
    ModbusAddress,
    ModbusRtuTarget,
    ModbusTcpTarget,
    PositionMove,
    RawInstruction,
    VelocityMove,
)
from laddercodec.model import Condition, Instruction
from laddercodec.operands.unchecked import unchecked

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
SECRET = "SECRETWORD"
#: A character and an IP address that some fields accept where they refuse SECRET.
ACCEPTED_SECRETS = ("~", "203.0.113.77")
WIRES = ["-"] * 30


def _rung(af: object, condition: object = None) -> Rung:
    first = Contact("X1") if condition is None else condition
    return Rung([[first, *WIRES]], [af], None)  # type: ignore[list-item]


def _project(*rungs: Rung, subs: tuple[tuple[str, tuple[Rung, ...]], ...] = ()) -> Project:
    return Project(
        Program("Main", 1, list(rungs)),
        [Program(name, i, list(rs)) for i, (name, rs) in enumerate(subs, 2)],
    )


def _written(
    project: Project, tmp_path: Path, name: str = "out", strip: bool | Literal["mark"] = True
) -> str:
    """Write *project* with *strip* and return the text of every file."""
    write_bundle(tmp_path / name, project, strip=strip)
    return "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((tmp_path / name).rglob("*.csv"))
    )


def _refused(project: Project, tmp_path: Path, match: str) -> None:
    with pytest.raises(CsvWriteError, match=match) as info:
        write_bundle(tmp_path / "out", project, strip=True)
    assert "strip" not in str(info.value)  # the message may be shown to a CLICK user
    assert not (tmp_path / "out").exists()


def _unused_csv_cell(text: str) -> str:
    """Return the AF cell of the first rung that the CSV text holds."""
    return next(line for line in text.splitlines() if line.startswith("R,")).split(",", 32)[-1]


# ---------------------------------------------------------------------------
# Every class is classified
# ---------------------------------------------------------------------------


def _all_subclasses(cls: type) -> set[type]:
    found: set[type] = set()
    for sub in cls.__subclasses__():
        found.add(sub)
        found |= _all_subclasses(sub)
    return found


def test_every_instruction_class_is_classified() -> None:
    """A new ``Condition`` or ``Instruction`` class fails here until ``strip.RULES`` lists it."""
    classes = _all_subclasses(Condition) | _all_subclasses(Instruction)
    # Other test modules define subclasses of their own.
    classes = {c for c in classes if c.__module__.split(".")[0] == "laddercodec"}
    classes -= {c for c in classes if c.__name__ == "PinnedInstruction"}
    unclassified = sorted(c.__name__ for c in classes if c not in strip_module.RULES)
    assert not unclassified, f"Add {unclassified} to laddercodec.csv.strip.RULES."
    assert set(strip_module.TEXT_FIELDS) == {
        c for c, rule in strip_module.RULES.items() if rule == "text"
    }


# ---------------------------------------------------------------------------
# A secret in every field of every class
# ---------------------------------------------------------------------------


def _shape(cell: object) -> tuple:
    """Return what makes two cells of one class differ in the secret test: the type and
    emptiness of each field, and the same for the fields of a nested target or address."""

    def one(obj: object) -> tuple:
        out: list[object] = [type(obj)]
        for f in dataclasses.fields(obj):  # type: ignore[arg-type]
            v = getattr(obj, f.name)
            if dataclasses.is_dataclass(v) and not isinstance(v, type):
                out.append((f.name, one(v)))
            else:
                out.append((f.name, type(v), bool(v)))
        return tuple(out)

    return one(cell.contact if isinstance(cell, Tee) else cell)


def _fixture_samples() -> list[tuple[Rung, object]]:
    """Return a rung and a cell for each shape of cell in the coverage goldens."""
    found: dict[tuple, tuple[Rung, object]] = {}
    for path in sorted((FIXTURES / "coverage" / "golden").glob("*.csv")):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                rungs = read_csv(path, strict=False, unchecked=True)
            except Exception:  # noqa: BLE001
                continue
        for rung in rungs:
            for cell in (*rung.instructions, *(c for row in rung.conditions for c in row)):
                inner = cell.contact if isinstance(cell, Tee) else cell
                if not isinstance(inner, str):
                    found.setdefault(_shape(cell), (rung, cell))
    return list(found.values())


def _swap(rung: Rung, old: object, new: object) -> Rung:
    return Rung(
        [[new if c is old else c for c in row] for row in rung.conditions],
        [new if c is old else c for c in rung.instructions],
        None,
    )


def _hand_samples() -> list[tuple[Rung, object]]:
    email = Email(tag_6235='"a"', tag_6236='"a"', tag_6217='"a"', tag_622a='"a"')
    raw = RawInstruction("Call", Call("Pump").build_blob())
    cells = [email, Home(), PositionMove(), VelocityMove(), Undecoded("why", 0), raw]
    texts = [Copy('"A"', "TXT1"), Fill('"A"', "TXT1", "TXT3")]
    compares = [CompareContact("==", "TXT1", '"A"'), CompareContact("==", '"A"', "TXT1")]
    return [(_rung(cell), cell) for cell in [*cells, *texts]] + [
        (Rung([[cell, *WIRES]], [Coil("Y1")], None), cell) for cell in compares
    ]


def _samples() -> list[tuple[Rung, object]]:
    return _fixture_samples() + _hand_samples()


def _inner(cell: object) -> object:
    return cell.contact if isinstance(cell, Tee) else cell


def test_every_class_has_a_sample() -> None:
    """The secret test below needs a sample of each class, so a new class needs one.  It
    also needs both kinds of Send and Receive target, and a Modbus address."""
    samples = [_inner(cell) for _rung_, cell in _samples()]
    classes = set(map(type, samples))
    missing = sorted(c.__name__ for c in strip_module.RULES if c not in classes)
    # An unknown cell is not an instruction object that a rung can hold fields of.
    assert missing == ["UnknownCondition", "UnknownInstruction"]
    for kind in (ModbusTcpTarget, ModbusRtuTarget):
        assert any(isinstance(getattr(s, "target", None), kind) for s in samples)
    assert any(isinstance(getattr(s, "remote_start", None), ModbusAddress) for s in samples)


def _variants(obj: object, path: tuple[str, ...] = ()):
    """Yield ``(path, value)`` for every field of *obj*, nested dataclasses included."""
    for f in dataclasses.fields(obj):  # type: ignore[arg-type]
        value = getattr(obj, f.name)
        yield (*path, f.name), value
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            yield from _variants(value, (*path, f.name))


def _set(obj: object, path: tuple[str, ...], value: object) -> object:
    if len(path) == 1:
        return dataclasses.replace(obj, **{path[0]: value})  # type: ignore[type-var]
    return dataclasses.replace(  # type: ignore[type-var]
        obj, **{path[0]: _set(getattr(obj, path[0]), path[1:], value)}
    )


def test_a_secret_in_any_field_is_not_written(tmp_path: Path) -> None:
    """Put a secret, bare and in quotes, in every field of every sample, including a field
    that is None or an empty tuple, built both checked and unchecked.  Each write either
    raises or leaves the secret out of every file."""
    written = raised = 0
    for rung, token in _samples():
        inner = _inner(token)
        for path, value in _variants(inner):
            secrets = (SECRET, *ACCEPTED_SECRETS)
            for secret, text in [(s, t) for s in secrets for t in (s, f'"{s}"')]:
                new_value = (text,) * max(len(value), 1) if isinstance(value, tuple) else text
                for refusing in (False, True):
                    try:
                        if refusing:
                            with unchecked():
                                new = _set(inner, path, new_value)
                        else:
                            new = _set(inner, path, new_value)
                    except Exception:  # noqa: BLE001  The class refuses this text outright.
                        continue
                    if isinstance(token, Tee):
                        new = Tee(new)  # type: ignore[arg-type]
                    project = _project(_swap(rung, token, new))
                    try:
                        with warnings.catch_warnings():
                            warnings.simplefilter("ignore")
                            text_out = _written(project, tmp_path, "secret")
                    except CsvWriteError as exc:
                        assert secret not in str(exc), (type(inner).__name__, path)
                        raised += 1
                        with warnings.catch_warnings(record=True) as caught:
                            warnings.simplefilter("always")
                            try:
                                marked = _written(project, tmp_path, "marked", "mark")
                            except CsvWriteError as marked_exc:
                                # The writer refuses the rung itself, not strip_cell.
                                assert "CSV round-trip validation failed" in str(marked_exc)
                                assert secret not in str(marked_exc)
                                continue
                        assert secret not in marked, (type(inner).__name__, path)
                        assert "undecoded(" in marked
                        assert not any(secret in str(w.message) for w in caught)
                        continue
                    assert secret not in text_out, (type(inner).__name__, path, text)
                    written += 1
    assert written > 10
    assert raised > 100


# ---------------------------------------------------------------------------
# Rule 1: quoted text
# ---------------------------------------------------------------------------


def test_quoted_text_becomes_x_of_the_same_length(tmp_path: Path) -> None:
    project = _project(
        _rung(Copy('"hello"', "TXT1")),
        _rung(Fill('"é"', "TXT1", "TXT3")),
        _rung(Search("TXT1", "TXT9", '"needle"', "DS1", "C1", "==")),
        _rung(Copy("5", "DS1")),
        _rung(Copy("$41", "TXT1")),
    )
    text = _written(project, tmp_path)
    assert [rung.instructions[0] for rung in read_csv(tmp_path / "out" / "main.csv")][:3] == [
        Copy('"xxxxx"', "TXT1"),
        Fill('"x"', "TXT1", "TXT3"),
        Search("TXT1", "TXT9", '"xxxxxx"', "DS1", "C1", "=="),
    ]
    assert "hello" not in text
    assert "needle" not in text
    assert "é" not in text
    assert "$41" in text
    # The length of the text still decides the TXT addresses that the Copy fills.
    kept = read_csv(tmp_path / "out" / "main.csv")
    assert kept[0].instructions[0] == Copy('"xxxxx"', "TXT1")


@pytest.mark.parametrize("op", ["==", "!="])
def test_compare_text_on_either_side_and_in_a_tee(tmp_path: Path, op: str) -> None:
    right = CompareContact(op, "TXT1", f'"{SECRET}"')  # type: ignore[arg-type]
    left = CompareContact(op, f'"{SECRET}"', "TXT1")  # type: ignore[arg-type]
    project = _project(
        _rung(Coil("Y1"), right),
        _rung(Coil("Y2"), left),
        _rung(Coil("Y3"), Tee(right)),
        _rung(Coil("Y4"), Tee(left)),
    )
    text = _written(project, tmp_path)
    assert SECRET not in text
    assert text.count('"xxxxxxxxxx"') == 4


def test_a_copy_that_x_would_make_refused_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If a class refuses the copy with ``x``, the write raises and names the rung."""

    def refuse(inst: object, **changes: object) -> object:
        raise FieldError("Copy.source: refused", code=Code.INVALID_TEXT_CONSTANT)

    monkeypatch.setattr(strip_module, "replace", refuse)
    project = _project(_rung(Coil("Y1")), _rung(Copy('"123"', "TXT1")))
    with pytest.raises(CsvWriteError, match=r"Main program, rung 2: .*replaced by x"):
        write_bundle(tmp_path / "out", project, strip=True)
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------------------
# Rule 2: IP address
# ---------------------------------------------------------------------------

TCP = ModbusTcpTarget(name="pump", ip="192.168.1.10", port=502, device_id=7)


def test_ip_becomes_zeros_and_the_rest_stays(tmp_path: Path) -> None:
    send = Send(TCP, ModbusAddress("400001"), "DS1", 1, "C1", "C2", "C3", "DS9")
    recv = Receive(TCP, ModbusAddress("400001"), "DS1", 1, "C1", "C2", "C3", "DS9")
    text = _written(_project(_rung(send), _rung(recv)), tmp_path)
    assert "192.168.1.10" not in text
    assert text.count('ip=""0.0.0.0""') == 2
    assert "pump" not in text
    assert text.count('name=""x""') == 2
    assert "port=502" in text
    assert "device_id=7" in text
    assert "400001" in text


def test_targets_with_different_names_all_become_x(tmp_path: Path) -> None:
    """The shared name changes nothing else.  The rungs read back with the same ports and
    Slave IDs, and they encode."""
    other = ModbusTcpTarget(name="boiler", ip="10.1.2.3", port=503, device_id=9)
    rtu = ModbusRtuTarget(name="press", com_port="cpu2", device_id=3)
    sends = [
        Send(t, ModbusAddress("400001"), "DS1", 1, "C1", "C2", "C3", "DS9")
        for t in (TCP, other, rtu)
    ]
    text = _written(_project(*(_rung(send) for send in sends)), tmp_path)
    for name in ("pump", "boiler", "press", "192.168.1.10", "10.1.2.3"):
        assert name not in text
    back = read_csv(tmp_path / "out" / "main.csv")
    targets = [rung.instructions[0].target for rung in back]  # type: ignore[union-attr]
    assert targets == [
        ModbusTcpTarget(name="x", ip="0.0.0.0", port=502, device_id=7),
        ModbusTcpTarget(name="x", ip="0.0.0.0", port=503, device_id=9),
        ModbusRtuTarget(name="x", com_port="cpu2", device_id=3),
    ]
    assert len(decode(encode(back))) == 3


@pytest.mark.parametrize("kind", ["tcp", "rtu"])
def test_a_name_that_equals_x_and_prints_as_another_text_becomes_x(
    tmp_path: Path, kind: str
) -> None:
    class Name(str):
        def __str__(self) -> str:
            return SECRET

    target: ModbusTcpTarget | ModbusRtuTarget = (
        ModbusTcpTarget(Name("x"), "192.168.1.10", 502, 7)
        if kind == "tcp"
        else ModbusRtuTarget(Name("x"), "cpu2", 3)
    )
    send = Send(target, ModbusAddress("400001"), "DS1", 1, "C1", "C2", "C3", "DS9")
    text = _written(_project(_rung(send)), tmp_path)
    assert SECRET not in text
    assert 'name=""x""' in text


# ---------------------------------------------------------------------------
# Rule 3: what laddercodec can't classify
# ---------------------------------------------------------------------------


def test_raw_instruction_raises(tmp_path: Path) -> None:
    raw = RawInstruction("Call", Call("Pump").build_blob())
    _refused(_project(_rung(raw)), tmp_path, r"Main program, rung 1: a raw\(\.\.\.\)")


def test_a_refusal_in_any_field_raises(tmp_path: Path) -> None:
    with unchecked():
        bad = Copy("DS1", "XYZ9")
        compare = CompareContact("==", "DS1", "QQ")
    _refused(_project(_rung(Coil("Y1")), _rung(bad)), tmp_path, r"rung 2: the Copy holds")
    _refused(_project(_rung(Coil("Y1"), compare)), tmp_path, r"rung 1: the CompareContact holds")
    _refused(_project(_rung(Coil("Y1"), Tee(compare))), tmp_path, r"rung 1: the CompareContact")


def test_a_refusal_in_a_target_raises_and_does_not_echo_the_value(tmp_path: Path) -> None:
    with unchecked():
        target = ModbusTcpTarget(name="n", ip=SECRET, port=502, device_id=1)
        send = Send(target, ModbusAddress("400001"), "DS1", 1, "C1", "C2", "C3", "DS9")
    with pytest.raises(CsvWriteError) as info:
        write_bundle(tmp_path / "out", _project(_rung(send)), strip=True)
    assert SECRET not in str(info.value)
    assert not (tmp_path / "out").exists()


def test_a_refusal_in_a_modbus_address_raises(tmp_path: Path) -> None:
    with unchecked():
        address = ModbusAddress("-1")
        send = Send(TCP, address, "DS1", 1, "C1", "C2", "C3", "DS9")
    _refused(_project(_rung(send)), tmp_path, r"rung 1: the Send holds")


# ---------------------------------------------------------------------------
# Rule 4 and 5: markers
# ---------------------------------------------------------------------------


def test_unknown_cells_become_a_fixed_marker(tmp_path: Path) -> None:
    project = _project(
        Rung([[UnknownCondition(SECRET.encode()), *WIRES]], [Coil("Y1")], "a comment"),
        _rung(UnknownInstruction(SECRET.encode())),
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        text = _written(project, tmp_path)
    assert SECRET not in text
    assert "no CSV token holds this unknown condition (10 bytes)" in text
    assert "no CSV token holds this unknown instruction (10 bytes)" in text


def test_an_undecoded_marker_keeps_no_reason(tmp_path: Path) -> None:
    marker = Undecoded(f"{SECRET} is broken", 4, 1, 2, "end", True)
    text = _written(_project(_rung(marker)), tmp_path)
    assert SECRET not in text
    assert strip_module.UNDECODED_REASON in text
    assert "rung=4,row=1,column=2,stop=end,to_the_end=1" in text


# ---------------------------------------------------------------------------
# Rule 6: Email, Home, PositionMove and VelocityMove
# ---------------------------------------------------------------------------


def _email(**tags: str) -> Email:
    return Email(**tags)


def test_email_text_becomes_x(tmp_path: Path) -> None:
    email = _email(
        tag_60a5="1",
        tag_6235='"abc"',
        tag_6236='"abc def"',
        tag_6217='"body text"',
        tag_622a='"body"',
        tag_607c="C1",
        tag_6083="DS1",
        tag_60ae="12",
    )
    text = _written(_project(_rung(email)), tmp_path)
    assert "abc" not in text
    assert "body" not in text
    assert '6236=""xxxxxxx""' in text
    assert '6217=""xxxxxxxxx""' in text
    assert "60a5=1" in text
    assert "607c=C1" in text


def test_an_email_in_hex_form_holds_no_original_text(tmp_path: Path) -> None:
    """Two recipients make the writer use the hex form, where a text search finds nothing, so
    compare the bytes."""
    texts = ("tag_6235", "tag_6236", "tag_6217", "tag_622a")
    email = _email(tag_60a5="1,2", **dict.fromkeys(texts, f'"{SECRET}"'))
    text = _written(_project(_rung(email)), tmp_path)
    assert "60a5=" not in text  # the hex form
    [rung] = read_csv(tmp_path / "out" / "main.csv")
    box = rung.instructions[0]
    assert isinstance(box, RawInstruction)
    masked = _email(tag_60a5="1,2", **dict.fromkeys(texts, '"' + "x" * len(SECRET) + '"'))
    assert box.blob == masked.build_blob()
    assert SECRET.encode("utf-16-le") not in box.blob


def test_an_empty_email_is_written(tmp_path: Path) -> None:
    assert "6235=," in _written(_project(_rung(_email())), tmp_path)


@pytest.mark.parametrize("tag", ["tag_2237", "tag_2238", "tag_2206"])
def test_an_email_with_a_dynamic_subject_or_body_raises(tmp_path: Path, tag: str) -> None:
    _refused(_project(_rung(_email(**{tag: "1"}))), tmp_path, rf"rung 1: .*{tag}")


@pytest.mark.parametrize("tag", ["tag_6235", "tag_6236", "tag_6217", "tag_622a"])
@pytest.mark.parametrize("value", ["abc", '"a"b"', '"', '""a""', '"a', 'a"'])
def test_an_email_text_that_is_not_one_quoted_text_raises(
    tmp_path: Path, tag: str, value: str
) -> None:
    _refused(_project(_rung(_email(**{tag: value}))), tmp_path, rf"rung 1: .*{tag}")


@pytest.mark.parametrize("tag", ["tag_60ae", "tag_60af", "tag_6081", "tag_607c", "tag_3218"])
@pytest.mark.parametrize("value", [SECRET, "1,2", "1.5x"])
def test_an_email_field_that_may_be_text_raises(tmp_path: Path, tag: str, value: str) -> None:
    _refused(_project(_rung(_email(**{tag: value}))), tmp_path, rf"rung 1: .*{tag}")


def test_a_list_of_numbers_is_accepted_in_three_fields_only() -> None:
    for tag in ("tag_60a5", "tag_60a6", "tag_60a7"):
        assert strip_module._email_unsafe(_email(**{tag: "1,2,3"})) is None
    assert strip_module._email_unsafe(_email(tag_60ae="1,2,3")) == "tag_60ae"


def test_an_email_read_from_csv_is_raw_and_raises(tmp_path: Path) -> None:
    path = tmp_path / "email.csv"
    from laddercodec import write_csv

    write_csv(path, [_rung(_email(tag_6236='"a"'))])
    [rung] = read_csv(path)
    assert isinstance(rung.instructions[0], RawInstruction)
    _refused(_project(rung), tmp_path, r"raw\(\.\.\.\)")


@pytest.mark.parametrize("opaque", [Home(), PositionMove(), VelocityMove()])
def test_an_opaque_instruction_raises(tmp_path: Path, opaque: object) -> None:
    _refused(
        _project(_rung(opaque)),
        tmp_path,
        rf"rung 1: laddercodec can't tell which values of a {type(opaque).__name__} are project text",
    )


# ---------------------------------------------------------------------------
# Rule 7: strings
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("cell", ["Y1", "out(Y1)", SECRET])
def test_a_string_in_an_af_cell_raises(tmp_path: Path, cell: str) -> None:
    with pytest.raises(CsvWriteError, match="not a wire token or NOP") as info:
        write_bundle(tmp_path / "out", _project(_rung(cell)), strip=True)
    assert SECRET not in str(info.value)


def test_a_string_in_a_condition_cell_raises(tmp_path: Path) -> None:
    rung = Rung([[SECRET, *WIRES]], [Coil("Y1")], None)
    _refused(_project(rung), tmp_path, "not a wire token or NOP")


def test_wire_tokens_nop_and_blank_stay(tmp_path: Path) -> None:
    blank = [""] * 31
    rung = Rung([[Contact("X1"), *WIRES], blank], [Coil("Y1"), "NOP"], None)
    _written(_project(rung), tmp_path)


# ---------------------------------------------------------------------------
# Messages and the caller's project
# ---------------------------------------------------------------------------


def test_the_message_names_the_original_program_and_the_rung(tmp_path: Path) -> None:
    ok = _rung(Coil("Y1"))
    bad = _rung(Home())
    project = _project(ok, subs=(("Pump", (ok, ok, bad)),))
    _refused(project, tmp_path, r"Subroutine 'Pump', rung 3: ")


def _marks() -> list[tuple[Rung, int, int, str]]:
    """Return rungs that ``strip=True`` refuses, with the row, column and reason of the marker."""
    with unchecked():
        compare = CompareContact("==", "DS1", SECRET)
    say = "The {} may hold project text."
    raw = RawInstruction("Call", Call(SECRET).build_blob())
    two_rows = Rung(
        [[Contact("X1"), *WIRES], ["", Tee(compare), *[""] * 29]], [Coil("Y1"), ""], SECRET
    )
    return [
        (_rung(Home()), 0, 31, say.format("Home")),
        (_rung(raw), 0, 31, say.format("RawInstruction")),
        (two_rows, 1, 1, say.format("CompareContact")),
        (_rung(SECRET), 0, 31, "A cell may hold project text."),
    ]


@pytest.mark.parametrize("case", range(4))
def test_mark_replaces_the_rung_and_keeps_the_others(tmp_path: Path, case: int) -> None:
    bad, row, column, reason = _marks()[case]
    ok = _rung(Coil("Y1"))
    project = _project(ok, bad, ok, subs=(("Pump", (bad, ok)),))
    with pytest.warns(UndecodedRungWarning) as caught:
        text = _written(project, tmp_path, strip="mark")
    assert SECRET not in text
    assert "Pump" not in text
    assert all(w.filename == __file__ for w in caught)
    assert [str(w.message) for w in caught] == [
        f"Main program, rung 2 is written as an undecoded marker: {reason}",
        f"Subroutine 'Pump', rung 1 is written as an undecoded marker: {reason}",
    ]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        back = read_bundle(tmp_path / "out")
    assert [r.instructions[0] for r in back.main.rungs] == [
        Coil("Y1"),
        Undecoded(reason, 1, row, column, "end"),
        Coil("Y1"),
    ]
    assert [r.instructions[0] for r in back.subroutines[0].rungs] == [
        Undecoded(reason, 0, row, column, "return"),
        Coil("Y1"),
    ]


def test_a_call_in_a_marked_rung_uses_up_no_number(tmp_path: Path) -> None:
    bad = Rung([[Contact("X1"), *WIRES], [""] * 31], [Call("Ghost"), Home()], None)
    with pytest.warns(UndecodedRungWarning):
        text = _written(_project(bad, _rung(Call("Other"))), tmp_path, strip="mark")
    assert 'call(""Sub1"")' in text
    assert "Sub2" not in text


def test_no_mark_warning_is_issued_when_the_write_raises(tmp_path: Path) -> None:
    short = Rung([[Contact("X1")]], [Coil("Y1")], None)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(CsvWriteError):
            write_bundle(tmp_path / "out", _project(_rung(Home()), short), strip="mark")
    assert not caught
    assert not (tmp_path / "out").exists()


def test_a_mark_warning_turned_into_an_error_writes_nothing(tmp_path: Path) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(UndecodedRungWarning):
            write_bundle(tmp_path / "out", _project(_rung(Home())), strip="mark")
    assert not (tmp_path / "out").exists()


def test_mark_writes_what_strip_true_writes_when_no_cell_is_refused(tmp_path: Path) -> None:
    project = _project(_rung(Copy(f'"{SECRET}"', "TXT1")), subs=(("Pump", (_rung(Coil("Y1")),)),))
    assert _written(project, tmp_path, "a", "mark") == _written(project, tmp_path, "b")


def test_another_strip_value_raises(tmp_path: Path) -> None:
    with pytest.raises(CsvWriteError, match="must be True, False or 'mark'"):
        write_bundle(tmp_path / "out", _project(), strip="marks")  # type: ignore[arg-type]
    assert not (tmp_path / "out").exists()


def test_the_project_is_not_changed(tmp_path: Path) -> None:
    rung = Rung([[Contact("X1"), *WIRES]], [Copy(f'"{SECRET}"', "TXT1")], "a comment")
    project = _project(rung, subs=(("Pump", (_rung(Call("Pump")),)),))
    before = (project.main.rungs[0], project.subroutines[0].name)
    write_bundle(tmp_path / "out", project, strip=True)
    assert (project.main.rungs[0], project.subroutines[0].name) == before
    assert project.main.rungs[0].comment == "a comment"
    assert (tmp_path / "out" / "subroutines" / "Sub1.csv").exists()


def test_an_email_field_that_is_not_text_raises_and_names_the_tag(tmp_path: Path) -> None:
    for tag in ("tag_60a5", "tag_6235"):
        _refused(_project(_rung(_email(**{tag: 5}))), tmp_path, rf"rung 1: .*{tag}")  # type: ignore[arg-type]


def test_a_rung_that_becomes_a_marker_does_not_raise_for_its_other_cells(tmp_path: Path) -> None:
    """The writer puts a marker in place of the rung and writes none of its cells, so a Home
    in it is not written and does not stop the write.  The rung's comment is dropped."""
    rung = Rung([[UnknownCondition(b"abc"), *WIRES]], [Home()], f"a comment {SECRET}")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        text = _written(_project(rung), tmp_path)
    assert SECRET not in text
    assert "unknown condition (3 bytes)" in text


def test_text_length_counts_characters(tmp_path: Path) -> None:
    project = _project(
        _rung(Copy('"é漢"', "TXT999")),
        _rung(Copy('"a"b\t"', "TXT1")),
    )
    text = _written(project, tmp_path)
    assert "é" not in text
    assert "漢" not in text
    [first, second] = [r.instructions[0] for r in read_csv(tmp_path / "out" / "main.csv")]
    assert first == Copy('"xx"', "TXT999")
    assert second == Copy('"xxxx"', "TXT1")


def test_a_compare_that_reads_back_once_its_text_is_x_keeps_its_rung(tmp_path: Path) -> None:
    compare = CompareContact("==", f'"{SECRET}"=="B"', '"C"')
    text = _written(_project(Rung([[compare, *WIRES]], [Coil("Y1")], None)), tmp_path)
    assert SECRET not in text
    assert "undecoded" not in text
    assert "out(Y001)" in text
