"""The OCR process of the image screening: the client against scripts that
misbehave, then the real engine on small images of each credential format."""

import asyncio
import io
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.agents import GuardianAgent
from app.multimodal import (
    ImageScreener,
    ScreeningUnavailableError,
    ocr,
    ocr_repair,
    ocr_worker,
)
from app.multimodal.ocr import OcrEngine, OcrError
from benchmarks.ocr import corpus

#: A stand-in for the worker: says it is ready, then runs {answer} per image.
FAKE = """
import json, os, struct, sys, time
out = sys.stdout.buffer
def send(message):
    body = json.dumps(message).encode()
    out.write(struct.pack(">I", len(body)) + body)
    out.flush()
send({ready})
while len(header := sys.stdin.buffer.read(8)) == 8:
    width, height = struct.unpack(">II", header)
    pixels = sys.stdin.buffer.read(width * height * 3)
    {answer}
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    engines = []

    def build(answer="send({'texts': ['a', 'b']})", ready="{'engine': 'fake 1'}", timeout=20.0):
        script = tmp_path / "worker.py"
        script.write_text(FAKE.replace("{ready}", ready).replace("{answer}", answer))
        monkeypatch.setattr(ocr, "WORKER", script)
        engine = OcrEngine(timeout_seconds=timeout, memory_mb=512)
        engines.append(engine)
        return engine

    yield build
    for engine in engines:
        asyncio.run(engine.aclose())


def read(engine, size=(40, 20)):
    return asyncio.run(engine.read(Image.new("RGB", size)))


def test_one_process_reads_every_image(fake):
    engine = fake("send({'texts': [str(os.getpid()), f'{width}x{height} {len(pixels)}']})")
    engine.start()
    assert engine.name == "fake 1"
    first, second = read(engine), read(engine, (3, 2))
    assert first[0] == second[0]
    assert (first[1], second[1]) == ("40x20 2400", "3x2 18")


def test_the_process_is_given_no_environment(fake, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-of-the-backend")
    engine = fake("send({'texts': ['', '']})", ready="{'engine': json.dumps(dict(os.environ))}")
    engine.start()
    assert set(json.loads(engine.name)) <= {"LC_CTYPE"}  # set by Python itself


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("sys.exit(3)", "ended unexpectedly"),
        ("os.kill(os.getpid(), 9)", "ended unexpectedly"),
        ("send({'error': 'MemoryError'})", "the OCR engine failed: MemoryError"),
        ("out.write(b'garbage!' * 9); out.flush()", "ended unexpectedly"),
        ("out.write(struct.pack('>I', 3) + b'{x}'); out.flush()", "ended unexpectedly"),
        ("send(['a', 'b'])", "ended unexpectedly"),
        ("send({'texts': ['only one reading']})", "unexpected answer"),
        ("send({'texts': ['a', None]})", "unexpected answer"),
        ("send({})", "unexpected answer"),
    ],
)
def test_anything_but_a_reading_is_an_error_and_ends_the_process(fake, answer, problem):
    engine = fake(answer)
    engine.start()
    process = engine._process
    with pytest.raises(OcrError, match=problem):
        read(engine)
    assert process.poll() is not None
    # The next reading starts a new process.
    fake()
    assert read(engine) == ["a", "b"]


def test_a_reading_that_takes_too_long_is_stopped(fake):
    engine = fake("time.sleep(60)", timeout=0.3)
    engine.start()
    process, started = engine._process, time.monotonic()
    with pytest.raises(OcrError, match="did not answer within 0.3 seconds"):
        read(engine)
    assert time.monotonic() - started < 10
    assert process.poll() is not None


def test_the_time_limit_is_for_the_image_not_for_each_rendering_of_it(fake):
    engine = fake("time.sleep(0.6); send({'texts': ['', '']})", timeout=1.5)
    engine.start()
    screener = ImageScreener(engine, GuardianAgent())

    def screen(alpha):
        data = io.BytesIO()
        Image.new("RGBA", (4, 4), (0, 0, 0, alpha)).save(data, format="PNG")
        return asyncio.run(screener.screen(data.getvalue()))

    assert screen(alpha=255).outcome == "no_findings"  # read once
    with pytest.raises(ScreeningUnavailableError):  # read three times
        screen(alpha=128)


def test_another_engine_after_a_restart_is_refused(fake):
    engine = fake("sys.exit(1)")
    engine.start()
    with pytest.raises(OcrError):
        read(engine)
    fake(ready="{'engine': 'fake 2'}")
    with pytest.raises(OcrError, match="restart the server"):
        read(engine)


@pytest.mark.parametrize(
    "ready", ["{'error': 'ModuleNotFoundError: no cv2'}", "{}", "{'engine': ''}", "sys.exit(1)"]
)
def test_an_engine_that_does_not_start_is_an_error(fake, ready):
    with pytest.raises(OcrError):
        fake(ready=ready).start()


def test_closing_stops_a_reading_and_allows_no_other(fake):
    engine = fake("time.sleep(60)")
    engine.start()

    async def close_while_reading():
        reading = asyncio.create_task(engine.read(Image.new("RGB", (4, 4))))
        await asyncio.sleep(0.2)
        await engine.aclose()
        return await asyncio.gather(reading, return_exceptions=True)

    started = time.monotonic()
    (result,) = asyncio.run(close_while_reading())
    assert isinstance(result, OcrError) and time.monotonic() - started < 10
    with pytest.raises(OcrError, match="shutting down"):
        read(engine)


# -- the real process -------------------------------------------------------


@pytest.mark.parametrize(
    ("attempt", "error"),
    [
        ("import socket; socket.create_connection(('127.0.0.1', 9), 1)", "PermissionError"),
        ("import subprocess; subprocess.run(['true'])", "PermissionError"),
        ("import os; os.system('true')", "PermissionError"),
        ("import os; os.fork()", "PermissionError"),
        ("open('written', 'w').write('x' * 100_000)", "OSError"),
        ("bytearray(600 * 1024 * 1024)", "MemoryError"),
        ("ocr_worker.seal(); open('/dev/null')", "OSError"),
        ("ocr_worker.seal(); assert ctypes.CDLL(None).socket(2, 1, 0) >= 0", "AssertionError"),
    ],
)
def test_the_process_is_restricted(tmp_path, attempt, error):
    code = (
        f"import ctypes, sys; sys.path.insert(0, {os.path.dirname(ocr_worker.__file__)!r})\n"
        f"import ocr_worker; ocr_worker.restrict(512)\n"
        f"try:\n    {attempt}\n"
        "except Exception as exc:\n    print(type(exc).__name__)\n"
        "else:\n    print('allowed')\n"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-c", code], cwd=tmp_path, capture_output=True, text=True
    )
    assert done.stdout.strip() == error, done.stderr


@pytest.fixture(scope="module")
def engine():
    engine = OcrEngine(timeout_seconds=60, memory_mb=2048)
    engine.start()
    yield engine
    asyncio.run(engine.aclose())


def draw(text: str, *, size=22, color="black", background="white") -> Image.Image:
    font = ImageFont.load_default(size=size)
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    _, _, right, bottom = probe.multiline_textbbox((0, 0), text, font=font)
    image = Image.new("RGB", (int(right) + 40, int(bottom) + 40), background)
    ImageDraw.Draw(image).multiline_text((20, 20), text, font=font, fill=color)
    return image


def rules(texts: list[str]) -> set[str]:
    guardian = GuardianAgent()
    return {
        finding.detail
        for text in texts
        for version in (text, ocr_repair.repair(text))
        for finding in guardian.check_output(version)
    }


def wrapped(text: str, width=60) -> str:
    lines = [line[i : i + width] for line in text.split("\n") for i in range(0, len(line), width)]
    return "\n".join(lines)


@pytest.mark.parametrize("part", [0, 1])
def test_the_engine_reads_each_credential_format(engine, part):
    # Two formats of the same rule are never in the same image.
    kinds = list(corpus.CREDENTIALS.items())[part::2]
    wanted = [f"output contains what looks like a {rule}" for _, (rule, _) in kinds]
    assert len(set(wanted)) == len(kinds) == 5
    lines = ["Settings of the service"]
    for kind, (_, make) in kinds:
        lines += [f"{kind}:", wrapped(make(random.Random(7)))]  # noqa: S311
    texts = asyncio.run(engine.read(draw("\n".join(lines))))
    assert len(texts) == len(ocr.SCALES)
    assert rules(texts) == set(wanted)


def test_the_engine_names_its_versions_and_finds_nothing_in_plain_text(engine):
    assert "rapidocr 3.10.1" in engine.name and "onnxruntime 1.32.0" in engine.name
    assert "models " in engine.name
    texts = asyncio.run(engine.read(draw("Quarterly report\nSales grew by 12 percent")))
    assert all("Quarterly report" in text for text in texts)
    assert rules(texts) == set()


@pytest.mark.parametrize("size", [(1, 1), (1, 1568), (1568, 1), (1568, 1568)])
def test_an_image_without_text_reads_as_empty(engine, size):
    assert asyncio.run(engine.read(Image.new("RGB", size, "white"))) == ["", ""]


def test_one_long_line_is_read(engine):
    """A strip is not enlarged until it needs gigabytes."""
    line = draw("token " + corpus.CREDENTIALS["KoreAI"][1](random.Random(3)) + " " + "word " * 60)  # noqa: S311
    assert line.width > 20 * line.height
    assert rules(asyncio.run(engine.read(line))) == {
        "output contains what looks like a KoreAI API key"
    }


def test_an_image_larger_than_the_engine_reads_whole_is_refused(engine):
    with pytest.raises(OcrError, match="ValueError"):
        asyncio.run(engine.read(Image.new("RGB", (ocr_worker.MAX_SIDE, 2))))


def test_the_process_has_no_thread_of_its_own_and_can_open_nothing(monkeypatch):
    """With one thread to read with, any other would be ONNX Runtime's telemetry
    (which goes to Microsoft), or the BLAS thread that NumPy and OpenCV start per
    core of the host: on a large server these would take all the memory."""
    monkeypatch.setattr(ocr, "THREADS", 1)
    monkeypatch.delenv("ORT_DISABLE_TELEMETRY", raising=False)
    one = OcrEngine(timeout_seconds=60, memory_mb=2048)
    one.start()
    try:
        process = Path(f"/proc/{one._process.pid}")
        assert len(list((process / "task").iterdir())) == 1
        limits = (process / "limits").read_text().splitlines()
        assert [line.split()[3:5] for line in limits if "Max open files" in line] == [["0", "0"]]
        assert all("plain" in text for text in asyncio.run(one.read(draw("some plain words"))))
    finally:
        asyncio.run(one.aclose())


def test_too_little_memory_is_an_error():
    with pytest.raises(OcrError):
        OcrEngine(timeout_seconds=60, memory_mb=100).start()
