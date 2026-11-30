import json
import re
from datetime import date, timedelta

from thecrag_heatmap.api_client import APIError, integer
from thecrag_heatmap.geometry import locate, mapping

ASCENT_DATE = re.compile(r"([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?")


def text(value):
    return value if isinstance(value, str) and value.strip() else None


def identifier(value):
    parsed = integer(value)
    return parsed if parsed is not None and 0 < parsed < 2**63 else None


def date_parts(value):
    """Preserve partial dates and calculate their possible date range."""
    if not isinstance(value, str):
        return None, None, None
    match = ASCENT_DATE.fullmatch(value)
    if not match:
        return None, None, None
    year_text, month_text, day_text = match.groups()
    try:
        year, month, day = int(year_text), int(month_text or 0), int(day_text or 0)
        if day:
            known = date(year, month, day)
            return known.isoformat(), known, known
        if month:
            start = date(year, month, 1)
            end = date(year, 12, 31) if month == 12 else date(year, month + 1, 1) - timedelta(days=1)
            return start.isoformat()[:7], start, end
        return year_text, date(year, 1, 1), date(year, 12, 31)
    except ValueError:
        return None, None, None


def ascent_record(ascent):
    ascent_id = identifier(ascent.get("id"))
    epoch = integer(ascent.get("epoch"))
    if ascent_id is None or epoch is None or not 0 <= epoch < 2**63:
        raise APIError("An ascent is missing a valid ID or epoch timestamp.")
    route = mapping(ascent.get("route"))
    ancestors = mapping(route.get("ancestors"))
    area = mapping(ancestors.get("parent")) or mapping(ancestors.get("TLC"))
    country = mapping(ancestors.get("country"))
    tick = mapping(ascent.get("tick"))
    latitude, longitude, source = locate(route)
    logged, start, end = date_parts(ascent.get("date"))
    stars = route.get("stars")
    if type(stars) not in (int, float) or not 0 <= stars <= 3:
        stars = None
    band = integer(route.get("gradeBand"))
    if band is not None and not 0 < band < 2**31:
        band = None
    height = route.get("height")
    return {
        "id": ascent_id, "epoch": epoch, "date": logged, "date_start": start, "date_end": end,
        "log_date": text(ascent.get("logDate")), "route_id": identifier(route.get("id")),
        "route_name": text(route.get("name")), "route_grade": text(route.get("grade")),
        "route_grade_band": band, "route_style": text(route.get("style")),
        "climbed_gear_style": text(ascent.get("climbedGearStyle")),
        "tick_label": text(tick.get("label")), "tick_name": text(tick.get("name")),
        "route_stars": stars, "route_height": json.dumps(height) if height is not None else None,
        "area_id": identifier(area.get("id")), "area_name": text(area.get("name")),
        "country": text(country.get("name")), "latitude": latitude, "longitude": longitude,
        "coordinate_source": source, "markdown": text(ascent.get("markdown")),
        "raw_json": json.dumps(ascent, ensure_ascii=False, sort_keys=True, allow_nan=False),
    }
