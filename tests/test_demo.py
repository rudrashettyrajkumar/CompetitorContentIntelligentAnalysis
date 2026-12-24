"""Demo seeding only adds rows, and leaves any database it does not own untouched."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError

from app import demo
from app.config.settings import get_settings
from app.db.engine import build_engine, build_session_factory, init_db
from app.db.models import Base
from app.db.repos import CompetitorRepo, InsightRepo, PostRepo, RunRepo

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path.as_posix()}/demo.db"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()

    def _never(*_args, **_kwargs):
        raise AssertionError("the demo must never drop tables")

    monkeypatch.setattr(Base.metadata, "drop_all", _never)
    yield url
    get_settings.cache_clear()


@pytest.fixture
def open_session(db_url):
    engine = build_engine(db_url)
    init_db(engine)
    session = build_session_factory(engine)()
    yield session
    session.close()
    engine.dispose()


def test_seeds_an_empty_database_once(db_url, open_session):
    assert demo.main(["--if-empty"]) == 0
    assert demo.main(["--if-empty"]) == 0
    runs = RunRepo(open_session).list_all()
    assert [(r.trigger, r.status) for r in runs] == [("demo", "completed")]
    assert PostRepo(open_session).count_for_run(runs[0].id) > 0


def test_running_the_demo_again_adds_a_comparable_run(db_url, open_session):
    demo.main([])
    demo.main([])
    newest, oldest = sorted(RunRepo(open_session).list_all(), key=lambda r: -r.id)
    counts = [PostRepo(open_session).count_for_run(r.id) for r in (oldest, newest)]
    assert counts[0] == counts[1] > 0
    diff = InsightRepo(open_session).get_payload(newest.id, "period_diff")
    assert diff["baseline_run_id"] == oldest.id


def test_demo_run_never_includes_uploaded_competitors(db_url, open_session):
    demo.main([])
    real = CompetitorRepo(open_session).upsert(
        name="Real Co", linkedin_url="https://www.linkedin.com/company/real"
    )
    open_session.commit()
    demo.main([])
    assert PostRepo(open_session).list_for_competitor(real.id) == []


def test_interrupted_first_seed_is_retried(db_url, open_session):
    RunRepo(open_session).create(period_days=30, adapter="mock", trigger="demo")
    open_session.commit()
    demo.main(["--if-empty"])
    open_session.expire_all()
    assert "completed" in [r.status for r in RunRepo(open_session).list_all()]


@pytest.mark.parametrize("args", [[], ["--if-empty"]])
@pytest.mark.parametrize("content", ["run", "competitor"])
def test_real_data_is_left_alone(db_url, open_session, args, content):
    if content == "run":
        RunRepo(open_session).create(period_days=30, adapter="apify")
    else:
        CompetitorRepo(open_session).upsert(
            name="Real Co", linkedin_url="https://www.linkedin.com/company/real"
        )
    open_session.commit()
    before = (
        len(RunRepo(open_session).list_all()),
        len(CompetitorRepo(open_session).list_all(status=None)),
    )
    assert demo.main(args) == 0
    open_session.expire_all()
    assert before == (
        len(RunRepo(open_session).list_all()),
        len(CompetitorRepo(open_session).list_all(status=None)),
    )


def test_database_error_writes_nothing_and_hides_the_url(db_url, open_session, monkeypatch, capsys):
    def _fail(_self):
        raise OperationalError("select 1", {}, Exception("password=hunter2"))

    monkeypatch.setattr(RunRepo, "list_all", _fail)
    assert demo.main(["--if-empty"]) == 1
    assert "hunter2" not in "".join(capsys.readouterr())
    monkeypatch.undo()
    assert RunRepo(open_session).list_all() == []


def test_entrypoint_seeds_and_then_starts_the_server(tmp_path):
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no POSIX shell")
    db = tmp_path / "boot.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{db.as_posix()}",
        "SEED_DEMO": "true",
        "PYTHONIOENCODING": "utf-8",  # Windows pipes default to cp1252
        "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]]),
    }

    def boot(**extra):
        return subprocess.run(
            [sh, "docker-entrypoint.sh", "echo", "SERVER-STARTED"],
            cwd=PROJECT_ROOT,
            env={**env, **extra},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )

    first = boot()
    assert "SERVER-STARTED" in first.stdout, first.stderr
    assert "opportunities" in first.stdout
    assert "already there" in boot().stdout

    broken = boot(DATABASE_URL="postgresql://u:hunter2@127.0.0.1:1/none")
    assert "SERVER-STARTED" in broken.stdout
    assert "seeding failed" in broken.stdout
    assert "hunter2" not in broken.stdout + broken.stderr
