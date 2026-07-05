#!/usr/bin/env python3
"""WP2: precompute the women's street-safety risk grid (spec §5.3).

Reads data/processed/incidents_unified.parquet (street-precision, lens-relevant
incidents only) and scores ~250 m cells on two independent time axes:
  axis "dark":  values bright / dark   (primary — powers Going Home)
  axis "clock": values Day / Evening / Night (secondary — Map filters, hints)

score(cell, axis, value) = Σ lens_weight · exp(−d/120 m) · 0.5^(age_months/18)
Cells whose kernel mass (score without lens weights) < EPSILON are "no_data" —
an honest state distinct from calm. Bands are percentiles over data cells only.

Output: data/processed/risk_grid.parquet — the dashboard only ever reads this.
Run: .venv/bin/python pipeline/build_risk_grid.py
"""
import math
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "data" / "processed" / "incidents_unified.parquet"
OUT = ROOT / "data" / "processed" / "risk_grid.parquet"

LAT_STEP, LON_STEP = 0.0025, 0.0041          # ~278 m at Berlin's latitude
KERNEL_RADIUS_M, KERNEL_D0_M = 250.0, 120.0  # hard cutoff, exponential scale
HALF_LIFE_MONTHS = 18.0                      # recency discount (spec §5.3)
EPSILON = 0.3                                # evidence gate on kernel mass
M_PER_DEG_LAT = 111_320.0
M_PER_DEG_LON = 111_320.0 * math.cos(math.radians(52.5))

# axis name -> (incident boolean/str column, list of values)
AXES = {"dark": ("is_dark", [False, True]), "clock": ("clock_band", ["Day", "Evening", "Night"])}
DARK_LABEL = {False: "bright", True: "dark"}


def cell_center(i, j):
    return (i + 0.5) * LAT_STEP, (j + 0.5) * LON_STEP


def main():
    uni = pd.read_parquet(UNIFIED)
    inc = uni[(uni.geo_precision == "street") & (uni.lens_weight > 0)].copy()
    ref_date = uni.datetime.max()  # newest incident anywhere = "now" for recency
    age_months = (ref_date - inc.datetime).dt.days / 30.44
    inc["recency"] = 0.5 ** (age_months / HALF_LIFE_MONTHS)
    print(f"street lens-relevant incidents: {len(inc)}, ref date {ref_date.date()}, "
          f"median recency factor {inc.recency.median():.2f}")

    # Candidate cells = every cell within one step of an incident (radius < cell size)
    ii = np.floor(inc.lat / LAT_STEP).astype(int)
    jj = np.floor(inc.lon / LON_STEP).astype(int)
    cells = {(i + di, j + dj) for i, j in zip(ii, jj) for di in (-1, 0, 1) for dj in (-1, 0, 1)}
    print(f"candidate cells: {len(cells)}")

    lat_i = inc.lat.values
    lon_i = inc.lon.values
    w_i = inc.lens_weight.values
    r_i = inc.recency.values

    rows = []
    for (i, j) in cells:
        clat, clon = cell_center(i, j)
        d = np.sqrt(((lat_i - clat) * M_PER_DEG_LAT) ** 2 + ((lon_i - clon) * M_PER_DEG_LON) ** 2)
        near = d < KERNEL_RADIUS_M
        if not near.any():
            continue
        kern_raw = np.exp(-d[near] / KERNEL_D0_M)      # evidence: how much data is near
        kern = kern_raw * r_i[near]                    # signal: discounted by age
        sub = inc.iloc[near.nonzero()[0]]
        for axis, (col, values) in AXES.items():
            colvals = sub[col].values
            for v in values:
                m = colvals == v
                mass = float(kern_raw[m].sum())                  # evidence: weight- and age-free
                score = float((kern[m] * w_i[near][m]).sum())    # lens-weighted signal
                cats = Counter(l for cts in sub.crime_types[m] for l in cts
                               if l not in ("other", "police_procedural"))
                rows.append({
                    "cell_i": i, "cell_j": j, "cell_lat": clat, "cell_lon": clon,
                    "axis": axis, "value": DARK_LABEL.get(v, v),
                    "score": score, "mass": mass,
                    "n_incidents": int(m.sum()),
                    "top_categories": "; ".join(f"{k} ×{n}" for k, n in cats.most_common(3)),
                    "newest": sub.datetime[m].max() if m.any() else pd.NaT,
                })

    grid = pd.DataFrame(rows)
    # Evidence gate + percentile bands per (axis, value), over data cells only
    grid["band"] = "no_data"
    for (axis, value), g in grid.groupby(["axis", "value"]):
        data = g[g.mass >= EPSILON]
        if data.empty:
            continue
        p60, p90 = data.score.quantile(0.6), data.score.quantile(0.9)
        band = np.where(data.score > p90, "high", np.where(data.score > p60, "elevated", "calm"))
        grid.loc[data.index, "band"] = band

    OUT.parent.mkdir(parents=True, exist_ok=True)
    grid.to_parquet(OUT, index=False)
    print(f"\nwrote {OUT} — {len(grid)} cell×axis×value rows")
    print(grid.groupby(["axis", "value"]).band.value_counts().unstack(fill_value=0).to_string())


if __name__ == "__main__":
    main()
