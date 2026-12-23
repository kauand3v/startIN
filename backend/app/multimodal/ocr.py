"""The text reader of the image screening: RapidOCR in a process of its own.

:class:`OcrEngine` starts :mod:`.ocr_worker` once, keeps it alive (loading
the models takes seconds) and gives it one image at a time, as pixels already
decoded. An image that takes longer than ``timeout_seconds``, all its
renderings together, or that fails in any way (a crash, the memory limit, an
answer that makes no sense), ends the process and raises :class:`OcrError`; the
next reading starts a new one. No answer is ever taken as "no text".

The process gets no environment variable, so none of the backend's secrets,
and what it prints is discarded. The text it returns is never logged here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import struct
import subprocess  # noqa: S404 - runs our own script, no shell
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

logger = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("ocr_worker.py")
#: Each image is read at each of these scales, and every reading is checked:
#: a line lost at one is often read at the other (docs/ocr-benchmark.md).
SCALES = (1.0, 1.25)
THREADS = min(4, os.cpu_count() or 1)
#: Loading the models and reading the test image.
START_TIMEOUT_SECONDS = 60.0
#: No image of the size kept here holds this much text.
_MAX_REPLY_BYTES = 16_000_000
_SIZE = struct.Struct(">II")
_LENGTH = struct.Struct(">I")


class OcrError(Exception):
    """An image could not be read. Its message never holds text of an image."""


class OcrEngine:
    """RapidOCR, started by :meth:`start` and used one image at a time."""

    def __init__(self, *, timeout_seconds: float, memory_mb: int):
        self.timeout_seconds = timeout_seconds
        self.memory_mb = memory_mb
        #: Versions of the engine and its models, once started.
        self.name = ""
        self._process: subprocess.Popen[bytes] | None = None
        self._closed = False
        # One reading at a time, in a thread of its own: waiting for the
        # process never takes a thread of the default executor.
        self._thread = ThreadPoolExecutor(1, thread_name_prefix="image-screening")

    def start(self) -> None:
        """Start the process and check that it reads. Raises :class:`OcrError`."""
        options = {"memory_mb": self.memory_mb, "threads": THREADS, "scales": SCALES}
        try:
            self._process = subprocess.Popen(  # noqa: S603 - our interpreter and script
                [sys.executable, "-I", str(WORKER), json.dumps(options)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={},
            )
        except OSError as exc:
            raise OcrError(f"the OCR process cannot be started: {type(exc).__name__}") from None
        reply = self._exchange(None, START_TIMEOUT_SECONDS, time.monotonic())
        name = str(reply.get("engine") or "")
        if not name or (self.name and name != self.name):
            self._stop()
            raise OcrError("the OCR engine changed since the server started: restart the server")
        self.name = name

    async def read(self, *renderings: Image.Image) -> list[str]:
        """The text of one image, given as its ``RGB`` renderings: one string
        per reading of each. ``timeout_seconds`` is for all of them."""
        if self._closed:
            raise OcrError("the server is shutting down")
        return await asyncio.get_running_loop().run_in_executor(
            self._thread, self._read, renderings
        )

    def _read(self, renderings: tuple[Image.Image, ...]) -> list[str]:
        if self._closed:  # since it was queued
            raise OcrError("the server is shutting down")
        if self._process is None:
            self.start()
        started = time.monotonic()
        return [text for image in renderings for text in self._texts(image, started)]

    def _texts(self, image: Image.Image, started: float) -> list[str]:
        request = _SIZE.pack(*image.size) + image.convert("RGB").tobytes()
        texts = self._exchange(request, self.timeout_seconds, started).get("texts")
        if (
            not isinstance(texts, list)
            or len(texts) != len(SCALES)
            or not all(isinstance(text, str) for text in texts)
        ):
            self._stop()
            raise OcrError("the OCR process gave an unexpected answer")
        return texts

    def _exchange(self, request: bytes | None, timeout: float, started: float) -> dict[str, object]:
        """Send ``request`` (if any) and return the process's next message.
        Anything else than a usable message within ``timeout`` seconds of
        ``started`` ends the process."""
        process = self._process
        if process is None or process.stdin is None or process.stdout is None:
            raise OcrError("the OCR process is not running")
        expired = threading.Event()

        def expire() -> None:
            expired.set()
            process.kill()

        timer = threading.Timer(max(started + timeout - time.monotonic(), 0), expire)
        timer.daemon = True
        timer.start()
        problem = "the OCR process ended unexpectedly"
        try:
            if request is not None:
                process.stdin.write(request)
                process.stdin.flush()
            header = process.stdout.read(_LENGTH.size)
            size = _LENGTH.unpack(header)[0] if len(header) == _LENGTH.size else 0
            if 0 < size <= _MAX_REPLY_BYTES:
                body = process.stdout.read(size)
                message = json.loads(body) if len(body) == size else None
                if isinstance(message, dict):
                    if "error" not in message:
                        return message
                    problem = f"the OCR engine failed: {message['error']}"
        except (OSError, ValueError):  # a closed pipe, or an answer that is not JSON
            pass
        finally:
            timer.cancel()
        self._stop()
        if expired.is_set():
            problem = f"the OCR engine did not answer within {timeout:g} seconds"
        logger.error("image text not read: %s", problem)
        raise OcrError(problem)

    def _stop(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.kill()
        # Reads what is left, closes the pipes and reaps the process.
        process.communicate()

    async def aclose(self) -> None:
        """End the process. A reading in progress fails."""
        if self._closed:
            return
        self._closed = True
        process = self._process
        if process is not None:
            process.kill()
        await asyncio.get_running_loop().run_in_executor(self._thread, self._stop)
        self._thread.shutdown(wait=False)
