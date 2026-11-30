import json

import httpx
import pytest

from conftest import ascent, response, synchronizer
from thecrag_heatmap.config import Settings
from thecrag_heatmap.main import create_app


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_database_and_web_endpoints(db):
    area = {"id": 23, "name": "Sector", "geometry": {"type": "Point", "coordinates": [16, 48]}}
    route = {
        "id": 42, "name": "<Route>", "style": "Sport", "grade": "7a", "gradeBand": 6,
        "ancestors": {"parent": area, "country": {"id": 4, "name": "Austria"}},
    }
    raw = [
        ascent(1, 100, route=route, date="2025-02-00", tick={"label": "custom", "name": "My Tick"}),
        ascent(2, 100, route=route, date="2025-02-20", tick={"label": "flash", "name": "Flash"}),
        ascent(3, 100, route={"id": 43}, date="2024-00-00"),
    ]
    synchronizer(db, lambda _: response(raw)).run()
    with db.connect() as connection:
        original = connection.execute("SELECT raw_json FROM ascents WHERE id=1").fetchone()[0]
    assert json.loads(original) == raw[0]

    app = create_app(Settings(db.path, ""))
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=transport, base_url="http://localhost"
    ) as client:
        assert (await client.get("/")).status_code == 200
        assert (await client.get("/api/heatmap")).json() == [[48, 16, 2]]
        assert (await client.get("/api/heatmap?year=2024")).json() == []
        assert (await client.get("/api/heatmap?year=2025&grade_band=6&tick=custom&country=Austria")).json() == [[48, 16, 1]]
        multi = "discipline=trad&discipline=sport&tick=custom&tick=flash&grade=7a&grade=6a"
        assert (await client.get(f"/api/heatmap?{multi}")).json() == [[48, 16, 2]]
        assert len((await client.get(f"/api/ascents?{multi}")).json()) == 2
        assert (await client.get("/api/heatmap?grade=6a&grade=6b")).json() == []
        assert (await client.get("/api/heatmap?date_from=2025-02-21")).json() == [[48, 16, 1]]
        assert (await client.get("/api/heatmap?date_from=2026-01-01&date_to=2025-01-01")).status_code == 422
        result = (await client.get("/api/ascents?geocoded=true&discipline=sport&area_id=23&limit=1")).json()
        assert len(result) == 1
        assert result[0]["route_url"] == "https://www.thecrag.com/route/42"
        stats = (await client.get("/api/stats")).json()
        assert stats["total_ascents"] == 3
        assert stats["unmapped_ascents"] == 1
        assert stats["areas"] == 1
        assert stats["routes"] == 2
        assert stats["last_sync_at"]
        options = (await client.get("/api/filters")).json()
        assert options["tick"] == [{"value": "flash", "label": "Flash"}, {"value": "custom", "label": "My Tick"}]
        assert options["grade"] == [{"value": "7a", "label": "7a", "band": 6}]
        assert (await client.post("/api/sync")).status_code == 403
        assert (await client.post("/api/sync", headers={"Origin": "https://example.org", "X-theCrag-Sync": "1"})).status_code == 403
        assert (await client.post("/api/sync", headers={"Origin": "http://localhost", "X-theCrag-Sync": "1"})).status_code == 502
        assert (await client.get("/api/stats")).json() == stats
        assert (await client.get("/api/sync/status")).json()["last_sync_status"] == "error"

        app.state.sync = synchronizer(db, lambda _: response([ascent(4, 101, route=route)]))
        result = await client.post("/api/sync", headers={"X-theCrag-Sync": "1"})
        assert result.status_code == 200
        assert result.json()["last_sync_epoch"] == 101
        assert (await client.get("/api/heatmap")).json() == [[48, 16, 3]]


def test_virtual_ascents_are_hidden_and_originals_retained(db):
    from thecrag_heatmap.queries import Filters, ascents, filter_options, heatmap, stats

    def recorded(identifier, name, stub=None, ancestor_stub=None):
        route = {
            "id": identifier, "grade": str(identifier),
            "ancestors": {
                "parent": {"id": identifier, "name": name, "geometry": [16, 48], "subType": "Gym"},
                "TLC": {"urlAncestorStub": ancestor_stub},
            },
        }
        if stub is not None:
            route["urlAncestorStub"] = stub
        return ascent(identifier, 100, route=route)

    rows = [
        recorded(1, "Kilter Board", stub="virtual"),
        recorded(2, "MoonBoard", ancestor_stub="virtual"),
        recorded(3, "Climbing gym", stub="austria"),
    ]
    synchronizer(db, lambda _: response(rows)).run()
    with db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM ascents").fetchone() == (3,)
    assert [row["id"] for row in ascents(db, Filters(), False, 100, 0)] == [3]
    assert heatmap(db, Filters()) == [(48, 16, 1)]
    assert stats(db, Filters())["total_ascents"] == 1
    assert filter_options(db)["area_id"] == [{"value": "3", "label": "Climbing gym"}]
