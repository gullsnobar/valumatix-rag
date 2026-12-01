"""Exercise abuse limits, upload hardening, and security headers through the HTTP API."""

import io
import time
import zipfile
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx
import pymupdf
import pytest

from app.config import get_settings
from app.ingestion import pipeline
from app.ingestion.extractors import MAX_ARCHIVE_MEMBER_BYTES, MAX_PDF_PAGES
from app.llm_client import get_chat_client
from app.main import app
from app.security import API_POLICY, HSTS
from tests.api.support import FakeChatClient, assert_error

_QUESTION = "How many annual leave days do employees get?"


def _note(index: int) -> tuple[str, bytes]:
    text = f"Policy note {index}: employees receive {20 + index} working days of annual leave."
    return f"note{index}.txt", text.encode()


async def test_document_limit_blocks_uploads_and_samples(
    document_api: tuple[httpx.AsyncClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop at MAX_DOCUMENTS_PER_USER with a 409 that explains how to make room."""

    client, _ = document_api
    monkeypatch.setattr(get_settings(), "max_documents_per_user", 2)
    for index in range(2):
        uploaded = await client.post("/documents", files={"file": _note(index)})
        assert uploaded.status_code == 201, uploaded.text
    error = assert_error(
        await client.post("/documents", files={"file": _note(2)}), 409, "document_limit_reached"
    )
    assert "limit of 2 documents" in error["message"]
    assert_error(await client.post("/documents/samples"), 409, "document_limit_reached")


async def test_daily_question_limit_counts_logged_questions(
    document_api: tuple[httpx.AsyncClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Answer until the quota is used, then refuse both ask routes before any work is done."""

    client, _ = document_api
    monkeypatch.setitem(app.dependency_overrides, get_chat_client, FakeChatClient)
    monkeypatch.setattr(get_settings(), "max_asks_per_user_per_day", 2)
    for _ in range(2):
        answered = await client.post("/ask", json={"question": _QUESTION})
        assert answered.status_code == 200, answered.text
    for path in ("/ask", "/ask/stream"):
        refused = await client.post(path, json={"question": _QUESTION})
        error = assert_error(refused, 429, "daily_limit_reached")
        assert refused.headers["content-type"].startswith("application/json")
        assert "2 questions" in error["message"]


def _office_bomb() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", bytes(MAX_ARCHIVE_MEMBER_BYTES + 1))
    return buffer.getvalue()


def _long_pdf() -> bytes:
    with pymupdf.open() as document:
        for _ in range(MAX_PDF_PAGES + 1):
            document.new_page()
        return document.tobytes()


@pytest.mark.parametrize(
    ("filename", "content", "code"),
    [
        pytest.param("bomb.docx", _office_bomb(), "corrupt_file", id="zip-bomb"),
        pytest.param("long.pdf", _long_pdf(), "too_many_pages", id="301-pages"),
    ],
)
async def test_unsafe_uploads_are_rejected(
    document_api: tuple[httpx.AsyncClient, str], filename: str, content: bytes, code: str
) -> None:
    """Refuse decompression bombs and oversized PDFs with a 400 before parsing."""

    client, _ = document_api
    assert len(content) < 1024 * 1024
    response = await client.post("/documents", files={"file": (filename, content)})
    assert_error(response, 400, code)


async def test_slow_extraction_times_out(
    document_api: tuple[httpx.AsyncClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Give up on a parse that outlasts EXTRACTION_TIMEOUT_SECONDS."""

    client, _ = document_api
    original = pipeline.extract_document

    def slow_extract(data: bytes, filename: str) -> object:
        time.sleep(0.5)
        return original(data, filename)

    monkeypatch.setattr(pipeline, "extract_document", slow_extract)
    monkeypatch.setattr(get_settings(), "extraction_timeout_seconds", 0.05)
    response = await client.post("/documents", files={"file": _note(9)})
    assert_error(response, 400, "extraction_timeout")


def _plain_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def _policy(response: httpx.Response) -> dict[str, list[str]]:
    directives = (part.split() for part in response.headers["content-security-policy"].split(";"))
    return {words[0]: words[1:] for words in directives if words}


def _assert_common_headers(response: httpx.Response) -> None:
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert response.headers["cross-origin-opener-policy"] == "same-origin"


@pytest.mark.parametrize("serverless", [False, True])
async def test_api_responses_carry_security_headers(
    monkeypatch: pytest.MonkeyPatch, serverless: bool
) -> None:
    """Lock down JSON responses, including errors, and send HSTS only on serverless hosts."""

    monkeypatch.setattr(get_settings(), "serverless", serverless)
    async with _plain_client() as client:
        for response in (await client.get("/limits"), await client.get("/no-such-route")):
            _assert_common_headers(response)
            assert response.headers["content-security-policy"] == API_POLICY
            expected_hsts = HSTS if serverless else None
            assert response.headers.get("strict-transport-security") == expected_hsts


class _AssetCollector(HTMLParser):
    """Collect the external scripts, stylesheets, and icons a docs page loads."""

    def __init__(self) -> None:
        super().__init__()
        self.assets: list[tuple[str, str]] = []
        self.inline_scripts = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "script" and values.get("src"):
            self.assets.append(("script-src", values["src"] or ""))
        elif tag == "script":
            self.inline_scripts += 1
        elif tag == "link" and values.get("href"):
            kind = "style-src" if values.get("rel") == "stylesheet" else "img-src"
            self.assets.append((kind, values["href"] or ""))


@pytest.mark.parametrize("path", ["/docs", "/redoc"])
async def test_docs_policy_allows_every_asset_the_page_loads(path: str) -> None:
    """Keep Swagger UI and ReDoc working under their own, still restrictive, policy."""

    async with _plain_client() as client:
        response = await client.get(path)
        schema = await client.get("/openapi.json")
    assert response.status_code == 200
    assert schema.status_code == 200 and schema.json()["info"]["title"] == "PolicyDesk RAG API"
    _assert_common_headers(response)
    policy = _policy(response)
    assert policy["default-src"] == ["'none'"]
    assert policy["frame-ancestors"] == ["'none'"]
    assert "'self'" in policy["connect-src"]
    page = _AssetCollector()
    page.feed(response.text)
    assert page.assets
    for directive, url in page.assets:
        parts = urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}" in policy[directive], (directive, url)
    if page.inline_scripts:
        assert "'unsafe-inline'" in policy["script-src"]
