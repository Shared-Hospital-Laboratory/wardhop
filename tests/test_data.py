"""Loading and normalising extracts, including the messy shapes real ones take."""

from __future__ import annotations

import pandas as pd
import pytest

from wardhop import load_stays, normalise_stays, read_table, sample_events
from wardhop.data import SchemaError, map_headers

from conftest import AS_OF, DEMO_XLSX


@pytest.mark.parametrize(
    "header,canonical",
    [
        ("Patient Last Name", "patient_name"),
        ("Last Name", "patient_name"),
        ("MRN", "patient_id"),
        ("Medical Record Number", "patient_id"),
        ("Sample Accession", "accession"),
        ("Accession #", "accession"),
        ("Sample Collection Date", "sample_date"),
        ("Date of Collection", "sample_date"),
        ("Genome Cluster", "genome_cluster"),
        ("WGS Cluster", "genome_cluster"),
        ("SNP Address", "genome_cluster"),
        ("Location, Site", "site"),
        ("Location, Unit (if known)", "unit"),
        ("Ward", "unit"),
        ("Room", "room"),
        ("Room Number", "room"),
        ("In", "admit"),
        ("Admit Date", "admit"),
        ("Out", "discharge"),
        ("Discharge Date", "discharge"),
    ],
)
def test_header_aliases(header, canonical):
    """Extracts come out of different systems with different headers."""
    assert map_headers([header]) == {header: canonical}


def test_example_extract_headers_all_map():
    raw = read_table(DEMO_XLSX)
    assert len(map_headers(raw.columns)) == len(raw.columns) == 10


def test_normalise_produces_expected_shape(stays):
    assert len(stays) == 13
    assert stays["patient_key"].nunique() == 11
    assert stays["admit"].is_monotonic_increasing
    for column in ("patient_key", "patient_label", "location_key", "open_stay",
                   "stay_id"):
        assert column in stays.columns


def test_numeric_rooms_from_excel_become_text(stays):
    """Excel returns room 512 as an integer, and 512.0 next to a blank.

    Plain ``str()`` on those keys one room as two, and string concatenation on
    them raises ``TypeError``.
    """
    assert set(stays["room"]) == {"512", "301", "210", "520", "305"}
    assert all(isinstance(room, str) for room in stays["room"])


def test_location_key_separates_rooms_by_unit(stays):
    rooms_512 = stays[stays["room"] == "512"]
    assert rooms_512["location_key"].nunique() == 2  # 5West and 3East both have a 512


def test_one_lane_per_patient_not_per_specimen(stays):
    """BROWN has three stay rows but is one person on one timeline lane."""
    brown = stays[stays["patient_key"] == "mrn:100002"]
    assert len(brown) == 3
    assert brown["patient_label"].nunique() == 1


def test_open_stay_is_censored_at_the_census_date(stays):
    garcia = stays[stays["patient_key"] == "mrn:100007"]
    assert garcia["open_stay"].all()
    assert garcia["discharge"].iloc[0] == pd.Timestamp(AS_OF)
    assert stays["open_stay"].sum() == 1


def test_specimen_markers_are_deduplicated(stays):
    """One marker per specimen, not one per stay row.

    BROWN's three stay rows carry the same specimen; plotting straight off the
    stay frame stamps the same marker three times.
    """
    samples = sample_events(stays)
    assert len(samples) == 11
    assert samples["patient_key"].nunique() == 11


def test_genome_clusters_travel_with_the_specimen(stays):
    """Sequencing results are what tie a ward contact to a transmission."""
    samples = sample_events(stays).set_index("patient_key")["genome_cluster"]
    assert samples["mrn:100001"] == "MRSA-A"   # ANDERSON, head of the chain
    assert samples["mrn:100003"] == "MRSA-A"   # CHEN, the far end of it
    assert samples["mrn:100005"] == "MRSA-B"   # EVANS shared 512, different genome
    assert samples["mrn:100008"] == "MRSA-C"   # the separate Riverside cluster
    assert samples["mrn:100004"] is None       # DIAZ: isolate never sequenced


