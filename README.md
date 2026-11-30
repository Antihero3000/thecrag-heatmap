# theCrag Heatmap

A local web app for your personal theCrag climbing logbook. FastAPI serves ascents stored in DuckDB for a Leaflet heatmap with an OpenStreetMap basemap.

![theCrag Heatmap dashboard with ascent statistics, filters, and an OpenStreetMap heatmap](docs/app-screenshot.png)

## Installation and API key

You need Linux (such as Fedora), Python 3.12 or later, and [uv](https://docs.astral.sh/uv/). Run these commands from the project directory.

```bash
uv sync --locked
cp .env.example .env
```

Create a personal key under **theCrag → Settings → API Keys** and add it to `.env`.

```dotenv
THECRAG_API_KEY=your-personal-api-key
```

An existing environment variable takes precedence. The app sends the key in the HTTP header required by the official [theCrag Personal API](https://www.thecrag.com/article/logbookreadapi). The key requires an active Supporter subscription and grants read access to your logbook, including private notes.

## Sync your logbook and open the map

```bash
uv run thecrag-heatmap sync
uv run thecrag-heatmap status
uv run thecrag-heatmap serve
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Use `serve --port 8080` to choose another port. **Sync now** runs the initial import or a subsequent sync from the browser. With no API key configured, the app can still show local data and reports the missing key when you try to sync.

The first import fetches all pages without `since`. Later runs use the same `since=last_sync_epoch-1` on every page. theCrag returns changes **after** that timestamp. The one-second overlap includes entries that become visible later with the same `epoch`. An empty initial import leaves the cursor unset. The next run uses `since=-1` to include valid Unix timestamps starting at zero.

The app fetches pages sequentially and checks page numbers, page sizes, total counts, and unique ascent IDs. After the download completes, it saves all upserts and the cursor in one transaction. A failed run can be retried from the existing cursor. A file lock prevents simultaneous syncs across the CLI and web server.

```bash
uv run thecrag-heatmap sync --full
```

A full sync fetches all pages again and saves new or updated entries. The Personal API documents neither deletion events nor a consistent snapshot across pages, so entries deleted on theCrag remain in the local database. The app stops if it detects a change in pagination. Concurrent logbook edits can require another sync.

The API has a weekly token budget. Check usage on theCrag's **API Keys** page. Network errors, HTTP 429, and server errors trigger up to two retries per page. If `Retry-After` requests a wait longer than 30 seconds, the app ends the run so you can retry later.

## Local data

The app creates `data/thecrag.duckdb` automatically. Set `THECRAG_DB_PATH` to choose a different path. Use a separate database file for each theCrag account. DuckDB stores structured ascent records, the complete original JSON for each ascent, sync state, and sync history.

The database can contain private notes. Git ignores `.env`, database files, write-ahead logs, and lock files. The web server binds to loopback, accepts local hostnames, and requires the `X-theCrag-Sync: 1` header for `POST /api/sync`. Browser requests must also come from the same origin.

## Map, coordinates, and filters

Ascents from virtual areas such as Kilter Board and MoonBoard are excluded from the map, lists, filter options, and statistics based on theCrag's `virtual` path. DuckDB retains the original records.

The app uses valid point coordinates from the route first, then the direct parent sector (`parent`), then the top-level crag (`TLC`). It skips country locations. The Personal API documentation lists area geometry without a coordinate example. The app accepts the longitude–latitude pairs observed in live theCrag imports, as well as GeoJSON Points and Features with point geometry, including JSON strings. Ascents without usable coordinates remain in the database.

Several routes can share one map location when only their common sector or crag has coordinates. The backend counts each ascent at that location. The map scales the aggregated counts logarithmically so differences remain visible even when one location has many more ascents.

Filter the heatmap by date range, year, discipline, ascent style, grade range, climbing area, and country. Discipline and ascent style support multiple selections. Partial dates such as `2025-02` are filtered by their possible date range and displayed at their original precision. The grade slider uses the grades in your data, ordered by theCrag's numeric `gradeBand` and then by grade label within each band.

The app serves Leaflet and Leaflet.heat locally. The browser loads visible basemap tiles from OpenStreetMap, and the local backend supplies the heatmap data.

## Local HTTP API

- `GET /api/ascents` returns ascents with `limit` (up to 1000), `offset`, and optional `geocoded=true`.
- `GET /api/heatmap` returns aggregated `[latitude, longitude, count]` triples.
- `GET /api/stats` returns counts and the time of the last successful sync.
- `GET /api/filters` returns available filter values and their display labels.
- `GET /api/sync/status` returns the cursor, sync status, and any error.
- `POST /api/sync` starts a sync and requires the `X-theCrag-Sync: 1` header.

The ascents, heatmap, and statistics endpoints support `date_from`, `date_to` (YYYY-MM-DD), `year`, `discipline`, `tick`, `grade`, `grade_band`, `area_id`, and `country`. Repeat `discipline`, `tick`, or `grade` to match any of the supplied values for that filter. Interactive API documentation is available at `/docs`.

## Tests

```bash
uv run pytest
```

The tests use mocked HTTP responses and temporary DuckDB files. They run without an API key or a connection to theCrag.
