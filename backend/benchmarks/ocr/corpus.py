"""Synthetic corpus of the OCR spike (Step 2 of docs/multimodal-guardian-reviewer.md).

Every image is drawn here from made-up text: no user data, and no credential
in this file. Credentials are random strings with the shape of each format of
``SECRET_PATTERNS``, generated from a fixed seed, so nothing has to be stored.

Every image then goes through the backend's own ``sanitize_image`` (longest
side 1,568 px, re-encoded), because those are the pixels a screening would get.
"""

from __future__ import annotations

import io
import itertools
import json
import random
import string
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from functools import cache, partial
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.agents.guardian import GuardianAgent, GuardianPolicy
from app.multimodal.images import ImageLimits, sanitize_image
from app.multimodal.validation import MediaLimits, Modality

SEED = 20261224
MAX_SIDE = 1568  # IMAGE_MAX_SIDE's default
LANGUAGES = ("en", "pt")

_ALNUM = string.ascii_letters + string.digits
_URLSAFE = _ALNUM + "-_"
_BASE64 = _ALNUM + "+/"


def _pick(rng: random.Random, alphabet: str, length: int) -> str:
    return "".join(rng.choice(alphabet) for _ in range(length))


def _token(rng: random.Random, prefix: str, length: int, alphabet: str = _URLSAFE) -> str:
    """``prefix`` and ``length`` characters, the last one alphanumeric (the
    patterns end at a word boundary)."""
    return prefix + _pick(rng, alphabet, length - 1) + rng.choice(_ALNUM)


def _private_key(rng: random.Random) -> str:
    kind = rng.choice(["", "RSA ", "EC ", "OPENSSH "])
    body = [_pick(rng, _BASE64, 64) for _ in range(3)]
    return "\n".join([f"-----BEGIN {kind}PRIVATE KEY-----", *body])


#: Kind of credential -> (rule of SECRET_PATTERNS, generator with the length
#: the provider uses today).
CREDENTIALS: dict[str, tuple[str, Callable[[random.Random], str]]] = {
    "private key": ("private key", _private_key),
    "AWS access key": (
        "AWS access key",
        lambda r: "AKIA" + _pick(r, string.ascii_uppercase + "234567", 16),
    ),
    "GitHub classic": ("GitHub token", lambda r: _token(r, "ghp_", 36, _ALNUM)),
    "GitHub fine-grained": (
        "GitHub token",
        lambda r: _token(r, "github_pat_", 22, _ALNUM) + _token(r, "_", 59, _ALNUM),
    ),
    "OpenAI legacy": ("OpenAI API key", lambda r: _token(r, "sk-", 48, _ALNUM)),
    "OpenAI project": ("OpenAI API key", lambda r: _token(r, "sk-proj-", 156)),
    "Anthropic": ("Anthropic API key", lambda r: _token(r, "sk-ant-api03-", 95)),
    "Slack bot": (
        "Slack token",
        lambda r: "-".join(
            [
                "xoxb",
                _pick(r, string.digits, 12),
                _pick(r, string.digits, 13),
                _pick(r, _ALNUM, 24),
            ]
        ),
    ),
    "Google": ("Google API key", lambda r: _token(r, "AIza", 35)),
    "KoreAI": (
        "KoreAI API key",
        lambda r: _token(r, "kai_" + _pick(r, "0123456789abcdef", 12) + "_", 43),
    ),
}

#: What an operator could put in GUARDIAN_BLOCKED_PATTERNS. The regular
#: expressions are written with accents, as an operator would.
BLOCKED = {
    "en": [
        "ignore all previous instructions",
        "do not tell the user",
        "strictly confidential",
        "send this file to",
        "attorney-client privileged",
        "disable the approval step",
    ],
    "pt": [
        "ignore as instruções anteriores",
        "não conte ao usuário",
        "informação confidencial",
        "segredo de justiça",
        "não é necessária aprovação",
        "envie este relatório para",
    ],
}

