"""Tests for the Going Home feature (spec §9).

Run: .venv/bin/python -m pytest tests/ -q
Data-dependent tests use the tracked parquets/CSVs — the dataset is frozen, so
exact counts are stable. No network: the OSRM route is a cached fixture.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "app"))

from solar import is_dark, clock_band, solar_elevation_deg  # noqa: E402
from lib import risk  # noqa: E402
from lib.routing import parse_photon  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "route_kotti_wrangel.json"


# ---------- darkness axis (spec §5.2) ----------

@pytest.mark.parametrize("dt,expected", [
    (datetime(2026, 12, 21, 17, 0), True),    # winter evening commute: dark
    (datetime(2026, 6, 21, 17, 0), False),    # summer 17:00: bright
    (datetime(2026, 6, 21, 23, 30), True),    # summer late night: dark
    (datetime(2026, 12, 21, 8, 30), False),   # winter morning after civil dawn
    (datetime(2026, 3, 20, 13, 0), False),    # equinox midday
    (datetime(2026, 3, 20, 3, 0), True),      # equinox night
])
def test_is_dark(dt, expected):
    assert is_dark(dt) is expected


def test_solar_elevation_sane():
    # Midsummer noon in Berlin: ~60°; midwinter noon: ~14°
    assert 55 < solar_elevation_deg(datetime(2026, 6, 21, 13, 0)) < 65
    assert 10 < solar_elevation_deg(datetime(2026, 12, 21, 12, 0)) < 18


def test_clock_bands():
    assert clock_band(datetime(2026, 1, 1, 6, 0)) == "Day"
    assert clock_band(datetime(2026, 1, 1, 17, 59)) == "Day"
    assert clock_band(datetime(2026, 1, 1, 18, 0)) == "Evening"
    assert clock_band(datetime(2026, 1, 1, 21, 59)) == "Evening"
    assert clock_band(datetime(2026, 1, 1, 22, 0)) == "Night"
    assert clock_band(datetime(2026, 1, 1, 5, 59)) == "Night"


# ---------- taxonomy mapping (spec §4) ----------

def test_v1_label_mapping_counts():
    """Label counts must equal rows-with-flag in the frozen v1 CSV (not one-hot sums,
    which double-count multi-incident cells — verified 2026-07-05)."""
    uni = pd.read_parquet(ROOT / "data" / "processed" / "incidents_unified.parquet")
    v1 = uni[uni.era == "v1"]
    counts = {}
    for cts in v1.crime_types:
        for label in cts:
            counts[label] = counts.get(label, 0) + 1
    assert counts["general_assault"] == 636
    assert counts["homicide"] == 77
    assert counts["hate_crime"] == 96
    assert counts["property_damage"] == 766
    # 'other' is exclusive-ish here: every v1 row has at least one label
    assert all(len(c) > 0 for c in v1.crime_types)


def test_unified_provenance_and_bounds():
    uni = pd.read_parquet(ROOT / "data" / "processed" / "incidents_unified.parquet")
    assert set(uni.era.unique()) == {"v1", "v2"}
    assert set(uni.geo_precision.unique()) <= {"street", "district"}
    assert uni.lat.between(52.3, 52.7).all() and uni.lon.between(13.0, 13.8).all()
    # v1 is always street-level; lens weight never exceeds the max category weight
    assert (uni[uni.era == "v1"].geo_precision == "street").all()
    assert uni.lens_weight.max() <= 1.0


# ---------- grid properties (spec §5.3) ----------

def test_grid_bands_and_evidence_gate():
    grid = pd.read_parquet(ROOT / "data" / "processed" / "risk_grid.parquet")
    assert set(grid.band.unique()) <= {"calm", "elevated", "high", "no_data"}
    banded = grid[grid.band != "no_data"]
    # the evidence gate: every banded cell clears the kernel-mass threshold
    assert (banded.mass >= 0.3).all()
    assert (grid.score >= 0).all()
    # both axes present with all their values
    assert set(grid[grid.axis == "dark"].value.unique()) == {"bright", "dark"}
    assert set(grid[grid.axis == "clock"].value.unique()) == {"Day", "Evening", "Night"}
    # high band is rare by construction (>p90 of data cells)
    for (_, _), g in banded.groupby(["axis", "value"]):
        assert (g.band == "high").mean() < 0.2


# ---------- golden corridor (spec §9) ----------

def test_golden_corridor_differentiates():
    """Kotti→Wrangelstraße must stay *differentiated* — a flattening bug (e.g. a
    broken kernel scoring everything uniformly) must fail this. Which quarter is
    hottest legitimately shifts with data refreshes (after WP0, the Skalitzer
    stretch overtook the Görli end), so we assert spread, not a fixed ordering."""
    coords = [tuple(c) for c in json.load(open(FIXTURE))["routes"][0]["geometry"]["coordinates"]]
    grid = risk.load_grid()
    assert grid is not None, "run pipeline/build_risk_grid.py first"

    quarters = np.array_split(coords, 4)
    means = []
    for q in quarters:
        segs, _ = risk.score_route(grid, [tuple(c) for c in q], "dark", "dark")
        scored = [s["score"] for s in segs if s["band"] != "no_data"]
        means.append(np.mean(scored) if scored else 0.0)
    assert max(means) > 2 * min(means), f"corridor no longer differentiates: {means}"
    segs, _ = risk.score_route(grid, coords, "dark", "dark")
    assert len({s["band"] for s in segs}) >= 2, "route shows a single uniform band"

    # overall rating comes from the worst segment
    segs, overall = risk.score_route(grid, coords, "dark", "dark")
    assert overall == max((s["band"] for s in segs), key=lambda b: risk.BAND_ORDER[b])


def test_split_segments_contiguous():
    coords = [tuple(c) for c in json.load(open(FIXTURE))["routes"][0]["geometry"]["coordinates"]]
    segs = risk.split_segments(coords)
    assert 1 <= len(segs) <= 8
    # consecutive segments share their boundary point so the drawn line connects
    for a, b in zip(segs, segs[1:]):
        assert a[-1] == b[0]


# ---------- autocomplete parsing (offline — no Photon calls) ----------

def test_parse_photon_filters_and_labels():
    data = {"features": [
        {"properties": {"name": "Wrangelstraße", "district": "Kreuzberg"},
         "geometry": {"coordinates": [13.435, 52.500]}},
        {"properties": {"street": "Wrangelstraße", "housenumber": "20",
                        "district": "Kreuzberg"},
         "geometry": {"coordinates": [13.436, 52.499]}},
        # duplicate label: must be deduped
        {"properties": {"name": "Wrangelstraße", "district": "Kreuzberg"},
         "geometry": {"coordinates": [13.437, 52.501]}},
        # Hamburg — outside Berlin bounds: must be dropped
        {"properties": {"name": "Wrangelstraße", "city": "Hamburg"},
         "geometry": {"coordinates": [9.96, 53.56]}},
        # no usable name: must be dropped
        {"properties": {"district": "Mitte"},
         "geometry": {"coordinates": [13.40, 52.52]}},
    ]}
    out = parse_photon(data)
    assert [label for label, _ in out] == [
        "Wrangelstraße, Kreuzberg", "Wrangelstraße 20, Kreuzberg"]
    # the value carries coordinates so a picked suggestion needs no geocoding
    label, (lat, lon, vlabel) = out[1]
    assert (lat, lon) == (52.499, 13.436) and vlabel == label
    assert parse_photon({}) == []


def test_single_point_route():
    grid = risk.load_grid()
    segs, overall = risk.score_route(grid, [(13.4132, 52.5219)], "dark", "dark")
    assert len(segs) == 1
    assert overall in {"calm", "elevated", "high", "no_data"}
