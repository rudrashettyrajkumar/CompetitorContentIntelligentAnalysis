"""Read-only result sections for a completed run (EPIC-07)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.auth import IsAdmin, can_view_run
from app.api.deps import get_session
from app.api.results_service import PostQuery, ResultsService, RunNotFound

router = APIRouter(prefix="/api/results", tags=["results"])
SessionDep = Annotated[Session, Depends(get_session)]


def _results(run_id: int, session: SessionDep, is_admin: IsAdmin) -> ResultsService:
    """The service for a finished run this caller may see (else 404, or 409 if unfinished)."""
    svc = ResultsService(session)
    if not can_view_run(svc.require_run(run_id), is_admin):
        raise RunNotFound(str(run_id))  # same answer as a run that does not exist
    svc.require_completed_run(run_id)
    return svc


ResultsDep = Annotated[ResultsService, Depends(_results)]


@router.get("/{run_id}/summary")
def summary(run_id: int, svc: ResultsDep):
    return svc.summary(run_id)


@router.get("/{run_id}/posts")
def posts(
    run_id: int,
    svc: ResultsDep,
    limit: int = Query(50, ge=1, le=100000),
    offset: int = Query(0, ge=0),
    competitor_id: int | None = None,
    format: str | None = None,
    topic: str | None = None,
    sort: str = "engagement_score",
    order: str = Query("desc", pattern="^(asc|desc)$"),
):
    q = PostQuery(
        limit=limit,
        offset=offset,
        competitor_id=competitor_id,
        format=format,
        topic=topic,
        sort=sort,
        order=order,
    )
    return svc.posts(run_id, q)


@router.get("/{run_id}/formats")
def formats(run_id: int, svc: ResultsDep):
    return svc.formats(run_id)


@router.get("/{run_id}/topics")
def topics(run_id: int, svc: ResultsDep):
    return svc.topics(run_id)


@router.get("/{run_id}/ctas")
def ctas(run_id: int, svc: ResultsDep):
    return svc.ctas(run_id)


@router.get("/{run_id}/keywords")
def keywords(run_id: int, svc: ResultsDep):
    return svc.keywords(run_id)


@router.get("/{run_id}/campaigns")
def campaigns(run_id: int, svc: ResultsDep):
    return svc.campaigns(run_id)


@router.get("/{run_id}/profiles")
def profiles(run_id: int, svc: ResultsDep):
    return svc.profiles(run_id)


@router.get("/{run_id}/cross")
def cross(run_id: int, svc: ResultsDep):
    return svc.cross(run_id)


@router.get("/{run_id}/top-content")
def top_content(run_id: int, svc: ResultsDep):
    return svc.top_content(run_id)


@router.get("/{run_id}/strategy")
def strategy(run_id: int, svc: ResultsDep):
    return svc.strategy(run_id)


@router.get("/{run_id}/opportunities")
def opportunities(run_id: int, svc: ResultsDep):
    return svc.opportunities(run_id)


@router.get("/{run_id}/calendar")
def calendar(run_id: int, svc: ResultsDep):
    return svc.calendar(run_id)


@router.get("/{run_id}/diff")
def diff(run_id: int, svc: ResultsDep):
    """Period-over-period diff + change report (EPIC-08); null when the run has none."""
    return {"diff": svc.diff(run_id), "change_report": svc.change_report(run_id)}
