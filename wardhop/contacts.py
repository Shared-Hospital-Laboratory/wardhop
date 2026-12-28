"""Contact detection between patients sharing a room in time.

Two tiers are reported:

``direct``
    The stays genuinely overlap -- both patients were in the room at once.

``indirect``
    The stays do not overlap, but the gap between one patient leaving and the
    next arriving is within ``buffer``. This is the environmental/turnover
    tier, reported with ``overlap_hours == 0`` and the real ``gap_hours``,
    never as fabricated contact time.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .data import ADMIT, DISCHARGE, LOCATION_KEY, PATIENT_KEY, PATIENT_LABEL

DIRECT = "direct"
INDIRECT = "indirect"

CONTACT_COLUMNS = (
    "patient_a", "patient_b", "label_a", "label_b", "site", "unit", "room_a",
    "room_b", "location", "contact_type", "window_start", "window_end",
    "overlap_hours", "overlap_days", "gap_hours", "stay_a", "stay_b",
    "contact_group",
)

_ZERO = pd.Timedelta(0)


@dataclass(frozen=True)
class ContactConfig:
    """Settings for :func:`find_contacts`.

    Attributes
    ----------
    buffer:
        How long after one patient leaves a room an arriving patient still
        counts as an ``indirect`` contact. ``0`` means only exact back-to-back
        turnover qualifies; raise it to match the organism's environmental
        persistence.
    min_overlap:
        Direct overlaps shorter than this are discarded as incidental.
    """

    buffer: pd.Timedelta = _ZERO
    min_overlap: pd.Timedelta = _ZERO

    def __post_init__(self) -> None:
        # Accept "12h" / timedelta / 0 as well as pd.Timedelta.
        object.__setattr__(self, "buffer", pd.Timedelta(self.buffer))
        object.__setattr__(self, "min_overlap", pd.Timedelta(self.min_overlap))
        if self.buffer < _ZERO or self.min_overlap < _ZERO:
            raise ValueError("buffer and min_overlap must not be negative")


def find_contacts(
    stays: pd.DataFrame, config: ContactConfig | None = None
) -> pd.DataFrame:
    """Find every contact window between distinct patients sharing a room.

    One row per contact *window*, so a pair who meet in two rooms, or whose stay
    is split across two ADT rows, yields several rows. Use
    :func:`summarise_contacts` to collapse to one row per pair.
    """
    config = config or ContactConfig()
    records: list[dict[str, object]] = []

    for location, group in stays.groupby(LOCATION_KEY, sort=False):
        ordered = group.sort_values([ADMIT, DISCHARGE], kind="stable")
        # Sweep in admission order, holding only the stays that could still
        # touch the next arrival.
        active: list = []
        for row in ordered.itertuples(index=False):
            cutoff = row.admit - config.buffer
            active = [prior for prior in active if prior.discharge >= cutoff]
            for prior in active:
                # A patient cannot be their own contact, and ADT systems
                # routinely split one admission into consecutive rows.
                if prior.patient_key != row.patient_key:
                    record = _evaluate_pair(prior, row, config, str(location))
                    if record is not None:
                        records.append(record)
            active.append(row)

    contacts = pd.DataFrame(records, columns=list(CONTACT_COLUMNS))
    if contacts.empty:
        return contacts
    return contacts.sort_values(["window_start", "label_a", "label_b"]).reset_index(
        drop=True
    )


def _evaluate_pair(prior, later, config: ContactConfig, location: str):
    """Classify one pair of stays, or return ``None`` if it is not a contact."""
    start = max(prior.admit, later.admit)
    end = min(prior.discharge, later.discharge)
    delta = end - start

    if delta > _ZERO:
        if delta < config.min_overlap:
            return None
        contact_type, overlap, gap = DIRECT, delta, _ZERO
        window_start, window_end = start, end
    else:
        gap = -delta
        if gap > config.buffer:
            return None
        contact_type, overlap = INDIRECT, _ZERO
        # The window is the turnover gap: earlier discharge -> later admission.
        window_start, window_end = end, start

    # Canonical ordering so the same pair always reads the same way.
    first, second = (
        (prior, later) if prior.patient_key <= later.patient_key else (later, prior)
    )
    return {
        "patient_a": first.patient_key,
        "patient_b": second.patient_key,
        "label_a": first.patient_label,
        "label_b": second.patient_label,
        "site": later.site,
        "unit": later.unit,
        "room_a": first.room,
        "room_b": second.room,
        "location": location,
        "contact_type": contact_type,
        "window_start": window_start,
        "window_end": window_end,
        # Reported in hours, not whole days: a six-hour shared bay truncates to
        # zero in day units and vanishes from the investigation.
        "overlap_hours": overlap.total_seconds() / 3600.0,
        "overlap_days": overlap.total_seconds() / 86400.0,
        "gap_hours": gap.total_seconds() / 3600.0,
        "stay_a": first.stay_id,
        "stay_b": second.stay_id,
        "contact_group": (
            f"{first.patient_label} \u2194 {second.patient_label} ({location})"
        ),
    }


SUMMARY_COLUMNS = (
    "patient_a", "patient_b", "label_a", "label_b", "contact_type", "overlap_hours",
    "overlap_days", "gap_hours", "n_windows", "n_locations", "locations",
    "first_contact", "last_contact",
)


def summarise_contacts(contacts: pd.DataFrame) -> pd.DataFrame:
    """Collapse contact windows to one row per patient pair."""
    if contacts.empty:
        return pd.DataFrame(columns=list(SUMMARY_COLUMNS))
    summary = (
        contacts.groupby(["patient_a", "patient_b"], sort=False)
        .agg(
            label_a=("label_a", "first"),
            label_b=("label_b", "first"),
            contact_type=(
                "contact_type",
                lambda values: DIRECT if DIRECT in set(values) else INDIRECT,
            ),
            overlap_hours=("overlap_hours", "sum"),
            gap_hours=("gap_hours", "min"),
            n_windows=("window_start", "size"),
            n_locations=("location", "nunique"),
            locations=("location", lambda values: "; ".join(sorted(set(values)))),
            first_contact=("window_start", "min"),
            last_contact=("window_end", "max"),
        )
        .reset_index()
    )
    summary["overlap_days"] = summary["overlap_hours"] / 24.0
    return (
        summary[list(SUMMARY_COLUMNS)]
        .sort_values("overlap_hours", ascending=False)
        .reset_index(drop=True)
    )


def contact_windows_long(contacts: pd.DataFrame) -> pd.DataFrame:
    """Reshape to two rows per window (one per patient), for plotting."""
    shared = ["window_start", "window_end", "location", "contact_type",
              "overlap_hours", "gap_hours", "contact_group"]
    if contacts.empty:
        return pd.DataFrame(columns=[PATIENT_KEY, PATIENT_LABEL] + shared)
    sides = []
    for key_column, label_column in (("patient_a", "label_a"), ("patient_b", "label_b")):
        side = contacts[[key_column, label_column] + shared].copy()
        side.columns = [PATIENT_KEY, PATIENT_LABEL] + shared
        sides.append(side)
    return (
        pd.concat(sides, ignore_index=True)
        .sort_values(["window_start", PATIENT_LABEL])
        .reset_index(drop=True)
    )


def assign_clusters(stays: pd.DataFrame, contacts: pd.DataFrame) -> pd.DataFrame:
    """Group patients into contact clusters (connected components).

    Transmission chains are transitive: an index case and a third patient can
    belong to one cluster through a shared intermediary without ever having
    been in a room together, which pairwise contacts alone do not show.

    Returns one row per patient with ``cluster_id`` (1 = largest) and
    ``cluster_size``; a patient with no contacts gets a cluster of size 1.
    """
    parent: dict[str, str] = {key: key for key in stays[PATIENT_KEY]}

    def find(item: str) -> str:
        while parent[item] != item:
            parent[item] = parent[parent[item]]  # path halving
            item = parent[item]
        return item

    if not contacts.empty:
        for left, right in zip(contacts["patient_a"], contacts["patient_b"]):
            left_root, right_root = find(left), find(right)
            if left_root != right_root:
                parent[right_root] = left_root

    patients = (
        stays.groupby(PATIENT_KEY, sort=False)
        .agg(patient_label=(PATIENT_LABEL, "first"), first_admit=(ADMIT, "min"))
        .reset_index()
    )
    patients["component"] = patients[PATIENT_KEY].map(find)
    patients["cluster_size"] = patients.groupby("component")[PATIENT_KEY].transform(
        "size"
    )

    # Degree counts distinct contacts, not windows: meeting the same person in
    # two rooms is one contact.
    degree: dict[str, int] = {key: 0 for key in patients[PATIENT_KEY]}
    if not contacts.empty:
        for left, right in (
            contacts[["patient_a", "patient_b"]].drop_duplicates().itertuples(index=False)
        ):
            degree[left] += 1
            degree[right] += 1
    patients["n_contacts"] = patients[PATIENT_KEY].map(degree)

    ranking = (
        patients.groupby("component")
        .agg(size=(PATIENT_KEY, "size"), earliest=("first_admit", "min"))
        .sort_values(["size", "earliest"], ascending=[False, True])
    )
    patients["cluster_id"] = patients["component"].map(
        {component: index for index, component in enumerate(ranking.index, start=1)}
    )
    return (
        patients.drop(columns="component")
        .sort_values(["cluster_id", "first_admit"])
        .reset_index(drop=True)
    )