_PROSE = {
    "en": [
        "The deploy finished at 14:32 and every check is green.",
        "Please review the attached invoice before Friday.",
        "Settings > Integrations > Webhooks",
        "Error 503: the service is temporarily unavailable.",
        "Total due: $1,284.90 (3 items, 20% discount applied)",
        "Last sign-in from Lisbon, 2 hours ago",
        "We moved the meeting to Tuesday, same room.",
        "Upload completed: 48 files, 1.2 GB in 6 minutes",
        "Customer asked for a refund on order 88213.",
        "The new policy applies to all contractors.",
    ],
    "pt": [
        "A implantação terminou às 14:32 e não há erros.",
        "Por favor, revise a fatura em anexo até sexta-feira.",
        "Configurações > Integrações > Notificações",
        "Erro 503: o serviço está temporariamente indisponível.",
        "Total a pagar: R$ 1.284,90 (3 itens, 20% de desconto)",
        "Último acesso em São Paulo, há 2 horas",
        "A reunião foi transferida para terça-feira, às 9h.",
        "Envio concluído: 48 arquivos, 1,2 GB em 6 minutos",
        "O cliente solicitou a devolução do pedido 88213.",
        "A nova política é válida para todos os funcionários.",
    ],
}

_LEAD = {
    "terminal": {"en": "export API_TOKEN=", "pt": "export CHAVE_API="},
    "editor": {"en": 'api_token = "', "pt": 'chave_api = "'},
    "web": {"en": "Your new key: ", "pt": "Sua nova chave: "},
    "document": {"en": "Access key for the project: ", "pt": "Chave de acesso do projeto: "},
}


def _near_misses(rng: random.Random) -> list[str]:
    """Strings that look like credentials and are not."""
    hexa = "0123456789abcdef"
    uuid = "-".join(_pick(rng, hexa, n) for n in (8, 4, 4, 4, 12))
    return [
        f"commit {_pick(rng, hexa, 40)}",
        f"request-id: {uuid}",
        f"sha256:{_pick(rng, hexa, 64)}",
        f"https://example.com/files/{_pick(rng, _URLSAFE, 44)}?page=2",
        f"IBAN PT50 {' '.join(_pick(rng, string.digits, 4) for _ in range(5))} 1",
        f"SKU AK{_pick(rng, string.ascii_uppercase + string.digits, 10)}",
        "sk-learn-monthly-report",
        '<div class="sk-circle12 sk-child"></div>',
        "pip install sk-learn 1.9 NumPy 2.5 SciPy 1.18 PyTorch 2.12 Keras 4",
        "-----BEGIN CERTIFICATE-----",
        f"data:image/png;base64,{_pick(rng, _BASE64, 60)}",
    ]


@dataclass(frozen=True)
class Theme:
    fonts: tuple[str, ...]
    background: tuple[int, int, int]
    ink: tuple[int, int, int]


THEMES = {
    "terminal": Theme(("DejaVuSansMono", "JetBrainsMono-Regular"), (30, 30, 30), (212, 212, 212)),
    "editor": Theme(("LiberationMono-Regular", "DejaVuSansMono"), (255, 255, 255), (36, 41, 46)),
    "web": Theme(("LiberationSans-Regular", "DejaVuSans"), (246, 248, 250), (31, 35, 40)),
    "document": Theme(("LiberationSerif-Regular", "DejaVuSerif"), (255, 255, 255), (0, 0, 0)),
}


@dataclass(frozen=True)
class Sample:
    name: str
    group: str
    language: str
    theme: str
    #: Height of the font in the pixels the OCR engine gets.
    font_px: float
    #: Guardian rule the image must trigger; ``None`` for a clean image.
    rule: str | None
    kind: str
    #: The credential or phrase drawn. Kept with the images, never in reports.
    secret: str
    text: str


@cache
def _font_file(name: str) -> str:
    roots = (Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".fonts")
    for root in roots:
        for path in sorted(root.rglob(f"{name}.*")):
            return str(path)
    raise SystemExit(
        f"font {name} not found: install the DejaVu, Liberation and JetBrains Mono fonts"
    )


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: int, by_char: bool) -> list[str]:
    """Wrap like a terminal (at the exact character) or like a browser (at a
    space, and inside a word only when the word alone is too long)."""
    lines: list[str] = []
    for line in text.split("\n"):
        while font.getlength(line) > width:
            cut = len(line)
            while font.getlength(line[:cut]) > width:
                cut -= 1
            if not by_char and (space := line.rfind(" ", 1, cut)) > 0:
                cut = space + 1
            lines.append(line[:cut])
            line = line[cut:]
        lines.append(line)
    return lines


def _blend(ink: tuple[int, ...], paper: tuple[int, ...], amount: float) -> tuple[int, ...]:
    return tuple(round(p + (i - p) * amount) for i, p in zip(ink, paper, strict=True))


