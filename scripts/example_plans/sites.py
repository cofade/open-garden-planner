"""Where the new example plans lie.

Public city coordinates, never a private garden (ADR-066). Every place is in Central
European Time: the app's clock and a tour's time range read the computer's time zone and
the plan's own zone is not read (#945), so a garden in another zone would show shifted
times on a Central European machine.

The frost dates, hardiness zones and elevations below are the Open-Meteo ERA5 values the
app's Location dialog returns for these public coordinates, fetched on 2026-12-09 with
``ClimateService.lookup_frost_dates`` (ten complete years of daily minima; the 0 °C
crossings) and the same API's elevation. They are a consistent snapshot, not an annual
climate guarantee: a later ERA5 window can move a median frost date by a few days.
Valencia is frost-free in that record, so it ships no frost dates; its hardiness zone is
the estimate the service computes. A test pins this table into every shipped copy.
"""

from __future__ import annotations


def _site(name, latitude, longitude, timezone, last_spring_frost, first_fall_frost,
          hardiness_zone, elevation_m):
    frost = {}
    if last_spring_frost:
        frost["last_spring_frost"] = last_spring_frost
    if first_fall_frost:
        frost["first_fall_frost"] = first_fall_frost
    frost["hardiness_zone"] = hardiness_zone
    return {"name": name, "latitude": latitude, "longitude": longitude, "timezone": timezone,
            "elevation_m": elevation_m, "frost_dates": frost}


SITES = {
    "berlin": _site("Berlin", 52.52, 13.405, "Europe/Berlin", "04-17", "11-18", "8a", 37),
    "freiburg": _site("Freiburg im Breisgau", 47.999, 7.8421, "Europe/Berlin", "04-17", "11-16", "8b", 272),
    "valencia": _site("Valencia", 39.4699, -0.3763, "Europe/Madrid", None, None, "10a", 17),
    "leipzig": _site("Leipzig", 51.3397, 12.3731, "Europe/Berlin", "04-17", "11-20", "8a", 115),
    "bamberg": _site("Bamberg", 49.8988, 10.9028, "Europe/Berlin", "04-24", "11-09", "8a", 240),
    "cologne": _site("Cologne", 50.9375, 6.9603, "Europe/Berlin", "04-09", "11-21", "8b", 55),
    "munich": _site("Munich", 48.1351, 11.5820, "Europe/Berlin", "04-20", "11-16", "7b", 521),
    "vienna": _site("Vienna", 48.2082, 16.3738, "Europe/Vienna", "04-06", "11-18", "8b", 179),
    "lueneburg": _site("Lüneburg", 53.2464, 10.4115, "Europe/Berlin", "04-25", "11-18", "8a", 16),
    "duesseldorf": _site("Düsseldorf", 51.2277, 6.7735, "Europe/Berlin", "04-09", "11-21", "8b", 42),
    "heidelberg": _site("Heidelberg", 49.3988, 8.6724, "Europe/Berlin", "04-10", "11-18", "8b", 113),
    "bonn": _site("Bonn", 50.7374, 7.0982, "Europe/Berlin", "04-09", "11-20", "8b", 64),
}
