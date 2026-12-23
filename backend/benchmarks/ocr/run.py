"""Compare Tesseract and RapidOCR on the synthetic corpus (see README.md).

    python -m benchmarks.ocr.run --work /tmp/ocr --tesseract /usr/bin/tesseract

Writes ``results.json`` (counts and timings only) and prints the tables of
docs/ocr-benchmark.md. The images and the recognised texts stay in ``--work``:
they contain credential-shaped strings, so do not commit them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import resource
import shutil
import statistics
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from functools import cache, partial
from importlib.metadata import version
from pathlib import Path

from app.multimodal.ocr_repair import repair
from benchmarks.ocr import corpus

ENGINES = ("tesseract eng", "tesseract eng+por", "rapidocr")
COSTED = (("tesseract eng", 1), ("tesseract eng+por", 1), ("rapidocr", 1), ("rapidocr", 4))
COST_IMAGES = 24


@cache
def _rapidocr(threads: int) -> Callable[[Path], str]:
    import cv2

    os.environ["ORT_DISABLE_TELEMETRY"] = "1"  # on by default, to Microsoft
    from rapidocr import RapidOCR

    cv2.setNumThreads(threads)
    engine = RapidOCR(
        params={
            "EngineConfig.onnxruntime.intra_op_num_threads": threads,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "Global.log_level": "error",
        }
    )
    return lambda path: "\n".join(engine(str(path)).txts or ())


def _tesseract(binary: str, languages: str, path: Path) -> str:
    command = [binary, str(path), "-", "-l", languages, "--psm", "6"]
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    done = subprocess.run(command, capture_output=True, check=True, env=env)  # noqa: S603
    return done.stdout.decode()


def recognise(engine: str, binary: str, path: Path, threads: int = 1) -> str:
    """The text ``engine`` reads in the image. Tesseract always uses one thread."""
    if engine == "rapidocr":
        return _rapidocr(threads)(path)
    return _tesseract(binary, engine.removeprefix("tesseract "), path)


def _same_inputs(work: Path, binary: str) -> None:
    """``work`` keeps the images and texts of earlier runs. Refuse it when they
    were made with another corpus or engine, instead of scoring stale texts."""
    asked = [[binary, "--version"], [binary, "--list-langs"]]  # the second names the data directory
    answers = [subprocess.run(a, capture_output=True, check=True, text=True) for a in asked]  # noqa: S603
    inputs = {
        "corpus.py": hashlib.sha256(Path(corpus.__file__).read_bytes()).hexdigest(),
        "tesseract": [shutil.which(binary), *(a.stdout.partition("\n")[0] for a in answers)],
        "rapidocr": [version("rapidocr"), version("onnxruntime")],
    }
    store = work / "inputs.json"
    work.mkdir(parents=True, exist_ok=True)
    if not any(work.iterdir()):
        store.write_text(json.dumps(inputs, indent=1))
    elif not store.exists() or json.loads(store.read_text()) != inputs:
        raise SystemExit(f"{work} was made with another corpus or engine: use a new --work")


def _texts(engine: str, binary: str, work: Path, samples: list[corpus.Sample]) -> dict[str, str]:
    """Every image read by ``engine``; kept in ``work`` so a run can be resumed."""
    store = work / f"{engine.replace(' ', '-')}.json"
    if store.exists():
        return json.loads(store.read_text())
    paths = [corpus.image_path(work / "corpus", s) for s in samples]
    with ProcessPoolExecutor() as pool:
        texts = list(pool.map(partial(recognise, engine, binary), paths))
    result = {s.name: t for s, t in zip(samples, texts, strict=True)}
    store.write_text(json.dumps(result, ensure_ascii=False))
    return result


def _detected(sample: corpus.Sample, text: str) -> bool:
    """Whether the Guardian finds in ``text`` what the image holds (for a
    clean image: whether it finds anything, a false alarm)."""
    findings = corpus.guardian().check_output(text)
    if sample.rule is None:
        return bool(findings)
    if sample.rule == "blocked":
        return any(f.rule == "blocked_pattern" for f in findings)
    return any(f.detail.endswith(f"like a {sample.rule}") for f in findings)


def _words_read(sample: corpus.Sample, text: str) -> tuple[int, int]:
    drawn, read = Counter(sample.text.split()), Counter(text.split())
    return (drawn & read).total(), drawn.total()


def score(samples: list[corpus.Sample], texts: dict[str, str]) -> dict[str, object]:
    """``[images, found, found after repair]`` by group, kind and font size."""
    tables: dict[str, dict[str, list[int]]] = {}
    words = {language: [0, 0] for language in corpus.LANGUAGES}
    for s in samples:
        text = texts[s.name]
        raw = _detected(s, text)
        counts = [1, raw, raw or _detected(s, repair(text))]
        keys = [("group", s.group)]
        if s.rule == "blocked":
            keys.append(("phrase language", s.language))
        elif s.rule:
            keys.append(("kind", s.kind))
            if s.group in ("screenshot", "reduced"):
                keys += [("font px", f"{s.font_px:g}"), ("theme", s.theme)]
        for table, key in keys:
            row = tables.setdefault(table, {}).setdefault(key, [0, 0, 0])
            row[:] = [a + b for a, b in zip(row, counts, strict=True)]
        if s.group == "clean":
            for i, n in enumerate(_words_read(s, text)):
                words[s.language][i] += n
    return {**tables, "words read": words}


def _cost_worker(engine: str, threads: str, *paths: str, binary: str) -> None:
    """Runs in its own process: seconds per image, and the peak memory."""
    seconds = []
    for path in paths:
        start = time.perf_counter()
        recognise(engine, binary, Path(path), int(threads))
        seconds.append(time.perf_counter() - start)
    who = resource.RUSAGE_SELF if engine == "rapidocr" else resource.RUSAGE_CHILDREN
    print(json.dumps({"seconds": seconds, "peak_mib": resource.getrusage(who).ru_maxrss / 1024}))


def cost(
    engine: str, threads: int, binary: str, work: Path, samples: list[corpus.Sample]
) -> dict[str, float]:
    chosen = random.Random(corpus.SEED).sample(samples, COST_IMAGES)  # noqa: S311
    paths = [str(corpus.image_path(work / "corpus", s)) for s in chosen]
    call = [
        sys.executable,
        "-m",
        "benchmarks.ocr.run",
        "--cost-worker",
        engine,
        str(threads),
        *paths,
    ]
    done = subprocess.run([*call, "--tesseract", binary], capture_output=True, check=True)  # noqa: S603
    measured = json.loads(done.stdout.splitlines()[-1])
    seconds = measured["seconds"]
    return {
        "first image s": round(seconds[0], 2),
        "median s": round(statistics.median(seconds[1:]), 2),
        "slowest s": round(max(seconds[1:]), 2),
        "peak MiB": round(measured["peak_mib"]),
    }


def interval(found: int, total: int) -> str:
    """The share and its 95% Wilson interval."""
    z, p = 1.96, found / total
    middle = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return f"{p:.0%} ({max(0, middle - half):.0%}-{min(1, middle + half):.0%})"


def tables(scores: dict[str, dict], costs: dict[tuple[str, int], dict[str, float]]) -> str:
    lines: list[str] = []
    first = scores[ENGINES[0]]
    for table in ("group", "kind", "font px", "theme", "phrase language"):
        lines += ["", f"| {table} | images | " + " | ".join(ENGINES) + " |"]
        lines.append("| --- | ---: |" + " ---: |" * len(ENGINES))
        for key, (total, *_) in first[table].items():
            cells = []
            for engine in ENGINES:
                _, raw, repaired = scores[engine][table][key]
                cells.append(f"{raw / total:.0%} / {interval(repaired, total)}")
            lines.append(f"| {key} | {total} | " + " | ".join(cells) + " |")
    lines += ["", "| engine | words read, en | words read, pt |", "| --- | ---: | ---: |"]
    for engine in ENGINES:
        words = [f"{a / b:.1%}" for a, b in scores[engine]["words read"].values()]
        lines.append(f"| {engine} | " + " | ".join(words) + " |")
    lines += ["", "| engine, threads | " + " | ".join(costs[COSTED[0]]) + " |"]
    lines.append("| --- |" + " ---: |" * len(costs[COSTED[0]]))
    for (engine, threads), row in costs.items():
        lines.append(f"| {engine}, {threads} | " + " | ".join(map(str, row.values())) + " |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--tesseract", default="tesseract")
    parser.add_argument("--cost-worker", nargs="+", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.cost_worker:
        _cost_worker(*args.cost_worker, binary=args.tesseract)
        return
    if args.work is None:
        parser.error("--work is required")
    _same_inputs(args.work, args.tesseract)
    directory = args.work / "corpus"
    built = (directory / "samples.json").exists()
    samples = corpus.load(directory) if built else corpus.build(directory)
    scores = {e: score(samples, _texts(e, args.tesseract, args.work, samples)) for e in ENGINES}
    costs = {(e, t): cost(e, t, args.tesseract, args.work, samples) for e, t in COSTED}
    named = {f"{engine}, {threads}": row for (engine, threads), row in costs.items()}
    (args.work / "results.json").write_text(json.dumps({"scores": scores, "cost": named}, indent=1))
    print(tables(scores, costs))


if __name__ == "__main__":
    main()
