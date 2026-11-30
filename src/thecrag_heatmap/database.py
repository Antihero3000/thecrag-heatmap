import fcntl
from contextlib import contextmanager

import duckdb

SCHEMA = """
CREATE TABLE IF NOT EXISTS ascents (
    id BIGINT PRIMARY KEY, epoch BIGINT NOT NULL,
    date VARCHAR, date_start DATE, date_end DATE, log_date VARCHAR,
    route_id BIGINT, route_name VARCHAR, route_grade VARCHAR, route_grade_band INTEGER,
    route_style VARCHAR, climbed_gear_style VARCHAR, tick_label VARCHAR, tick_name VARCHAR,
    route_stars DOUBLE, route_height JSON, area_id BIGINT, area_name VARCHAR, country VARCHAR,
    latitude DOUBLE, longitude DOUBLE, coordinate_source VARCHAR, markdown VARCHAR,
    raw_json JSON NOT NULL, synced_at TIMESTAMPTZ NOT NULL
);
CREATE VIEW IF NOT EXISTS visible_ascents AS
SELECT * FROM ascents
WHERE NOT EXISTS (
    SELECT 1 FROM unnest(json_extract_string(raw_json, [
        '$.route.urlAncestorStub',
        '$.route.ancestors.parent.urlAncestorStub',
        '$.route.ancestors.TLC.urlAncestorStub'
    ])) AS location(stub)
    WHERE lower(trim(stub, '/ ')) = 'virtual'
);
CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_sync_epoch BIGINT, last_sync_at TIMESTAMPTZ,
    last_sync_status VARCHAR NOT NULL, last_sync_count BIGINT NOT NULL, last_error VARCHAR
);
INSERT INTO sync_state VALUES (1, NULL, NULL, 'idle', 0, NULL) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS sync_history (
    id UUID PRIMARY KEY, started_at TIMESTAMPTZ NOT NULL, ended_at TIMESTAMPTZ,
    api_requests INTEGER NOT NULL DEFAULT 0, received BIGINT NOT NULL DEFAULT 0,
    inserted BIGINT NOT NULL DEFAULT 0, updated BIGINT NOT NULL DEFAULT 0,
    status VARCHAR NOT NULL, error VARCHAR
);
"""
GEO = "latitude IS NOT NULL AND longitude IS NOT NULL"


class SyncBusy(Exception):
    pass


class Database:
    def __init__(self, path):
        self.path = path.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute(SCHEMA)

    @contextmanager
    def lock(self, kind, blocking=True):
        with self.path.with_suffix(self.path.suffix + f".{kind}.lock").open("ab") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            except BlockingIOError:
                raise SyncBusy("A sync is already in progress.") from None
            yield

    @contextmanager
    def connect(self):
        with self.lock("db"), duckdb.connect(str(self.path)) as connection:
            yield connection

    @staticmethod
    def rows(connection, query, params=None):
        result = connection.execute(query, params)
        columns = [column[0] for column in result.description]
        return [dict(zip(columns, row)) for row in result.fetchall()]

    def status(self):
        with self.connect() as connection:
            return self.rows(connection, "SELECT * EXCLUDE(id) FROM sync_state")[0]

    @staticmethod
    def upsert(connection, records):
        if not records:
            return 0, 0
        columns = list(records[0])
        names = ", ".join(columns)
        values = ", ".join("?" for _ in columns)
        connection.execute("CREATE TEMP TABLE incoming AS FROM ascents LIMIT 0")
        connection.executemany(
            f"INSERT INTO incoming ({names}, synced_at) VALUES ({values}, current_timestamp)",
            [tuple(record[column] for column in columns) for record in records],
        )
        new, updated = connection.execute("""
            SELECT count(*) FILTER (WHERE a.id IS NULL),
                   count(*) FILTER (WHERE a.id IS NOT NULL AND
                       (i.epoch > a.epoch OR (i.epoch = a.epoch AND i.raw_json <> a.raw_json)))
            FROM incoming i LEFT JOIN ascents a USING (id)
        """).fetchone()
        assignments = ", ".join(f"{column} = excluded.{column}" for column in columns if column != "id")
        connection.execute(f"""
            INSERT INTO ascents SELECT * FROM incoming
            ON CONFLICT (id) DO UPDATE SET {assignments}, synced_at = excluded.synced_at
            WHERE excluded.epoch > ascents.epoch OR
                  (excluded.epoch = ascents.epoch AND excluded.raw_json <> ascents.raw_json)
        """)
        return new, updated
