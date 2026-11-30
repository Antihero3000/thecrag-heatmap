import httpx
import pytest

from thecrag_heatmap.database import Database
from thecrag_heatmap.sync import Synchronizer


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "logbook.duckdb")


def response(rows, page=1, total=None, size=250):
    return httpx.Response(200, json={"data": {
        "account": {}, "ascents": rows, "page": str(page),
        "numberAscents": len(rows) if total is None else total, "perPage": size,
    }})


def ascent(identifier, epoch, **fields):
    return {"id": identifier, "epoch": epoch, **fields}


def synchronizer(db, handler):
    return Synchronizer(db, "test-only", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
