"""Text-only requests reach every provider exactly as before Phase 7.2b.

The bodies in ``golden/`` were captured from the adapters of ``main`` before
images were added (commit 6140fcf); see :mod:`tests.llm.golden`."""

import pytest

from .golden import capture, cases, path, requests


@pytest.mark.parametrize(("provider", "case"), cases())
def test_text_only_payload_is_unchanged_byte_for_byte(provider, case):
    assert capture(provider, requests()[case]) == path(provider, case).read_bytes()


def test_every_golden_file_is_checked():
    files = {file.name for file in path("openai", "simple").parent.glob("*.json")}
    assert files == {path(provider, case).name for provider, case in cases()}
