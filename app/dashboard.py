"""go-home-safe — Berlin women's street-safety route check.

Single-purpose Streamlit app: enter a walk (or one place) and a time, get the
route colored by the precomputed attention grid for the actual light conditions
at that hour. All scoring is precomputed (pipeline/build_risk_grid.py); this app
only reads parquets and calls two free OSM services (Nominatim, OSRM foot).

Spec: docs/specs/2026-07-05-going-home-womens-safety-design.html
Run:  .venv/bin/streamlit run app/dashboard.py
"""
from datetime import datetime, time as dtime

import plotly.graph_objects as go
import streamlit as st
from streamlit_searchbox import st_searchbox

from lib import content, risk, routing

st.set_page_config(page_title="Go Home Safe", page_icon="🌙", layout="wide")

st.title("🌙 Go Home Safe")
st.caption("Check your walk home through Berlin — or a single place (leave *From* empty). "
           "Scored against reported police incidents for the actual light conditions at that hour.")


@st.cache_resource
def load_grid():
    return risk.load_grid()


@st.cache_data(ttl=86400, show_spinner=False)
def geocode_cached(text):
    """Cache user-input geocoding so Streamlit reruns don't hammer Nominatim."""
    return routing.geocode_berlin(text)


@st.cache_data(ttl=3600, show_spinner=False)
def route_cached(start, end):
    return routing.walking_route(start, end)


@st.cache_data(ttl=86400, show_spinner=False)
def suggest_cached(term):
    return routing.photon_suggest(term)


def resolve_place(value):
    """Searchbox value -> geocode result. A picked suggestion already carries its
    coordinates (Photon); free-typed text falls back to exact Nominatim lookup."""
    if isinstance(value, tuple):
        lat, lon, label = value
        return lat, lon, label
    return geocode_cached(value)


grid = load_grid()
if grid is None:
    st.error("Risk grid not built — run `.venv/bin/python pipeline/build_risk_grid.py` first.")
    st.stop()

col_left, col_right = st.columns([2, 3], gap="large")


def run_check(from_val, to_val, when):
    """Resolve inputs, score the walk, and stash result/notice in session state
    (rendering happens in the result column on the following full rerun)."""
    # Darkness resolves automatically from the chosen moment (spec §5.2)
    axis_value = risk.axis_value_for(when)
    dark_note = "after dark" if axis_value == "dark" else "in daylight"
    st.session_state.pop("result", None)
    st.session_state.notice = None
    if not to_val:
        st.session_state.notice = ("warning", "Enter a destination first.")
        return
    dest = resolve_place(to_val)
    origin = resolve_place(from_val) if from_val else None
    if dest is None or (from_val and origin is None):
        st.session_state.notice = ("error", content.GEOCODE_MISS)
    elif dest == "out_of_area" or origin == "out_of_area":
        st.session_state.notice = ("error", content.OUT_OF_AREA)
    else:
        if origin:
            coords, dist_m, fallback = route_cached((origin[0], origin[1]), (dest[0], dest[1]))
            walk_desc = f"{dist_m / 1000:.1f} km walk · checked {dark_note}"
        else:
            coords, fallback = [(dest[1], dest[0])], False
            walk_desc = f"single place · checked {dark_note}"
        segments, overall = risk.score_route(grid, coords, "dark", axis_value)
        hint = risk.safer_time_hint(grid, coords, axis_value) if len(coords) > 1 else None
        # Persist so the result survives Streamlit widget reruns
        st.session_state.result = dict(segments=segments, overall=overall, coords=coords,
                                       fallback=fallback, walk_desc=walk_desc, hint=hint,
                                       when=when.strftime("%H:%M"))


