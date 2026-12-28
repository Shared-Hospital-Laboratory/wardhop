"""Reading and normalising ward-stay (ADT) extracts.

Extracts arrive with whatever headers the source system produced, so headers
are matched against a table of aliases and renamed to the canonical names used
everywhere else.
"""

from __future__ import annotations

import re
import warnings
from pathlib import Path

import pandas as pd

# Canonical source columns.
PATIENT_ID = "patient_id"
PATIENT_NAME = "patient_name"
ACCESSION = "accession"
SAMPLE_DATE = "sample_date"
GENOME_CLUSTER = "genome_cluster"
SITE = "site"
UNIT = "unit"
ROOM = "room"
ADMIT = "admit"
DISCHARGE = "discharge"

# Derived columns added by normalise_stays.
PATIENT_KEY = "patient_key"      # stable identity used for contact logic
PATIENT_LABEL = "patient_label"  # display string used on plot axes
LOCATION_KEY = "location_key"    # site | unit | room, never room alone
OPEN_STAY = "open_stay"          # True where discharge was blank and censored
STAY_ID = "stay_id"

UNKNOWN = "?"  # placeholder for a blank site or unit

#: Accepted source headers per canonical column, matched case- and
#: punctuation-insensitively (see :func:`canon`).
ALIASES: dict[str, tuple[str, ...]] = {
    PATIENT_ID: ("patient_id", "mrn", "patient mrn", "patient id",
                 "medical record number", "chart number"),
    PATIENT_NAME: ("patient_name", "patient last name", "last name", "surname",
                   "patient name"),
    ACCESSION: ("accession", "sample accession", "accession #", "accession number",
                "specimen id", "isolate id"),
    SAMPLE_DATE: ("sample_date", "sample collection date", "date of collection",
                  "collection date", "sample date"),
    GENOME_CLUSTER: ("genome_cluster", "genome cluster", "genomic cluster",
                     "wgs cluster", "sequencing cluster", "snp cluster",
                     "snp address", "sequence cluster", "cluster code"),
    SITE: ("site", "location site", "facility", "hospital"),
    UNIT: ("unit", "ward", "location unit", "location unit if known",
           "nursing unit"),
    ROOM: ("room", "room number", "bed", "room bed"),
    ADMIT: ("admit", "in", "room in", "admission", "admit date", "date in", "from"),
    DISCHARGE: ("discharge", "out", "room out", "discharge date", "date out", "to"),
}

DATETIME_COLUMNS = (SAMPLE_DATE, ADMIT, DISCHARGE)
REQUIRED_COLUMNS = (ROOM, ADMIT, DISCHARGE)
IDENTITY_COLUMNS = (PATIENT_ID, PATIENT_NAME, ACCESSION)
OPTIONAL_COLUMNS = (PATIENT_ID, PATIENT_NAME, ACCESSION, SAMPLE_DATE,
                    GENOME_CLUSTER, SITE, UNIT)

READABLE_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".csv", ".tsv"}


class SchemaError(ValueError):
    """Raised when an extract cannot be mapped onto the canonical schema."""


def canon(header: object) -> str:
    """Normalise a header for alias matching.

    ``"Location, Unit (if known)"`` and ``"location unit if known"`` both
    reduce to the same thing.
    """
    text = re.sub(r"[^a-z0-9]+", " ", str(header).strip().lower())
    return re.sub(r"\s+", " ", text).strip()


_ALIAS_INDEX = {
    canon(variant): canonical
    for canonical, variants in ALIASES.items()
    for variant in variants
}


def map_headers(headers: object) -> dict[str, str]:
    """Map recognised source headers to canonical names; first match wins."""
    mapping: dict[str, str] = {}
    for header in headers:
        canonical = _ALIAS_INDEX.get(canon(header))
        if canonical is not None and canonical not in mapping.values():
            mapping[header] = canonical
    return mapping


def _as_text(value: object) -> str | None:
    """Render a cell as tidy text, collapsing Excel's float-ified integers.

    Room ``512`` comes back from Excel as ``512``, or as ``512.0`` when the
    column contains a blank; plain ``str()`` would key those as two rooms.
    """
    try:
        if value is None or pd.isna(value):
            return None
    except (TypeError, ValueError):  # non-scalar; fall through to str()
        pass
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip() or None


