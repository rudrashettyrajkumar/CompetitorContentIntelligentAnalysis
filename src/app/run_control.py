"""Creating runs, one at a time.

Manual and scheduled runs both come through ``create_exclusive_run``. The app runs as a
single process (see docs/deployment.md), so a process-wide lock closes the gap between
checking for an active run and inserting the new one.
"""

from __future__ import annotations

from threading import Lock

from sqlalchemy.orm import Session

from app.db.models import Run
from app.db.repos import RunRepo

_create_lock = Lock()


class RunInProgress(RuntimeError):
    def __init__(self, run_id: int) -> None:
        self.run_id = run_id
        super().__init__(f"Run {run_id} is still in progress")


def create_exclusive_run(session: Session, **fields) -> Run:
    """Create and commit a pending run, or raise ``RunInProgress``."""
    with _create_lock:
        active = RunRepo(session).any_in_progress()
        if active is not None:
            raise RunInProgress(active.id)
        run = RunRepo(session).create(**fields)
        session.commit()
        return run
