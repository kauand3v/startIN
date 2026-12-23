"""Give the corpus to the backend's own image screening (see README.md).

    python -m benchmarks.ocr.screening --work /tmp/ocr

``run.py`` compares engines; this measures what the product does with the one
it uses: its OCR process, both readings, the repair and the Guardian. ``--work``
is a directory where ``run.py`` built the corpus. Prints counts and timings only.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import time
from collections import Counter
from pathlib import Path

from app.multimodal import ImageScreener, MultimodalSettings, ScreeningUnavailableError, ocr
from benchmarks.ocr import corpus


async def measure(directory: Path, samples: list[corpus.Sample], processes: int) -> None:
    settings = MultimodalSettings()
    left = iter(samples)
    counts: Counter[tuple[str, str]] = Counter()
    seconds: list[float] = []

    async def screen_images() -> None:
        engine = ocr.OcrEngine(
            timeout_seconds=settings.image_screening_timeout_seconds,
            memory_mb=settings.image_screening_memory_mb,
        )
        engine.start()
        screener = ImageScreener(engine, corpus.guardian())
        for sample in left:
            data = corpus.image_path(directory, sample).read_bytes()
            start = time.perf_counter()
            try:
                outcome = (await screener.screen(data)).outcome
            except ScreeningUnavailableError:
                outcome = "unavailable"
            seconds.append(time.perf_counter() - start)
            kind = {None: "clean", "blocked": "phrase"}.get(sample.rule, "credential")
            counts[kind, outcome] += 1
            if (outcome == "blocked") != (sample.rule is not None):
                print("wrong:", sample.name, sample.group, sample.kind, outcome, flush=True)
        await screener.aclose()

    await asyncio.gather(*(screen_images() for _ in range(processes)))
    for (kind, outcome), count in sorted(counts.items()):
        print(f"{kind}: {count} {outcome}")
    print(f"seconds per image: median {statistics.median(seconds):.1f}, max {max(seconds):.1f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--limit", type=int, help="only this many images, evenly spread")
    args = parser.parse_args()
    directory = args.work / "corpus"
    samples = corpus.load(directory)
    if args.limit:
        samples = samples[:: max(1, len(samples) // args.limit)]
    # One thread per process: faster for many images than one with several.
    ocr.THREADS = 1
    asyncio.run(measure(directory, samples, os.cpu_count() or 1))


if __name__ == "__main__":
    main()
