"""Guard the Vercel entry point, which only re-exports the FastAPI application."""

import index
from app.main import app


def test_vercel_entry_point_exports_the_app() -> None:
    """Keep `index:app` importable, since Vercel serves that name."""

    assert index.app is app
