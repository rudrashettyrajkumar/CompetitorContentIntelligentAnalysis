"""The SPA fallback must never serve a file from outside ``frontend/dist``."""

import httpx
import pytest

from app.api import main

SECRET = "TOP-SECRET-CONTENT"


@pytest.fixture
async def client(tmp_path, monkeypatch):
    dist = tmp_path / "frontend" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>spa</html>")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / ".env").write_text(SECRET)
    (tmp_path / "frontend" / "dist-private").mkdir()  # shares the "dist" name prefix
    (tmp_path / "frontend" / "dist-private" / "x.txt").write_text(SECRET)
    monkeypatch.setattr(main, "FRONTEND_DIST", dist)
    app = main.create_app()
    async with httpx.ASGITransport(app=app) as transport:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            c.secret_path = tmp_path / ".env"
            yield c


@pytest.mark.parametrize(
    "path",
    [
        "/../../.env",
        "/..%2f..%2f.env",
        "/%2e%2e%2f%2e%2e%2f.env",
        "/%2e%2e/%2e%2e/.env",
        "/..%5c..%5c.env",
        "/assets/..%2f..%2f..%2f.env",
        "/assets/%2e%2e/%2e%2e/%2e%2e/.env",
        "/..%2fdist-private%2fx.txt",
        "/favicon.svg%00",
    ],
)
async def test_traversal_never_leaves_dist(client, path):
    # raw_path keeps the encoding exactly as an attacker would send it
    url = httpx.URL("http://test").copy_with(raw_path=path.encode())
    resp = await client.get(url)
    assert SECRET not in resp.text
    assert resp.status_code in (200, 404)
    if resp.status_code == 200:
        assert resp.text == "<html>spa</html>"


async def test_absolute_path_is_not_served(client):
    encoded = str(client.secret_path).replace("\\", "%5c").replace("/", "%2f")
    url = httpx.URL("http://test").copy_with(raw_path=f"/{encoded}".encode())
    resp = await client.get(url)
    assert SECRET not in resp.text


async def test_static_files_and_spa_routes_still_work(client):
    assert (await client.get("/favicon.svg")).text == "<svg/>"
    assert (await client.get("/overview")).text == "<html>spa</html>"
    assert (await client.get("/api/nope")).status_code == 404
