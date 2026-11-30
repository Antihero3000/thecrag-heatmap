import logging
from dataclasses import dataclass, field
from uuid import uuid4

import httpx

from thecrag_heatmap.api_client import APIClient, APIError
from thecrag_heatmap.database import SyncBusy
from thecrag_heatmap.models import ascent_record

LOG = logging.getLogger(__name__)


@dataclass
class Download:
    received: int = 0
    records: dict = field(default_factory=dict)

    def fetch(self, api, since):
        page = 1
        while True:
            result = api.get_page(page, since)
            self.received += len(result.ascents)
            if page == 1:
                total, size = result.total, result.size
            if (result.total, result.size) != (total, size):
                raise APIError("Pagination changed during the download. Please sync again.")
            for raw in result.ascents:
                try:
                    record = ascent_record(raw)
                except ValueError:
                    raise APIError("An ascent contains invalid JSON data.") from None
                if record["id"] in self.records:
                    raise APIError("A duplicate ascent ID appeared in the download. Please sync again.")
                self.records[record["id"]] = record
            if page * size >= total:
                return
            page += 1


class Synchronizer:
    def __init__(self, db, key, client_factory=httpx.Client):
        self.db = db
        self.key = key
        self.client_factory = client_factory

    def running(self):
        try:
            with self.db.lock("sync", blocking=False):
                return False
        except SyncBusy:
            return True

    def run(self, full=False):
        with self.db.lock("sync", blocking=False), self.client_factory() as client:
            api = APIClient(self.key, client)
            download = Download()
            run_id = uuid4()
            with self.db.connect() as connection:
                cursor, last_success = connection.execute(
                    "SELECT last_sync_epoch, last_sync_at FROM sync_state"
                ).fetchone()
                connection.execute("""
                    UPDATE sync_history SET status = 'interrupted', ended_at = current_timestamp,
                        error = 'The previous sync was interrupted.' WHERE status = 'running'
                """)
                connection.execute("""
                    INSERT INTO sync_history (id, started_at, status)
                    VALUES (?, current_timestamp, 'running')
                """, [run_id])
            since = None if full or last_success is None else (cursor or 0) - 1
            LOG.info("Sync started, since=%s", since)
            try:
                download.fetch(api, since)
                records = list(download.records.values())
                highest = max((record["epoch"] for record in records), default=None)
                next_cursor = max((epoch for epoch in (cursor, highest) if epoch is not None), default=None)
                with self.db.connect() as connection:
                    connection.begin()
                    inserted, updated = self.db.upsert(connection, records)
                    connection.execute("""
                        UPDATE sync_state SET last_sync_epoch = ?, last_sync_at = current_timestamp,
                            last_sync_status = 'success', last_sync_count = ?, last_error = NULL
                    """, [next_cursor, download.received])
                    connection.execute("""
                        UPDATE sync_history SET ended_at = current_timestamp, api_requests = ?,
                            received = ?, inserted = ?, updated = ?, status = 'success' WHERE id = ?
                    """, [api.requests, download.received, inserted, updated, run_id])
                    connection.commit()
            except (Exception, KeyboardInterrupt) as exc:
                if isinstance(exc, APIError):
                    message = str(exc)
                elif isinstance(exc, KeyboardInterrupt):
                    message = "Sync interrupted."
                else:
                    message = "A local storage error prevented the sync from being saved."
                LOG.error("%s (%s)", message, type(exc).__name__)
                with self.db.connect() as connection:
                    connection.begin()
                    connection.execute("""
                        UPDATE sync_state SET last_sync_status = 'error', last_error = ?
                    """, [message])
                    connection.execute("""
                        UPDATE sync_history SET ended_at = current_timestamp, api_requests = ?,
                            received = ?, status = 'error', error = ? WHERE id = ?
                    """, [api.requests, download.received, message, run_id])
                    connection.commit()
                if isinstance(exc, (APIError, KeyboardInterrupt)):
                    raise
                raise APIError(message) from None
            LOG.info("Sync complete: %d received, %d new, %d updated", download.received, inserted, updated)
            return {
                "received": download.received, "inserted": inserted, "updated": updated,
                "api_requests": api.requests, "last_sync_epoch": next_cursor,
            }
