from __future__ import annotations

from pathlib import Path

import laddercodec
from laddercodec import (
    BlockCopy,
    Call,
    Coil,
    CompareContact,
    Contact,
    Copy,
    Counter,
    Drum,
    End,
    Fill,
    ForLoop,
    Math,
    ModbusAddress,
    ModbusRtuTarget,
    ModbusTcpTarget,
    Next,
    Pack,
    Program,
    Project,
    RawInstruction,
    Receive,
    Return,
    Rung,
    Search,
    Send,
    Shift,
    Timer,
    Unpack,
    decode,
    decode_program,
    encode,
    read_csv,
    write_csv,
)

EXPECTED_ROOT_EXPORTS = (
    "encode",
    "decode",
    "decode_program",
    "read_csv",
    "write_csv",
    "csv_rows",
    "CSV_HEADER",
    "read_bundle",
    "write_bundle",
    "CsvLocation",
    "find_v4_only",
    "is_v4_only",
    "addresses",
    "check",
    "Finding",
    "steps",
    "StepCount",
    "STEP_LIMIT",
    "lay_out",
    "circuits",
    "Circuit",
    "Branch",
    "Box",
    "Series",
    "Parallel",
    "Term",
    "Rung",
    "Program",
    "Project",
    "FieldError",
    "AddressError",
    "Reason",
    "Code",
    "CLICK_IDS",
    "LaddercodecError",
    "DecodeError",
    "EncodeError",
    "CsvWriteError",
    "CsvReadError",
    "LayoutError",
    "LegacyEncodingWarning",
    "RefusedFieldWarning",
    "UndecodedRungWarning",
    "UndecodedCommentWarning",
    "marker_rung",
    "Condition",
    "Instruction",
    "ConditionToken",
    "InstructionToken",
    "BlockCopy",
    "Call",
    "Contact",
    "CompareContact",
    "Counter",
    "Coil",
    "OutVariant",
    "Drum",
    "Copy",
    "Email",
    "End",
    "Fill",
    "ForLoop",
    "Home",
    "Math",
    "Next",
    "Break",
    "Continue",
    "ModbusAddress",
    "ModbusRtuTarget",
    "ModbusTcpTarget",
    "Pack",
    "PositionMove",
    "Receive",
    "Send",
    "Timer",
    "Undecoded",
    "UnknownCondition",
    "UnknownInstruction",
    "Unpack",
    "VelocityMove",
    "RawInstruction",
    "Return",
    "Search",
    "Shift",
    "Tee",
    "BlockCopyConvert",
    "CoilKind",
    "CompareOp",
    "ContactKind",
    "CopyConvert",
    "CounterKind",
    "DrumKind",
    "MathMode",
    "ModbusRegisterType",
    "ModbusRtuPort",
    "ModbusTcpPort",
    "OutVariantKind",
    "OutVariantUnit",
    "PackKind",
    "ReceiveFunctionCode",
    "SendFunctionCode",
    "TimeUnit",
    "TimerKind",
    "UndecodedStop",
    "UnpackKind",
    "constant_text",
    "replace",
)


def test_root_public_api_manifest_is_explicit() -> None:
    assert tuple(laddercodec.__all__) == EXPECTED_ROOT_EXPORTS
    for name in EXPECTED_ROOT_EXPORTS:
        assert getattr(laddercodec, name) is not None


def test_marker_rung_is_exported_from_the_top_level() -> None:
    from laddercodec import marker_rung
    from laddercodec.undecoded import marker_rung as from_module

    assert marker_rung is from_module


def test_root_public_api_supports_basic_roundtrip(tmp_path: Path) -> None:
    rung = Rung(
        conditions=[[Contact.from_csv_token("X001")] + [""] * 30],
        instructions=[Coil.from_csv_token("out(Y001)")],
        comment="Motor start circuit",
    )

    encoded = encode(rung)
    decoded_rungs = decode(encoded)

    assert isinstance(decoded_rungs, list) and len(decoded_rungs) == 1
    decoded = decoded_rungs[0]
    assert isinstance(decoded, Rung)
    assert decoded.logical_rows == 1
    assert decoded.comment == "Motor start circuit"
    assert isinstance(decoded.conditions[0][0], Contact)
    assert isinstance(decoded.instructions[0], Coil)

    csv_path = tmp_path / "roundtrip.csv"
    write_csv(csv_path, [decoded])
    reread = read_csv(csv_path)

    assert len(reread) == 1
    assert reread[0].logical_rows == 1
    assert reread[0].conditions == decoded.conditions
    assert reread[0].instructions == decoded.instructions
    assert reread[0].comment == decoded.comment


