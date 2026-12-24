"""APScheduler wiring for recurring runs (EPIC-08).

An ``AsyncIOScheduler`` started with the FastAPI lifespan. Jobs are the ``schedules``
rows; each fires ``_fire`` which — unless a run is already in progress (overlap guard) —
creates a ``trigger='scheduled'`` run and executes the full pipeline in a worker thread.
The pipeline's own loop step then diffs against the previous run.

``cron`` is a standard 5-field crontab expression, or ``@every <n>s`` (interval, mainly
for tests / tight cadences).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from itertools import pairwise

import anyio
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.core.logging import get_logger
from app.datasources.base import get_datasource
from app.db.models import Schedule
from app.db.repos import CompetitorRepo, ScheduleRepo
from app.pipeline import run_pipeline
from app.run_control import RunInProgress, create_exclusive_run

log = get_logger(__name__)


_FIRES_CHECKED = 100


class InvalidCronError(ValueError):
    pass


_WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
_WEEKDAY_ITEM = re.compile(r"(?:(\*)|([0-7])(?:-([0-7]))?)(?:/([1-9]\d*))?")


def _name_weekdays(cron: str) -> str:
    """Spell out numeric weekdays. Cron counts from Sunday=0 but APScheduler from Monday=0,
    so passing "1" through would run a Monday schedule on Tuesday."""
    fields = cron.split()
    if len(fields) != 5 or fields[4] == "*":
        return cron
    days: set[int] = set()
    for item in fields[4].split(","):
        match = _WEEKDAY_ITEM.fullmatch(item)
        if match is None:  # already names, or invalid: APScheduler decides
            return cron
        star, first, last, step = match.groups()
        start = 0 if star else int(first)
        # As in cron, "2/3" means "from 2 to the end of the week, every 3".
        end = 6 if star or (step and not last) else int(last or first)
        if end < start:
            raise InvalidCronError(f"weekday range {item!r} runs backwards")
        days.update(day % 7 for day in range(start, end + 1, int(step or 1)))
    return " ".join([*fields[:4], ",".join(_WEEKDAYS[day] for day in sorted(days))])


def make_trigger(cron: str):
    cron = cron.strip()
    if cron.startswith("@every "):
        raw = cron.split(None, 1)[1].strip().rstrip("s")
        try:
            seconds = float(raw)
        except ValueError as exc:
            raise InvalidCronError(f"bad interval {cron!r}") from exc
        if seconds <= 0:
            raise InvalidCronError("interval must be positive")
        return IntervalTrigger(seconds=seconds)
    try:
        return CronTrigger.from_crontab(_name_weekdays(cron))
    except ValueError as exc:
        raise InvalidCronError(f"invalid cron expression {cron!r}: {exc}") from exc


def validate_cron(cron: str, *, min_interval_seconds: float = 0) -> None:
    """Raise ``InvalidCronError`` if ``cron`` is malformed, never fires, or fires too often."""
    trigger = make_trigger(cron)
    if min_interval_seconds <= 0:
        return
    if isinstance(trigger, IntervalTrigger):
        shortest = trigger.interval.total_seconds()
    else:
        # Uneven expressions ("0,1 6 * * *") hide a short gap, so look at several fires.
        now = datetime.now(UTC)
        fires = []
        previous = None
        for _ in range(_FIRES_CHECKED):
            fire = trigger.get_next_fire_time(previous, previous or now)
            if fire is None:
                break
            fires.append(fire)
            previous = fire + timedelta(microseconds=1)
        if not fires:
            raise InvalidCronError(f"{cron!r} never fires")
        gaps = [(b - a).total_seconds() for a, b in pairwise(fires)]
        shortest = min(gaps, default=float("inf"))
    if shortest < min_interval_seconds:
        raise InvalidCronError(
            f"{cron!r} fires more often than every {min_interval_seconds / 60:.0f} minutes"
        )


class SchedulerService:
    def __init__(self, session_factory, scheduler: AsyncIOScheduler | None = None) -> None:
        self.session_factory = session_factory
        self.scheduler = scheduler or AsyncIOScheduler()

    # -- lifecycle --------------------------------------------------- #
    def start(self) -> None:
        session = self.session_factory()
        try:
            for sched in ScheduleRepo(session).list_all(enabled_only=True):
                self._add_job(sched)
        finally:
            session.close()
        if not self.scheduler.running:
            self.scheduler.start()
        log.info("scheduler_started", jobs=len(self.scheduler.get_jobs()))

    def shutdown(self, wait: bool = False) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=wait)

    # -- job management -------------------------------------------- #
    def _job_id(self, schedule_id: int) -> str:
        return f"schedule-{schedule_id}"

    def _add_job(self, sched: Schedule) -> None:
        self.scheduler.add_job(
            self._fire,
            make_trigger(sched.cron),
            args=[sched.id],
            id=self._job_id(sched.id),
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    def sync_schedule(self, sched: Schedule) -> None:
        """Add / replace / remove a job to match a schedule row."""
        job_id = self._job_id(sched.id)
        existing = self.scheduler.get_job(job_id)
        if sched.enabled:
            self._add_job(sched)
        elif existing:
            self.scheduler.remove_job(job_id)

    def remove_schedule(self, schedule_id: int) -> None:
        job = self.scheduler.get_job(self._job_id(schedule_id))
        if job:
            self.scheduler.remove_job(self._job_id(schedule_id))

    def next_run_time(self, schedule_id: int):
        job = self.scheduler.get_job(self._job_id(schedule_id))
        return job.next_run_time if job else None

    # -- the job body -------------------------------------------- #
    async def _fire(self, schedule_id: int) -> None:
        run_id = self._start_scheduled_run(schedule_id)
        if run_id is not None:
            await anyio.to_thread.run_sync(run_pipeline, self.session_factory, run_id)

    def _start_scheduled_run(self, schedule_id: int) -> int | None:
        session = self.session_factory()
        try:
            sched = ScheduleRepo(session).get(schedule_id)
            if sched is None or not sched.enabled:
                return None
            competitors = CompetitorRepo(session).list_all(status="active")
            if not competitors:
                log.info("scheduled_run_skipped_no_competitors", schedule_id=schedule_id)
                return None
            # surfaces a bad adapter config early
            get_datasource(sched.adapter)
            try:
                run = create_exclusive_run(
                    session,
                    period_days=sched.period_days,
                    adapter=sched.adapter,
                    trigger="scheduled",
                )
            except RunInProgress as exc:
                log.info(
                    "scheduled_run_skipped_overlap",
                    schedule_id=schedule_id,
                    active_run=exc.run_id,
                )
                return None
            ScheduleRepo(session).set_last_run(schedule_id, run.id)
            session.commit()
            log.info("scheduled_run_created", schedule_id=schedule_id, run_id=run.id)
            return run.id
        finally:
            session.close()
