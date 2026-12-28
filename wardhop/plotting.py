"""Interactive timeline figures for IPAC investigations."""

from __future__ import annotations

import warnings
from itertools import islice
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from .contacts import DIRECT, contact_windows_long
from .data import (
    ACCESSION,
    ADMIT,
    DISCHARGE,
    GENOME_CLUSTER,
    OPEN_STAY,
    PATIENT_KEY,
    PATIENT_LABEL,
    ROOM,
    SAMPLE_DATE,
    SITE,
    UNIT,
    sample_events,
)

#: Zero-width windows (exact back-to-back turnover) need a little width to be
#: visible. A drawing allowance only; it never enters the contact data.
VISUAL_PAD = pd.Timedelta("2h")

#: Shading every window on a large outbreak makes the figure unreadable.
MAX_SHADED_WINDOWS = 40

WARD = "ward"  # site + unit, the colour dimension

#: Label for a specimen with no genome cluster, i.e. one not sequenced.
UNSEQUENCED = "not sequenced"

_WARD_COLORS = list(px.colors.qualitative.Dark24) + list(px.colors.qualitative.Light24)
#: Genome clusters get their own sequence, so a specimen marker is never the
#: same colour as the ward bar it sits on.
_GENOME_COLORS = list(px.colors.qualitative.Bold)