@st.fragment
def route_form():
    """Isolated fragment: autocomplete keystrokes rerun only this form, never the
    map — a full-app rerun per keystroke is what made suggestions feel slow."""
    with st.container(border=True):
        st.markdown("##### Your route")
        # Typo-tolerant autocomplete (Photon); free-typed text still submits as-is
        from_val = st_searchbox(suggest_cached, key="gh_from", label="From (optional)",
                                placeholder="e.g., U Kottbusser Tor",
                                default_use_searchterm=True, debounce=150,
                                rerun_scope="fragment")
        to_val = st_searchbox(suggest_cached, key="gh_to",
                              label="To — or leave From empty to check one place",
                              placeholder="e.g., Wrangelstraße 20, Kreuzberg",
                              default_use_searchterm=True, debounce=150,
                              rerun_scope="fragment")
        when_mode = st.radio("When?", ["Now", "Pick a time"], horizontal=True)
        when = datetime.now()
        if when_mode == "Pick a time":
            # Stable defaults + keys: a changing default (like "now") makes
            # Streamlit reset the widget on every rerun, eating the user's pick
            c1, c2 = st.columns(2)
            when = datetime.combine(
                c1.date_input("Date", value=datetime.now().date(), key="gh_date"),
                c2.time_input("Time", value=dtime(22, 0), key="gh_time"))
        if st.button("Check my walk", type="primary", use_container_width=True):
            run_check(from_val, to_val, when)
            st.rerun(scope="app")  # full rerun so the result column updates


with col_left:
    route_form()
    # Practical help is always visible — no interaction needed (spec §3)
    with st.container(border=True):
        st.markdown(content.HELP_PANEL_MD)

res = st.session_state.get("result")
with col_right:
    notice = st.session_state.get("notice")
    if notice:
        (st.warning if notice[0] == "warning" else st.error)(notice[1])
    if res is None:
        st.info("Enter a destination (and optionally a start) on the left, pick a time, "
                "and check your walk.")
    else:
        if res["fallback"]:
            st.warning(content.FALLBACK_NOTICE)
        st.markdown(f'#### This walk at {res["when"]} &nbsp; {content.BAND_EMOJI[res["overall"]]} '
                    f'{content.BAND_LABELS[res["overall"]]}\n<small>{res["walk_desc"]}</small>',
                    unsafe_allow_html=True)
        if res["overall"] == "no_data":
            st.info("No reported street-level incidents near this route in our data. "
                    "Remember: no data is not a guarantee of safety.")

        coords, segments = res["coords"], res["segments"]
        fig = go.Figure()
        for seg in segments:
            fig.add_trace(go.Scattermapbox(
                lat=[c[1] for c in seg["coords"]], lon=[c[0] for c in seg["coords"]],
                mode="lines", line=dict(width=6, color=content.BAND_COLORS[seg["band"]]),
                showlegend=False, hoverinfo="text",
                hovertext=f'{content.BAND_LABELS[seg["band"]]} — {seg["top_categories"] or "no reported incidents"}'))
        ends = [coords[0], coords[-1]] if len(coords) > 1 else coords
        fig.add_trace(go.Scattermapbox(
            lat=[c[1] for c in ends], lon=[c[0] for c in ends], mode="markers",
            marker=dict(size=14, color="#f2d43d"), showlegend=False,
            hovertext=["Start", "Home"][:len(ends)], hoverinfo="text"))
        fig.update_layout(mapbox=dict(style="carto-darkmatter", zoom=13.5,
                                      center=dict(lat=sum(c[1] for c in coords) / len(coords),
                                                  lon=sum(c[0] for c in coords) / len(coords))),
                          margin=dict(r=0, l=0, b=0, t=0), height=400)
        st.plotly_chart(fig, use_container_width=True)

        with st.container(border=True):
            for n, seg in enumerate(segments, 1):
                label = f'{content.BAND_EMOJI[seg["band"]]} **Segment {n} — {content.BAND_LABELS[seg["band"]]}**'
                if seg["band"] == "no_data":
                    st.markdown(f'{label}<br><small>No reported incidents in our street-level data '
                                f'— not a safety guarantee.</small>', unsafe_allow_html=True)
                else:
                    newest = f' · newest {seg["newest"].date()}' if seg["newest"] is not None else ""
                    st.markdown(f'{label}<br><small>{seg["n_incidents"]} weighted reports nearby: '
                                f'{seg["top_categories"]}{newest}</small>', unsafe_allow_html=True)
            if res["hint"]:
                st.info(f'💡 {res["hint"]}')

st.divider()
st.markdown(content.SEXUAL_OFFENSE_DISCLOSURE)
st.caption(content.HONESTY_FOOTER)
