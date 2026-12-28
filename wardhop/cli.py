"""Command line interface: ``wardhop -i extract.xlsx -o prefix``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from .contacts import (
    DIRECT,
    ContactConfig,
    assign_clusters,
    find_contacts,
    summarise_contacts,
)
from .data import PATIENT_KEY, SchemaError, load_stays
from .plotting import contact_timeline, stay_timeline, write_html


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wardhop",
        description="Visualise patient movements across wards and time for IPAC "
                    "investigations.",
    )
    parser.add_argument(
        "-i", "--input", dest="input_data", required=True,
        help="Line list of ward stays (.xlsx, .xls, .csv or .tsv).",
    )
    parser.add_argument(
        "-o", "--output", default="plot",
        help="Output path prefix; files get _timeline.html, _contacts.csv etc. "
             "(default: plot)",
    )
    parser.add_argument("--sheet", default=None, help="Worksheet name or index.")
    parser.add_argument(
        "--buffer", default="0h",
        help="How long after a patient leaves a room an arriving patient still "
             "counts as an indirect (environmental) contact, e.g. 12h, 2d. "
             "Default 0h: exact back-to-back turnover only.",
    )
    parser.add_argument(
        "--min-overlap", default="0h",
        help="Discard direct overlaps shorter than this, e.g. 1h (default: 0h).",
    )
    return parser


def _report(stays: pd.DataFrame, contacts: pd.DataFrame, clusters: pd.DataFrame) -> None:
    """Print the investigator-facing summary."""
    direct = int((contacts["contact_type"] == DIRECT).sum()) if not contacts.empty else 0
    print(
        f"\n{len(stays)} stays | {stays[PATIENT_KEY].nunique()} patients | "
        f"{direct} direct and {len(contacts) - direct} indirect contact windows"
    )

    summary = summarise_contacts(contacts)
    print("\nContacts by pair (hours shared, longest first)")
    if summary.empty:
        print("  none at these settings")
    else:
        print(
            summary[["label_a", "label_b", "contact_type", "overlap_hours",
                     "n_windows", "locations", "first_contact"]].to_string(index=False)
        )

    multi = clusters[clusters["cluster_size"] > 1]
    print("\nContact clusters (transitive; patients linked through shared contacts)")
    if multi.empty:
        print("  no cluster larger than one patient")
    else:
        print(
            multi[["cluster_id", "cluster_size", "patient_label", "n_contacts",
                   "first_admit"]].to_string(index=False)
        )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    sheet: str | int | None = args.sheet
    if isinstance(sheet, str) and sheet.isdigit():
        sheet = int(sheet)

    try:
        stays = load_stays(args.input_data, sheet=sheet)
        config = ContactConfig(
            buffer=pd.Timedelta(args.buffer),
            min_overlap=pd.Timedelta(args.min_overlap),
        )
    except (SchemaError, FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    contacts = find_contacts(stays, config)
    clusters = assign_clusters(stays, contacts)
    _report(stays, contacts, clusters)

    prefix = Path(args.output)
    prefix.parent.mkdir(parents=True, exist_ok=True)

    def at(suffix: str) -> Path:
        return prefix.with_name(prefix.name + suffix)

    written = [
        write_html(stay_timeline(stays, contacts), at("_timeline.html")),
        write_html(contact_timeline(contacts, stays), at("_contacts.html")),
    ]
    summarise_contacts(contacts).to_csv(at("_contacts.csv"), index=False)
    clusters.to_csv(at("_clusters.csv"), index=False)
    written += [at("_contacts.csv"), at("_clusters.csv")]

    print("\nWritten:")
    for path in written:
        print(f"  {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
