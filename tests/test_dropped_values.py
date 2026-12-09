"""No constructor accepts a value that its CSV token or its blob drops.

If an instruction accepts a value, ``write_csv`` writes a token that ``read_csv`` reads back
as the same instruction, and ``decode(encode(...))`` returns the same instruction.  The sweep
takes one rung for each instruction class and kind in the golden CSV files.  It sets each
field to a value of the wrong type, such as None or False, or to ``" "``.  A field that holds
text, a bool or None also gets values of the right type, such as ``"DS1"`` and ``True``.
Each value must be refused, or it must survive both round trips.
"""

from __future__ import annotations

import dataclasses
import itertools
import warnings
from pathlib import Path
from typing import Any

import pytest

from laddercodec import (
    AddressError,
    Code,
    Copy,
    Drum,
    FieldError,
    ModbusAddress,
    ModbusTcpTarget,
    OutVariant,
    RawInstruction,
    Receive,
    Rung,
    Send,
    Tee,
    decode,
    encode,
    read_csv,
    write_csv,
)
from laddercodec.model import Condition, Instruction
from tests.sweep_keys import kind_of

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures"

#: The values that each field gets in turn.
ODD: list[Any] = [None, False, 0, (), [], " "]

#: The values of the right type that a field gets when it holds text, a bool or None.
RIGHT: list[Any] = [
    True,
    "DS1",
    "DS5",
    "C1",
    "TD1",
    "X001",
    "Ts",
    "1",
    "0",
    "T1",
    "CT1",
    "DF1",
    "TXT1",
]


def _values(current: Any) -> list[Any]:
    """Return the values to try in a field that holds ``current``."""
    if current is None or isinstance(current, (str, bool)):
        return ODD + [value for value in RIGHT if value != current]
    return ODD


#: The fields that set the rows of a box's pins.  A rung's rows follow these fields, so
#: changing one alone leaves a rung that does not match its box.
PIN_FIELDS = {
    ("Counter", "down_enabled"),
    ("Timer", "retained"),
    ("Drum", "jog_enabled"),
    ("Drum", "jump_enabled"),
    ("Drum", "pin_rows"),
    # A raw box's rows set its height, and with no rows it takes the height of the
    # instruction that its blob holds.  Encoding it then writes that instruction.
    ("RawInstruction", "rows"),
    ("RawInstruction", "sub"),
}


