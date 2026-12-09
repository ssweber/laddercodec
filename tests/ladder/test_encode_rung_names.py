"""Tests that each error that ``encode()`` raises for a list of rungs names the rung, from 1."""

from __future__ import annotations

import csv
import pickle
import warnings
from dataclasses import dataclass
from pathlib import Path

import pytest

from laddercodec import Coil, EncodeError, FieldError, Rung, encode, read_csv
from laddercodec.csv import CSV_HEADER
from laddercodec.operands.unchecked import refusals


def _ok() -> Rung:
    return Rung([["-"] * 31], [Coil("Y001")], None)


def _refused(tmp_path: Path) -> Rung:
    """Return a rung that ``read_csv(unchecked=True)`` read with a Copy that holds a refusal.

    The Copy has no blob to write, so ``encode()`` raises the refusal that it holds.
    """
    return _read_unchecked(tmp_path, ["-"] * 31 + ["copy(DS1,C1)"])


def _read_unchecked(tmp_path: Path, cells: list[str]) -> Rung:
    """Return the one rung that ``read_csv(unchecked=True)`` reads from a row of *cells*."""
    path = tmp_path / "refused.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        w.writerow(["R", *cells])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        [rung] = read_csv(path, unchecked=True)
    return rung


def test_field_error_names_the_rung(tmp_path: Path) -> None:
    rung = _refused(tmp_path)
    [held] = refusals(rung.instructions[0])
    before = str(held)
    with pytest.raises(FieldError) as caught:
        encode([_ok(), rung])
    error = caught.value
    assert type(error) is type(held)
    assert str(error) == f"{before} (rung 2)"
    assert (error.field, error.fields, error.reason) == (held.field, held.fields, held.reason)
    assert (error.code, error.click_id, error.obj) == (held.code, held.click_id, held.obj)
    assert error.errors == (error,)
    # message() renders the parts and keeps the rung; short() and detail() leave it out.
    assert error.message({"C1": "Valve"}).endswith("(rung 2)")
    assert "Valve" in error.message({"C1": "Valve"})
    assert error.short() == held.short()
    assert error.detail() == held.detail()
    # The refusal that the Copy holds is not changed, so a second encode names it once.
    assert str(held) == before
    with pytest.raises(FieldError) as again:
        encode([_ok(), rung])
    assert str(again.value) == str(error)


def test_contact_refusal_names_the_rung(tmp_path: Path) -> None:
    """A refusal that a contact holds names the rung, as one in the AF column does."""
    rung = _read_unchecked(tmp_path, ["X1", "DS2", *["-"] * 29, "out(Y001)"])
    [held] = refusals(rung.conditions[0][1])
    with pytest.raises(FieldError) as caught:
        encode([_ok(), rung])
    assert str(caught.value) == f"{held} (rung 2)"
    assert caught.value.code == held.code


def test_named_field_error_pickles(tmp_path: Path) -> None:
    with pytest.raises(FieldError) as caught:
        encode([_ok(), _refused(tmp_path)])
    copy = pickle.loads(pickle.dumps(caught.value))
    assert str(copy) == str(caught.value)
    assert copy.code == caught.value.code


def test_list_of_one_rung_names_rung_1(tmp_path: Path) -> None:
    with pytest.raises(FieldError, match=r"\(rung 1\)$"):
        encode([_refused(tmp_path)])
    two_nops = Rung([["-"] * 31, ["-"] * 31], ["NOP", "NOP"], None)
    with pytest.raises(EncodeError, match="^Rung 1: Only one NOP"):
        encode([two_nops])
    with pytest.raises(EncodeError, match="^The comment of rung 1 is too long"):
        encode([Rung([["-"] * 31], [""], "x" * 1500)])


def test_single_rung_names_no_rung(tmp_path: Path) -> None:
    rung = _refused(tmp_path)
    [held] = refusals(rung.instructions[0])
    with pytest.raises(FieldError) as caught:
        encode(rung)
    assert str(caught.value) == str(held)


def test_unsupported_af_token_names_the_rung() -> None:
    bad = Rung([["-"] * 31], [None], None)  # type: ignore[list-item]
    with pytest.raises(EncodeError, match=r"^Rung 2: Unsupported AF token: None\. "):
        encode([_ok(), bad])


@dataclass(frozen=True)
class _Unwritable(Coil):
    """A Coil whose blob can't be built."""

    def build_blob(self) -> bytes:
        raise EncodeError("can't build this blob")


def test_error_while_writing_cells_names_the_rung() -> None:
    bad = Rung([["-"] * 31], [_Unwritable("Y002")], None)
    with pytest.raises(EncodeError, match=r"^can't build this blob \(rung 3\)$"):
        encode([_ok(), _ok(), bad])
    with pytest.raises(EncodeError, match=r"^can't build this blob \(rung 1\)$"):
        encode([bad])
    with pytest.raises(EncodeError, match=r"^can't build this blob$"):
        encode(bad)