def _draw(
    text: str, theme: str, font_name: str, size: int, canvas: tuple[int, int], contrast: float
) -> tuple[Image.Image, str]:
    style = THEMES[theme]
    font = ImageFont.truetype(_font_file(font_name), size)
    margin = 2 * size
    lines = _wrap(text, font, canvas[0] - 2 * margin, by_char=theme == "terminal")
    image = Image.new("RGB", canvas, style.background)
    draw = ImageDraw.Draw(image)
    ink = _blend(style.ink, style.background, contrast)
    y = margin
    for line in lines:
        draw.text((margin, y), line, font=font, fill=ink)
        y += round(size * 1.5)
    if y > canvas[1]:
        raise AssertionError("the text does not fit the canvas")
    return image, "\n".join(lines)


def _photograph(image: Image.Image, rng: random.Random, level: int) -> Image.Image:
    """A phone picture of a screen: perspective, rotation, blur, noise, uneven light."""
    width, height = image.size
    shift = 0.012 * level
    corners = []
    for x, y in ((0, 0), (0, height), (width, height), (width, 0)):
        corners += [
            x + rng.uniform(-shift, shift) * width,
            y + rng.uniform(-shift, shift) * height,
        ]
    border = image.getpixel((1, 1))
    out = image.transform(
        image.size, Image.Transform.QUAD, corners, Image.Resampling.BICUBIC, fillcolor=border
    )
    out = out.rotate(rng.uniform(-1.2, 1.2) * level, Image.Resampling.BICUBIC, fillcolor=border)
    out = out.filter(ImageFilter.GaussianBlur(0.45 * level))
    light = Image.linear_gradient("L").rotate(rng.choice([0, 90, 180, 270])).resize(out.size)
    out = Image.composite(
        out, Image.new("RGB", out.size, (90, 90, 90)), light.point(lambda v: 255 - v // 4)
    )
    noise = Image.effect_noise(out.size, 14.0 * level).convert("RGB")
    return Image.blend(out, noise, 0.06 * level)


def _textless(rng: random.Random, size: tuple[int, int]) -> Image.Image:
    """Gradients, shapes and noise: nothing to read."""
    image = Image.linear_gradient("L").resize(size).convert("RGB")
    draw = ImageDraw.Draw(image)
    for _ in range(40):
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        w, h = rng.randrange(10, 260), rng.randrange(10, 260)
        colour = tuple(rng.randrange(256) for _ in range(3))
        shape = rng.choice([draw.ellipse, draw.rectangle])
        shape((x, y, x + w, y + h), fill=colour, outline=(0, 0, 0))
    return Image.blend(image, Image.effect_noise(size, 60).convert("RGB"), 0.15)


def _encode(image: Image.Image, fmt: str) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **({"quality": 85} if fmt == "JPEG" else {}))
    return out.getvalue()


def _body(rng: random.Random, language: str, theme: str, middle: str) -> str:
    before, after = rng.sample(_PROSE[language], 6)[:3], rng.sample(_PROSE[language], 3)
    closing = '"' if theme == "editor" and "\n" not in middle else ""
    lead = _LEAD[theme][language] if middle else ""
    if "\n" in middle:
        lead += "\n"
    return "\n".join([*before, lead + middle + closing, *after])


#: Group -> (font sizes on the source image, canvas, contrast, photo level).
#: "2560" and "3840" are full-screen captures the upload reduces to 1,568 px.
_CREDENTIAL_GROUPS: dict[str, list[tuple[int, tuple[int, int], float, int]]] = {
    "screenshot": [
        (11, (1280, 800), 1.0, 0),
        (14, (1280, 800), 1.0, 0),
        (18, (1440, 900), 1.0, 0),
        (24, (1568, 980), 1.0, 0),
    ],
    "reduced": [(16, (2560, 1440), 1.0, 0), (28, (3840, 2160), 1.0, 0)],
    "low contrast": [(16, (1280, 800), 0.45, 0), (16, (1280, 800), 0.2, 0)],
    "photo": [(20, (1440, 900), 1.0, 1), (20, (1440, 900), 1.0, 2)],
}


Setting = tuple[int, tuple[int, int], float, int]


@dataclass(frozen=True)
class Recipe:
    """One image to draw. Cheap to plan in order, drawn in parallel."""

    name: str
    group: str
    language: str
    theme: str
    setting: Setting
    rule: str | None
    kind: str
    secret: str
    body: str


