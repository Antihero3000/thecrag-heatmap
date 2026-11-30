import httpx
import pytest

from conftest import ascent, response, synchronizer
from thecrag_heatmap.api_client import APIError
from thecrag_heatmap.database import SyncBusy


def test_initial_pagination_then_updates_and_boundary(db):
    calls = []
    replies = iter([
        response([ascent(1, 5), ascent(2, 10)], 1, 3, 2),
        response([ascent(3, 10)], 2, 3, 2),
        response([ascent(2, 10, markdown="same-second edit")], 1, 3, 1),
        response([ascent(4, 10)], 2, 3, 1),
        response([ascent(3, 10)], 3, 3, 1),
        response([ascent(2, 10, markdown="same-second edit"), ascent(4, 10)]),
        response([]),
    ])

    def handler(request):
        calls.append(dict(request.url.params))
        assert request.headers["X-CData-Key"] == "key=test-only"
        return next(replies)

    sync = synchronizer(db, handler)
    assert sync.run() == {
        "received": 3, "inserted": 3, "updated": 0, "api_requests": 2, "last_sync_epoch": 10,
    }
    assert calls == [{"page": "1"}, {"page": "2"}]
    assert sync.run() == {
        "received": 3, "inserted": 1, "updated": 1, "api_requests": 3, "last_sync_epoch": 10,
    }
    assert calls[2:5] == [{"page": str(page), "since": "9"} for page in (1, 2, 3)]
    assert sync.run()["updated"] == 0
    assert sync.run()["last_sync_epoch"] == 10
    with db.connect() as connection:
        assert connection.execute("SELECT id, markdown FROM ascents ORDER BY id").fetchall() == [
            (1, None), (2, "same-second edit"), (3, None), (4, None),
        ]


def test_interrupted_import_keeps_cursor_and_retries_all_pages(db):
    synchronizer(db, lambda _: response([ascent(1, 10)])).run()
    before = db.status()
    calls = []

    def broken(request):
        calls.append(dict(request.url.params))
        if request.url.params["page"] == "1":
            return response([ascent(1, 20)], 1, 2, 1)
        return httpx.Response(503, headers={"Retry-After": "3600"})

    with pytest.raises(APIError, match="503"):
        synchronizer(db, broken).run()
    after = db.status()
    assert before["last_sync_at"] == after["last_sync_at"]
    assert after["last_sync_epoch"] == 10
    assert after["last_sync_status"] == "error"
    with db.connect() as connection:
        assert connection.execute("SELECT epoch FROM ascents").fetchone() == (10,)
        assert connection.execute("""
            SELECT api_requests, received, status FROM sync_history ORDER BY started_at DESC LIMIT 1
        """).fetchone() == (2, 1, "error")

    def fixed(request):
        assert request.url.params["since"] == "9"
        page = int(request.url.params["page"])
        return response([ascent(page, 20 + page)], page, 2, 1)

    assert synchronizer(db, fixed).run()["last_sync_epoch"] == 22
    assert calls == [{"page": "1", "since": "9"}, {"page": "2", "since": "9"}]


def test_full_sync_and_empty_initial_sync(db):
    calls = []

    def empty(request):
        calls.append(dict(request.url.params))
        return response([])

    sync = synchronizer(db, empty)
    assert sync.run()["last_sync_epoch"] is None
    assert sync.run()["received"] == 0
    assert sync.run(full=True)["received"] == 0
    assert calls == [{"page": "1"}, {"page": "1", "since": "-1"}, {"page": "1"}]
    synchronizer(db, lambda _: response([ascent(1, 10)])).run(full=True)
    synchronizer(db, empty).run(full=True)
    assert calls[-1] == {"page": "1"}
    assert db.status()["last_sync_epoch"] == 10


def test_parallel_sync_is_rejected(db):
    sync = synchronizer(db, lambda _: pytest.fail("Unexpected API request"))
    with db.lock("sync", blocking=False):
        assert sync.running()
        with pytest.raises(SyncBusy):
            sync.run()
    assert not sync.running()


def test_failed_database_commit_rolls_back_rows_and_cursor(db, monkeypatch):
    synchronizer(db, lambda _: response([ascent(1, 10)])).run()
    original = db.upsert

    def fail_after_upsert(connection, records):
        original(connection, records)
        raise RuntimeError("simulated storage error")

    monkeypatch.setattr(db, "upsert", fail_after_upsert)
    with pytest.raises(APIError, match="local storage error"):
        synchronizer(db, lambda _: response([ascent(1, 20), ascent(2, 20)])).run()
    assert db.status()["last_sync_epoch"] == 10
    with db.connect() as connection:
        assert connection.execute("SELECT id, epoch FROM ascents").fetchall() == [(1, 10)]


def test_duplicate_pages_fail_before_commit(db):
    def repeated(request):
        page = int(request.url.params["page"])
        return response([ascent(1, 10)], page, 2, 1)

    with pytest.raises(APIError, match="duplicate ascent ID"):
        synchronizer(db, repeated).run()
    assert db.status()["last_sync_epoch"] is None
