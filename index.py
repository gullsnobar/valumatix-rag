"""Expose the FastAPI application as the Vercel entry point.

Vercel's Python runtime looks for an ASGI instance named ``app`` in a root ``index.py``.
Local development still runs ``uvicorn app.main:app``.
"""

from app.main import app
