"""Contact detection, checked against the known contents of the example
extract. Each test names the real-world failure it guards against.
"""

from __future__ import annotations

import pandas as pd
import pytest

from wardhop import (
    ContactConfig,
    assign_clusters,
    contact_windows_long,
    find_contacts,
    summarise_contacts,
)
from wardhop.contacts import DIRECT, INDIRECT

# What the example extract contains, at the default settings.
EXPECTED_WINDOWS = 9
EXPECTED_PAIRS = [
    # patient a, patient b, type, hours shared
    ("ANDERSON", "BROWN", DIRECT, 141.0),
    ("ANDERSON", "DIAZ", DIRECT, 6.0),
    ("ANDERSON", "EVANS", INDIRECT, 0.0),
    ("BROWN", "CHEN", DIRECT, 193.0),
    ("BROWN", "DIAZ", DIRECT, 6.0),
    ("BROWN", "EVANS", DIRECT, 47.0),
    ("CHEN", "GARCIA", DIRECT, 73.0),
    ("HUSSEIN", "IVANOV", DIRECT, 140.0),
]
EXPECTED_CLUSTERS = [
    {"ANDERSON", "BROWN", "CHEN", "DIAZ", "EVANS", "GARCIA"},
    {"HUSSEIN", "IVANOV"},
    {"FOSTER"},
    {"JOHNSON"},
    {"KOWALSKI"},
]


def _pairs(contacts: pd.DataFrame) -> set[frozenset[str]]:
    return {
        frozenset((a, b))
        for a, b in zip(contacts["patient_a"], contacts["patient_b"])
    }


def _pair_row(summary: pd.DataFrame, left: str, right: str) -> pd.Series:
    wanted = frozenset((left, right))
    matched = summary[
        [frozenset((a, b)) == wanted
         for a, b in zip(summary["patient_a"], summary["patient_b"])]
    ]
    assert len(matched) == 1, f"expected one row for {wanted}, got {len(matched)}"
    return matched.iloc[0]


def test_window_count(contacts):
    assert len(contacts) == EXPECTED_WINDOWS


def test_every_expected_pair_is_found_and_nothing_else(contacts, key_of):
    expected = {frozenset((key_of(a), key_of(b))) for a, b, _, _ in EXPECTED_PAIRS}
    assert _pairs(contacts) == expected


@pytest.mark.parametrize("left,right,contact_type,hours", EXPECTED_PAIRS)
def test_pair_durations(contacts, key_of, left, right, contact_type, hours):
    row = _pair_row(summarise_contacts(contacts), key_of(left), key_of(right))
    assert row["contact_type"] == contact_type
    assert row["overlap_hours"] == pytest.approx(hours)


def test_short_overlap_survives_in_hours(contacts, key_of):
    """A six-hour shared bay must not round away.

    The previous implementation reported overlap as ``Timedelta.days``, so this
    contact was recorded as 0 and read as nothing.
    """
    row = _pair_row(summarise_contacts(contacts), key_of("ANDERSON"), key_of("DIAZ"))
    assert row["overlap_hours"] == pytest.approx(6.0)
    assert row["overlap_days"] == pytest.approx(0.25)


def test_back_to_back_turnover_is_indirect_not_invented_overlap(contacts, key_of):
    """EVANS takes the bed the minute ANDERSON leaves.

    An exposure worth showing, but not shared time: it must be reported as
    indirect with zero overlap, not as a fabricated two-hour stay.
    """
    row = _pair_row(summarise_contacts(contacts), key_of("ANDERSON"), key_of("EVANS"))
    assert row["contact_type"] == INDIRECT
    assert row["overlap_hours"] == 0.0
    assert row["gap_hours"] == 0.0


def test_same_room_number_on_another_unit_is_not_contact(contacts, key_of):
    """FOSTER is in room 512 on 3East while others are in 512 on 5West.

    Grouping on room number alone invents four contacts here.
    """
    involved = set(contacts["patient_a"]) | set(contacts["patient_b"])
    assert key_of("FOSTER") not in involved


def test_split_admission_rows_do_not_contact_themselves(contacts, key_of):
    """BROWN's 3East stay is two ADT rows with no gap between them."""
    brown = key_of("BROWN")
    assert contacts[
        (contacts["patient_a"] == brown) & (contacts["patient_b"] == brown)
    ].empty


