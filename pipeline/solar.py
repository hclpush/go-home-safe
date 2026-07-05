#!/usr/bin/env python3
"""Civil-twilight darkness flag for Berlin (spec §5.2).

`is_dark(dt_local)` = True when the sun is below -6° (civil twilight) at the
given naive Europe/Berlin local datetime. Uses the standard NOAA solar-position
approximation — accurate to well under a degree, no dependencies. One citywide
reference point is enough: across Berlin the twilight boundary shifts by ~2 min.
"""
import math
from datetime import datetime
from zoneinfo import ZoneInfo

BERLIN_LAT = 52.52
BERLIN_LON = 13.405
CIVIL_TWILIGHT_DEG = -6.0
_TZ = ZoneInfo("Europe/Berlin")


def solar_elevation_deg(dt_local: datetime, lat=BERLIN_LAT, lon=BERLIN_LON) -> float:
    """Sun elevation in degrees for a naive local Berlin datetime (NOAA approximation)."""
    dt_utc = dt_local.replace(tzinfo=_TZ).astimezone(ZoneInfo("UTC"))
    doy = dt_utc.timetuple().tm_yday
    minutes_utc = dt_utc.hour * 60 + dt_utc.minute + dt_utc.second / 60

    # Fractional year (radians), including time of day
    gamma = 2 * math.pi / 365 * (doy - 1 + (minutes_utc / 60 - 12) / 24)

    # Equation of time (minutes) and solar declination (radians) — NOAA series
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                       - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))

    # True solar time (minutes) -> hour angle (degrees from solar noon)
    tst = minutes_utc + eqtime + 4 * lon
    ha = math.radians(tst / 4 - 180)

    lat_r = math.radians(lat)
    cos_zenith = (math.sin(lat_r) * math.sin(decl)
                  + math.cos(lat_r) * math.cos(decl) * math.cos(ha))
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    return 90.0 - math.degrees(math.acos(cos_zenith))


def is_dark(dt_local: datetime) -> bool:
    """True when Berlin is past civil twilight (sun below -6°) at this local time."""
    return solar_elevation_deg(dt_local) < CIVIL_TWILIGHT_DEG


def clock_band(dt_local: datetime) -> str:
    """Secondary clock axis (spec §5.2): Day 06-18, Evening 18-22, Night 22-06."""
    h = dt_local.hour
    if 6 <= h < 18:
        return "Day"
    if 18 <= h < 22:
        return "Evening"
    return "Night"
