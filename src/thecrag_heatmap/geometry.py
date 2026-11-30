import json
import math


def mapping(value):
    return value if isinstance(value, dict) else {}


def point(geometry):
    """Read theCrag coordinates or a GeoJSON Point as (latitude, longitude)."""
    if isinstance(geometry, str):
        try:
            geometry = json.loads(geometry)
        except ValueError:
            return None
    if isinstance(geometry, list):
        coordinates = geometry
    else:
        geometry = mapping(geometry)
        if geometry.get("type") == "Feature":
            geometry = mapping(geometry.get("geometry"))
        coordinates = geometry.get("coordinates")
        if geometry.get("type") != "Point" or not isinstance(coordinates, list):
            return None
    if len(coordinates) not in (2, 3):
        return None
    longitude, latitude = coordinates[:2]
    if type(latitude) not in (int, float) or type(longitude) not in (int, float):
        return None
    if -90 <= latitude <= 90 and -180 <= longitude <= 180:
        if len(coordinates) == 3:
            altitude = coordinates[2]
            if type(altitude) not in (int, float) or (isinstance(altitude, float) and not math.isfinite(altitude)):
                return None
        return float(latitude), float(longitude)
    return None


def locate(route):
    ancestors = mapping(route.get("ancestors"))
    country_id = str(mapping(ancestors.get("country")).get("id") or "")
    for source, node in (
        ("route", route),
        ("parent", mapping(ancestors.get("parent"))),
        ("TLC", mapping(ancestors.get("TLC"))),
    ):
        if source != "route" and (
            (country_id and str(node.get("id")) == country_id)
            or str(node.get("subType", "")).casefold() == "country"
        ):
            continue
        coordinates = point(node.get("geometry"))
        if coordinates is not None:
            return *coordinates, source
    return None, None, None
