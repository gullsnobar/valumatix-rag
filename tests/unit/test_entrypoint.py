"""Guard the Vercel entry point and what a visitor sees at the bare API address."""

import httpx

import index
from app.main import app


def test_vercel_entry_point_exports_the_app() -> None:
    """Keep `index:app` importable, since Vercel serves that name."""

    assert index.app is app


async def test_root_redirects_to_the_api_documentation() -> None:
    """Show the interactive docs instead of a 404 at the backend's address."""

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/")
    assert response.status_code == 307
    assert response.headers["location"] == "/docs"
    assert "/" not in (await _schema_paths())


async def _schema_paths() -> dict[str, object]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return (await client.get("/openapi.json")).json()["paths"]
