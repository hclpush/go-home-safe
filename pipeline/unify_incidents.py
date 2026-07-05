#!/usr/bin/env python3
"""WP1: unify v1 (OpenAI-labeled, street-level) and v2 (rule-labeled) incidents
into one provenance-aware store: data/processed/incidents_unified.parquet.

Spec: docs/superpowers/specs/2026-07-05-going-home-womens-safety-design.html §4-5.
- v1 source: data/raw_v1/final_table_v1.csv (cleaned copy from the v1 repo;
  the _archive variant has corrupt geocoding and must never be used).
- v2 source: data/processed/incidents_2024_2026.parquet, with multi-label
  crime_types recomputed in-memory from raw text (labels were never persisted).
Run: .venv/bin/python pipeline/unify_incidents.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from extract_rulebased import classify_crime_types  # noqa: E402
from solar import is_dark, clock_band  # noqa: E402

V1_CSV = ROOT / "data" / "raw_v1" / "final_table_v1.csv"
V2_PARQUET = ROOT / "data" / "processed" / "incidents_2024_2026.parquet"
RAW_DIR = ROOT / "data" / "raw"
STREET_GEOCODES = ROOT / "data" / "processed" / "street_geocodes.json"  # WP0 output
OUT = ROOT / "data" / "processed" / "incidents_unified.parquet"

# Berlin sanity bounds (spec §4) — anything outside is a geocoding error
LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = 52.3, 52.7, 13.0, 13.8

# The lens (spec §5.1). THE single source of truth for category weights —
# changing a weight is a one-line diff reviewed against the golden corridor test.
LENS_WEIGHTS = {
    "homicide": 1.0, "sexual_assault": 1.0, "sexual_harassment": 0.9,
    "robbery": 0.8, "general_assault": 0.7, "weapon_offense": 0.6,
    "hate_crime": 0.6, "verbal_assault": 0.3, "burglary": 0.15,
    "property_crime": 0.15,
    # explicitly 0 — not street-confrontation relevant for this lens:
    "traffic_incident": 0.0, "property_damage": 0.0, "drug_offenses": 0.0,
    "arson_explosive": 0.0, "police_procedural": 0.0, "other": 0.0,
}

# v1 one-hot column -> v2 label (spec §4). Hate subtypes collapse to hate_crime
# but the subtype list is preserved in a metadata column.
V1_DIRECT = ["homicide", "general_assault", "sexual_assault", "sexual_harassment",
             "verbal_assault", "property_crime", "property_damage", "drug_offenses"]
V1_HATE = ["hate_crime-disability", "hate_crime-gender", "hate_crime-gender_identity",
           "hate_crime-religious", "hate_crime-sexual_orientation", "hate_crime-racial/ethnicity"]


def load_v1() -> pd.DataFrame:
    df = pd.read_csv(V1_CSV)
    df["datetime"] = pd.to_datetime(df["datetime"], errors="coerce")
    n0 = len(df)
    df = df.dropna(subset=["datetime", "lat", "lon"])
    df = df[df.lat.between(LAT_MIN, LAT_MAX) & df.lon.between(LON_MIN, LON_MAX)]
    print(f"v1: {len(df)}/{n0} rows kept after datetime + Berlin-bounds filter")

    def onehots(row):
        labels = [c for c in V1_DIRECT if (pd.to_numeric(row.get(c), errors="coerce") or 0) > 0]
        subtypes = [c.split("-", 1)[1] for c in V1_HATE
                    if (pd.to_numeric(row.get(c), errors="coerce") or 0) > 0]
        if subtypes:
            labels.append("hate_crime")
        if (pd.to_numeric(row.get("unclassified"), errors="coerce") or 0) > 0 or not labels:
            labels.append("other")
        return labels, ",".join(subtypes)

    out = pd.DataFrame({
        "incident_id": "v1_" + df["official_case_id"].astype(str),
        "era": "v1", "label_source": "openai", "geo_precision": "street",
        "lat": df["lat"].astype(float), "lon": df["lon"].astype(float),
        "datetime": df["datetime"],
        "source_url": "",
    })
    pairs = [onehots(r) for _, r in df.iterrows()]
    out["crime_types"] = [p[0] for p in pairs]
    out["hate_subtypes"] = [p[1] for p in pairs]
    return out


def load_v2() -> pd.DataFrame:
    df = pd.read_parquet(V2_PARQUET)
    print(f"v2: {len(df)} rows from processed parquet")

    # Index raw reports once: source_id -> (title+subtitle, {number: description})
    raw_index = {}
    for f in RAW_DIR.glob("pressemitteilung.*.json"):
        rep = json.loads(f.read_text())
        head = f"{rep.get('title', '')} {rep.get('subtitle', '')}"
        raw_index[str(rep.get("incident_id", f.stem.split(".")[1]))] = (
            head, {str(i.get("number")): i.get("description", "") for i in rep.get("incidents", [])})

    def labels_for(incident_id, fallback_scalar):
        source_id, _, number = str(incident_id).partition("_")
        head, incidents = raw_index.get(source_id, ("", {}))
        text = f"{head} {incidents.get(number, '')}".strip()
        if not text:
            return [fallback_scalar] if fallback_scalar else ["other"]
        labels, _, _ = classify_crime_types(text)
        return labels

    out = pd.DataFrame({
        "incident_id": df["incident_id"].astype(str),
        "era": "v2", "label_source": "rules",
        # All v2 geocoding is district-centroid level until WP0 re-geocodes it
        "geo_precision": "district",
        "lat": df["lat"].astype(float), "lon": df["lon"].astype(float),
        "datetime": pd.to_datetime(df["datetime"]),
        "source_url": df.get("source_url", pd.Series([""] * len(df))).fillna(""),
    })
    out["crime_types"] = [labels_for(i, s) for i, s in zip(df["incident_id"], df["crime_type"])]
    out["hate_subtypes"] = ""

    # WP0 upgrade: replace district centroids with street-level coordinates
    if STREET_GEOCODES.exists():
        geo = json.loads(STREET_GEOCODES.read_text())
        hits = out.incident_id.map(geo.__contains__)
        out.loc[hits, "lat"] = [geo[i]["lat"] for i in out.incident_id[hits]]
        out.loc[hits, "lon"] = [geo[i]["lon"] for i in out.incident_id[hits]]
        out.loc[hits, "geo_precision"] = "street"
        print(f"v2: WP0 street geocodes applied to {int(hits.sum())} incidents")
    return out


def main():
    parts = [load_v1()]
    if V2_PARQUET.exists():
        parts.append(load_v2())
    else:
        print(f"NOTE: v2 source not found ({V2_PARQUET}) — building from v1 only.\n"
              "      The v2 era (2024–26 scrape) lives in the finding-conan-v2 repo; copy its\n"
              "      data/processed/incidents_2024_2026.parquet and data/raw/ here to include it.")
    uni = pd.concat(parts, ignore_index=True)

    # Time axes (spec §5.2) + lens weight (max over labels, never the sum)
    uni["is_dark"] = [is_dark(t.to_pydatetime()) for t in uni["datetime"]]
    uni["clock_band"] = [clock_band(t.to_pydatetime()) for t in uni["datetime"]]
    uni["lens_weight"] = [max((LENS_WEIGHTS.get(c, 0.0) for c in cts), default=0.0)
                          for cts in uni["crime_types"]]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    uni.to_parquet(OUT, index=False)

    # Verification summary (handoff WP1 gate)
    print(f"\nwrote {OUT} — {len(uni)} incidents")
    print(uni.groupby(["era", "geo_precision"]).size().to_string())
    print(f"dark share: {uni.is_dark.mean():.0%} | clock bands: {uni.clock_band.value_counts().to_dict()}")
    print(f"lens_weight>0: {(uni.lens_weight > 0).sum()} "
          f"(v1 street: {((uni.era == 'v1') & (uni.lens_weight > 0)).sum()})")
    bad = uni[~(uni.lat.between(LAT_MIN, LAT_MAX) & uni.lon.between(LON_MIN, LON_MAX))]
    print(f"out-of-bounds rows in output (must be 0): {len(bad)}")


if __name__ == "__main__":
    main()