def test_genome_cluster_is_optional():
    """Most extracts arrive before sequencing does, or without it at all."""
    raw = pd.DataFrame(
        {
            "MRN": ["900001"],
            "Room": ["401"],
            "In": ["2026-03-01 09:00"],
            "Out": ["2026-03-05 09:00"],
        }
    )
    stays = normalise_stays(raw)
    assert stays["genome_cluster"].isna().all()


def test_csv_round_trip(tmp_path):
    path = tmp_path / "extract.csv"
    read_table(DEMO_XLSX).to_csv(path, index=False)
    assert len(load_stays(path, as_of=AS_OF)) == 13


def test_duplicate_surnames_get_separate_lanes():
    """Two different patients called SMITH must not share a timeline lane."""
    raw = pd.DataFrame(
        {
            "Patient Last Name": ["SMITH", "SMITH"],
            "MRN": ["900001", "900002"],
            "Room": ["401", "402"],
            "Ward": ["4North", "4North"],
            "In": ["2026-03-01 09:00", "2026-03-02 09:00"],
            "Out": ["2026-03-05 09:00", "2026-03-06 09:00"],
        }
    )
    assert normalise_stays(raw)["patient_label"].nunique() == 2


def test_blank_mrns_do_not_merge_patients():
    """A blank cell in an MRN column must not become a shared identity.

    pandas stores a missing string as NaN, which is truthy, so every row with a
    blank MRN keys as ``mrn:nan``: unrelated patients collapse onto one lane and
    their contacts with each other vanish.
    """
    raw = pd.DataFrame(
        {
            "MRN": ["100001", None, None],
            "Patient Last Name": ["ANDERSON", "BROWN", "CHEN"],
            "Room": ["401", "401", "401"],
            "Ward": ["4North"] * 3,
            "In": ["2026-03-01 09:00", "2026-03-02 09:00", "2026-03-03 09:00"],
            "Out": ["2026-03-10 09:00", "2026-03-11 09:00", "2026-03-12 09:00"],
        }
    )
    stays = normalise_stays(raw)
    assert stays["patient_key"].nunique() == 3
    assert list(stays["patient_label"]) == ["ANDERSON [100001]", "BROWN", "CHEN"]


def test_missing_required_column_is_reported_clearly():
    raw = pd.DataFrame({"Patient Last Name": ["X"], "In": ["2026-01-01"]})
    with pytest.raises(SchemaError, match="discharge"):
        normalise_stays(raw)


def test_no_identity_column_is_rejected():
    raw = pd.DataFrame({"Room": ["1"], "In": ["2026-01-01"], "Out": ["2026-01-02"]})
    with pytest.raises(SchemaError, match="tell patients apart"):
        normalise_stays(raw)


def test_discharge_before_admission_is_rejected():
    """A transposed in/out pair would otherwise produce negative overlaps."""
    raw = pd.DataFrame(
        {
            "Patient Last Name": ["X"],
            "Room": ["1"],
            "In": ["2026-01-10"],
            "Out": ["2026-01-02"],
        }
    )
    with pytest.raises(SchemaError, match="precedes admission"):
        normalise_stays(raw)


def test_rows_without_an_admission_date_are_dropped_with_a_warning():
    raw = pd.DataFrame(
        {
            "Patient Last Name": ["X", "Y"],
            "Room": ["1", "1"],
            "In": ["2026-01-01", None],
            "Out": ["2026-01-05", "2026-01-06"],
        }
    )
    with pytest.warns(UserWarning, match="no parseable admission date"):
        assert len(normalise_stays(raw)) == 1


def test_unreadable_suffix_is_rejected(tmp_path):
    path = tmp_path / "extract.parquet"
    path.write_bytes(b"not really a parquet file")
    with pytest.raises(ValueError, match="suffix"):
        load_stays(path)


def test_missing_file_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_stays(tmp_path / "absent.xlsx")
