"""Reject unsafe Office archives and oversized PDFs before any parser touches them."""

import io
import zipfile
from pathlib import Path

import pymupdf
import pytest

from app.errors import CorruptFileError, TooManyPagesError
from app.ingestion.extractors import (
    MAX_ARCHIVE_MEMBER_BYTES,
    MAX_ARCHIVE_MEMBERS,
    MAX_ARCHIVE_UNCOMPRESSED_BYTES,
    MAX_PDF_PAGES,
    check_office_archive,
    extract_document,
)


def _archive(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _declare_size(data: bytes, name: str, declared: int) -> bytes:
    """Rewrite a member's uncompressed size in the central directory, like a crafted bomb."""

    entry = data.rindex(b"PK\x01\x02")
    while data[entry + 46 : entry + 46 + len(name)] != name.encode():
        entry = data.rindex(b"PK\x01\x02", 0, entry)
    size_offset = entry + 24
    return data[:size_offset] + declared.to_bytes(4, "little") + data[size_offset + 4 :]


def test_a_small_archive_declaring_a_huge_member_is_rejected() -> None:
    """A few hundred bytes that claim to unpack to 3 GB never reach python-docx."""

    name = "word/document.xml"
    data = _declare_size(_archive({name: b"<w:document/>"}), name, 3_000_000_000)
    assert len(data) < 1024
    with pytest.raises(CorruptFileError, match="too large to unpack"):
        check_office_archive(data)
    with pytest.raises(CorruptFileError) as raised:
        extract_document(data, "bomb.docx")
    assert raised.value.error_code == "corrupt_file"


def test_highly_compressible_member_over_the_limit_is_rejected() -> None:
    """A member that really inflates past 25 MB is refused from its declared size."""

    data = _archive({"ppt/slides/slide1.xml": bytes(MAX_ARCHIVE_MEMBER_BYTES + 1)})
    assert len(data) < 100_000
    with pytest.raises(CorruptFileError, match="too large to unpack"):
        extract_document(data, "bomb.pptx")


def test_total_uncompressed_size_is_limited() -> None:
    """Members that are each under 25 MB still fail once they add up to more than 50 MB."""

    member = bytes(MAX_ARCHIVE_UNCOMPRESSED_BYTES // 3 + 1)
    assert len(member) < MAX_ARCHIVE_MEMBER_BYTES
    data = _archive({"a.xml": member, "b.xml": member, "c.xml": member})
    with pytest.raises(CorruptFileError, match="too large to unpack"):
        check_office_archive(data)


def test_too_many_members_are_rejected() -> None:
    """Refuse archives with more internal files than any real document has."""

    data = _archive({f"part{index}.xml": b"" for index in range(MAX_ARCHIVE_MEMBERS + 1)})
    with pytest.raises(CorruptFileError, match="too many internal files"):
        check_office_archive(data)


@pytest.mark.parametrize(
    "name", ["/etc/passwd", "\\windows\\win.ini", "C:/evil.xml", "../../evil.xml", "word/../x.xml"]
)
def test_absolute_and_parent_paths_are_rejected(name: str) -> None:
    """Refuse member names that could point outside an extraction folder."""

    with pytest.raises(CorruptFileError, match="unsafe internal path"):
        check_office_archive(_archive({name: b"x"}))


def test_corpus_office_files_pass_the_archive_checks(corpus_dir: Path) -> None:
    """The limits leave every real DOCX and PPTX in the sample corpus untouched."""

    paths = [*corpus_dir.glob("*.docx"), *corpus_dir.glob("*.pptx")]
    assert paths
    for path in paths:
        check_office_archive(path.read_bytes())


def _pdf(pages: int) -> bytes:
    with pymupdf.open() as document:
        for _ in range(pages):
            document.new_page()
        return document.tobytes()


def test_pdf_over_the_page_limit_is_rejected() -> None:
    """Stop before extracting a single page of a 301-page PDF."""

    with pytest.raises(TooManyPagesError) as raised:
        extract_document(_pdf(MAX_PDF_PAGES + 1), "long.pdf")
    assert raised.value.error_code == "too_many_pages"
    assert raised.value.status_code == 400
