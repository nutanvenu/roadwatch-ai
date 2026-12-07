import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import ColumnElement, and_, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..analytics import count_map, rate, suppress, suppress_total, threshold_for
from ..audit import record
from ..config import get_settings
from ..db import get_session
from ..deps import Principal, require
from ..errors import ApiError
from ..models import AnalyticsSnapshot, Category, Report
from ..rbac import Perm
from ..redaction import csv_safe
from ..status import ReportStatus

router = APIRouter(prefix="/api/v1/staff/analytics", tags=["analytics"])

CAVEATS = [
    "Counts are citizen-submitted reports, not verified incidents.",
    "Report volume reflects who chooses to report and where; it is not a measure of "
    "actual incident frequency.",
    "Cells with fewer than the minimum count are suppressed to reduce re-identification risk.",
    "Locations are generalized to grid cells; exact points, plate text, contact details and "
    "raw descriptions are never included.",
]
CLOSED_STATUSES = ("closed", "resolved", "duplicate", "insufficient_evidence", "out_of_scope")


class Window:
    def __init__(self, date_from: datetime | None, date_to: datetime | None) -> None:
        now = datetime.now(UTC)
        self.end = (date_to or now).astimezone(UTC)
        self.start = (date_from or self.end - timedelta(days=90)).astimezone(UTC)
        if self.start >= self.end:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "date_from must be before date_to",
                [{"field": "date_from", "message": "Must be before date_to"}],
            )
        if self.end - self.start > timedelta(days=732):
            raise ApiError(422, "VALIDATION_ERROR", "Date range is limited to two years")


def _filters(
    principal: Principal, window: Window, category_id: Any | None
) -> list[ColumnElement[bool]]:
    clauses: list[ColumnElement[bool]] = [
        Report.tenant_id == principal.tenant_id,
        Report.received_at >= window.start,
        Report.received_at < window.end,
        Report.status != ReportStatus.RECEIVED,
    ]
    if category_id is not None:
        clauses.append(Report.category_id == category_id)
    return clauses


async def _category_id(session: AsyncSession, principal: Principal, key: str | None) -> Any:
    if not key:
        return None
    category = await session.scalar(
        select(Category).where(Category.tenant_id == principal.tenant_id, Category.key == key)
    )
    if category is None:
        raise ApiError(422, "UNKNOWN_CATEGORY", "Unknown category")
    return category.id


def _meta(principal: Principal, window: Window, threshold: int) -> dict[str, Any]:
    return {
        "date_from": window.start,
        "date_to": window.end,
        "min_cell_size": threshold,
        "caveats": CAVEATS,
        "demo_data": get_settings().demo_mode,
        "tenant": principal.tenant.slug,
    }


async def build_summary(
    session: AsyncSession, principal: Principal, window: Window, category_id: Any | None
) -> dict[str, Any]:
    threshold = threshold_for(principal.tenant.config_json)
    where = and_(*_filters(principal, window, category_id))
    total = int(await session.scalar(select(func.count()).select_from(Report).where(where)) or 0)
    categories = (
        await session.scalars(
            select(Category)
            .where(Category.tenant_id == principal.tenant_id)
            .order_by(Category.sort_order)
        )
    ).all()
    by_cat = count_map(
        (
            await session.execute(
                select(Report.category_id, func.count()).where(where).group_by(Report.category_id)
            )
        ).all()
    )
    category_cells = [
        {"key": c.key, "label": c.label, "count": int(by_cat.get(c.id, 0))} for c in categories
    ]
    if by_cat.get(None):
        category_cells.append(
            {"key": "unclassified", "label": "Not yet classified", "count": int(by_cat[None])}
        )
    by_status = count_map(
        (
            await session.execute(
                select(Report.status, func.count()).where(where).group_by(Report.status)
            )
        ).all()
    )
    groups = {
        "awaiting_review": (
            "received",
            "screening",
            "awaiting_review",
            "in_review",
            "needs_information",
        ),
        "accepted_or_assigned": ("accepted_for_routing", "assigned"),
        "closed_or_resolved": CLOSED_STATUSES,
    }
    status_cells = [
        {
            "key": key,
            "label": key.replace("_", " "),
            "count": sum((int(by_status.get(s, 0)) for s in statuses), 0),
        }
        for key, statuses in groups.items()
    ]
    local = func.timezone(principal.tenant.timezone, Report.received_at)
    hour_rows = count_map(
        (
            await session.execute(
                select((func.floor(extract("hour", local) / 4)).label("b"), func.count())
                .where(where)
                .group_by("b")
            )
        ).all()
    )
    hour_cells = [
        {
            "key": f"{b * 4:02d}-{b * 4 + 4:02d}",
            "label": f"{b * 4:02d}:00–{b * 4 + 3:02d}:59",
            "count": int(hour_rows.get(float(b), hour_rows.get(b, 0))),
        }
        for b in range(6)
    ]
    duplicates = int(by_status.get("duplicate", 0))
    out_of_scope = int(by_status.get("out_of_scope", 0))
    unknown_location = int(
        await session.scalar(
            select(func.count())
            .select_from(Report)
            .where(where, Report.location_method == "unknown")
        )
        or 0
    )
    reviewed = (
        await session.execute(
            select(
                func.count(),
                func.percentile_cont(0.5).within_group(
                    extract("epoch", Report.first_reviewed_at - Report.received_at)
                ),
            ).where(where, Report.first_reviewed_at.isnot(None))
        )
    ).one()
    reviewed_count = int(reviewed[0] or 0)
    median_hours = (
        round(float(reviewed[1]) / 3600, 1)
        if reviewed[1] is not None and reviewed_count >= threshold
        else None
    )
    return {
        "meta": _meta(principal, window, threshold),
        "total_reports": suppress_total(total, threshold),
        "by_category": suppress(category_cells, threshold),
        "by_status_group": suppress(status_cells, threshold),
        "by_time_of_day": suppress(hour_cells, threshold),
        "duplicate_rate": rate(duplicates, total, threshold),
        "out_of_scope_rate": rate(out_of_scope, total, threshold),
        "location_unknown_rate": rate(unknown_location, total, threshold),
        "median_hours_to_first_review": median_hours,
    }


