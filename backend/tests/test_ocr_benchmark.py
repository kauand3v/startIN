"""The OCR benchmark (benchmarks/ocr) measures what it says: the credentials it
draws match the Guardian's rules, and its repair step undoes OCR mistakes
without raising false alarms. No OCR engine or font is needed."""

import random

import pytest

from app.multimodal.ocr_repair import repair
from benchmarks.ocr import corpus


def details(text: str) -> list[str]:
    return [f.detail for f in corpus.guardian().check_output(text)]


@pytest.mark.parametrize("kind", corpus.CREDENTIALS)
def test_a_drawn_credential_triggers_its_rule_only(kind):
    rule, make = corpus.CREDENTIALS[kind]
    for seed in range(20):
        found = details(make(random.Random(seed)))  # noqa: S311
        assert found == [f"output contains what looks like a {rule}"]


@pytest.mark.parametrize("kind", corpus.CREDENTIALS)
def test_repair_finds_a_credential_an_engine_split(kind):
    rule, make = corpus.CREDENTIALS[kind]
    secret = make(random.Random(7))  # noqa: S311
    if kind == "private key":
        read = secret.replace("-----", "—")
    else:
        read = secret.replace("_", " ") if "_" in secret[:12] else secret
        middle = len(read) // 2
        read = f"{read[:middle]} {read[middle:]}"
    assert details(repair(read)) == [f"output contains what looks like a {rule}"]


def test_repair_raises_no_alarm_on_clean_text():
    for language in corpus.LANGUAGES:
        for seed in range(50):
            rng = random.Random(seed)  # noqa: S311
            lines = [*corpus._PROSE[language], *corpus._near_misses(rng)]
            rng.shuffle(lines)
            text = "\n".join(lines)
            assert details(text) == []
            assert details(repair(text)) == []
