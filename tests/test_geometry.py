import pytest

from thecrag_heatmap.geometry import locate, point


@pytest.mark.parametrize("value", [
    None, "", "invalid", {}, {"type": "Polygon", "coordinates": [[[15, 48]]]},
    {"type": "Point", "coordinates": [181, 48]}, {"type": "Point", "coordinates": [15, -91]},
    {"type": "Point", "coordinates": [None, 48]}, {"type": "Point", "coordinates": []},
    {"type": "Point", "coordinates": [15, True]}, {"type": "Point", "coordinates": [15, float("nan")]},
])
def test_invalid_or_missing_point(value):
    assert point(value) is None


def test_geojson_order_and_priority():
    parent = {"id": 2, "geometry": {"type": "Point", "coordinates": [15, 48]}}
    tlc = {"id": 3, "geometry": '{"type":"Feature","geometry":{"type":"Point","coordinates":[8,46,700]}}'}
    country = {"id": 4, "geometry": {"type": "Point", "coordinates": [12, 47]}}
    ancestors = {"parent": parent, "country": country, "TLC": tlc}
    route = {"ancestors": ancestors, "geometry": {"type": "Point", "coordinates": [16, 49]}}
    assert locate(route) == (49, 16, "route")
    del route["geometry"]
    assert locate(route) == (48, 15, "parent")
    ancestors["parent"] = country
    assert locate(route) == (46, 8, "TLC")
    ancestors["TLC"] = country
    assert locate(route) == (None, None, None)


def test_thecrag_coordinate_pair():
    route = {"ancestors": {"parent": {"geometry": [15.35, 47.12]}}}
    assert locate(route) == (47.12, 15.35, "parent")
    assert point([15.35, None]) is None
    assert point([[15.35, 47.12], [15.4, 47.2]]) is None
