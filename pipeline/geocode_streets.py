#!/usr/bin/env python3
"""WP0: upgrade v2 incidents from district-centroid to street-level geocoding.

Spec §6 "WP0". For every raw incident whose narrative names a street/platz/
U-/S-Bahnhof (~61% of the corpus), query Nominatim with "<street>, <district>,
Berlin" at 1 req/s with a disk cache, and record street-level coordinates.

Outputs (both tracked, so the run is reproducible and resumable):
  data/processed/street_geocode_cache.json   query -> raw Nominatim hit (or null)
  data/processed/street_geocodes.json        incident_id -> {lat, lon, street}

pipeline/unify_incidents.py picks street_geocodes.json up automatically on the
next run and flips those incidents to geo_precision="street".

Run (long: ~1-2 h wall time, resumable — just rerun if interrupted):
  .venv/bin/python pipeline/geocode_streets.py
"""
import json
import re
import time
from pathlib import Path

from geopy.geocoders import Nominatim

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
CACHE_PATH = ROOT / "data" / "processed" / "street_geocode_cache.json"
OUT_PATH = ROOT / "data" / "processed" / "street_geocodes.json"

LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = 52.3, 52.7, 13.0, 13.8

# Three anchored forms, tightest first — no free-text prefixes can leak in:
#   BAHNHOF: "U-Bahnhof Zoologischer Garten" (capitalized words after the token)
#   TWOWORD: "Landsberger Allee" (capitalized adjectival word + capitalized suffix word)
#   SINGLE:  "Friedrichstraße", "Karl-Marx-Straße" (suffix glued into one token)
_BAHNHOF = r"(?P<bhf>[US]-Bahnhofs?\s+[A-ZÄÖÜ][\wäöüß-]+(?:\s+[A-ZÄÖÜ][\wäöüß-]+){0,2})"
_TWOWORD = (r"(?P<two>[A-ZÄÖÜ][\wäöüß-]+\s+"
            r"(?:Straße|Strasse|Allee|Chaussee|Platz|Damm|Ufer|Ring|Steig|Promenade|Brücke))")
_SINGLE = (r"(?P<one>[A-ZÄÖÜ][\wäöüß]*(?:-[\wÄÖÜäöüß]+)*"
           r"(?:straße|strasse|allee|chaussee|platz|damm|weg|ufer|ring|steig|gasse|zeile|korso|promenade))")
STREET_RE = re.compile(rf"\b(?:{_BAHNHOF}|{_TWOWORD}|{_SINGLE})\b", re.U)

# Compounds that match the suffix pattern but are generic nouns, not streets
BLOCKLIST = {"gehweg", "radweg", "fußweg", "fussweg", "heimweg", "rückweg", "umweg",
             "nachhauseweg", "fluchtweg", "rettungsweg", "parkplatz", "spielplatz",
             "arbeitsplatz", "sitzplatz", "tatort", "autobahnring", "bahnsteig",
             "aufsteig", "einsteig", "gehsteig", "sportplatz", "campingplatz",
             "festplatz", "rastplatz", "vorplatz", "bahnhofsvorplatz"}


def street_mention(text):
    """First plausible street-level mention in a narrative, or None."""
    for m in STREET_RE.finditer(text):
        cand = (m.group("bhf") or m.group("two") or m.group("one")).strip(" .-")
        if cand.lower() in BLOCKLIST or len(cand) < 6:
            continue
        return cand.replace("U-Bahnhofs", "U-Bahnhof").replace("S-Bahnhofs", "S-Bahnhof")
    return None


def main():
    if not RAW_DIR.exists():
        print(f"NOTE: raw corpus not found ({RAW_DIR}) — nothing to geocode.\n"
              "      The scraped v2 reports live in the finding-conan-v2 repo (data/raw/).\n"
              "      The existing street_geocodes.json already covers the 2024–26 backfill.")
        return
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    geolocator = Nominatim(user_agent="finding_conan_wp0_street_geocoder")

    # Collect (incident_id, query) for every raw incident with a street mention
    tasks = []
    for f in sorted(RAW_DIR.glob("pressemitteilung.*.json")):
        rep = json.loads(f.read_text())
        source_id = str(rep.get("incident_id", f.stem.split(".")[1]))
        district = (rep.get("place") or "").strip()
        head = f"{rep.get('title', '')} {rep.get('subtitle', '')}"
        for inc in rep.get("incidents", []):
            text = f"{head} {inc.get('description', '')}"
            street = street_mention(text)
            if street:
                query = f"{street}, {district}, Berlin" if district and district.lower() != "berlinweit" \
                    else f"{street}, Berlin"
                tasks.append((f"{source_id}_{inc.get('number')}", street, query))

    print(f"incidents with street mention: {len(tasks)}; unique queries: {len({q for _, _, q in tasks})}")

    results, misses, done = {}, 0, 0
    for incident_id, street, query in tasks:
        if query not in cache:                       # cache = resumable checkpoint
            try:
                loc = geolocator.geocode(query, timeout=10)
                cache[query] = ([loc.latitude, loc.longitude, loc.address] if loc else None)
            except Exception:
                cache[query] = None                  # transient errors retryable by deleting key
            time.sleep(1.1)                          # Nominatim usage policy: max 1 req/s
            done += 1
            if done % 200 == 0:
                CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False))
                print(f"  ...{done} queries done, cache saved")
        hit = cache[query]
        if hit and LAT_MIN <= hit[0] <= LAT_MAX and LON_MIN <= hit[1] <= LON_MAX:
            results[incident_id] = {"lat": hit[0], "lon": hit[1], "street": street}
        else:
            misses += 1

    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False))
    OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=0))
    print(f"street-geocoded incidents: {len(results)} | misses/out-of-bounds: {misses}")
    print(f"wrote {OUT_PATH} — rerun unify_incidents.py + build_risk_grid.py to refresh the grid")


if __name__ == "__main__":
    main()
