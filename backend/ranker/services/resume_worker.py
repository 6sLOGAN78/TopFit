"""Parse a single in-memory resume. Executed as an isolated Python script."""

import io
import sys
from enum import IntEnum
from pathlib import PurePosixPath
from zipfile import ZipFile

MAX_BYTES = 5_000_000
MAX_HEADERS = 8192
MAX_PAGES = 10
# Conservative fallback for text without reliable layout: 4,000 characters per page.
MAX_CHARS = 4000 * MAX_PAGES
MAX_EXPANDED = 20_000_000


class Failure(IntEnum):
    invalid = 10
    too_large = 11
    too_many_pages = 12
    encrypted = 13
    scanned = 14


def check(condition: bool, error: Failure = Failure.invalid) -> None:
    if not condition:
        raise SystemExit(error)


def check_pages(pages: int) -> None:
    check(pages <= MAX_PAGES, Failure.too_many_pages)


def multipart(header: str, body: bytes) -> tuple[str, bytes]:
    from python_multipart.multipart import MultipartParser, parse_options_header

    media, params = parse_options_header(header)
    boundary = params[b"boundary"]
    check(media == b"multipart/form-data" and 0 < len(boundary) <= 70)
    filename = ""
    data = bytearray()
    ended = False
    disposition = False
    started = False

    def field(buf: bytes, start: int, end: int) -> None:
        nonlocal disposition
        disposition = buf[start:end].lower() == b"content-disposition"

    def value(buf: bytes, start: int, end: int) -> None:
        nonlocal filename
        if not disposition:
            return
        check(not filename and end <= MAX_HEADERS)
        kind, opts = parse_options_header(buf[start:end])
        check(kind == b"form-data" and opts.get(b"name") == b"file")
        filename = opts[b"filename"].decode()
        check(bool(filename))

    def part(buf: bytes, start: int, end: int) -> None:
        check(len(data) + end - start <= MAX_BYTES, Failure.too_large)
        data.extend(buf[start:end])

    def finish() -> None:
        nonlocal ended
        ended = True

    def begin() -> None:
        nonlocal started
        check(not started)
        started = True

    parser = MultipartParser(
        boundary,
        {
            "on_part_begin": begin,
            "on_header_field": field,
            "on_header_value": value,
            "on_part_data": part,
            "on_end": finish,
        },
    )
    parser.write(body)
    parser.finalize()
    check(ended and bool(filename) and len(body) - len(data) <= MAX_HEADERS)
    return filename, bytes(data)


def docx(data: bytes) -> str:
    from defusedxml.ElementTree import fromstring

    with ZipFile(io.BytesIO(data)) as archive:
        names = set[str]()
        expanded = 0
        for member in archive.infolist():
            name = member.filename
            path = PurePosixPath(name)
            check(
                name == member.orig_filename
                and name not in names
                and not path.is_absolute()
                and ".." not in path.parts
                and "\\" not in name
                and ":" not in name
            )
            names.add(name)
            check(not member.flag_bits & 1, Failure.encrypted)
            expanded += member.file_size
            check(expanded <= MAX_EXPANDED and len(names) <= 1024, Failure.too_large)
        check(archive.testzip() is None)
        types = fromstring(archive.read("[Content_Types].xml"), forbid_dtd=True)
        ct = "{http://schemas.openxmlformats.org/package/2006/content-types}"
        main = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
        check(
            types.tag == ct + "Types"
            and [
                x.get("ContentType")
                for x in types.findall(ct + "Override")
                if x.get("PartName") == "/word/document.xml"
            ]
            == [main]
        )
        if "docProps/app.xml" in names:
            props = fromstring(archive.read("docProps/app.xml"), forbid_dtd=True)
            for pages in props.findall("{*}Pages"):
                check_pages(int(pages.text or "0"))
        xml = fromstring(archive.read("word/document.xml"), forbid_dtd=True)
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    check(xml.tag == w + "document" and xml.find(w + "body") is not None)
    explicit = rendered = 1
    out: list[str] = []
    for node in xml.iter():
        if node.tag == w + "t":
            out.append(node.text or "")
        elif node.tag in (w + "br", w + "p", w + "tab"):
            out.append("\n" if node.tag != w + "tab" else "\t")
            if node.tag == w + "br" and node.get(w + "type") == "page":
                explicit += 1
        elif node.tag == w + "pageBreakBefore" and node.get(w + "val") not in {"0", "false", "off"}:
            explicit += 1
        elif node.tag == w + "lastRenderedPageBreak":
            rendered += 1
    check_pages(max(explicit, rendered))
    return "".join(out)


def extract(filename: str, data: bytes) -> str:
    suffix = PurePosixPath(filename).suffix.lower()
    check(len(data) <= MAX_BYTES, Failure.too_large)
    if suffix == ".pdf":
        check(data.startswith(b"%PDF-"))
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        check(not reader.is_encrypted, Failure.encrypted)
        check_pages(len(reader.pages))
        text = "\n".join(page.extract_text() for page in reader.pages)
    elif suffix == ".docx":
        check(data.startswith(b"PK\x03\x04"))
        text = docx(data)
    else:
        check(suffix == ".txt")
        text = data.decode("utf-8-sig")
        check(not text.lstrip().startswith("%PDF-"))
        check_pages(text.count("\f") + 1)
    check(len(text) <= MAX_CHARS, Failure.too_many_pages)
    check(all(c in "\t\n\r\f" or not (ord(c) < 32 or 127 <= ord(c) <= 159) for c in text))
    check(bool(text.strip()), Failure.scanned)
    return text.strip()


def run() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    header = sys.stdin.buffer.readline(12 + MAX_HEADERS)
    check(header.endswith(b"\n"))
    mode, label = header[:-1].decode().split(":", 1)
    data = sys.stdin.buffer.read(MAX_BYTES + MAX_HEADERS + 1)
    if mode == "multipart":
        label, data = multipart(label, data)
    sys.stdout.buffer.write(extract(label, data).encode())


if __name__ == "__main__":
    try:
        run()
    except Exception:
        raise SystemExit(Failure.invalid) from None