def _cycle(base: list[str], n: int) -> list[str]:
    """``n`` colours from ``base``, cycling rather than running out."""
    if n <= 0:
        return []
    repeats = (n // len(base)) + 1
    return list(islice((color for _ in range(repeats) for color in base), n))


def palette(n: int) -> list[str]:
    """``n`` distinct-ish ward colours.

    Indexing a fixed 24-colour sequence raises ``IndexError`` on any outbreak
    with more than 24 contact windows, which is when the plot matters most.
    """
    return _cycle(_WARD_COLORS, n)


def _label_order(stays: pd.DataFrame) -> list[str]:
    """Patient labels in order of first admission."""
    return list(stays.groupby(PATIENT_LABEL, sort=False)[ADMIT].min().sort_values().index)


def _add_sample_markers(fig: go.Figure, stays: pd.DataFrame) -> None:
    """Mark specimen collection dates, one marker per specimen.

    Markers are grouped by genome cluster: isolates that sequencing puts
    together get one colour and a star, so a genomic link shows up against the
    ward bars underneath it. Unsequenced specimens stay a black cross.
    """
    samples = sample_events(stays)
    if samples.empty:
        return
    samples = samples.copy()
    samples[GENOME_CLUSTER] = samples[GENOME_CLUSTER].fillna(UNSEQUENCED)
    clusters = sorted(set(samples[GENOME_CLUSTER]) - {UNSEQUENCED})
    colors = dict(zip(clusters, _cycle(_GENOME_COLORS, len(clusters))))

    for cluster in clusters + [UNSEQUENCED]:
        group = samples[samples[GENOME_CLUSTER] == cluster]
        if group.empty:
            continue
        sequenced = cluster != UNSEQUENCED
        fig.add_trace(
            go.Scatter(
                x=group[SAMPLE_DATE],
                y=group[PATIENT_LABEL],
                mode="markers",
                name=f"Genome {cluster}" if sequenced else f"Specimen, {UNSEQUENCED}",
                legendgroup="specimen",
                legendgrouptitle_text="Specimen",
                marker=dict(
                    size=14 if sequenced else 11,
                    symbol="star" if sequenced else "x-thin",
                    color=colors.get(cluster, "black"),
                    line=dict(width=1.5 if sequenced else 2.5, color="black"),
                ),
                customdata=group[[ACCESSION, GENOME_CLUSTER]].fillna("").to_numpy(),
                hovertemplate=(
                    "<b>%{y}</b><br>Specimen %{customdata[0]}<br>"
                    "Genome cluster %{customdata[1]}<br>"
                    "Collected %{x|%Y-%m-%d}<extra></extra>"
                ),
            )
        )


def _finish(fig: go.Figure, frame: pd.DataFrame) -> None:
    """Shared axis, legend and sizing treatment."""
    order = _label_order(frame)
    fig.update_yaxes(categoryorder="array", categoryarray=order, title="Patient",
                     showgrid=True, gridcolor="rgba(0,0,0,0.08)")
    fig.update_xaxes(title="Date", showgrid=True, gridcolor="rgba(0,0,0,0.08)")
    fig.update_layout(
        height=max(420, 36 * len(order) + 200),
        # Traces share a legend group only to get a heading; without this a
        # click would toggle every ward at once instead of the one clicked.
        legend=dict(groupclick="toggleitem"),
        # The group headings label the legend; plotly express otherwise adds
        # the raw column name above them.
        legend_title_text="",
        hovermode="closest",
        plot_bgcolor="white",
        margin=dict(l=10, r=10, t=70, b=10),
    )


def stay_timeline(
    stays: pd.DataFrame,
    contacts: pd.DataFrame | None = None,
    *,
    title: str = "Patient movements by ward and time",
) -> go.Figure:
    """Gantt-style timeline of every stay, one lane per patient.

    Bars are coloured by ward, so transfers stand out, and labelled with the
    room. Direct contact windows are shaded; indirect (turnover) contacts are
    drawn as dashed vertical lines.
    """
    frame = stays.copy()
    frame[WARD] = frame[SITE] + " / " + frame[UNIT]
    frame["stay_days"] = (frame[DISCHARGE] - frame[ADMIT]).dt.total_seconds() / 86400.0
    frame["status"] = frame[OPEN_STAY].map({True: "still admitted", False: "discharged"})
    # A stay recorded with identical in/out times would draw as nothing at all.
    degenerate = frame[DISCHARGE] <= frame[ADMIT]
    frame.loc[degenerate, DISCHARGE] = frame.loc[degenerate, ADMIT] + VISUAL_PAD

    fig = px.timeline(
        frame,
        x_start=ADMIT,
        x_end=DISCHARGE,
        y=PATIENT_LABEL,
        color=WARD,
        text=ROOM,
        opacity=0.85,
        color_discrete_sequence=palette(max(frame[WARD].nunique(), 1)),
        hover_data={SITE: True, UNIT: True, ROOM: True, "stay_days": ":.2f",
                    "status": True, PATIENT_LABEL: False, WARD: False},
        title=title,
    )
    fig.update_traces(textposition="inside", insidetextanchor="middle",
                      textfont_size=10, legendgroup="ward",
                      legendgrouptitle_text="Ward", selector=dict(type="bar"))

    if contacts is not None and not contacts.empty:
        _shade_contacts(fig, contacts)

    _add_sample_markers(fig, stays)
    _finish(fig, frame)
    return fig


def _shade_contacts(fig: go.Figure, contacts: pd.DataFrame) -> None:
    """Shade direct contact windows; mark turnover contacts with a dashed line."""
    windows = contacts.sort_values("overlap_hours", ascending=False)
    if len(windows) > MAX_SHADED_WINDOWS:
        warnings.warn(
            f"{len(windows)} contact windows found; shading the "
            f"{MAX_SHADED_WINDOWS} longest only. The contact table lists them all.",
            stacklevel=3,
        )
        windows = windows.head(MAX_SHADED_WINDOWS)

    for color, (_, window) in zip(palette(len(windows)), windows.iterrows()):
        if window["contact_type"] == DIRECT:
            fig.add_vrect(x0=window["window_start"], x1=window["window_end"],
                          fillcolor=color, opacity=0.13, line_width=0, layer="below")
        else:
            fig.add_vline(x=window["window_start"], line_width=1.5,
                          line_dash="dot", line_color=color)


def contact_timeline(
    contacts: pd.DataFrame,
    stays: pd.DataFrame,
    *,
    title: str = "Contact windows between patients",
) -> go.Figure:
    """Timeline of contact windows only, coloured by patient pair."""
    long = contact_windows_long(contacts)
    if long.empty:
        fig = go.Figure()
        fig.update_layout(
            title=title,
            annotations=[dict(text="No contacts found at the current settings",
                              showarrow=False, xref="paper", yref="paper", x=0.5, y=0.5)],
        )
        return fig

    frame = long.copy()
    # Indirect contacts are instants, not intervals; widen them to be visible.
    instant = frame["window_end"] <= frame["window_start"]
    frame.loc[instant, "window_start"] -= VISUAL_PAD
    frame.loc[instant, "window_end"] += VISUAL_PAD

    fig = px.timeline(
        frame,
        x_start="window_start",
        x_end="window_end",
        y=PATIENT_LABEL,
        color="contact_group",
        opacity=0.8,
        color_discrete_sequence=palette(frame["contact_group"].nunique()),
        hover_data={"location": True, "contact_type": True, "overlap_hours": ":.1f",
                    "gap_hours": ":.1f", PATIENT_LABEL: False},
        title=title,
    )
    fig.update_traces(legendgroup="pair", legendgrouptitle_text="Contact pair",
                      selector=dict(type="bar"))

    involved = stays[stays[PATIENT_KEY].isin(set(long[PATIENT_KEY]))]
    _add_sample_markers(fig, involved)
    _finish(fig, involved)
    return fig


def write_html(fig: go.Figure, path: str | Path) -> Path:
    """Write a figure to a self-contained HTML file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(path, include_plotlyjs="cdn")
    return path