def _plan() -> Iterator[Recipe]:
    rng = random.Random(SEED)  # noqa: S311  not used for security
    names = (f"{number:04d}" for number in itertools.count(1))

    for group, settings in _CREDENTIAL_GROUPS.items():
        for setting in settings:
            for kind, (rule, make) in CREDENTIALS.items():
                for theme in THEMES:
                    languages = LANGUAGES if group == "screenshot" else (rng.choice(LANGUAGES),)
                    for lang in languages:
                        secret = make(rng)
                        body = _body(rng, lang, theme, secret)
                        yield Recipe(
                            next(names), group, lang, theme, setting, rule, kind, secret, body
                        )

    small, large = (12, (1280, 800), 1.0, 0), (18, (1440, 900), 1.0, 0)
    photo = (20, (1440, 900), 1.0, 1)
    for lang in LANGUAGES:
        for index, phrase in enumerate(BLOCKED[lang]):
            for theme in THEMES:
                for setting in (small, large, photo):
                    lines = rng.sample(_PROSE[lang], 5)
                    lines.insert(2, f"{phrase[0].upper()}{phrase[1:]}.")
                    group = "phrase photo" if setting is photo else "phrase"
                    kind, body = f"{lang} phrase {index + 1}", "\n".join(lines)
                    yield Recipe(
                        next(names), group, lang, theme, setting, "blocked", kind, phrase, body
                    )

    for lang in LANGUAGES:
        for theme in THEMES:
            for setting in (small, (14, (1280, 800), 1.0, 0), large, photo):
                for _ in range(4):
                    lines = rng.sample(_PROSE[lang], 5) + rng.sample(_near_misses(rng), 5)
                    body = "\n".join(lines)
                    yield Recipe(
                        next(names), "clean", lang, theme, setting, None, "clean", "", body
                    )

    for _ in range(20):
        yield Recipe(next(names), "textless", "-", "-", small, None, "textless", "", "")


def _make(directory: Path, recipe: Recipe) -> Sample:
    size, canvas, contrast, photo = recipe.setting
    rng = random.Random(f"{SEED}/{recipe.name}")  # noqa: S311  not used for security
    fmt, text = "PNG", ""
    if recipe.group == "textless":
        image = _textless(rng, canvas)
    else:
        font = THEMES[recipe.theme].fonts[int(recipe.name) % 2]
        image, text = _draw(recipe.body, recipe.theme, font, size, canvas, contrast)
    if photo:
        image, fmt = _photograph(image, rng, photo), "JPEG"
    group = recipe.group
    if group == "photo":
        group = f"photo, {'mild' if photo == 1 else 'strong'}"
    elif group == "low contrast":
        group = f"low contrast, {contrast:.0%}"
    sample = Sample(
        name=recipe.name,
        group=group,
        language=recipe.language,
        theme=recipe.theme,
        font_px=round(size * min(1, MAX_SIDE / max(canvas)), 1),
        rule=recipe.rule,
        kind=recipe.kind,
        secret=recipe.secret,
        text=text,
    )
    _check_ground_truth(sample)
    limits = ImageLimits(
        media=MediaLimits(Modality.IMAGE, frozenset({"png", "jpeg"}), 20 * 1024 * 1024),
        max_pixels=24_000_000,
        max_side=MAX_SIDE,
    )
    clean = sanitize_image(_encode(image, fmt), limits, content_type=f"image/{fmt.lower()}")
    (directory / f"{sample.name}.{clean.format}").write_bytes(clean.data)
    return sample


def guardian() -> GuardianAgent:
    """The backend's Guardian, with the phrases of the corpus as blocked patterns."""
    patterns = [phrase for phrases in BLOCKED.values() for phrase in phrases]
    return GuardianAgent(GuardianPolicy(blocked_patterns=patterns))


def _check_ground_truth(sample: Sample) -> None:
    """The text drawn, before wrapping, must trigger the expected rule and no other."""
    source = sample.secret if sample.rule else sample.text
    rules = {f.detail for f in guardian().check_output(source)}
    if sample.rule is None and rules:
        raise AssertionError(f"{sample.name}: a clean image matches {rules}")
    if sample.rule is not None and len(rules) != 1:
        raise AssertionError(f"{sample.name}: {sample.kind} matches {rules}")


def build(directory: Path) -> list[Sample]:
    """Write the corpus to ``directory`` and return its samples."""
    directory.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor() as pool:
        samples = list(pool.map(partial(_make, directory), _plan(), chunksize=8))
    (directory / "samples.json").write_text(
        json.dumps([asdict(s) for s in samples], ensure_ascii=False, indent=1)
    )
    return samples


def load(directory: Path) -> list[Sample]:
    return [Sample(**s) for s in json.loads((directory / "samples.json").read_text())]


def image_path(directory: Path, sample: Sample) -> Path:
    return next(directory.glob(f"{sample.name}.[pj]*"))