@router.get("/summary")
async def summary(
    principal: Principal = Depends(require(Perm.ANALYTICS_READ)),
    session: AsyncSession = Depends(get_session),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    category: str | None = Query(default=None, max_length=64),
) -> dict[str, Any]:
    window = Window(date_from, date_to)
    return await build_summary(
        session, principal, window, await _category_id(session, principal, category)
    )


@router.get("/map")
async def map_cells(
    principal: Principal = Depends(require(Perm.ANALYTICS_READ)),
    session: AsyncSession = Depends(get_session),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    category: str | None = Query(default=None, max_length=64),
) -> dict[str, Any]:
    window = Window(date_from, date_to)
    threshold = threshold_for(principal.tenant.config_json)
    cell = max(0.005, float(principal.tenant.config_json.get("map_grid_degrees", 0.01)))
    category_id = await _category_id(session, principal, category)
    lat_bin = func.floor(Report.latitude / cell).label("lat_bin")
    lon_bin = func.floor(Report.longitude / cell).label("lon_bin")
    rows = (
        await session.execute(
            select(lat_bin, lon_bin, func.count())
            .where(*_filters(principal, window, category_id), Report.latitude.isnot(None))
            .group_by(lat_bin, lon_bin)
        )
    ).all()
    cells, suppressed_cells = [], 0
    for lat_index, lon_index, count in rows:
        if int(count) < threshold:
            suppressed_cells += 1
            continue
        south, west = float(lat_index) * cell, float(lon_index) * cell
        cells.append(
            {
                "count": int(count),
                "center": [round(south + cell / 2, 5), round(west + cell / 2, 5)],
                "bounds": [
                    [round(south, 5), round(west, 5)],
                    [round(south + cell, 5), round(west + cell, 5)],
                ],
            }
        )
    return {
        "meta": _meta(principal, window, threshold),
        "grid_degrees": cell,
        "cells": cells,
        "suppressed_cells": suppressed_cells,
    }


@router.get("/trends")
async def trends(
    principal: Principal = Depends(require(Perm.ANALYTICS_READ)),
    session: AsyncSession = Depends(get_session),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    category: str | None = Query(default=None, max_length=64),
) -> dict[str, Any]:
    window = Window(date_from, date_to)
    threshold = threshold_for(principal.tenant.config_json)
    category_id = await _category_id(session, principal, category)
    week = func.date_trunc("week", func.timezone(principal.tenant.timezone, Report.received_at))
    rows = (
        await session.execute(
            select(week.label("week"), func.count())
            .where(*_filters(principal, window, category_id))
            .group_by("week")
            .order_by("week")
        )
    ).all()
    series = [
        {"key": r[0].date().isoformat(), "label": r[0].date().isoformat(), "count": int(r[1])}
        for r in rows
    ]
    return {"meta": _meta(principal, window, threshold), "weekly": suppress(series, threshold)}


@router.get("/export.csv")
async def export_csv(
    principal: Principal = Depends(require(Perm.ANALYTICS_EXPORT)),
    session: AsyncSession = Depends(get_session),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Response:
    window = Window(date_from, date_to)
    data = await build_summary(session, principal, window, None)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["# Aggregate report counts – citizen-submitted, not verified incidents"])
    writer.writerow(["# Cells under", data["meta"]["min_cell_size"], "are suppressed"])
    writer.writerow(["dimension", "key", "label", "count", "suppressed"])
    for dimension in ("by_category", "by_status_group", "by_time_of_day"):
        for cell in data[dimension]:
            writer.writerow(
                [
                    dimension,
                    csv_safe(cell["key"]),
                    csv_safe(cell["label"]),
                    "" if cell["count"] is None else cell["count"],
                    cell["suppressed"],
                ]
            )
    session.add(
        AnalyticsSnapshot(
            tenant_id=principal.tenant_id,
            period=f"{window.start.date()}..{window.end.date()}",
            dimensions={"export": ["by_category", "by_status_group", "by_time_of_day"]},
            metrics={"total_reports": data["total_reports"]},
        )
    )
    await record(
        session,
        principal.actor,
        "analytics.exported",
        "analytics",
        None,
        {"date_from": window.start.isoformat(), "date_to": window.end.isoformat()},
    )
    await session.commit()
    return Response(
        buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="roadwatch-aggregate.csv"'},
    )
