from dataclasses import dataclass
from datetime import date
from typing import Annotated

from fastapi import HTTPException, Query

from thecrag_heatmap.database import GEO

DISCIPLINE = """CASE lower(coalesce(route_style, climbed_gear_style))
    WHEN 'sport' THEN 'sport' WHEN 'trad' THEN 'trad'
    WHEN 'boulder' THEN 'boulder' ELSE 'other' END"""
FILTER_COLUMNS = {
    "year": "year(date_start)", "discipline": DISCIPLINE, "tick": "coalesce(tick_label, tick_name)",
    "grade": "route_grade", "grade_band": "route_grade_band",
    "area_id": "area_id", "country": "country",
}


@dataclass
class Filters:
    date_from: date | None = None
    date_to: date | None = None
    year: Annotated[int | None, Query(ge=1, le=9999)] = None
    discipline: Annotated[list[str] | None, Query()] = None
    tick: Annotated[list[str] | None, Query()] = None
    grade: Annotated[list[str] | None, Query()] = None
    grade_band: Annotated[int | None, Query(ge=1, le=2147483647)] = None
    area_id: Annotated[int | None, Query(ge=1, le=9223372036854775807)] = None
    country: str | None = None

    def where(self, geocoded=False):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise HTTPException(422, "The start date must be on or before the end date.")
        clauses = [GEO] if geocoded else []
        values = []
        for name, column in FILTER_COLUMNS.items():
            value = getattr(self, name)
            if isinstance(value, list):
                if value:
                    placeholders = ", ".join("?" for _ in value)
                    clauses.append(f"({column}) IN ({placeholders})")
                    values.extend(value)
            elif value is not None:
                clauses.append(f"({column}) = ?")
                values.append(value)
        if self.date_from:
            clauses.append("date_end >= ?")
            values.append(self.date_from)
        if self.date_to:
            clauses.append("date_start <= ?")
            values.append(self.date_to)
        return ("WHERE " + " AND ".join(clauses) if clauses else ""), values


def ascents(db, filters, geocoded, limit, offset):
    where, values = filters.where(geocoded)
    with db.connect() as connection:
        rows = db.rows(connection, f"""
            SELECT * EXCLUDE (raw_json, date_start, date_end, route_height, route_id, area_id),
                   route_id::VARCHAR AS route_id, area_id::VARCHAR AS area_id, route_height
            FROM visible_ascents {where}
            ORDER BY date_start DESC NULLS LAST, id DESC LIMIT ? OFFSET ?
        """, [*values, limit, offset])
    for row in rows:
        if row["route_id"]:
            row["route_url"] = f"https://www.thecrag.com/route/{row['route_id']}"
    return rows


def heatmap(db, filters):
    where, values = filters.where(geocoded=True)
    with db.connect() as connection:
        return connection.execute(f"""
            SELECT latitude, longitude, count(*) AS weight
            FROM visible_ascents {where} GROUP BY latitude, longitude ORDER BY latitude, longitude
        """, values).fetchall()


def stats(db, filters):
    where, values = filters.where()
    with db.connect() as connection:
        return db.rows(connection, f"""
            SELECT count(*) AS total_ascents, count(*) FILTER (WHERE {GEO}) AS geocoded_ascents,
                   count(*) - count(*) FILTER (WHERE {GEO}) AS unmapped_ascents,
                   count(DISTINCT route_id) AS routes, count(DISTINCT area_id) AS areas,
                   (SELECT last_sync_at FROM sync_state) AS last_sync_at
            FROM visible_ascents {where}
        """, values)[0]


def filter_options(db):
    columns = {
        "year": ("year(date_start)", "year(date_start)"),
        "discipline": (DISCIPLINE, DISCIPLINE),
        "tick": ("coalesce(tick_label, tick_name)", "coalesce(tick_name, tick_label)"),
        "area_id": ("area_id::VARCHAR", "coalesce(area_name, area_id::VARCHAR)"),
        "country": ("country", "country"),
    }
    with db.connect() as connection:
        options = {
            name: db.rows(connection, f"""
                SELECT {value} AS value, min({label}) AS label FROM visible_ascents
                WHERE ({value}) IS NOT NULL GROUP BY 1 ORDER BY label, value
            """)
            for name, (value, label) in columns.items()
        }
        options["grade"] = db.rows(connection, """
            SELECT route_grade AS value, route_grade AS label, min(route_grade_band) AS band
            FROM visible_ascents WHERE route_grade IS NOT NULL GROUP BY route_grade
            ORDER BY band NULLS LAST, label
        """)
        return options
