"""Schedule management routes (EPIC-08)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import require_admin
from app.api.deps import get_session
from app.config.settings import get_app_config
from app.core.logging import get_logger
from app.datasources.base import get_datasource, validate_period_days
from app.db.repos import ScheduleRepo
from app.scheduler.service import validate_cron

log = get_logger(__name__)
router = APIRouter(prefix="/api/schedule", tags=["schedule"], dependencies=[Depends(require_admin)])
SessionDep = Annotated[Session, Depends(get_session)]


# Each run costs LLM quota, so the API refuses schedules that would run back to back.
MIN_INTERVAL_SECONDS = 15 * 60
MAX_SCHEDULES = 20


class ScheduleCreate(BaseModel):
    cron: str = Field(
        default_factory=lambda: get_app_config().loop.get("default_cron", "0 6 * * 1"),
        max_length=120,
    )
    period_days: int = 30
    adapter: str = "mock"
    enabled: bool = True


class ScheduleOut(BaseModel):
    id: int
    cron: str
    period_days: int
    adapter: str
    enabled: bool
    last_run_id: int | None
    next_run_at: str | None


def _scheduler(request: Request):
    return getattr(request.app.state, "scheduler", None)


def _out(row, request: Request) -> ScheduleOut:
    svc = _scheduler(request)
    nxt = svc.next_run_time(row.id) if svc else None
    return ScheduleOut(
        id=row.id,
        cron=row.cron,
        period_days=row.period_days,
        adapter=row.adapter,
        enabled=row.enabled,
        last_run_id=row.last_run_id,
        next_run_at=nxt.isoformat() if nxt else None,
    )


@router.post("", response_model=ScheduleOut, status_code=201)
def create_schedule(body: ScheduleCreate, request: Request, session: SessionDep) -> ScheduleOut:
    try:
        validate_cron(body.cron, min_interval_seconds=MIN_INTERVAL_SECONDS)
        validate_period_days(body.period_days)
        adapter = get_datasource(body.adapter).name
    except (ValueError, RuntimeError) as exc:  # InvalidCronError is a ValueError
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if len(ScheduleRepo(session).list_all()) >= MAX_SCHEDULES:
        raise HTTPException(status_code=409, detail=f"At most {MAX_SCHEDULES} schedules")

    row = ScheduleRepo(session).create(
        cron=body.cron,
        period_days=body.period_days,
        adapter=adapter,
        enabled=body.enabled,
    )
    session.commit()
    svc = _scheduler(request)
    if svc:
        svc.sync_schedule(row)
    log.info("schedule_created", schedule_id=row.id, cron=row.cron)
    return _out(row, request)


@router.get("", response_model=list[ScheduleOut])
def list_schedules(request: Request, session: SessionDep) -> list[ScheduleOut]:
    return [_out(r, request) for r in ScheduleRepo(session).list_all()]


@router.delete("/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: int, request: Request, session: SessionDep) -> None:
    if not ScheduleRepo(session).delete(schedule_id):
        raise HTTPException(status_code=404, detail=f"No schedule {schedule_id}")
    session.commit()
    svc = _scheduler(request)
    if svc:
        svc.remove_schedule(schedule_id)