def test_root_csv_writers_accept_a_circuit(tmp_path: Path) -> None:
    import typing
    from collections.abc import Iterable

    circuit = laddercodec.Circuit(
        laddercodec.Branch((Contact("X001"),), (laddercodec.Box(Coil("Y001")),)),
        comment="Motor start circuit",
    )
    rungs = laddercodec.lay_out(circuit)
    assert laddercodec.csv_rows([circuit]) == laddercodec.csv_rows(rungs)

    csv_path = tmp_path / "circuit.csv"
    write_csv(csv_path, [circuit])
    assert read_csv(csv_path) == rungs

    for writer in (laddercodec.csv_rows, write_csv):
        hint = typing.get_type_hints(writer)["rungs"]
        assert hint == Iterable[Rung | laddercodec.Circuit]


def test_program_and_project_models_are_root_exports() -> None:
    main = Program(name="Main", prog_idx=1, rungs=[])
    project = Project(main=main)

    assert project.main is main
    assert project.subroutines == []


def test_new_root_exports_are_their_home_module_objects() -> None:
    import importlib

    decode_mod = importlib.import_module("laddercodec.decode")
    from laddercodec import instructions
    from laddercodec.csv import converter, writer

    assert laddercodec.DecodeError is decode_mod.DecodeError
    assert laddercodec.CsvWriteError is writer.CsvWriteError
    assert laddercodec.CsvReadError is converter.CsvReadError
    assert laddercodec.UnknownCondition is instructions.UnknownCondition
    assert laddercodec.UnknownInstruction is instructions.UnknownInstruction
    assert laddercodec.Email is instructions.email.Email
    assert laddercodec.Home is instructions.home.Home
    assert laddercodec.PositionMove is instructions.position.PositionMove
    assert laddercodec.VelocityMove is instructions.velocity.VelocityMove
    codes = importlib.import_module("laddercodec.codes")
    assert laddercodec.Code is codes.Code
    assert laddercodec.CLICK_IDS is codes.CLICK_IDS
    assert laddercodec.CLICK_IDS[laddercodec.Code.ADDRESS_OUT_OF_RANGE] == ("OBJ-002", "OBJ-003")
    unchecked = importlib.import_module("laddercodec.operands.unchecked")
    assert laddercodec.replace is unchecked.replace
    circuit = importlib.import_module("laddercodec.circuit")
    for name in ("Box", "Branch", "Circuit", "Parallel", "Series", "Term", "circuits", "lay_out"):
        assert getattr(laddercodec, name) is getattr(circuit, name), name
    errors = importlib.import_module("laddercodec.errors")
    assert laddercodec.LayoutError is errors.LayoutError


def test_errors_form_one_tree_of_value_errors() -> None:
    base = laddercodec.LaddercodecError
    assert issubclass(base, ValueError)
    for error in (
        laddercodec.DecodeError,
        laddercodec.EncodeError,
        laddercodec.CsvReadError,
        laddercodec.CsvWriteError,
        laddercodec.FieldError,
        laddercodec.LayoutError,
    ):
        assert issubclass(error, base), error
    assert issubclass(laddercodec.AddressError, laddercodec.FieldError)
    assert not hasattr(laddercodec, "ConvertError")


def test_advanced_helpers_remain_module_scoped() -> None:
    from laddercodec.csv.bundle import parse_bundle
    from laddercodec.decode import decode_rung, decode_rungs, inspect_cells

    assert callable(decode_rung)
    assert callable(decode_rungs)
    assert callable(inspect_cells)
    assert callable(parse_bundle)

    assert "decode_rung" not in laddercodec.__all__
    assert "decode_rungs" not in laddercodec.__all__
    assert "inspect_cells" not in laddercodec.__all__
    assert "parse_bundle" not in laddercodec.__all__


def test_root_imports_are_all_usable() -> None:
    # Use each name imported at the top of the file, so that no import goes unused.
    assert encode
    assert decode
    assert decode_program
    assert read_csv
    assert write_csv
    assert Rung
    assert Program
    assert Project
    assert Contact
    assert CompareContact
    assert Coil
    assert Timer
    assert Counter
    assert Copy
    assert BlockCopy
    assert Fill
    assert Pack
    assert Unpack
    assert Math
    assert Shift
    assert Search
    assert Drum
    assert Call
    assert Return
    assert End
    assert ForLoop
    assert Next
    assert Send
    assert Receive
    assert ModbusAddress
    assert ModbusRtuTarget
    assert ModbusTcpTarget
    assert RawInstruction
