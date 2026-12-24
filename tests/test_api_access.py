"""Who may do what, and the request limits."""

import asyncio
import time

import httpx
import pytest

from app.api import auth, main
from app.api.limits import client_address
from app.config.settings import Settings, get_settings
from app.db.repos import CompetitorRepo, PostRepo, RunRepo
from app.schemas.collection import RawPost
from conftest import ADMIN_HEADERS, ADMIN_TOKEN


@pytest.fixture
async def make_client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path.as_posix()}/api.db")
    monkeypatch.setenv("LLM_FAKE_MODE", "true")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path / "none")
    stack = []

    async def _make(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, str(value))
        get_settings.cache_clear()
        app = main.create_app()
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test.local"
        )
        client.app = app
        stack.append((client, lifespan))
        return client

    yield _make
    for client, lifespan in reversed(stack):
        await client.aclose()
        await lifespan.__aexit__(None, None, None)


def _seed(client):
    """One demo run and one private run, each with its own competitor and post."""
    ids = {}
    with client.app.state.session_factory.begin() as session:
        for kind, trigger in (("demo", "demo"), ("private", "manual")):
            comp = CompetitorRepo(session).upsert(
                name=kind, linkedin_url=f"https://www.linkedin.com/company/{kind}"
            )
            run = RunRepo(session).create(period_days=30, adapter="mock", trigger=trigger)
            PostRepo(session).insert_new(
                run_id=run.id,
                competitor_id=comp.id,
                posts=[RawPost(url=f"https://li/{kind}", posted_at="2026-08-01", content=kind)],
                source_adapter="mock",
            )
            RunRepo(session).finish(run.id)
            ids[kind] = (run.id, comp.id)
    return ids


# Every API route is listed here, so a new one fails the test until someone classifies it.
PUBLIC = {
    ("GET", "/api/health"),
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"),
}
DEMO_ONLY = {
    ("GET", "/api/competitors"),
    ("GET", "/api/competitors/{competitor_id}"),
    ("GET", "/api/runs"),
    ("GET", "/api/runs/{run_id}"),
    ("GET", "/api/exports/{run_id}.json"),
    ("GET", "/api/exports/{run_id}.xlsx"),
}
ADMIN = {
    ("POST", "/api/competitors/upload"),
    ("DELETE", "/api/competitors/{competitor_id}"),
    ("POST", "/api/runs"),
    ("GET", "/api/schedule"),
    ("POST", "/api/schedule"),
    ("DELETE", "/api/schedule/{schedule_id}"),
}


async def test_every_route_enforces_its_access_level(make_client):
    client = await make_client()
    run_id, comp_id = _seed(client)["private"]
    paths = client.app.openapi()["paths"]
    routes = {(m.upper(), p) for p, methods in paths.items() for m in methods}
    results = {r for r in routes if r[1].startswith("/api/results/{run_id}/")}
    assert len(results) >= 12
    assert routes == PUBLIC | DEMO_ONLY | ADMIN | results

    def url(path):
        return path.format(run_id=run_id, competitor_id=comp_id, schedule_id=1)

    for method, path in ADMIN:
        resp = await client.request(method, url(path), json={}, headers={})
        # the body is checked before access, so an upload without a file may be a 422
        assert resp.status_code in ({401, 422} if "upload" in path else {401}), (method, path)
    for method, path in results | {r for r in DEMO_ONLY if "{" in r[1]}:
        assert (await client.request(method, url(path))).status_code == 404, path
    upload = {"file": ("a.xlsx", b"x")}
    assert (await client.post("/api/competitors/upload", files=upload)).status_code == 401


async def test_visitors_see_demo_data_only(make_client):
    client = await make_client()
    ids = _seed(client)
    demo_run, demo_comp = ids["demo"]
    assert [r["id"] for r in (await client.get("/api/runs")).json()] == [demo_run]
    assert [c["id"] for c in (await client.get("/api/competitors")).json()] == [demo_comp]
    assert (await client.get(f"/api/results/{demo_run}/summary")).status_code == 200
    assert (await client.get(f"/api/exports/{demo_run}.json")).status_code == 200

    everything = await client.get("/api/runs", headers=ADMIN_HEADERS)
    assert len(everything.json()) == 2
    private = f"/api/results/{ids['private'][0]}/summary"
    assert (await client.get(private, headers=ADMIN_HEADERS)).status_code == 200


async def test_sign_in_and_out(make_client):
    client = await make_client()
    bad = await client.post("/api/auth/login", json={"token": "wrong"})
    assert bad.status_code == 401 and "set-cookie" not in bad.headers

    good = await client.post("/api/auth/login", json={"token": ADMIN_TOKEN})
    cookie = good.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    assert ADMIN_TOKEN not in cookie
    assert (await client.get("/api/auth/me")).json()["signed_in"] is True
    assert (await client.get("/api/schedule")).status_code == 200

    cross_site = await client.delete("/api/schedule/1", headers={"Sec-Fetch-Site": "same-site"})
    assert cross_site.status_code == 401
    assert (await client.delete("/api/schedule/1")).status_code == 404  # allowed, none there

    await client.post("/api/auth/logout")
    assert (await client.get("/api/schedule")).status_code == 401


