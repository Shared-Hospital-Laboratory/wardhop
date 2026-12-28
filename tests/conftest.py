from __future__ import annotations

from pathlib import Path

import pytest

from wardhop import find_contacts, load_stays

#: The example extract, which doubles as the test fixture. Its contents are
#: described in README.md; every row exists to exercise one behaviour.
DEMO_XLSX = Path(__file__).resolve().parent.parent / "example" / "demo_stays.xlsx"

#: Census date for the fixture, so the still-admitted patient is censored at a
#: fixed point and the expected durations below never move.
AS_OF = "2026-02-06 09:00"


def key(mrn: str | int) -> str:
    """The patient key the pipeline assigns to a medical record number."""
    return f"mrn:{mrn}"


# Medical record numbers in the example extract, by surname.
MRN = {
    "ANDERSON": 100001, "BROWN": 100002, "CHEN": 100003, "DIAZ": 100004,
    "EVANS": 100005, "FOSTER": 100006, "GARCIA": 100007, "HUSSEIN": 100008,
    "IVANOV": 100009, "JOHNSON": 100010, "KOWALSKI": 100011,
}


@pytest.fixture(scope="session")
def stays():
    return load_stays(DEMO_XLSX, as_of=AS_OF)


@pytest.fixture(scope="session")
def contacts(stays):
    """Contact windows at the default settings: zero buffer."""
    return find_contacts(stays)


@pytest.fixture(scope="session")
def key_of():
    """Map a surname in the example extract to its patient key."""
    return lambda surname: key(MRN[surname])
