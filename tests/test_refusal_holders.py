"""``refusals()`` sees every dataclass field of an instruction.

``refusals()`` returns an empty tuple at once when neither the instruction nor any
dataclass in its ``__dict__`` holds a refusal.  Otherwise it walks the instruction's
dataclass fields.  The two agree only if every dataclass field is stored in ``__dict__``,
so the first test fails if a class of laddercodec keeps a field in ``__slots__``.
``tests/test_instruction_allow.py`` checks the refusals of a Modbus target in a Send or
Receive.
"""

from __future__ import annotations

import dataclasses
import importlib
import pkgutil

import laddercodec
from laddercodec import Contact
from laddercodec.operands.unchecked import refusals


def _dataclasses() -> list[type]:
    found = []
    for info in pkgutil.walk_packages(laddercodec.__path__, "laddercodec."):
        module = importlib.import_module(info.name)
        for value in vars(module).values():
            if (
                isinstance(value, type)
                and dataclasses.is_dataclass(value)
                and value.__module__.startswith("laddercodec")
            ):
                found.append(value)
    return found


def test_no_dataclass_field_is_in_slots() -> None:
    classes = _dataclasses()
    assert len(classes) > 50  # the walk found the instruction classes
    slotted = [
        f"{cls.__qualname__}.{f.name}"
        for cls in classes
        for f in dataclasses.fields(cls)
        if any(f.name in getattr(base, "__slots__", ()) for base in cls.__mro__)
    ]
    assert slotted == []


def test_no_refusals() -> None:
    assert refusals(Contact("X001")) == ()
    assert refusals("-") == ()
