"""End-to-end runs through the command line interface."""

from __future__ import annotations

import pandas as pd
import pytest

from wardhop.cli import main

from conftest import DEMO_XLSX


def test_writes_every_artefact(tmp_path, capsys):
    prefix = tmp_path / "case"
    assert main(["-i", str(DEMO_XLSX), "-o", str(prefix)]) == 0

    for suffix in ("_timeline.html", "_contacts.html", "_contacts.csv",
                   "_clusters.csv"):
        path = prefix.with_name(prefix.name + suffix)
        assert path.exists() and path.stat().st_size > 0, f"missing {suffix}"

    out = capsys.readouterr().out
    assert "13 stays | 11 patients" in out
    assert "8 direct and 1 indirect contact windows" in out
    assert "Contact clusters" in out


def test_contact_table_matches_expectation(tmp_path):
    prefix = tmp_path / "case"
    main(["-i", str(DEMO_XLSX), "-o", str(prefix)])

    summary = pd.read_csv(prefix.with_name("case_contacts.csv"))
    assert len(summary) == 8
    assert summary["overlap_hours"].max() == pytest.approx(193.0)
    assert set(summary["contact_type"]) == {"direct", "indirect"}

    clusters = pd.read_csv(prefix.with_name("case_clusters.csv"))
    assert len(clusters) == 11
    assert (clusters["cluster_id"] == 1).sum() == 6


def test_buffer_widens_the_search(tmp_path, capsys):
    main(["-i", str(DEMO_XLSX), "-o", str(tmp_path / "tight")])
    tight = capsys.readouterr().out

    main(["-i", str(DEMO_XLSX), "-o", str(tmp_path / "loose"), "--buffer", "12h"])
    loose = capsys.readouterr().out

    # The six-hour turnover between DIAZ and EVANS only appears once the buffer
    # is wide enough to cover it.
    assert "8 direct and 1 indirect" in tight
    assert "8 direct and 2 indirect" in loose


def test_min_overlap_narrows_the_search(tmp_path, capsys):
    main(["-i", str(DEMO_XLSX), "-o", str(tmp_path / "filtered"),
          "--min-overlap", "12h"])
    assert "6 direct and 1 indirect" in capsys.readouterr().out


def test_missing_input_exits_with_an_error(tmp_path, capsys):
    assert main(["-i", str(tmp_path / "nope.xlsx"), "-o", str(tmp_path / "x")]) == 2
    assert "error:" in capsys.readouterr().err
