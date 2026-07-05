"""Risk-grid lookup and route scoring for Going Home (spec §5.3).

Pure functions over the precomputed risk_grid.parquet — no scoring math happens
in the app beyond aggregation; the grid is the single source of truth.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))
from solar import is_dark, clock_band  # noqa: E402  (shared with the pipeline)

GRID_PATH = ROOT / "data" / "processed" / "risk_grid.parquet"
LAT_STEP, LON_STEP = 0.0025, 0.0041  # must match pipeline/build_risk_grid.py

# Severity order for "worst band wins" aggregation
BAND_ORDER = {"no_data": 0, "calm": 1, "elevated": 2, "high": 3}


def load_grid():
    """Load the grid indexed for fast cell lookup. Returns None if not built yet."""
    if not GRID_PATH.exists():
        return None
    g = pd.read_parquet(GRID_PATH)
    return g.set_index(["axis", "value", "cell_i", "cell_j"]).sort_index()


def axis_value_for(dt_local):
    """Darkness axis value for a naive Berlin datetime — the primary axis."""
    return "dark" if is_dark(dt_local) else "bright"


def cell_for(lat, lon):
    return int(np.floor(lat / LAT_STEP)), int(np.floor(lon / LON_STEP))


def lookup(grid, lat, lon, axis, value):
    """Grid row for the cell containing (lat, lon), or None (= no data)."""
    key = (axis, value, *cell_for(lat, lon))
    try:
        return grid.loc[key]
    except KeyError:
        return None


def split_segments(coords, target_len_m=200.0, max_segments=8):
    """Split a route [(lon,lat)...] into contiguous segments of ~target_len_m."""
    if len(coords) < 2:
        return [coords]
    lons, lats = np.array([c[0] for c in coords]), np.array([c[1] for c in coords])
    step_m = np.sqrt(((np.diff(lats)) * 111_320) ** 2
                     + ((np.diff(lons)) * 111_320 * np.cos(np.radians(52.5))) ** 2)
    total = float(step_m.sum())
    n_seg = int(np.clip(round(total / target_len_m), 1, max_segments))
    bounds = np.searchsorted(np.cumsum(step_m), np.linspace(0, total, n_seg + 1)[1:-1])
    pieces = np.split(np.arange(len(coords)), bounds + 1)
    # overlap by one point so drawn segments connect
    return [[coords[i] for i in np.append(p, min(p[-1] + 1, len(coords) - 1))] for p in pieces if len(p)]


def score_segment(grid, seg_coords, axis, value):
    """Aggregate the cells a segment passes through.

    Returns dict: band (worst data band, else no_data), mean score over data
    cells, and the worst cell's explanation payload for the UI.
    """
    seen, cells = set(), []
    for lon, lat in seg_coords:
        key = cell_for(lat, lon)
        if key in seen:
            continue
        seen.add(key)
        row = lookup(grid, lat, lon, axis, value)
        if row is not None:
            cells.append(row)
    data = [c for c in cells if c.band != "no_data"]
    if not data:
        return {"band": "no_data", "score": 0.0, "n_incidents": 0,
                "top_categories": "", "newest": None}
    worst = max(data, key=lambda c: (BAND_ORDER[c.band], c.score))
    return {
        "band": worst.band,
        "score": float(np.mean([c.score for c in data])),
        "n_incidents": int(sum(c.n_incidents for c in data)),
        "top_categories": worst.top_categories,
        "newest": worst.newest,
    }


def score_route(grid, coords, axis, value):
    """Score all segments; overall rating = worst segment band (spec §5.3)."""
    segments = split_segments(coords)
    results = [dict(score_segment(grid, s, axis, value), coords=s) for s in segments]
    overall = max((r["band"] for r in results), key=lambda b: BAND_ORDER[b])
    return results, overall


def safer_time_hint(grid, coords, current_band_value):
    """One actionable hint: compare this route's mean score across clock bands."""
    means = {}
    for band in ("Day", "Evening", "Night"):
        segs, _ = score_route(grid, coords, "clock", band)
        scored = [s["score"] for s in segs if s["band"] != "no_data"]
        if scored:
            means[band] = float(np.mean(scored))
    if len(means) < 2:
        return None
    calmest = min(means, key=means.get)
    busiest = max(means, key=means.get)
    if means[busiest] <= 0 or calmest == busiest:
        return None
    ratio = means[busiest] / max(means[calmest], 1e-9)
    windows = {"Day": "06:00–18:00", "Evening": "18:00–22:00", "Night": "22:00–06:00"}
    return (f"This route is calmest during **{calmest.lower()}** hours ({windows[calmest]}) — "
            f"{busiest.lower()} levels run ≈{ratio:.1f}× higher on this corridor.")
