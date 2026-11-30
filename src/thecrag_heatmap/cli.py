import argparse
import json
import logging

import uvicorn

from thecrag_heatmap.api_client import APIError
from thecrag_heatmap.config import Settings
from thecrag_heatmap.database import Database, SyncBusy
from thecrag_heatmap.queries import Filters, stats
from thecrag_heatmap.sync import Synchronizer


def main():
    parser = argparse.ArgumentParser(prog="thecrag-heatmap")
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser("sync", help="Sync the logbook")
    sync.add_argument("--full", action="store_true", help="Fetch every page without a since timestamp")
    serve = commands.add_parser("serve", help="Start the local web server")
    serve.add_argument("--port", type=int, default=8000)
    commands.add_parser("status", help="Show sync status and statistics")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.command == "serve":
        uvicorn.run("thecrag_heatmap.main:app", host="127.0.0.1", port=args.port, proxy_headers=False)
        return 0
    settings = Settings.load()
    db = Database(settings.db_path)
    synchronizer = Synchronizer(db, settings.api_key)
    try:
        if args.command == "sync":
            result = synchronizer.run(full=args.full)
        else:
            result = {**db.status(), **stats(db, Filters()), "running": synchronizer.running()}
    except (APIError, SyncBusy) as exc:
        parser.exit(1, f"{exc}\n")
    except KeyboardInterrupt:
        return 130
    print(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    return 0
