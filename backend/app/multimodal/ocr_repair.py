"""Undo, by rule, the mistakes OCR engines make inside a credential.

The Guardian's patterns expect the exact characters. An engine that reads a
key almost perfectly still defeats them by putting a space in it, by reading
``_`` as a space or by turning ``-----`` into a dash. ``repair`` returns a
second text to give to the *same* Guardian rules; it never replaces the text
the engine returned, and it adds no rule.

The image screening (:mod:`.screening`) checks both texts. What the repair
finds, and its false alarms, are measured in docs/ocr-benchmark.md: measure
again (``benchmarks/ocr``) after changing it.
"""

from __future__ import annotations

import re
import unicodedata

_SEP = r"[ ._,\-—–]{0,3}"  # what "_" or "-" may have become
_L = r"[iIl1|!]"


def _koreai_prefix(match: re.Match[str]) -> str:
    """Twelve hexadecimal digits: a letter that is not one was a digit."""
    return f"kai_{match[1].translate(str.maketrans('lIoO', '1100'))}_"


#: Start of a credential as an engine may return it -> what it should be.
_PREFIXES = [
    (re.compile(r"\bgh([pousr])[ ._,\-]{1,3}(?=[A-Za-z0-9])"), r"gh\1_"),
    (re.compile(rf"\bg{_L}thub[ ._,\-]{{1,3}}pat[ ._,\-]{{1,3}}"), "github_pat_"),
    (re.compile(rf"\bsk{_SEP}ant{_SEP}(?=ap)"), "sk-ant-"),
    (re.compile(rf"\bsk{_SEP}pro[jil]{_SEP}"), "sk-proj-"),
    (re.compile(r"\bsk ?[\-—–~] ?(?=[A-Za-z0-9])"), "sk-"),
    (re.compile(rf"\bxox([abposr]){_SEP}(?=\d)"), r"xox\1-"),
    (re.compile(rf"\bA{_L}za"), "AIza"),
    (re.compile(rf"\bka{_L}{_SEP}([0-9a-flIoO]{{12}}){_SEP}(?=\w)"), _koreai_prefix),
    (re.compile(rf"\b([A4])K{_L}A(?=[ 0-9A-Z])"), "AKIA"),
]
_KEY_HEADER = re.compile(r"[^\w\n]*\bBEG[Il1|]N ((?:[A-Z]+ )?)PR[Il1|]VATE KEY\b[^\w\n]*")
_START = re.compile(r"\b(?:gh[pousr]_|github_pat_|sk-|xox[abposr]-|AIza|kai_|AKIA|ASIA)")


def _random_like(piece: str) -> bool:
    """A digit, or capitals beyond the first letter: not an ordinary word."""
    return any(c.isdigit() for c in piece) or piece[1:] != piece[1:].lower()


def _joined(text: str, start: int, end: int) -> str:
    """The credential whose prefix is ``text[start:end]``, without the spaces
    and line breaks inside it. Pieces are added while they look like part of a
    random string, so ordinary words end it."""
    pieces = text[end:].split(maxsplit=12)[:12]
    joined = ""
    for piece in pieces:
        core = piece.strip("\"'`.,;:|")
        if not _random_like(core) or re.search(r"[^\w\-.,;:|\"'`]", piece):
            break
        joined += core
    return text[start:end] + joined


def repair(text: str) -> str:
    """The credentials ``text`` may contain, one per line, with the usual OCR
    mistakes undone; empty when nothing starts like a credential."""
    text = unicodedata.normalize("NFKC", text).replace("×", "x")
    fixed = _KEY_HEADER.sub(lambda m: f"\n-----BEGIN {m[1]}PRIVATE KEY-----\n", text)
    found = re.findall(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----", fixed)
    for pattern, replacement in _PREFIXES:
        fixed = pattern.sub(replacement, fixed)
    found += [_joined(fixed, m.start(), m.end()) for m in _START.finditer(fixed)]
    return "\n".join(found)
