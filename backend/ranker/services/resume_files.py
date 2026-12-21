"""Bounded ingestion without UploadFile's disk spooling or logging document data."""

import asyncio
import sys
from collections.abc import AsyncIterable
from contextlib import suppress
from pathlib import Path

from ranker.services.resume_worker import MAX_BYTES, MAX_CHARS, MAX_HEADERS, Failure

_WORKER = str(Path(__file__).with_name("resume_worker.py").resolve())
_TIMEOUT = 5.0
_SLOTS = asyncio.Semaphore(2)


class ResumeError(ValueError):
    """Stable, non-sensitive error for the HTTP layer."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


async def _parse(mode: str, label: str, chunks: AsyncIterable[bytes]) -> str:
    if not label or "\n" in label or "\r" in label or len(label.encode()) > MAX_HEADERS:
        raise ResumeError("invalid")
    limit = MAX_BYTES + (MAX_HEADERS if mode == "multipart" else 0)
    try:
        async with asyncio.timeout(30), _SLOTS:
            return await _consume(label, mode, chunks, limit)
    except TimeoutError:
        raise ResumeError("timeout") from None


async def _consume(label: str, mode: str, chunks: AsyncIterable[bytes], limit: int) -> str:
    buf = bytearray()
    async for chunk in chunks:
        if len(buf) + len(chunk) > limit:
            raise ResumeError("too_large")
        buf.extend(chunk)
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        _WORKER,
        env={},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(_TIMEOUT):
            if proc.stdin is None or proc.stdout is None:
                raise ResumeError("invalid")
            # The child consumes stdin before writing. Keep a separate parent-side
            # ceiling even if a future parser writes to stdout unexpectedly.
            with suppress(BrokenPipeError, ConnectionResetError):
                proc.stdin.write(f"{mode}:{label}\n".encode())
                proc.stdin.write(buf)
                await proc.stdin.drain()
                proc.stdin.close()
            output = bytearray()
            while block := await proc.stdout.read(8192):
                if len(output) + len(block) > 4 * MAX_CHARS:
                    raise ResumeError("invalid")
                output.extend(block)
            await proc.wait()
    except TimeoutError:
        raise ResumeError("timeout") from None
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.communicate()
    if proc.returncode:
        failure = next((e for e in Failure if e.value == proc.returncode), Failure.invalid)
        raise ResumeError(failure.name)
    if not output:
        raise ResumeError("invalid")
    try:
        text = output.decode()
    except UnicodeDecodeError:
        raise ResumeError("invalid") from None
    if len(text) > MAX_CHARS:
        raise ResumeError("invalid")
    return text


async def extract_resume(filename: str, chunks: AsyncIterable[bytes]) -> str:
    """Consume at most 5 MB of a single raw upload."""
    return await _parse("file", filename, chunks)


async def extract_multipart(content_type: str, chunks: AsyncIterable[bytes]) -> str:
    """Pass request.stream() directly. Permit 8 KiB extra for the multipart envelope."""
    return await _parse("multipart", content_type, chunks)
