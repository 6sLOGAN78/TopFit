"""Generated resumes only. Never bring real user uploads into fixtures."""

import os
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from ranker.services import resume_files as files


async def chunks(data: bytes):
    yield data[:5]
    yield data[5:]


def pdf(pages: int = 1, *, encrypted: bool = False, scanned: bool = False) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(300, 300)
        if not scanned:
            font = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
            )
            stream = DecodedStreamObject()
            stream.set_data(b"BT /F1 10 Tf 20 20 Td (Synthetic Resume) Tj ET")
            page[NameObject("/Contents")] = stream
    if encrypted:
        writer.encrypt("secret")
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def docx(pages: int = 1, breaks: int = 0, *, wrong: bool = False, extra: str = "") -> bytes:
    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as archive:
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'<Override PartName="/word/document.xml" ContentType="{"bad" if wrong else mime}"/>'
            "</Types>",
        )
        archive.writestr(
            "docProps/app.xml",
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/'
            f'2006/extended-properties"><Pages>{pages}</Pages></Properties>',
        )
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Synthetic Resume</w:t>"
            + '<w:br w:type="page"/>' * breaks
            + "</w:r></w:p></w:body></w:document>",
        )
        if extra:
            archive.writestr(extra, b"x" * (21_000_000 if extra == "large" else 1))
    return out.getvalue()


@pytest.mark.parametrize(
    ("name", "data"),
    [("cv.PDF", pdf()), ("cv.docx", docx()), ("cv.txt", b"Synthetic Resume")],
    ids=["pdf", "docx", "txt"],
)
async def test_valid(name: str, data: bytes):
    assert await files.extract_resume(name, chunks(data)) == "Synthetic Resume"


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("cv.pdf", b"not pdf", "invalid"),
        ("cv.pdf", b"%PDF-1.7 damaged", "invalid"),
        ("cv.txt", b"%PDF-1.7", "invalid"),
        ("cv.txt", b"\x00secret", "invalid"),
        ("cv.txt", b"\xff", "invalid"),
        ("cv.exe", b"text", "invalid"),
        ("cv.docx", b"PK\x03\x04", "invalid"),
        ("cv.docx", docx(wrong=True), "invalid"),
        ("cv.docx", docx(extra="../bad"), "invalid"),
        ("cv.docx", docx(extra="large"), "too_large"),
        ("cv.pdf", pdf(encrypted=True), "encrypted"),
        ("cv.pdf", pdf(scanned=True), "scanned"),
        ("cv.txt", b"   ", "scanned"),
        ("cv.pdf", pdf(11), "too_many_pages"),
        ("cv.docx", docx(11), "too_many_pages"),
        ("cv.docx", docx(breaks=10), "too_many_pages"),
        ("cv.txt", b"ab\f" * 10 + b"c", "too_many_pages"),
        ("cv.txt", b"x" * 50_001, "too_many_pages"),
    ],
    ids=lambda x: str(len(x)) if isinstance(x, bytes) else str(x),
)
async def test_invalid(name: str, data: bytes, expected: str):
    with pytest.raises(files.ResumeError) as exc:
        await files.extract_resume(name, chunks(data))
    assert exc.value.code == expected


async def test_limit_stops_reading():
    async def big():
        yield b"a" * 5_000_000
        yield b"x"
        pytest.fail("read after sentinel")

    with pytest.raises(files.ResumeError, match="too_large"):
        await files.extract_resume("cv.txt", big())


async def test_multipart(caplog: pytest.LogCaptureFixture):
    head = (
        b'--abc\r\nContent-Disposition: form-data; name="file"; filename="private.txt"\r\n'
        b"Content-Type: application/pdf\r\n\r\n"
    )
    body = head + b"Personal Data\r\n--abc--\r\n"
    mime = "multipart/form-data; boundary=abc"
    assert await files.extract_multipart(mime, chunks(body)) == "Personal Data"
    for bad in [body[:-5], head + b"x\r\n" + body, head + b"x" * 5_000_001 + b"\r\n--abc--\r\n"]:
        with pytest.raises(files.ResumeError):
            await files.extract_multipart(mime, chunks(bad))
    assert "Personal Data" not in caplog.text and "private.txt" not in caplog.text


async def test_stalled_worker_reaped(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    worker = tmp_path / "stall.py"
    pid = tmp_path / "pid"
    worker.write_text(
        f"import os, time, pathlib; pathlib.Path({str(pid)!r}).write_text(str(os.getpid())); "
        "time.sleep(30)"
    )
    with monkeypatch.context() as m:
        m.setattr(files, "_WORKER", str(worker))
        m.setattr(files, "_TIMEOUT", 0.5)
        with pytest.raises(files.ResumeError, match="timeout"):
            await files.extract_resume("cv.txt", chunks(b"text"))
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)
    assert await files.extract_resume("cv.txt", chunks(b"text")) == "text"


async def test_worker_output_bounded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    worker = tmp_path / "output.py"
    worker.write_text("import sys; sys.stdin.read(); print('x' * 1000000)")
    monkeypatch.setattr(files, "_WORKER", str(worker))
    with pytest.raises(files.ResumeError, match="invalid"):
        await files.extract_resume("cv.txt", chunks(b"text"))


async def test_exact_page_boundary():
    assert (await files.extract_resume("cv.pdf", chunks(pdf(10)))).count("Synthetic Resume") == 10
    assert await files.extract_resume("cv.docx", chunks(docx(10, 9))) == "Synthetic Resume"
    plain = b"text\f" * 9 + b"last"
    assert await files.extract_resume("cv.txt", chunks(plain)) == plain.decode()


async def test_malformed_worker_response(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    worker = tmp_path / "response.py"
    worker.write_text("import sys; sys.stdin.read(); sys.stdout.buffer.write(bytes([255]))")
    monkeypatch.setattr(files, "_WORKER", str(worker))
    with pytest.raises(files.ResumeError, match="invalid"):
        await files.extract_resume("cv.txt", chunks(b"text"))
