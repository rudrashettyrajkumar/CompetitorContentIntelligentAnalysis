"""Runs share stored posts but keep their own metrics; older databases are backfilled."""

from datetime import datetime

import pytest
from sqlalchemy import func, select, text

from app.analysis.engagement import score_run
from app.api.results_service import ResultsService
from app.db.engine import build_engine, build_session_factory, init_db
from app.db.models import Post, RunPost
from app.db.repos import (
    AnalysisRepo,
    CompetitorRepo,
    InsightRepo,
    PostIntelligenceRepo,
    PostRepo,
    RunRepo,
)
from app.scheduler.diff import _same_campaign, diff_against_previous
from app.schemas.collection import RawPost
from app.schemas.intelligence import PostClassification


def _post(n, reactions=10):
    return RawPost(
        url=f"https://li/{n}",
        posted_at=datetime(2026, 8, 1),
        content=f"post {n}",
        reactions=reactions,
        comments=0,
        reposts=0,
    )


def _competitor(session):
    return CompetitorRepo(session).upsert(
        name="Acme", linkedin_url="https://www.linkedin.com/company/acme"
    )


def _run(session, posts, *, finish=True, **kwargs):
    fields = {"period_days": 30, "adapter": "mock", **kwargs}
    run = RunRepo(session).create(**fields)
    PostRepo(session).insert_new(
        run_id=run.id, competitor_id=_competitor(session).id, posts=posts, source_adapter="mock"
    )
    for post_id in PostRepo(session).ids_for_run(run.id):
        PostIntelligenceRepo(session).upsert(
            post_id,
            PostClassification(index=0, format="text_only", topic="ai", cta="none", keywords=[]),
            hashtags=[],
            prompt_versions={"v": 1},
        )
    score_run(session, run_id=run.id)
    if finish:
        RunRepo(session).finish(run.id)
    session.commit()
    return run


def test_later_run_sees_known_posts_with_its_own_metrics(db_session):
    first = _run(db_session, [_post(1, 10), _post(2, 20)])
    second = _run(db_session, [_post(1, 500), _post(3, 30)])

    assert PostRepo(db_session).count_all() == 3
    assert PostRepo(db_session).count_for_run(first.id) == 2
    assert PostRepo(db_session).count_for_run(second.id) == 2

    def scores(run):
        rows = AnalysisRepo(db_session).scored_rows_for_run(run.id)
        return {r.url: r.engagement_score for r in rows}

    assert scores(first) == {"https://li/1": 10, "https://li/2": 20}  # unchanged by run 2
    assert scores(second) == {"https://li/1": 500, "https://li/3": 30}


def test_linking_is_idempotent_within_a_run(db_session):
    run = _run(db_session, [_post(1), _post(1)])
    PostRepo(db_session).insert_new(
        run_id=run.id, competitor_id=1, posts=[_post(1, 99)], source_adapter="mock"
    )
    links = db_session.scalars(select(RunPost).where(RunPost.run_id == run.id)).all()
    assert [link.reactions for link in links] == [99]


@pytest.mark.parametrize(
    "other", [{"period_days": 90}, {"adapter": "import"}, {"competitor_ids": [7]}]
)
def test_only_like_for_like_runs_are_compared(db_session, other):
    baseline = _run(db_session, [_post(1)])
    _run(db_session, [_post(1)], **other)
    _run(db_session, [])  # collected nothing
    current = _run(db_session, [_post(1), _post(2)])

    diff = diff_against_previous(db_session, run_id=current.id).diff
    assert diff.baseline_run_id == baseline.id
    assert diff.new_posts == 1


def test_run_that_collected_nothing_reports_no_changes(db_session):
    _run(db_session, [_post(1)])
    empty = _run(db_session, [])
    assert diff_against_previous(db_session, run_id=empty.id).diff is None


def test_campaign_renamed_by_the_llm_is_not_new():
    class C:
        def __init__(self, name, post_ids, competitor_id=1):
            self.name, self.post_ids, self.competitor_id = name, post_ids, competitor_id

    assert _same_campaign(C("Cloud push", [1, 2, 3]), C("Cloud adoption drive", [1, 2, 4]))
    assert not _same_campaign(C("Cloud push", [1, 2, 3]), C("AI blitz", [3, 5, 6]))
    assert not _same_campaign(C("Launch", [1]), C("Launch", [1], competitor_id=2))


def test_existing_database_is_backfilled_without_losing_data(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    engine = build_engine(url)
    init_db(engine)
    session = build_session_factory(engine)()
    good = _run(session, [_post(1, 10), _post(2, 20)])
    empty = _run(session, [])  # what a repeat run looked like before the fix
    InsightRepo(session).put(empty.id, "period_diff", {"new_campaigns": ["bogus"]})
    session.commit()
    before = ResultsService(session).summary(good.id)
    good_id, empty_id = good.id, empty.id
    session.close()
    with engine.begin() as conn:  # rewind to the schema that had no link table
        conn.execute(text("DROP TABLE run_posts"))
    engine.dispose()

    engine = build_engine(url)
    init_db(engine)
    init_db(engine)  # a second startup must not duplicate links
    session = build_session_factory(engine)()
    assert session.scalar(select(func.count()).select_from(Post)) == 2
    assert session.scalar(select(func.count()).select_from(RunPost)) == 2
    assert ResultsService(session).summary(good_id) == before
    assert ResultsService(session).diff(empty_id) is None  # stored false diff is hidden
    session.close()
    engine.dispose()
