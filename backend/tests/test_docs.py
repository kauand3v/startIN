"""The documentation stays true to the repository: links and anchors resolve,
the README points at the current repository, the feature-flag dependencies it
documents are the ones the settings enforce, and the production restore
runbook is the sequence the production smoke test runs in CI."""

import os
import re
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
DEPLOYMENT = ROOT / "docs" / "deployment.md"
COMPOSE = ROOT / "infrastructure" / "compose"

# The maintained documentation. Not checked: prototypes/, installed packages,
# and hidden directories (.git, .venv, and tool caches such as .pytest_cache,
# which write their own README.md), so the set is the same locally and in CI.
SKIPPED = {"prototypes", "node_modules", "site-packages"}
DOCS = sorted(
    path
    for path in ROOT.rglob("*.md")
    if not any(part in SKIPPED or part.startswith(".") for part in path.relative_to(ROOT).parts)
)

FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
# [text](target) or [text](target "title"), not images; text may hold [brackets].
LINK = re.compile(r"(?<!!)\[(?:[^\[\]]|\[[^\]]*\])*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def prose_lines(text: str) -> list[str]:
    """The lines of a Markdown file with fenced blocks blanked and inline code
    emptied, so examples in code are not taken for links or headings."""
    lines, fenced = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
            lines.append("")
        elif fenced:
            lines.append("")
        else:
            lines.append(re.sub(r"`[^`]*`", "``", line))
    return lines


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: link text kept, lower case, punctuation
    dropped (word characters, hyphens and spaces stay), spaces to hyphens."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    found: set[str] = set()
    seen: dict[str, int] = {}
    fenced = False
    for line in path.read_text().splitlines():
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced or not (match := HEADING.match(line)):
            continue
        base = slug(match.group(2))
        count = seen.get(base, 0)
        seen[base] = count + 1
        found.add(base if count == 0 else f"{base}-{count}")
    return found


def test_the_slug_follows_github():
    assert slug("Backend readiness and Redis health are two different signals") == (
        "backend-readiness-and-redis-health-are-two-different-signals"
    )
    assert slug("`up --wait` fails with `container ... is unhealthy`") == (
        "up---wait-fails-with-container--is-unhealthy"
    )
    assert slug("Image attachments (optional, Phase 7.2a)") == (
        "image-attachments-optional-phase-72a"
    )
    assert slug("3. Configure") == "3-configure"


def test_the_main_documents_are_checked():
    names = {path.relative_to(ROOT).as_posix() for path in DOCS}
    assert {"README.md", "docs/deployment.md", "docs/multimodal.md", "backend/README.md"} <= names


@pytest.mark.parametrize("doc", DOCS, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_relative_links_and_anchors_resolve(doc):
    broken = []
    for number, line in enumerate(prose_lines(doc.read_text()), 1):
        for match in LINK.finditer(line):
            target = match.group(1)
            if re.match(r"^[a-z][a-z0-9+.-]*:", target):  # https:, mailto:, ...
                continue
            path, _, fragment = target.partition("#")
            dest = (doc.parent / path).resolve() if path else doc
            if not dest.exists():
                broken.append(f"line {number}: {target} does not exist")
            elif fragment and dest.suffix == ".md" and fragment not in anchors(dest):
                broken.append(f"line {number}: no heading for #{fragment} in {dest.name}")
    assert not broken, "\n".join(broken)


def test_the_readme_points_at_the_current_repository():
    text = README.read_text()
    badge = "https://github.com/kauand3v/startIN/actions/workflows/ci.yml"
    assert f"[![CI]({badge}/badge.svg?branch=main)]({badge})" in text
    assert not re.search(r"github\.com/kauand3v/koreai\b", text, re.IGNORECASE)
    assert (ROOT / ".github" / "workflows" / "ci.yml").is_file()


def documented_flag_tree() -> dict[str, str]:
    """Each flag of the README's "Feature-flag dependencies" tree, mapped to
    the flag it is drawn under."""
    text = README.read_text()
    section = text[text.index("### Feature-flag dependencies") :]
    block = section[section.index("```text\n") + len("```text\n") :]
    block = block[: block.index("```")]
    parents: dict[str, str] = {}
    stack: list[tuple[int, str]] = []
    for line in block.splitlines():
        match = re.search(r"([A-Z_]+_ENABLED)", line)
        if not match:
            continue
        depth = match.start()
        while stack and stack[-1][0] >= depth:
            stack.pop()
        if stack:
            parents[match.group(1)] = stack[-1][1]
        stack.append((depth, match.group(1)))
    return parents


def settings(monkeypatch, **flags: bool) -> Settings:
    for name in list(os.environ):
        if name.endswith("_ENABLED"):
            monkeypatch.delenv(name)
    values: dict[str, Any] = {"_env_file": None, "runs_api_key": "k" * 32}
    values.update((name.lower(), on) for name, on in flags.items())
    return Settings(**values)


def test_the_documented_flag_dependencies_are_the_enforced_ones(monkeypatch):
    parents = documented_flag_tree()
    assert parents["IMAGE_INPUT_ENABLED"] == "ATTACHMENTS_ENABLED"
    fields = {name.upper() for name in Settings.model_fields if name.endswith("_enabled")}
    assert set(parents) | set(parents.values()) <= fields

    def ancestors(flag: str) -> list[str]:
        chain = []
        while flag in parents:
            flag = parents[flag]
            chain.append(flag)
        return chain

    for flag, parent in parents.items():
        # With its whole chain, the flag starts.
        settings(monkeypatch, **{flag: True, **dict.fromkeys(ancestors(flag), True)})
        # Without its parent (and with everything above it), it does not.
        above = dict.fromkeys(ancestors(parent), True)
        with pytest.raises(ValueError, match=f"{flag} requires {parent}"):
            settings(monkeypatch, **{flag: True, **above})

    # Every flag the settings refuse without another flag is in the documented
    # tree (METRICS_ENABLED needs a token, not a flag).
    for flag in sorted(fields):
        try:
            settings(monkeypatch, **{flag: True})
        except ValueError as exc:
            if required := re.search(rf"{flag} requires ([A-Z_]+_ENABLED)", str(exc)):
                assert parents.get(flag) == required.group(1), f"{flag} is not in the README tree"


def restore_section() -> str:
    text = DEPLOYMENT.read_text()
    start = text.index("\n## Restoring\n")
    return text[start : text.index("\n## ", start + 1)]


def test_the_restore_runbook_waits_for_redis_health_before_up_wait():
    lines = restore_section().splitlines()
    commands = [line.strip() for line in lines]
    wait = next(i for i, line in enumerate(commands) if line.startswith("./wait-for-health.sh"))
    assert '"$(docker compose -f docker-compose.prod.yml ps -q redis)" healthy 60' in commands[wait]
    ups = [i for i, line in enumerate(commands) if " up -d --wait" in line]
    assert ups, "the restore starts the backend with up -d --wait"
    assert all(i > wait for i in ups), "every up --wait comes after the Redis health wait"
    assert all("--wait-timeout" in commands[i] for i in ups), "up --wait is bounded"

    script = COMPOSE / "wait-for-health.sh"
    assert script.is_file()
    assert os.access(script, os.X_OK)


def test_the_smoke_test_runs_the_documented_restore_checks():
    section = restore_section()
    smoke = (COMPOSE / "prod-smoke-test.sh").read_text()
    # The integrity check of the backup, word for word.
    check = re.search(r"python -c '(import sqlite3.*?)'", section)
    assert check, "the runbook checks the backup's integrity before restoring it"
    assert check.group(1) in smoke
    # The database copy, word for word.
    copy = re.search(r"sh -c '(cp /restore/koreai\.db .*?)'", section)
    assert copy
    assert copy.group(1) in smoke
    # The same health wait, then the bounded up --wait of the backend.
    assert '"$here/wait-for-health.sh" "$redis_id"' in smoke
    restore = smoke[smoke.index("# Restore, step by step as in docs/deployment.md") :]
    assert restore.index("wait_redis_health healthy") < restore.index("up -d --wait")
