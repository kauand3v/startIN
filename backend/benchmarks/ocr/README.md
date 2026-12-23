# OCR benchmark

Compares Tesseract and RapidOCR for the image screening proposed in
[the design decision](../../../docs/multimodal-guardian-reviewer.md) (Step 2,
decision D2). The results are in [docs/ocr-benchmark.md](../../../docs/ocr-benchmark.md).
Nothing here is part of the backend: the package and its Docker image contain
only `app/`, and no backend code imports this directory.

| File | What it does |
| --- | --- |
| `corpus.py` | Draws 852 images from made-up text and random credentials, and passes each through the backend's `sanitize_image` |
| `repair.py` | Undoes usual OCR mistakes inside credentials, before the Guardian's unchanged rules |
| `run.py` | Reads every image with each engine, applies the Guardian, measures time and memory |

## Run it

It needs Tesseract 5 with the `eng` and `por` data, and the DejaVu,
Liberation and JetBrains Mono fonts. From `backend/`:

```bash
pip install -e . -r benchmarks/ocr/requirements.txt
python -m benchmarks.ocr.run --work /tmp/ocr --tesseract /usr/bin/tesseract
```

A run takes about 15 minutes on 4 cores, most of it RapidOCR. The recognised
texts are kept in `--work`, so a second run repeats only the scoring and the
timings. `--work` must be an empty directory, or one made with the same corpus and
engines: the script refuses any other. Keep the machine idle while the timings
run.

The images and texts in `--work` contain credential-shaped strings. They are
random and open nothing, but secret scanners will flag them: do not commit them.
