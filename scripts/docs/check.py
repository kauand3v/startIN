"""Checks the documentation against the code, beyond what backend/tests/test_docs.py does.

    cd backend && python ../scripts/docs/check.py

Uses the backend's own environment. It starts nothing and needs no network. It checks that

- every image a page shows exists, and every image has a text alternative;
- docs/api-reference.md lists exactly the operations of the OpenAPI schema;
- every setting the code reads is in docs/configuration.md;
- README.md and README.pt-BR.md have the same sections, diagrams, commands, images and links.
  Objectives, comments and <placeholders> in commands may be translated.
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIPPED = {"prototypes", "node_modules", "site-packages"}
METHODS = "GET|POST|PUT|PATCH|DELETE"
VARIABLE = r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+"
problems: list[str] = []


def pages() -> list[Path]:
    return sorted(
        path
        for path in ROOT.rglob("*.md")
        if not any(p in SKIPPED or p.startswith(".") for p in path.relative_to(ROOT).parts)
    )


def without_code(text: str) -> str:
    return re.sub(r"`[^`\n]*`", "", re.sub(r"^\s*```.*?^\s*```", "", text, flags=re.S | re.M))


def check_images() -> int:
    count = 0
    for page in pages():
        text, where = without_code(page.read_text()), page.relative_to(ROOT)
        found = [(target, alt) for alt, target in re.findall(r"!\[([^\]]*)\]\(([^)\s]+)", text)]
        for tag in re.findall(r"<(?:img|source)\b[^>]*>", text):
            target = re.search(r'\bsrc(?:set)?="([^"]+)"', tag)
            alt = re.search(r'\balt="([^"]*)"', tag)
            decorated = tag.startswith("<source") or (alt and alt[1])
            found.append((target[1] if target else "", "x" if decorated else ""))
        for target, alt in found:
            count += 1
            if not alt:
                problems.append(f"{where}: image {target} has no text alternative")
            if not target.startswith("https://") and not (page.parent / target).is_file():
                problems.append(f"{where}: image {target} does not exist")
    return count


def check_api() -> int:
    with tempfile.TemporaryDirectory() as folder:
        tools = Path(folder) / "tools.json"
        tools.write_text(json.dumps({"connectors": [], "permissions": {}}))
        flags = "RUNS_API MEMORY KNOWLEDGE TOOLS METRICS MULTIMODAL VOICE ATTACHMENTS IMAGE_INPUT"
        os.environ.update({f"{flag}_ENABLED": "true" for flag in flags.split()})
        os.environ.update(
            RUNS_API_KEY="x" * 32,
            METRICS_TOKEN="y" * 32,
            TOOLS_CONFIG_PATH=str(tools),
            SQLITE_PATH=f"{folder}/check.db",
            ATTACHMENTS_DIR=f"{folder}/attachments",
            MEDIA_TMP_DIR=f"{folder}/media",
            STT_MODEL="openai/whisper-1",
            OPENAI_API_KEY="not-used",
        )
        from app.main import create_app

        schema = create_app().openapi()
    declared = {(method.upper(), path) for path, item in schema["paths"].items() for method in item}
    text = (ROOT / "docs" / "api-reference.md").read_text()
    written = set(re.findall(rf"^\| `({METHODS})` \| `(/[^`?]*)", text, flags=re.M))
    for method, path in sorted(declared - written):
        problems.append(f"docs/api-reference.md: {method} {path} is not described")
    for method, path in sorted(written - declared):
        problems.append(f"docs/api-reference.md: {method} {path} is not in the schema")
    return len(declared)


def check_settings() -> int:
    from app.core.config import Settings

    names = {name.upper() for name in Settings.model_fields}
    for source in (ROOT / "backend" / "app").rglob("*.py"):
        code = source.read_text()
        if "from_env" in code:  # {"field": "VARIABLE"}
            names |= set(re.findall(rf': "({VARIABLE})",?$', code, flags=re.M))
        names |= set(re.findall(rf'\benv(?:iron)?(?:\.get\(|\[)"({VARIABLE})"(?!\] =)', code))
        names |= set(re.findall(rf'\bread_secret\("({VARIABLE})"', code))
    text = (ROOT / "docs" / "configuration.md").read_text()
    for name in sorted(names):
        if not re.search(rf"\b{name}\b", text):
            problems.append(f"docs/configuration.md: {name} is not described")
    return len(names)


def check_readmes() -> int:
    def shape(name: str) -> dict[str, list[str]]:
        text = (ROOT / name).read_text().replace(".pt-BR.svg", ".svg")
        blocks = re.findall(r"^```(\w+)\n(.*?)^```", text, flags=re.S | re.M)
        prose = without_code(text)
        targets = re.findall(r'(?:\]\(|href=")([^)"\s]+)', prose)
        return {
            "heading levels": re.findall(r"^(#+) ", prose, flags=re.M),
            "code blocks": [language for language, _ in blocks],
            "commands": [
                re.sub(r'(?<="objective": ")[^"]*|<[^>]+>|\s+#.*', "", line)
                for language, body in blocks
                if language == "bash"
                for line in body.splitlines()
                if line and not line.startswith("#")
            ],
            "images": re.findall(r'(?:!\[[^\]]*\]\(|<img[^>]*\bsrc=")([^)"\s]+)', prose),
            "links": sorted(t for t in targets if not t.startswith(("#", "README"))),
        }

    english, portuguese = shape("README.md"), shape("README.pt-BR.md")
    for what, expected in english.items():
        if portuguese[what] != expected:
            different = [
                f"{a!r} / {b!r}" for a, b in zip(expected, portuguese[what], strict=False) if a != b
            ]
            detail = different[0] if different else f"{len(expected)} / {len(portuguese[what])}"
            problems.append(f"README.md and README.pt-BR.md differ in {what}: {detail}")
    return len(english)


if __name__ == "__main__":
    print(f"{check_images()} images")
    print(f"{check_api()} API operations")
    print(f"{check_settings()} settings")
    print(f"{check_readmes()} comparisons between the READMEs")
    for problem in problems:
        print(f"PROBLEM {problem}")
    sys.exit(1 if problems else 0)
