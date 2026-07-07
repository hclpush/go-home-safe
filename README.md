# 🌙 Go Home Safe

**A Berlin street-safety route check for women.** Enter where you are, where you're
going, and when — get your walking route colored segment-by-segment by an attention
score computed from reported police incidents, aware of whether it will actually be
dark at that hour (Berlin's civil twilight swings from 15:51 in December to 21:33 in
June). Practical help — Heimwegtelefon **030 12074182**, emergency **110** — is always
one glance away.

Extracted 2026-07-05 from the [finding-conan](https://github.com/hclpush/finding-conan)
project as a clean, single-purpose app. No LLM API key, no paid services: Photon
(komoot) for typo-tolerant address autocomplete, OpenStreetMap Nominatim for exact
geocoding, the FOSSGIS OSRM foot profile for routing, everything else precomputed
locally.

## Quickstart

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/streamlit run app/dashboard.py     # data ships prebuilt — this just works
.venv/bin/python -m pytest tests/ -q         # 14 tests, no network needed
```

## How the score works

1. **Incidents** (`data/processed/incidents_unified.parquet`, prebuilt): two eras —
   2021–23 (street-level locations, LLM-labeled) and 2024–26 (Berlin police press
   releases, rule-labeled, street locations recovered from report text for ~75%).
2. **Lens**: each incident is weighted by relevance to street safety at night —
   homicide/sexual 1.0, robbery 0.8, assault 0.7, weapon/hate 0.6, down to 0 for
   traffic accidents. Multi-label incidents take their max weight, never the sum.
3. **Grid** (`data/processed/risk_grid.parquet`, prebuilt): ~250 m cells, kernel-smoothed
   (exp(−d/120 m)), recency-discounted (18-month half-life), scored separately for
   **bright vs dark** (per-incident civil-twilight flag) and for clock bands.
4. **Honesty gate**: cells without enough evidence say **no data** — never "safe".
   Bands are citywide percentiles over data-bearing cells: calm < p60, elevated
   p60–p90, high > p90.

Full design: [docs/specs/2026-07-05-going-home-womens-safety-design.html](docs/specs/2026-07-05-going-home-womens-safety-design.html)
· UX mockup: [docs/specs/2026-07-05-going-home-mockup.html](docs/specs/2026-07-05-going-home-mockup.html)

## What this cannot show

Police press releases systematically underreport **sexual offenses** (fewer than 10
published cases among ~7,200 reports — in both data eras, regardless of labeling
method). This app measures *confrontational street crime*; it cannot measure
sexual-violence risk, and it says so on every result. Support resources:
[Heimwegtelefon](https://heimwegtelefon.net) 030 12074182 · [LARA Berlin](https://lara-berlin.de/) 030 216 8888.

Reported incidents skew toward newsworthy cases; absence of data is not safety;
scores are historical, not predictions.

## Rebuilding the data (optional)

The parquets ship prebuilt. To rebuild: `pipeline/unify_incidents.py` then
`pipeline/build_risk_grid.py`. The 2024–26 raw corpus (5,800+ scraped reports) lives
in the sibling `finding-conan-v2` repo; without it the pipeline rebuilds from the v1
era only and says so. `pipeline/geocode_streets.py` (street-name extraction + cached
Nominatim) only applies to that raw corpus.

---
*This project analyzes publicly available data for informational purposes only. It is
not an official service of the Berlin Police.*