def _rungs() -> dict[tuple[str, str | None], tuple[Rung, tuple[Any, ...], Any]]:
    """Return one rung for each instruction class and kind, with the place of the box."""
    found: dict[tuple[str, str | None], tuple[Rung, tuple[Any, ...], Any]] = {}
    paths = itertools.chain(
        sorted((GOLDEN / "coverage" / "golden").glob("*.csv")),
        sorted((GOLDEN / "ladder_captures" / "golden").glob("*.csv")),
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for path in paths:
            for rung in read_csv(path):
                for r, row in enumerate(rung.conditions):
                    for c, cell in enumerate(row):
                        inner = cell.contact if isinstance(cell, Tee) else cell
                        if isinstance(inner, Condition):
                            key = (type(inner).__name__, kind_of(inner, ""))
                            found.setdefault(key, (rung, (r, c, isinstance(cell, Tee)), inner))
                for i, cell in enumerate(rung.instructions):
                    if isinstance(cell, Instruction):
                        key = (type(cell).__name__, kind_of(cell, ""))
                        found.setdefault(key, (rung, (i,), cell))
    return found


def _put(rung: Rung, where: tuple[Any, ...], new: Any) -> Rung:
    """Return ``rung`` with ``new`` in place of the box at ``where``."""
    if len(where) == 1:
        instructions = list(rung.instructions)
        instructions[where[0]] = new
        return dataclasses.replace(rung, instructions=instructions)
    r, c, tee = where
    conditions = [list(row) for row in rung.conditions]
    conditions[r][c] = Tee(new) if tee else new
    return dataclasses.replace(rung, conditions=conditions)


def _cases() -> list[Any]:
    cases = []
    for (cls, kind), (rung, where, inst) in _rungs().items():
        for f in dataclasses.fields(inst):
            if f.init and (cls, f.name) not in PIN_FIELDS:
                cases.append(pytest.param(rung, where, inst, f.name, id=f"{cls}-{kind}-{f.name}"))
    return cases


@pytest.mark.parametrize(("rung", "where", "inst", "name"), _cases())
def test_an_accepted_value_survives_both_round_trips(
    rung: Rung, where: tuple[Any, ...], inst: Any, name: str, tmp_path: Path
) -> None:
    for value in _values(getattr(inst, name)):
        try:
            new = dataclasses.replace(inst, **{name: value})
        except FieldError:
            continue
        changed = _put(rung, where, new)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            write_csv(tmp_path / "rung.csv", [changed])
            assert read_csv(tmp_path / "rung.csv") == [changed], f"{name}={value!r}"
            assert decode(encode(changed)) == [changed], f"{name}={value!r}"


def test_the_sweep_covers_the_classes() -> None:
    classes = {cls for cls, _kind in _rungs()}
    assert {"Copy", "Drum", "OutVariant", "RawInstruction", "Receive", "Send"} <= classes


# --- Send and Receive ---------------------------------------------------------------------

_TCP = ModbusTcpTarget(name="tcp", ip="192.168.1.10", port=502, device_id=1)


def _send(**changes: Any) -> Send:
    fields: dict[str, Any] = {
        "target": _TCP,
        "remote_start": ModbusAddress("0h", "coil"),
        "source": "C11",
        "quantity": 1,
        "sending": "C1",
        "success": "C2",
        "error": "C3",
        "exception_response": "DS100",
    }
    return Send(**{**fields, **changes})


def _receive(**changes: Any) -> Receive:
    fields: dict[str, Any] = {
        "target": _TCP,
        "remote_start": ModbusAddress("0h", "coil"),
        "dest": "C11",
        "quantity": 1,
        "receiving": "C1",
        "success": "C2",
        "error": "C3",
        "exception_response": "DS100",
    }
    return Receive(**{**fields, **changes})


@pytest.mark.parametrize("value", [None, False, 0, (), []])
@pytest.mark.parametrize(
    ("build", "name"),
    [
        *((_send, name) for name in ("sending", "success", "error", "exception_response")),
        *((_receive, name) for name in ("receiving", "success", "error", "exception_response")),
    ],
)
def test_a_status_field_that_is_not_text_is_refused(build: Any, name: str, value: Any) -> None:
    with pytest.raises(AddressError) as err:
        build(**{name: value})
    assert err.value.field == f"{build.__name__[1:].capitalize()}.{name}"
    assert err.value.code == Code.NOT_AN_ADDRESS
    assert str(err.value).endswith("Pass the address as a str.")


@pytest.mark.parametrize("build", [_send, _receive])
def test_a_blank_status_field_is_off(build: Any) -> None:
    inst = build(success="", error="", exception_response="")
    assert "success=" not in inst.to_csv()


# --- Drum ---------------------------------------------------------------------------------


def _event_drum(**changes: Any) -> Drum:
    fields: dict[str, Any] = {
        "kind": "event_drum",
        "outputs": ("C1", "C2"),
        "events": ("X001", "X002"),
        "pattern": ((1, 0), (0, 1)),
        "current_step": "DS1",
        "completion_flag": "C3",
    }
    return Drum(**{**fields, **changes})


@pytest.mark.parametrize("value", [None, False, 0, (), []])
def test_an_event_drum_refuses_a_unit_that_is_not_blank_text(value: Any) -> None:
    with pytest.raises(FieldError) as err:
        _event_drum(unit=value)
    assert err.value.field == "Drum.unit"
    assert err.value.code == Code.OPTION_NOT_OFFERED


@pytest.mark.parametrize("value", ["TD1", "0", "QQ9"])
def test_an_event_drum_refuses_an_accumulator(value: str) -> None:
    with pytest.raises(FieldError) as err:
        _event_drum(accumulator=value)
    assert err.value.field == "Drum.accumulator"
    assert err.value.code == Code.OPTION_NOT_OFFERED
    assert "an event drum has no accumulator" in str(err.value)


def test_read_csv_refuses_an_event_drum_accumulator(tmp_path: Path) -> None:
    golden = GOLDEN / "coverage" / "golden" / "event_drum__basic.csv"
    text = golden.read_text(encoding="utf-8")
    assert "completion_flag=C187)" in text
    path = tmp_path / "drum.csv"
    path.write_text(
        text.replace("completion_flag=C187)", "completion_flag=C187,accumulator=TD1)"),
        encoding="utf-8",
    )
    with pytest.raises(FieldError) as err:
        read_csv(path)
    assert err.value.field == "Drum.accumulator"
    assert err.value.code == Code.OPTION_NOT_OFFERED


@pytest.mark.parametrize("value", [" ", "0", "1", "C1", "DS1", "DS5"])
def test_a_jump_step_with_the_jump_off_is_refused(value: Any) -> None:
    with pytest.raises(FieldError) as err:
        _event_drum(jump_step=value)
    assert err.value.fields == ("Drum.jump_step", "Drum.jump_enabled")
    assert err.value.code == Code.OPTION_NOT_OFFERED
    assert str(err.value).endswith("Set jump_enabled to True, or leave jump_step blank.")


def test_a_blank_jump_step_with_the_jump_off_is_accepted() -> None:
    assert _event_drum(jump_step="").jump_step == ""


# --- OutVariant ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, False, 0, (), []])
def test_a_toggle_refuses_a_unit_that_is_not_blank_text(value: Any) -> None:
    with pytest.raises(FieldError) as err:
        OutVariant("toggle", "C1", unit=value)
    assert err.value.field == "OutVariant.unit"
    assert err.value.code == Code.OPTION_NOT_OFFERED


# --- Copy ---------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["suppress_zero", "exponential"])
@pytest.mark.parametrize(
    ("source", "dest", "convert"),
    [
        ('"A"', "TXT1", None),
        ("TXT1", "TXT2", None),
        ("DS1", "DS2", None),
        ("TXT1", "DS1", "to_value"),
        ("DS1", "TXT1", "to_binary"),
        ("TXT1", "DS1", "to_ascii"),
    ],
)
def test_a_copy_refuses_a_text_option_without_to_text(
    name: str, source: str, dest: str, convert: Any
) -> None:
    with pytest.raises(FieldError) as err:
        Copy(source, dest, convert=convert, **{name: True})
    assert err.value.code == Code.OPTION_NOT_OFFERED
    assert name in err.value.fields[0]


@pytest.mark.parametrize(("source", "name"), [("DS1", "suppress_zero"), ("DF1", "exponential")])
def test_a_copy_to_text_keeps_its_option(source: str, name: str) -> None:
    copy = Copy(source, "TXT1", convert="to_text", **{name: True})
    assert f"{name}=1" in copy.to_csv()


# --- RawInstruction -----------------------------------------------------------------------


def _blob() -> bytes:
    return Copy("DS1", "DS2").build_blob()


def test_a_raw_refuses_a_class_name_that_differs_from_its_blob() -> None:
    with pytest.raises(FieldError) as err:
        RawInstruction("Math", _blob())
    assert err.value.field == "RawInstruction.class_name"
    assert err.value.code == Code.INVALID_RAW
    assert str(err.value).endswith("Pass class_name='Copy'.")


@pytest.mark.parametrize("count", [0, 2, 5])
def test_a_raw_refuses_a_part_count_that_differs_from_its_blob(count: int) -> None:
    with pytest.raises(FieldError) as err:
        RawInstruction("Copy", _blob(), count)
    assert err.value.field == "RawInstruction.part_count"
    assert err.value.code == Code.INVALID_RAW


def test_a_raw_that_matches_its_blob_is_accepted() -> None:
    assert RawInstruction("Copy", _blob(), 1).class_name == "Copy"


@pytest.mark.parametrize("blob", [b"", b"x", b"\xff" * 10])
def test_a_raw_refuses_a_blob_too_short_to_encode(blob: bytes) -> None:
    with pytest.raises(FieldError) as err:
        RawInstruction("Copy", blob)
    assert err.value.field == "RawInstruction.blob"
    assert err.value.code == Code.INVALID_RAW


def test_a_raw_whose_blob_does_not_parse_is_not_compared() -> None:
    assert RawInstruction("Zzz", b"\xff" * 11, part_count=3).part_count == 3
