"""The figures must build, and keep building when the outbreak gets big."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import pytest

from wardhop import find_contacts, normalise_stays
from wardhop.plotting import contact_timeline, palette, stay_timeline, write_html


def _crowded_room(n_patients: int) -> pd.DataFrame:
    """Normalised stays for ``n`` patients overlapping in one room.

    Gives ``n * (n - 1) / 2`` contact windows, for checking behaviour at a
    scale the example extract does not reach.
    """
    return normalise_stays(
        pd.DataFrame(
            {
                "Patient Last Name": [f"PATIENT{n:02d}" for n in range(n_patients)],
                "MRN": [str(900000 + n) for n in range(n_patients)],
                "Ward": ["4North"] * n_patients,
                "Room": ["401"] * n_patients,
                "In": [f"2026-03-{1 + n:02d} 09:00" for n in range(n_patients)],
                "Out": ["2026-04-01 09:00"] * n_patients,
            }
        )
    )


def test_palette_cycles_past_the_builtin_sequences():
    """A fixed 24-colour list raises IndexError exactly when the plot matters.

    The original indexed ``Dark24[ix]`` per contact window, so any outbreak
    with more than 24 windows crashed instead of plotting.
    """
    assert len(palette(200)) == 200
    assert all(isinstance(color, str) for color in palette(200))
    assert palette(0) == []


def test_stay_timeline_builds(stays, contacts):
    fig = stay_timeline(stays, contacts)
    assert isinstance(fig, go.Figure)
    assert any(trace.type == "scatter" for trace in fig.data)


def test_specimen_markers_are_split_by_genome_cluster(stays, contacts):
    """Isolates sequencing groups together must be distinguishable on sight.

    A single black marker trace shows when a specimen was taken but not which
    specimens are the same organism, which is the question the figure exists to
    answer.
    """
    names = {trace.name for trace in stay_timeline(stays, contacts).data}
    assert {"Genome MRSA-A", "Genome MRSA-B", "Genome MRSA-C"} <= names
    assert "Specimen, not sequenced" in names


def test_wards_toggle_independently_of_each_other(stays, contacts):
    """Legend groups exist for the headings; a click must not hide every ward."""
    fig = stay_timeline(stays, contacts)
    assert fig.layout.legend.groupclick == "toggleitem"


def test_stay_timeline_orders_lanes_by_admission(stays, contacts):
    fig = stay_timeline(stays, contacts)
    order = list(fig.layout.yaxis.categoryarray)
    assert order[0] == stays.sort_values("admit")["patient_label"].iloc[0]
    assert set(order) == set(stays["patient_label"])


def test_contact_timeline_builds(stays, contacts):
    fig = contact_timeline(contacts, stays)
    labels: set[str] = set()
    for trace in fig.data:
        if trace.y is not None:
            labels.update(trace.y)
    # Only patients with contacts appear; the decoy and two singletons do not.
    assert len(labels) == 8


def test_contact_timeline_handles_no_contacts(stays):
    """An investigation that finds nothing still has to render something."""
    one = stays.head(1)
    fig = contact_timeline(find_contacts(one), one)
    assert "No contacts found" in fig.layout.annotations[0].text


def test_zero_width_turnover_window_is_padded(stays, contacts):
    """An indirect contact is an instant; it needs width to be visible at all.

    Every bar must have positive width, or the turnover contacts render as
    nothing and quietly disappear from the figure.
    """
    bars = [trace for trace in contact_timeline(contacts, stays).data
            if trace.type == "bar"]
    assert bars
    for trace in bars:
        assert all(width > 0 for width in trace.x)


def test_many_contact_windows_still_plot(tmp_path):
    """45 windows is past the 24 the original could colour."""
    crowded = _crowded_room(10)
    contacts = find_contacts(crowded)
    assert len(contacts) == 45

    with pytest.warns(UserWarning, match="shading the"):
        fig = stay_timeline(crowded, contacts)

    path = write_html(fig, tmp_path / "nested" / "timeline.html")
    assert path.exists() and path.stat().st_size > 1000
