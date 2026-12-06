"""Wet-test analytics for admins (spec v0.3 section 6): summary, drill-down list and CSV export.

Codes, counts and document ids only; the document itself opens in the existing document panel.
"""
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Query, Request, Response

from .. import analytics
from .deps import auth, error, factory_of, require_staff
from .staff import require_admin

router = APIRouter()


def _admin(request, db):
    a = auth(request, db)
    require_staff(a)
    require_admin(db, a)
    return a


def _moment(value, name):
    """Unix seconds (what the screen sends), or a YYYY-MM-DD date (UTC midnight)."""
    if value is None or value == '':
        return None
    try:
        return float(value)
    except ValueError:
        pass
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise error(422, 'bad_range', 'התאריך שנבחר אינו תקין')
    seconds = datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()
    return seconds + 86400 if name == 'to' else seconds     # a date in `to` includes that whole day


@router.get('/api/analytics/summary')
def summary(request: Request, start: str | None = Query(default=None, alias='from', max_length=32),
            end: str | None = Query(default=None, alias='to', max_length=32)):
    low, high = _moment(start, 'from'), _moment(end, 'to')
    if low is not None and high is not None and high < low:
        raise error(422, 'bad_range', 'תאריך הסיום מוקדם מתאריך ההתחלה')
    with factory_of(request)() as db:
        _admin(request, db)
        return analytics.summary(db, low, high)


@router.get('/api/analytics/documents')
def documents(request: Request, filter: Literal['failed', 'held', 'corrected', 'reader_used'] = 'held',
              limit: int = Query(default=50, ge=1, le=200), cursor: str | None = Query(default=None, max_length=12)):
    if cursor is not None and not cursor.isdigit():
        raise error(422, 'bad_cursor', 'הדף המבוקש אינו תקין; טענו את הרשימה מחדש')
    with factory_of(request)() as db:
        _admin(request, db)
        return analytics.documents(db, filter, limit, cursor)


@router.get('/api/analytics/export.csv')
def export_csv(request: Request):
    with factory_of(request)() as db:
        _admin(request, db)
        body = analytics.export_csv(db)
    return Response('﻿' + body, media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="tik-analytics.csv"'})