def read_table(path: str | Path, sheet: str | int | None = None) -> pd.DataFrame:
    """Read an Excel or delimited extract into a raw DataFrame."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist")
    suffix = path.suffix.lower()
    if suffix not in READABLE_SUFFIXES:
        raise ValueError(
            f"{path} has suffix {suffix!r}; expected one of "
            f"{', '.join(sorted(READABLE_SUFFIXES))}"
        )
    if suffix in {".csv", ".tsv"}:
        return pd.read_csv(path, sep="\t" if suffix == ".tsv" else ",")
    return pd.read_excel(path, sheet_name=0 if sheet is None else sheet)


def normalise_stays(
    raw: pd.DataFrame, *, as_of: pd.Timestamp | str | None = None
) -> pd.DataFrame:
    """Map an extract onto the canonical schema and derive working columns.

    ``as_of`` is the census date used to close off stays with a blank discharge
    (patients still admitted); it defaults to the latest date in the data.
    """
    df = raw.rename(columns=map_headers(raw.columns)).copy()

    missing = [column for column in REQUIRED_COLUMNS if column not in df.columns]
    if missing:
        raise SchemaError(
            f"Extract is missing required field(s): {', '.join(missing)}. "
            f"Columns found: {', '.join(str(c) for c in raw.columns)}"
        )
    if not any(column in df.columns for column in IDENTITY_COLUMNS):
        raise SchemaError(
            f"Extract needs at least one of {', '.join(IDENTITY_COLUMNS)} to tell "
            f"patients apart. Columns found: {', '.join(str(c) for c in raw.columns)}"
        )

    for column in OPTIONAL_COLUMNS:
        if column not in df.columns:
            df[column] = pd.NA
    for column in DATETIME_COLUMNS:
        df[column] = pd.to_datetime(df[column], errors="coerce")

    unplaceable = df[ADMIT].isna()
    if unplaceable.any():
        warnings.warn(
            f"Dropping {int(unplaceable.sum())} row(s) with no parseable admission "
            "date; they cannot be placed on a timeline.",
            stacklevel=2,
        )
        df = df.loc[~unplaceable].copy()
    if df.empty:
        raise SchemaError("No rows with a usable admission date.")

    for column in (SITE, UNIT, ROOM):
        df[column] = df[column].map(_as_text).fillna(UNKNOWN)
    for column in (PATIENT_ID, PATIENT_NAME, ACCESSION, GENOME_CLUSTER):
        # Blank text fields must end up as None, not NaN. pandas stores a
        # missing string as NaN, which is *truthy*, so an extract with an MRN
        # column that is blank on some rows keys every one of those rows as
        # "mrn:nan" -- silently merging unrelated patients into one timeline
        # lane. Identity is the one thing that cannot be allowed to guess.
        df[column] = df[column].map(_as_text).astype(object)
        df.loc[df[column].isna(), column] = None

    # Room alone is not a location: the same room number recurs on every unit of
    # every site, and grouping on it invents contacts between patients who were
    # never in the same place.
    df[LOCATION_KEY] = df[SITE] + " | " + df[UNIT] + " | " + df[ROOM]
    df[PATIENT_KEY] = df.apply(_patient_key, axis=1)

    # Close off patients who are still admitted rather than dropping them: a
    # blank discharge compares as NaT and would silently lose live contacts.
    census = _resolve_as_of(df, as_of)
    df[OPEN_STAY] = df[DISCHARGE].isna()
    df.loc[df[OPEN_STAY], DISCHARGE] = df.loc[df[OPEN_STAY], ADMIT].clip(lower=census)

    inverted = df[DISCHARGE] < df[ADMIT]
    if inverted.any():
        offenders = df.loc[inverted, [PATIENT_KEY, ROOM, ADMIT, DISCHARGE]]
        raise SchemaError(
            f"Discharge precedes admission on {int(inverted.sum())} row(s):\n"
            f"{offenders.to_string(index=False)}"
        )

    df = df.sort_values([ADMIT, DISCHARGE, PATIENT_KEY], kind="stable").reset_index(
        drop=True
    )
    df[STAY_ID] = [f"S{index:04d}" for index in range(len(df))]
    df[PATIENT_LABEL] = df[PATIENT_KEY].map(_labels(df))
    return df


def _patient_key(row: pd.Series) -> str:
    """Stable identity, preferring the medical record number.

    Identity is deliberately separate from the display label: a patient with two
    specimens is one person on one timeline lane, not two.
    """
    if row[PATIENT_ID]:
        return f"mrn:{row[PATIENT_ID]}"
    if row[PATIENT_NAME] and row[ACCESSION]:
        return f"name:{row[PATIENT_NAME].casefold()}|{row[ACCESSION]}"
    if row[PATIENT_NAME]:
        return f"name:{row[PATIENT_NAME].casefold()}"
    return f"accession:{row[ACCESSION]}"


def _resolve_as_of(df: pd.DataFrame, as_of: pd.Timestamp | str | None) -> pd.Timestamp:
    if as_of is not None:
        return pd.Timestamp(as_of)
    candidates = [df[c].max() for c in DATETIME_COLUMNS if df[c].notna().any()]
    return max(candidates) if candidates else pd.Timestamp.now()


def _labels(df: pd.DataFrame) -> dict[str, str]:
    """One display label per patient."""
    labels: dict[str, str] = {}
    for row in df.drop_duplicates(subset=PATIENT_KEY).itertuples(index=False):
        name, identifier = row.patient_name, row.patient_id
        if name and identifier:
            label = f"{name} [{identifier}]"
        elif name and row.accession:
            label = f"{name} ({row.accession})"
        else:
            label = str(name or identifier or row.accession)
        labels[row.patient_key] = label
    return labels


def load_stays(
    path: str | Path,
    *,
    sheet: str | int | None = None,
    as_of: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    """Read and normalise a ward-stay extract in one step."""
    return normalise_stays(read_table(path, sheet), as_of=as_of)


def sample_events(stays: pd.DataFrame) -> pd.DataFrame:
    """One row per specimen, for plotting collection markers.

    Specimen columns repeat on every stay row for a patient, so plotting
    straight off ``stays`` stamps the same marker once per stay. The genome
    cluster travels with the specimen; it is ``None`` where the isolate was not
    sequenced.
    """
    columns = [PATIENT_KEY, PATIENT_LABEL, ACCESSION, SAMPLE_DATE, GENOME_CLUSTER]
    samples = stays.loc[stays[SAMPLE_DATE].notna(), columns]
    return samples.drop_duplicates().sort_values(SAMPLE_DATE).reset_index(drop=True)