def test_split_admission_totals_both_windows(contacts, key_of):
    """The pair total is the sum of both windows: 47 h + 146 h."""
    pair = frozenset((key_of("BROWN"), key_of("CHEN")))
    windows = contacts[
        [frozenset((a, b)) == pair
         for a, b in zip(contacts["patient_a"], contacts["patient_b"])]
    ]
    assert len(windows) == 2
    assert sorted(windows["overlap_hours"]) == pytest.approx([47.0, 146.0])


def test_open_stay_is_censored_not_dropped(contacts, stays, key_of):
    """GARCIA has a blank discharge and is still admitted.

    A blank compares as NaT, so an unguarded comparison loses the live contact
    with CHEN -- the one most likely to still matter.
    """
    garcia = key_of("GARCIA")
    assert stays.loc[stays["patient_key"] == garcia, "open_stay"].all()
    row = _pair_row(summarise_contacts(contacts), garcia, key_of("CHEN"))
    assert row["overlap_hours"] == pytest.approx(73.0)


def test_clusters_match_expectation(stays, contacts, key_of):
    clusters = assign_clusters(stays, contacts)
    grouped: dict[int, set[str]] = {}
    for row in clusters.itertuples():
        grouped.setdefault(row.cluster_id, set()).add(row.patient_key)

    expected = {
        frozenset(key_of(surname) for surname in group) for group in EXPECTED_CLUSTERS
    }
    assert {frozenset(group) for group in grouped.values()} == expected


def test_largest_cluster_is_first_and_spans_two_wards(stays, contacts, key_of):
    """ANDERSON and CHEN never shared a room; only the chain links them."""
    clusters = assign_clusters(stays, contacts)
    first = clusters[clusters["cluster_id"] == 1]
    assert len(first) == 6
    assert {key_of("ANDERSON"), key_of("CHEN")} <= set(first["patient_key"])
    assert frozenset((key_of("ANDERSON"), key_of("CHEN"))) not in _pairs(contacts)


def test_buffer_admits_near_miss_turnover(stays, key_of):
    """DIAZ leaves 512 six hours before EVANS arrives.

    Not a contact at a zero buffer; an environmental one once the buffer covers
    the organism's persistence.
    """
    pair = frozenset((key_of("DIAZ"), key_of("EVANS")))
    assert pair not in _pairs(find_contacts(stays))

    widened = find_contacts(stays, ContactConfig(buffer="12h"))
    assert pair in _pairs(widened)
    row = _pair_row(summarise_contacts(widened), *pair)
    assert row["contact_type"] == INDIRECT
    assert row["gap_hours"] == pytest.approx(6.0)


def test_min_overlap_filters_incidental_contact(stays, key_of):
    filtered = find_contacts(stays, ContactConfig(min_overlap="12h"))
    assert frozenset((key_of("ANDERSON"), key_of("DIAZ"))) not in _pairs(filtered)
    assert frozenset((key_of("ANDERSON"), key_of("BROWN"))) in _pairs(filtered)


def test_contact_windows_long_has_two_rows_per_window(contacts):
    long = contact_windows_long(contacts)
    assert len(long) == 2 * len(contacts)
    assert {"patient_key", "patient_label", "window_start"} <= set(long.columns)


def test_no_contacts_does_not_break_downstream(stays, key_of):
    alone = stays[stays["patient_key"] == key_of("FOSTER")]
    empty = find_contacts(alone)
    assert empty.empty
    assert summarise_contacts(empty).empty
    assert contact_windows_long(empty).empty

    clusters = assign_clusters(alone, empty)
    assert len(clusters) == 1
    assert clusters.iloc[0]["cluster_size"] == 1


def test_config_rejects_negative_durations():
    with pytest.raises(ValueError, match="must not be negative"):
        ContactConfig(buffer=pd.Timedelta("-1h"))


def test_config_accepts_friendly_durations():
    config = ContactConfig(buffer="12h", min_overlap="30min")
    assert config.buffer == pd.Timedelta(hours=12)
    assert config.min_overlap == pd.Timedelta(minutes=30)
