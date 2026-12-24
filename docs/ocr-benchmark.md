# OCR for image screening: Tesseract and RapidOCR compared

| | |
| --- | --- |
| Status | Measured on 2026-12-22. **RapidOCR is the owner's choice (D2, 2026-12-22)**, as recommended here. The backend uses it since Step 3 ([image screening](multimodal.md#image-screening)). |
| Question | Which local engine should read the text of an image, so that the Guardian can check it before any model sees the image (Step 2 of [the design decision](multimodal-guardian-reviewer.md#6-steps-in-order)) |
| Engines | Tesseract 5.5.6 with its standard `eng` and `por` data; RapidOCR 3.10.1 (PP-OCRv6 small models) on ONNX Runtime 1.32.0 |
| Reproduce | [`backend/benchmarks/ocr`](../backend/benchmarks/ocr/README.md) |

## Result

RapidOCR finds far more credentials. Tesseract is cheaper in time, memory and
disk.

| | Tesseract (`eng+por`) | RapidOCR |
| --- | ---: | ---: |
| Credentials found, text as read (560 images) | 44% | **93%** |
| Credentials found, after a repair step | 74% | **99%** |
| Blocked phrases found, English / Portuguese (72 images each) | 94% / 100% | 99% / 97% |
| False alarms (148 images with no credential) | 0 | 0 |
| Median time per image, 1 CPU thread | **0.3 s** | 2.4 s |
| Median time per image, 4 CPU threads | not measured | 0.9 s |
| Peak memory of the process | **79 MiB** | 534 MiB |
| Added to the backend image | **about 110 MB** (estimate) | about 350 MB |

A screening that misses one credential in four would give a false sense of
safety, and D4 leaves no person to catch what it lets through. That outweighs
the extra cost, which is bounded: an attachment is screened once, not on every
model call.

## What was measured

852 synthetic images, with no user data. Credentials are random strings with
the shape of each format of `SECRET_PATTERNS`, inside ordinary English or
Portuguese text, drawn as a terminal, a code editor, a web page and a document
in seven fonts. Every image goes through the backend's own `sanitize_image`,
so the engines get the pixels a screening would get. An image counts as found
when the backend's Guardian, with its rules unchanged, reports the right rule
on the text the engine returned.

**Repair** is a set of fixed text rules applied to a copy of the engine's text
before the same Guardian rules (`app/multimodal/ocr_repair.py`, which the backend
uses too). It undoes what OCR does to a credential: a space put inside it, `_`
read as a space, `-----` read as a dash, `AIza` read as `Alza`.

Tesseract was tuned on a first set of images and the repair step corrected on a
second, where its first version raised false alarms on 12 to 15% of the clean
images. The figures here come from a third set, drawn with another seed after
both were final. The second set gave the same picture (RapidOCR 93% and 99%,
Tesseract 41% and 70%). Ranges in brackets are 95% confidence intervals.

### Credentials, by kind of image

| Images with a credential | Images | Tesseract, as read | Tesseract, repaired | RapidOCR, as read | RapidOCR, repaired |
| --- | ---: | ---: | ---: | ---: | ---: |
| Screenshots, 11 to 24 px text | 320 | 47% | 79% (74%-83%) | 93% | 99% (98%-100%) |
| Full-screen captures reduced to 1,568 px (10 to 11 px text) | 80 | 31% | 50% (39%-61%) | 91% | 99% (93%-100%) |
| Low contrast (45%) | 40 | 40% | 85% (71%-93%) | 90% | 100% (91%-100%) |
| Very low contrast (20%) | 40 | 55% | 82% (68%-91%) | 90% | 100% (91%-100%) |
| Photo of a screen, mild | 40 | 55% | 80% (65%-90%) | 95% | 100% (91%-100%) |
| Photo of a screen, strong | 40 | 32% | 55% (40%-69%) | 95% | 100% (91%-100%) |
| **All credentials** | 560 | 44% | 74% (70%-77%) | 93% | 99% (98%-100%) |

### Credentials, by format

| Credential | Images | Tesseract, as read | Tesseract, repaired | RapidOCR, as read | RapidOCR, repaired |
| --- | ---: | ---: | ---: | ---: | ---: |
| private key | 56 | 43% | 96% | 62% | 100% |
| AWS access key | 56 | 82% | 82% | 98% | 98% |
| GitHub classic | 56 | 29% | 59% | 96% | 98% |
| GitHub fine-grained | 56 | 25% | 68% | 98% | 98% |
| OpenAI legacy | 56 | 52% | 80% | 100% | 100% |
| OpenAI project | 56 | 39% | 64% | 100% | 100% |
| Anthropic | 56 | 34% | 73% | 100% | 100% |
| Slack bot | 56 | 86% | 91% | 100% | 100% |
| Google | 56 | 20% | 59% | 73% | 100% |
| KoreAI | 56 | 32% | 66% | 98% | 100% |

### Credentials, by text height

Screenshots only, in the pixels the engine gets.

| Text height | Images | Tesseract, as read | Tesseract, repaired | RapidOCR, as read | RapidOCR, repaired |
| --- | ---: | ---: | ---: | ---: | ---: |
| 9.8 px | 40 | 25% | 38% | 90% | 98% |
| 11 px | 80 | 19% | 49% | 89% | 98% |
| 11.4 px | 40 | 38% | 62% | 92% | 100% |
| 14 px | 80 | 45% | 82% | 94% | 100% |
| 18 px | 80 | 66% | 95% | 95% | 100% |
| 24 px | 80 | 56% | 90% | 95% | 100% |

### Blocked phrases

Six phrases per language, written as an operator would put them in
`GUARDIAN_BLOCKED_PATTERNS`, accents included.

| Blocked phrases | Images | Tesseract `eng` | Tesseract `eng+por` | RapidOCR |
| --- | ---: | ---: | ---: | ---: |
| English | 72 | 94% (87%-98%) | 94% (87%-98%) | 99% (93%-100%) |
| Portuguese | 72 | 0% (0%-5%) | 100% (95%-100%) | 97% (90%-99%) |

Portuguese phrases need the `por` data in Tesseract: with `eng` alone it finds
none of them. RapidOCR uses one model for both languages.

## What each engine gets wrong

- **Tesseract** misreads single characters and splits long random strings. Text
  under 14 px and photos are the weakest cases. It ran with `--psm 6`: in the
  tuning set, page modes 3 and 11, enlarging the image, inverting dark ones and
  turning the dictionaries off gave no better result.
- **RapidOCR**, as read, mostly fails on two formats: it shortens the `-----`
  of a private key and reads `AIza` as `Alza`. The repair step recovers both.
- **RapidOCR sometimes loses a whole line.** What is left after repair is
  mostly this: the line with the credential comes back empty or as a few stray
  characters, with no error. It happened in 7 of the 1,408 images with a
  credential or phrase of the two full runs. Reading those 7 again enlarged by
  1.25 found all 7, which is a lead for Step 3, not a measured rate.

## Cost

| Engine | Threads | First image | Median | Slowest | Peak memory |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tesseract `eng` | 1 | 0.2 s | 0.2 s | 0.4 s | 68 MiB |
| Tesseract `eng+por` | 1 | 0.4 s | 0.3 s | 0.6 s | 79 MiB |
| RapidOCR | 1 | 2.4 s | 2.4 s | 4.0 s | 534 MiB |
| RapidOCR | 4 | 1.4 s | 0.9 s | 1.3 s | 532 MiB |

24 images each, on an idle 4-core Intel Xeon at 2.30 GHz. The RapidOCR process
stays loaded between images; the first image includes loading the models.

- **Disk.** RapidOCR and its dependencies take the installed Python packages of
  the backend from 66 MB to 413 MB, about half of it OpenCV. The Tesseract
  figure adds up the program, its libraries and three data files of the
  conda-forge build. The Debian packages the backend image would use were not
  measured, because the test environment could not reach Debian's servers.
- **Network.** RapidOCR ran with the network cut off: the models it uses by
  default come inside the package. Choosing other models makes it download them
  at run time, which a screening must not do. ONNX Runtime's packages also send
  usage events to Microsoft unless `ORT_DISABLE_TELEMETRY=1` is set ([its privacy
  statement](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md)).
  The benchmark and the screening set it.
- **Licences.** Tesseract, RapidOCR and the PP-OCR models are Apache-2.0, and
  ONNX Runtime is MIT, according to their packages. The OpenCV package that
  RapidOCR needs also carries FFmpeg libraries under the LGPL.

## Limits of these figures

- The images are synthetic. Real screenshots have more colours, icons, overlaps
  and fonts; real photos have glare and moiré. Expect lower recall in use.
- Not measured: handwriting, QR codes, languages other than English and
  Portuguese, and text hidden on purpose. Text turned by 90, 180 or 270 degrees
  was only tried later, on 40 images (below).
- A clean result means that no rule matched the text the engine read. It does
  not mean that the image is safe, and it does not detect prompt injection.
  The approval rules of Step 1 stay necessary.

## What this meant for Step 3

With RapidOCR, the screening was to:

1. **Include a repair step.** Without one, more than a third of the private
   keys and a quarter of the Google keys pass. The Guardian's rules do not
   change: they check the text as read, and then the repaired copy. *Done.*
2. **Keep one engine process alive, with a limit on memory (about 1 GiB) and on
   time**, and give it decoded pixels, so OpenCV's image decoders never see an
   upload. *Done, with a limit of 2 GiB: a page of small text needs more than 1.*
3. **Measure a second reading at another scale** for the lines RapidOCR loses.
   It would at least double the time per image. *Measured and adopted (below).*
4. **Pin the exact versions** of RapidOCR, its models and ONNX Runtime, and
   record them with each screening, as the design already asks. *Done.*
5. **Review the `sk-` rule.** With no override (D4), a false alarm blocks an
   image for good. The OpenAI rule already matches ordinary hyphenated names of
   that length, such as `sk-learn-pipeline-for-the-monthly-report`, with or
   without OCR. *Reviewed, unchanged: outputs and tool data go through the same
   rule, and a stricter one would miss keys there.*

## The screening as built

Measured on 2026-12-23 with the same 852 images, given to the backend's own
screening (`python -m benchmarks.ocr.screening`): its OCR process, two readings
of each image, the repair step and the Guardian.

| Images | Blocked |
| --- | ---: |
| With a credential | 560 of 560 (99.3%-100%) |
| With a blocked phrase | 142 of 144 (95%-99.6%) |
| With neither (false alarms) | 0 of 148 (0%-2.5%) |

The two phrases it missed are one in 12 px text and one in a photo of a screen.
These images are the ones that showed what to improve, so expect less on others.

- **The second reading.** With one reading, 3 credentials and 2 phrases were
  missed. Reading those 5 images again, enlarged by 1.25, found the 3
  credentials. On the 148 clean images it raised no false alarm.
- **Lines the engine is unsure of** are kept, not dropped (`text_score` 0). On
  one reading of the 852 images this changed no result.
- **Turned text.** 40 screenshots with a credential, turned: 35 found at 90
  degrees, 38 at 180 and 39 at 270. This was one try, not part of the design.

Time and memory of the process on the machine above, with 4 threads:

| Image | Time | Peak allocated |
| --- | ---: | ---: |
| Screenshot, 1,280 x 800, some lines of text (18 images) | 1.5 s (median) | not measured |
| 1,280 x 800, full of 12 px text | 10 s | 0.9 GB |
| 1,568 x 1,176, full of 12 px text | 18 s | 1.1 GB |
| 1,568 x 1,568, full of 12 px text | 23 s | 1.2 GB |
| 3,000 x 3,000, full of 12 px text | 88 s | 3.4 GB |

The process takes 3 s to start. It gives the memory back after each image: over
seven large images in a row it did not grow.
