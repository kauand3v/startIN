"""The process that reads the text in images for the image screening.

:mod:`.ocr` runs this file as a script of its own (``python -I``) and keeps it
alive between images. It is separate from the backend so that native code that
handles untrusted pixels (OpenCV, ONNX Runtime) can be limited and killed. It
imports nothing of the backend and is given nothing of it: no environment
variables, no open files, no file names, only pixels already decoded.

What it may do is reduced before any library is loaded:

- memory is capped (``RLIMIT_DATA``), and files can be neither written nor
  dumped (``RLIMIT_FSIZE`` and ``RLIMIT_CORE`` are 0);
- an audit hook refuses sockets and new processes to Python code. RapidOCR
  downloads a model that is missing or damaged: here that is an error, never a
  download;
- ONNX Runtime's telemetry, which its packages turn on, is off: native code
  that would send events to Microsoft.

Once the engine is loaded, and before it is given an image, no file, socket or
pipe can be opened any more, by native code either (``RLIMIT_NOFILE`` is 0).

This limits accidents and what a bug can reach. It is not a sandbox like the
one of :mod:`app.security.sandbox`: the process runs as the backend's user.

Protocol, over standard input and output. The first message is
``{"engine": "<versions>"}`` once a test image was read correctly, or
``{"error": "..."}``. Then, for each request (width and height as two
big-endian 32-bit integers, then the RGB pixels), one ``{"texts": [...]}``,
a text per reading, or ``{"error": "<exception type>"}``. A message is its
length (32 bits) and that many bytes of JSON. Nothing is logged: the text read
in an image goes to the backend's memory only.
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import struct
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any, BinaryIO

SIZE = struct.Struct(">II")
LENGTH = struct.Struct(">I")
#: Drawn and read when the process starts, so an engine that loads but does
#: not read is found then.
TEST_WORD = "SCREENING"
#: Images larger than this after scaling are refused: RapidOCR would reduce
#: them, and lose small text without a word. ``IMAGE_MAX_SIDE`` is at most 8000.
MAX_SIDE = 10_000
#: A longer image gets blank space on its short side up to this shape: RapidOCR
#: enlarges an image until its short side is 736 pixels, which for one line of
#: text would take gigabytes, and fails on one a few pixels thin.
MAX_RATIO = 4
_REFUSED = ("socket.", "subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.fork", "pty.")


def _refuse(event: str, _args: object) -> None:
    if event.startswith(_REFUSED):
        raise PermissionError(f"the OCR process may not use {event}")


def restrict(memory_mb: int) -> None:
    """For the whole life of the process. Before any library is imported."""
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    # NumPy and OpenCV would each start a BLAS thread per core of the host, with
    # memory of its own: on a large server, more than the limit. Reading does
    # not need them (ONNX Runtime has its own threads).
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    for limit, value in (
        (resource.RLIMIT_DATA, memory_mb * 1024 * 1024),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_CORE, 0),
    ):
        resource.setrlimit(limit, (value, value))
    sys.addaudithook(_refuse)


def seal() -> None:
    """Nothing more can be opened: what reading needs is loaded."""
    resource.setrlimit(resource.RLIMIT_NOFILE, (0, 0))


class Engine:
    """RapidOCR with the models its package contains."""

    def __init__(self, *, threads: int, scales: list[float]):
        import cv2
        import rapidocr
        from rapidocr.utils.output import RapidOCROutput

        self._cv2 = cv2
        self._output = RapidOCROutput
        self._scales = scales
        cv2.setNumThreads(threads)
        self._ocr = rapidocr.RapidOCR(
            params={
                "EngineConfig.onnxruntime.intra_op_num_threads": threads,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                "Global.log_level": "critical",
                "Global.max_side_len": MAX_SIDE,
                # Lines it is unsure of are checked too, not dropped.
                "Global.text_score": 0.0,
            }
        )
        models = hashlib.sha256()
        for path in sorted((Path(rapidocr.__file__).parent / "models").glob("*.onnx")):
            models.update(path.read_bytes())
        packages = ("rapidocr", "onnxruntime", "opencv-python-headless")
        self.name = ", ".join(
            [*(f"{name} {version(name)}" for name in packages), f"models {models.hexdigest()[:12]}"]
        )

    def _read(self, image: Any) -> str:
        result = self._ocr(image)
        if not isinstance(result, self._output):
            # RapidOCR found text and could not read it. It logs that and
            # answers with the boxes only: not the same as finding no text.
            raise RuntimeError("text was found but not read")
        return "\n".join(result.txts or ())

    def read(self, width: int, height: int, pixels: bytes) -> list[str]:
        import numpy

        if max(width, height) * max(self._scales) > MAX_SIDE:
            raise ValueError("the image is too large")
        rgb = numpy.frombuffer(pixels, dtype=numpy.uint8).reshape(height, width, 3)
        # RapidOCR takes an array as blue, green, red.
        image = self._cv2.cvtColor(rgb, self._cv2.COLOR_RGB2BGR)
        shape = (max(height, width // MAX_RATIO), max(width, height // MAX_RATIO), 3)
        if shape != image.shape:
            padded = numpy.full(shape, 255, dtype=numpy.uint8)
            top, left = (shape[0] - height) // 2, (shape[1] - width) // 2
            padded[top : top + height, left : left + width] = image
            image = padded
        texts = []
        for scale in self._scales:
            scaled = image
            if scale != 1:
                scaled = self._cv2.resize(
                    image, None, fx=scale, fy=scale, interpolation=self._cv2.INTER_CUBIC
                )
            texts.append(self._read(scaled))
        return texts

    def test(self) -> None:
        import numpy

        image = numpy.full((80, 420, 3), 255, dtype=numpy.uint8)
        font = self._cv2.FONT_HERSHEY_SIMPLEX
        self._cv2.putText(image, TEST_WORD, (20, 55), font, 1.6, (0, 0, 0), 3)
        if any(TEST_WORD not in text for text in self.read(420, 80, image.tobytes())):
            raise RuntimeError("the test image was not read correctly")


def _send(out: BinaryIO, message: dict[str, object]) -> None:
    body = json.dumps(message).encode()
    out.write(LENGTH.pack(len(body)) + body)
    out.flush()


def serve(engine: Engine, requests: BinaryIO, out: BinaryIO) -> None:
    """Answer requests until the backend closes the pipe (or is gone)."""
    while len(header := requests.read(SIZE.size)) == SIZE.size:
        width, height = SIZE.unpack(header)
        pixels = requests.read(width * height * 3)
        if len(pixels) != width * height * 3:
            return
        try:
            message: dict[str, object] = {"texts": engine.read(width, height, pixels)}
        except Exception as exc:  # the message of a library may quote the text
            message = {"error": type(exc).__name__}
        _send(out, message)


def main() -> int:
    options = json.loads(sys.argv[1])
    # Keep the reply pipe to ourselves: whatever a library prints is discarded.
    out = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)
    try:
        restrict(options["memory_mb"])
        engine = Engine(threads=options["threads"], scales=options["scales"])
        engine.test()
        seal()
        engine.test()  # reading still works
    except Exception as exc:  # no image was read yet: the message is safe to show
        reason = str(exc).strip().splitlines()[-1:]  # RapidOCR's holds a traceback
        _send(out, {"error": ": ".join([type(exc).__name__, *reason])})
        return 1
    _send(out, {"engine": engine.name})
    serve(engine, sys.stdin.buffer, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
