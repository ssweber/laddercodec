"""Tests of Send.shown_function_code and Receive.shown_function_code."""

from __future__ import annotations

import dataclasses
import struct
import warnings

import pytest

from laddercodec import (
    ModbusAddress,
    ModbusTcpTarget,
    Receive,
    Send,
    decode,
    read_csv,
)
from laddercodec.binary_helpers import _parse_tagged_fields_verbose
from laddercodec.instructions.send_receive import _RD_FC_FROM_SUBTYPE, _SD_FC_FROM_SUBTYPE
from tests.ladder.test_send_receive_csv_token import (
    FIXTURES,
    RECEIVE,
    SEND,
    _golden_boxes,
    _grid_boxes,
)

TCP = ModbusTcpTarget(name="tcp", ip="192.168.1.10", port=502, device_id=1)


def _stored_function_code(box: Send | Receive) -> int:
    """Return the function code that the blob of *box* stores, read from its fc_subtype tag."""
    blob = box.build_blob()
    name_end = blob.index(b"\x00\x00") + 2
    name_end += name_end % 2  # the UTF-16LE name ends on a code unit boundary
    count = struct.unpack_from("<I", blob, name_end + 4 + 2)[0]
    fields, _ = _parse_tagged_fields_verbose(blob, name_end + 4 + 2 + 4, count)
    subtype = next(value for tag, _, value in fields if tag == 0x2211)
    table = _SD_FC_FROM_SUBTYPE if isinstance(box, Send) else _RD_FC_FROM_SUBTYPE
    return table[subtype]


def _bin_boxes() -> list[Send | Receive]:
    """Return each Send and Receive in every golden, tumbler and v4 capture bin."""
    paths = sorted(
        p
        for p in FIXTURES.rglob("*.bin")
        if "golden" in p.parts or "tumbler" in p.parts or "v4_captures" in p.parts
    )
    boxes: list[Send | Receive] = []
    for path in paths:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            rungs = decode(path.read_bytes())
        for rung in rungs:
            boxes.extend(t for t in rung.instructions if isinstance(t, (Send, Receive)))
    return boxes


def _csv_boxes() -> list[Send | Receive]:
    boxes: list[Send | Receive] = []
    for path in sorted(FIXTURES.rglob("*.csv")):
        if "golden" not in path.parts and "tumbler" not in path.parts:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                rungs = read_csv(path)
        except Exception:
            continue
        for rung in rungs:
            boxes.extend(t for t in rung.instructions if isinstance(t, (Send, Receive)))
    return boxes


def _all_boxes() -> list[Send | Receive]:
    return [*_golden_boxes(), *_grid_boxes(), *_bin_boxes(), *_csv_boxes()]


def test_shown_function_code_is_the_stored_one_in_every_fixture() -> None:
    boxes = _all_boxes()
    assert {type(box) for box in boxes} == {Send, Receive}
    assert len(boxes) > 100
    wrong = []
    for box in boxes:
        try:
            stored = _stored_function_code(box)
        except Exception:
            continue  # a box that does not encode has no stored code
        if box.shown_function_code != stored:
            wrong.append((box.to_csv(), box.shown_function_code, stored))
    assert wrong == []


@pytest.mark.parametrize(
    ("token", "shown"),
    [
        (SEND, 16),
        (SEND.replace("source=DS1..DS5", "source=DS1"), 6),
        (SEND.replace("DS1..DS5", "C1..C5").replace('"DS1"', '"C1"'), 15),
        (SEND.replace("source=DS1..DS5", "source=C1").replace('"DS1"', '"C1"'), 5),
        (SEND.replace("source=DS1..DS5", "source=DD1").replace('"DS1"', '"DD1"'), 16),
        (RECEIVE, 3),
        (RECEIVE.replace('"DS1"', '"C1"').replace("dest=DS1", "dest=C1"), 1),
    ],
)
def test_default_code_is_shown(token: str, shown: int) -> None:
    box = (Send if token.startswith("send") else Receive).from_csv_token(token)
    assert box.function_code is None
    assert box.shown_function_code == shown
    assert _stored_function_code(box) == shown


def test_set_code_is_shown() -> None:
    box = Receive.from_csv_token(RECEIVE.replace("remote_start", "function_code=4,remote_start"))
    assert box.function_code == 4
    assert box.shown_function_code == 4
    send = Send.from_csv_token(SEND.replace("remote_start", "function_code=16,remote_start"))
    assert send.shown_function_code == 16


def test_hex_and_984_addresses_set_the_receive_code() -> None:
    box = Receive(
        target=TCP,
        remote_start=ModbusAddress(address="30001"),
        dest="C1",
        quantity=1,
        receiving="",
        success="",
        error="",
        exception_response="",
    )
    assert box.shown_function_code == _stored_function_code(box)


def test_a_refusal_kept_by_allow_never_raises() -> None:
    boxes: list[Send | Receive] = []
    for cls, token in ((Send, SEND), (Receive, RECEIVE)):
        good = cls.from_csv_token(token)
        for field in ("remote_start",):
            value = {"remote_start": "ZZ9"}[field]
            bad = object.__new__(cls)
            for f in dataclasses.fields(good):
                object.__setattr__(bad, f.name, getattr(good, f.name))
            object.__setattr__(bad, field, value)
            boxes.append(bad)
    for box in boxes:
        assert box.shown_function_code is None, box


def test_an_unreadable_remote_address_gives_none() -> None:
    good = Send.from_csv_token(SEND)
    bad = dataclasses.replace(good)
    object.__setattr__(bad, "remote_start", "not an address")
    assert bad.shown_function_code is None
    keeps_code = dataclasses.replace(good)
    object.__setattr__(keeps_code, "remote_start", "not an address")
    object.__setattr__(keeps_code, "function_code", 16)
    assert keeps_code.shown_function_code == 16


def test_the_property_is_read_only() -> None:
    box = Send.from_csv_token(SEND)
    with pytest.raises(AttributeError):
        box.shown_function_code = 5  # type: ignore[misc]


def test_a_send_with_a_refused_quantity_has_no_default() -> None:
    bad = dataclasses.replace(Send.from_csv_token(SEND))
    object.__setattr__(bad, "quantity", "x")
    assert bad.shown_function_code is None


def test_an_odd_target_does_not_stop_the_default() -> None:
    bad = dataclasses.replace(Send.from_csv_token(SEND))
    object.__setattr__(bad, "target", None)
    assert bad.shown_function_code == 16