def test_sessions_expire_and_cannot_be_forged(monkeypatch):
    cookie = auth.issue_session(ADMIN_TOKEN, hours=1)
    assert auth.session_is_valid(ADMIN_TOKEN, cookie)
    assert not auth.session_is_valid("another-token", cookie)  # rotating the token signs out
    expires, signature = cookie.split(".")
    for forged in ("", "x", ".", "é.é", f"{int(expires) + 1}.{signature}", f"{expires}."):
        assert not auth.session_is_valid(ADMIN_TOKEN, forged)
    monkeypatch.setattr(time, "time", lambda: int(expires) + 1)
    assert not auth.session_is_valid(ADMIN_TOKEN, cookie)


async def test_without_a_token_the_api_is_read_only(make_client):
    client = await make_client(ADMIN_TOKEN="")
    assert (await client.get("/api/auth/me")).json() == {
        "signed_in": False,
        "sign_in_available": False,
    }
    assert (await client.post("/api/auth/login", json={"token": "x"})).status_code == 503
    for header in ("Bearer ", "Bearer None", "Bearer"):
        resp = await client.post("/api/runs", json={}, headers={"Authorization": header})
        assert resp.status_code == 401


def test_weak_token_is_refused_without_being_printed():
    with pytest.raises(ValueError) as exc:
        Settings(admin_token="hunter2", _env_file=None)
    assert "hunter2" not in str(exc.value)


async def test_database_url_is_not_logged(make_client, tmp_path, capsys):
    await make_client(DATABASE_URL=f"sqlite:///{tmp_path.as_posix()}/hunter2.db")
    out = "".join(capsys.readouterr())
    assert "app_started" in out and "hunter2" not in out


async def test_only_one_run_at_a_time_and_interrupted_runs_do_not_block(make_client):
    client = await make_client()
    with client.app.state.session_factory.begin() as session:
        CompetitorRepo(session).upsert(name="A", linkedin_url="https://www.linkedin.com/company/a")
        stuck = RunRepo(session).create(period_days=30, adapter="mock").id
    resp = await client.post("/api/runs", json={}, headers=ADMIN_HEADERS)
    assert resp.status_code == 409

    restarted = await make_client()
    run = (await restarted.get(f"/api/runs/{stuck}", headers=ADMIN_HEADERS)).json()
    assert run["status"] == "failed" and "interrupted" in run["error"]


async def test_upload_and_body_limits(make_client):
    client = await make_client(MAX_UPLOAD_BYTES=2048)

    async def upload(size):
        files = {"file": ("a.xlsx", b"x" * size)}
        return await client.post("/api/competitors/upload", files=files, headers=ADMIN_HEADERS)

    assert (await upload(100)).status_code == 400  # small enough, but not a workbook
    assert (await upload(4096)).status_code == 413
    assert (await upload(200_000)).status_code == 413

    async def chunks():  # no Content-Length
        for _ in range(30):
            yield b" " * 10_000

    resp = await client.post("/api/runs", content=chunks(), headers=ADMIN_HEADERS)
    assert resp.status_code == 413


async def test_rate_limits_are_per_client_and_per_kind(make_client, monkeypatch):
    monkeypatch.setattr(time, "monotonic", lambda: 1000.0)
    client = await make_client(RATE_LIMIT_LOGINS=2, RATE_LIMIT_READS=3, TRUSTED_PROXY_HOPS=1)

    async def login(forwarded):
        headers = {"X-Forwarded-For": forwarded}
        resp = await client.post("/api/auth/login", json={"token": "no"}, headers=headers)
        return resp.status_code

    assert [await login("1.1.1.1") for _ in range(3)] == [401, 401, 429]
    assert await login("9.9.9.9, 1.1.1.1") == 429  # a forged first entry does not help
    assert await login("2.2.2.2") == 401
    reads = await asyncio.gather(*(client.get("/api/runs") for _ in range(4)))
    assert sorted(r.status_code for r in reads) == [200, 200, 200, 429]
    assert (await client.get("/api/health")).status_code == 200
    monkeypatch.setattr(time, "monotonic", lambda: 1061.0)
    assert await login("1.1.1.1") == 401


def test_forwarded_address_is_ignored_unless_a_proxy_is_trusted():
    scope = {"headers": [(b"x-forwarded-for", b"6.6.6.6, 7.7.7.7")], "client": ("5.5.5.5", 1)}
    assert client_address(scope, 0) == "5.5.5.5"
    assert client_address(scope, 1) == "7.7.7.7"
    assert client_address(scope, 2) == "6.6.6.6"


def test_the_hosts_own_client_address_header_wins():
    scope = {
        "headers": [(b"x-forwarded-for", b"6.6.6.6"), (b"cf-connecting-ip", b"8.8.8.8")],
        "client": ("5.5.5.5", 1),
    }
    assert client_address(scope, 0, "CF-Connecting-IP") == "8.8.8.8"
    assert client_address(scope, 0, "X-Absent") == "5.5.5.5"
    assert client_address(scope, 1) == "6.6.6.6"  # not trusted unless configured
