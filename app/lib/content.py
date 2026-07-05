"""All user-facing safety wording for the Going Home feature (spec §8).

The safety-communication rules live HERE as reviewable strings:
- say "attention", never "dangerous"; never name-call a neighborhood
- disclose the sexual-offense reporting gap on every result
- "no data" is never presented as "safe"
"""

BAND_LABELS = {
    "calm": "Calm",
    "elevated": "Elevated attention",
    "high": "High attention",
    "no_data": "No data",
}

BAND_COLORS = {
    "calm": "#3f9474",
    "elevated": "#b8862e",
    "high": "#c05550",
    "no_data": "#9aa0ab",
}

BAND_EMOJI = {"calm": "🟢", "elevated": "🟡", "high": "🔴", "no_data": "⚪"}

HELP_PANEL_MD = """
**If you feel unsafe**

**Heimwegtelefon** — stays on the phone with you until you're home:
**030 12074182** (nightly)

**Emergency: 110** · BVG night buses run all night on weekends
"""

SEXUAL_OFFENSE_DISCLOSURE = (
    "**What this cannot show:** police press releases systematically underreport "
    "sexual offenses (fewer than 10 published cases in ~7,200 reports). This score "
    "measures *confrontational street crime* — robbery, assault, weapon and hate "
    "incidents — not sexual-violence risk. Support: Heimwegtelefon 030 12074182, "
    "[LARA Berlin](https://lara-berlin.de/) crisis line 030 216 8888."
)

HONESTY_FOOTER = (
    "Based on reported police incidents (2021–2026, two data eras) — press releases "
    "skew toward newsworthy cases. **Absence of data is not a guarantee of safety.** "
    "Gray segments mean *no data*, not *safe*. About 4,500 incidents carry street-level "
    "locations (extracted from report text); the rest are known only at district level "
    "and never color the map."
)

FALLBACK_NOTICE = "⚠️ Route service unreachable — showing straight-line corridor instead of a walking route."

OUT_OF_AREA = "That address doesn't resolve inside Berlin — this dashboard covers Berlin only."

GEOCODE_MISS = "Couldn't find that address. Try adding a district (e.g. “Wrangelstraße 20, Kreuzberg”)."
