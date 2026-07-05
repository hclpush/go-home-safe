# Handoff: fresh start in go-home-safe (2026-07-05)

Context for the next session — this repo was extracted from `~/Developer/finding-conan-v2`
because the legacy multi-tab dashboard kept interfering with the Going Home feature.
Everything here was **built, browser-verified, and test-covered** in the source repo on
2026-07-05, then carried over clean. Read `CLAUDE.md` first, then the spec in
`docs/specs/`.

## State on arrival

- `app/dashboard.py` is **new**: single-purpose Going Home UI (mockup layout, night
  theme via `.streamlit/config.toml`), written fresh for this repo — boot-verified but
  not yet browser-verified here. Verify the full flow once: U Kottbusser Tor →
  Wrangelstraße 20 at 23:00 should give "High attention · checked after dark" with a
  segment-colored route.
- `pipeline/`, `app/lib/`, `tests/` are verbatim from the source repo (14 tests green
  there and re-run here at extraction time).
- Data parquets are prebuilt and tracked; the app works without running any pipeline.

## What deliberately stayed behind (in finding-conan-v2)

- The 2024–26 raw corpus (`data/raw/`, 5,800+ scraped reports, ~large) and its
  scraper/extractor/reclassification tooling. `unify_incidents.py` and
  `geocode_streets.py` detect the absence and degrade gracefully with a NOTE.
- The legacy dashboard (Map/Neighborhoods/Trends tabs), Kriminalitätsatlas data, and
  the in-session LLM re-classification workflow.

## Sensible next steps (none blocking)

1. Browser-verify the fresh dashboard once (see above), then delete that item.
2. Decide the v2-refresh story: either copy `incidents_2024_2026.parquet` + `data/raw/`
   from finding-conan-v2 when refreshing data, or port the scraper here eventually.
3. Deploy (Streamlit Cloud works — no secrets needed). Mind the OSRM/Nominatim usage
   policies at public scale.
4. Deferred design ideas live in the spec §10 (atlas-prior blend, gender-data audit,
   v1 robbery-label recovery) — recreate a BACKLOG.md here if the project grows.
5. Known data bug inherited: some v2 datetimes parse into the future (max 2026-12-28);
   fix belongs in finding-conan-v2's extractor if the corpus is refreshed.

Delete this file once the next session has absorbed it.
