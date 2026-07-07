# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Single-purpose Streamlit app: Berlin women's street-safety route check ("Going Home").
Extracted 2026-07-05 from `~/Developer/finding-conan-v2` to escape that repo's legacy
dashboard. The approved design is `docs/specs/2026-07-05-going-home-womens-safety-design.html`
(read it before structural changes); the UX target is `docs/specs/2026-07-05-going-home-mockup.html`.
**Hard constraints: no LLM API key, no paid services.** Free OSM services only
(Nominatim geocoding, FOSSGIS OSRM foot routing), all scoring precomputed to parquets.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt

.venv/bin/streamlit run app/dashboard.py        # app — parquets ship prebuilt
.venv/bin/python -m pytest tests/ -q            # regression gate: 14 tests, no network
.venv/bin/python -m pytest tests/test_going_home.py::test_golden_corridor_differentiates -q  # single test

# Rebuild pipeline (only when data changes), in order:
.venv/bin/python pipeline/unify_incidents.py    # → data/processed/incidents_unified.parquet
.venv/bin/python pipeline/build_risk_grid.py    # → data/processed/risk_grid.parquet
# pipeline/geocode_streets.py (street-level geocoding of v2 raw text, ~1–2 h, resumable)
# only matters when the v2 raw corpus is present; its JSON outputs are tracked.
```

Manual smoke test: U Kottbusser Tor → Wrangelstraße 20 at 23:00 should give
"High attention · checked after dark" with a segment-colored route.

`pytest tests/` is THE regression gate: any change to lens weights, kernel, or scoring
must keep the golden corridor test passing (Kotti→Wrangelstraße stays differentiated —
max quarter > 2× min, ≥2 distinct bands; the OSRM geometry is a cached fixture).

## Architecture

Everything flows through two tracked parquets in `data/processed/` (all of `data/` is
intentionally git-tracked — the app must work from a fresh clone):

1. `pipeline/unify_incidents.py` → `incidents_unified.parquet`. Merges two eras with
   provenance columns (`era`, `label_source`, `geo_precision`): v1 = 2021–23,
   street-level, OpenAI-labeled (`data/raw_v1/final_table_v1.csv`); v2 = 2024–26,
   rule-labeled via `extract_rulebased.py::classify_crime_types()` over raw text.
   Adds `is_dark` (civil twilight via `solar.py`, sun < −6°), `clock_band`, and
   `lens_weight` (**max** over labels; the weight table `LENS_WEIGHTS` in this file is
   the single source of truth). The v2 raw corpus stays in finding-conan-v2 — the
   script degrades to v1-only with a printed NOTE if it's absent.
2. `pipeline/build_risk_grid.py` → `risk_grid.parquet`. ~250 m cells × two axes
   (dark: bright/dark; clock: Day/Evening/Night): score = Σ lens_weight ·
   exp(−d/120 m) · 0.5^(months/18) over street-precision incidents within 250 m.
   Evidence gate: undiscounted kernel mass < 0.3 → `no_data` (never conflate with
   calm). Bands = percentiles over data cells only (calm<p60, elevated p60–90, high>p90).
3. `app/dashboard.py` (thin UI, night theme from `.streamlit/config.toml`) +
   `app/lib/`: `risk.py` (grid lookup, route segmentation, worst-band aggregation,
   safer-time hint), `routing.py` (Photon autocomplete + Nominatim exact geocode +
   OSRM with straight-line-corridor fallback — degradation must always be visible),
   `content.py` (ALL user-facing safety wording).

Address inputs are `streamlit-searchbox` widgets backed by Photon (komoot) —
typo-tolerant, free, OSM-based, and its terms allow search-as-you-type, which
**Nominatim's usage policy explicitly forbids** (never wire Nominatim to a
keystroke). A picked suggestion carries its own coordinates; free-typed text
still goes through the exact Nominatim lookup. Photon 403s the default
python-requests User-Agent — keep the custom UA header. Suggestion latency is
carried by two things: the pooled `requests.Session` (fresh TLS per request costs
~1 s; pooled ~250 ms) and the `@st.fragment` around the form (`rerun_scope=
"fragment"` keeps keystrokes from rerunning the whole app, i.e. the map redraw).

`pipeline/solar.py` is shared: both the pipeline and `app/lib/risk.py` import it
(via `sys.path`), so darkness/clock-band changes there hit precomputed scores AND
live app lookups — rebuild the parquets after touching it.

## Non-negotiable content rules (public-facing app)

Wording lives in `app/lib/content.py`, and these rules are design decisions, not style:
"attention" never "dangerous"; no neighborhood name-calling (color speaks only at
cell/segment level); the sexual-offense disclosure appears on every result — police
press releases contain ≤10 sexual-offense cases in ~7,200 reports, so the app must
never imply it measures sexual-violence risk; "no data ≠ safe" wherever gray renders.

## Data quirks that will bite you

- v1 one-hot columns hold counts (2–3), not booleans — label counts ≠ column sums.
- Some v2 datetimes parsed into the future (max 2026-12-28) — harmless for recency
  (relative), wrong for absolute displays; percentile the range, don't min/max it.
- Streamlit: widgets with changing defaults (e.g. `value=datetime.now()`) reset on
  every rerun — stable default + `key=` (see the time picker). Module-level imports
  from `lib/` are cached by the running server; restart after editing them.
- Don't name a variable `go` — it shadows `plotly.graph_objects as go` (bit us once).
