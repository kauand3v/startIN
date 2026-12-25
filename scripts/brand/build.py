"""Draws the startIN brand files and the static README badges.

Text becomes outlines, so the images look the same on every machine and load no font.

    pip install fonttools
    curl -LO "https://raw.githubusercontent.com/google/fonts/main/ofl/hankengrotesk/HankenGrotesk%5Bwght%5D.ttf"
    python scripts/brand/build.py "HankenGrotesk%5Bwght%5D.ttf"

The font is Hanken Grotesk, under the SIL Open Font License. It is not stored here.
"""

# ruff: noqa: E501
import sys
from functools import cache
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ASSETS = Path(__file__).resolve().parents[2] / "assets"
INK, PAPER, LIME, CORAL = "#111214", "#E9E7DF", "#B7F36B", "#FF765E"
SVG = '<svg xmlns="http://www.w3.org/2000/svg"'

# The two folds of the mark, on a 35 x 33 grid.
LEFT = [(1.2, 12.8), (14.7, 1.3), (16.9, 2.9), (16.9, 16.3), (10.1, 22.8), (1.2, 14)]
RIGHT = [(17.6, 13.2), (23.6, 8.6), (33.5, 18), (33.5, 20.3), (19.6, 32), (17.6, 30.4)]


@cache
def font(weight: int) -> TTFont:
    return instantiateVariableFont(TTFont(sys.argv[1]), {"wght": weight})


def text(value: str, x: float, y: float, size: float, weight: int, tracking: float):
    """The outline of a line of text, and the x where it ends."""
    face = font(weight)
    glyphs, cmap, scale = face.getGlyphSet(), face.getBestCmap(), size / face["head"].unitsPerEm
    pen = SVGPathPen(glyphs, ntos=lambda n: f"{n:.1f}".rstrip("0").rstrip("."))
    for char in value:
        name = cmap[ord(char)]
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x, y)))
        x += face["hmtx"][name][0] * scale + tracking * size
    return pen.getCommands(), x


def mark(x: float, y: float, height: float, left: str, right: str) -> str:
    def fold(points, colour):
        joined = " ".join(f"{px},{py}" for px, py in points)
        return f'<polygon points="{joined}" fill="{colour}" stroke="{colour}"/>'

    scale = height / 33
    return (
        f'<g transform="translate({x} {y}) scale({scale:.4f})" stroke-linejoin="round">'
        f"{fold(LEFT, left)}{fold(RIGHT, right)}</g>"
    )


def wordmark(ink: str) -> str:
    outline, end = text("startIN", 212, 142, 128, 600, -0.03)
    width = round(end + 12)
    return (
        f'{SVG} viewBox="0 0 {width} 200" width="{width}" height="200" role="img" aria-label="startIN">'
        f'<title>startIN</title>{mark(20, 22, 156, LIME, ink)}<path d="{outline}" fill="{ink}"/></svg>\n'
    )


def icon() -> str:
    return (
        f'{SVG} viewBox="0 0 200 200" width="200" height="200" role="img" aria-label="startIN">'
        f'<title>startIN</title><rect width="200" height="200" rx="36" fill="{INK}"/>'
        f"{mark(41, 44, 112, LIME, PAPER)}</svg>\n"
    )


def banner() -> str:
    """The mark at the scale of a building, crossed by the shape of a run.

    One line comes in, four agents work side by side, and the line passes a gate before it leaves.
    It is an illustration. It shows no screen and no data of the product.
    """
    width, height, scale = 1600, 720, 27.0

    def face(points, colour):
        joined = " ".join(f"{752 + px * scale:.0f},{-118 + py * scale:.0f}" for px, py in points)
        return f'<polygon points="{joined}" fill="{colour}"/>'

    folds = [
        face([(1.2, 12.8), (14.7, 1.3), (14.7, 15.2), (8.6, 21.2), (1.2, 14)], LIME),
        face([(14.7, 1.3), (16.9, 2.9), (16.9, 16.3), (14.7, 15.2)], "#7FB83F"),
        face([(8.6, 21.2), (14.7, 15.2), (16.9, 16.3), (10.1, 22.8)], "#5E8F2A"),
        face([(17.6, 13.2), (23.6, 8.6), (33.5, 18), (19.6, 29.8)], PAPER),
        face([(17.6, 13.2), (19.6, 29.8), (19.6, 32), (17.6, 30.4)], "#A9A69B"),
        face([(19.6, 29.8), (33.5, 18), (33.5, 20.3), (19.6, 32)], "#C9C6BA"),
    ]

    base, start, end, gate = 628, 560, 1330, 1452
    lanes = [
        f"M{start} {base}C{start + 130} {base} {start + 120} {y} {start + 250} {y}"
        f"H{end - 250}C{end - 110} {y} {end - 110} {base} {end} {base}"
        for y in (196, 300, 404, 508)
    ]
    ends = [f"M0 {base}H{start}", f"M{end} {base}H{gate - 22}M{gate + 22} {base}H{width}"]
    # A dark edge keeps each line readable where it crosses a pale fold.
    lines = "".join(f'<path class="e" d="{d}"/><path class="l" d="{d}"/>' for d in ends + lanes)
    pulses = "".join(
        f'<path class="p" d="{d}" stroke="{colour}" style="animation-delay:-{delay}s"/>'
        for d, colour, delay in zip(
            lanes, (LIME, PAPER, LIME, PAPER), (1, 4, 6.5, 2.5), strict=True
        )
    )
    name, _ = text("startIN", 134, 100, 46, 600, -0.025)
    first, _ = text("Intelligence", 70, 268, 136, 500, -0.035)
    second, _ = text("in Motion.", 70, 402, 136, 500, -0.035)
    return f"""{SVG} viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="startIN. Intelligence in Motion.">
<title>startIN. Intelligence in Motion.</title>
<style>
.e,.l,.p{{fill:none}}.e{{stroke:{INK};stroke-width:9}}.l{{stroke:{PAPER};stroke-width:2.5}}
.p{{stroke-width:5;stroke-linecap:round;stroke-dasharray:46 1154;animation:run 9s linear infinite}}
@keyframes run{{from{{stroke-dashoffset:1200}}to{{stroke-dashoffset:0}}}}
@media (prefers-reduced-motion:reduce){{.p{{display:none}}}}
</style>
<clipPath id="c"><rect width="{width}" height="{height}" rx="20"/></clipPath>
<g clip-path="url(#c)">
<rect width="{width}" height="{height}" fill="{INK}"/>
{"".join(folds)}
{lines}
{pulses}
<circle cx="{start}" cy="{base}" r="9" fill="{LIME}"/>
<circle cx="{gate}" cy="{base}" r="22" fill="{INK}" stroke="{CORAL}" stroke-width="7"/>
{mark(72, 60, 50, LIME, PAPER)}
<path d="{name}{first}{second}" fill="{PAPER}"/>
</g></svg>
"""


def badge(label: str, value: str, background: str = PAPER) -> str:
    left, end = text(label, 7, 14.2, 11.5, 600, 0.01)
    split = end + 6
    right, end = text(value, split + 7, 14.2, 11.5, 600, 0.01)
    width = round(end + 7)
    return (
        f'{SVG} width="{width}" height="20" viewBox="0 0 {width} 20" role="img" aria-label="{label}: {value}">'
        f'<title>{label}: {value}</title><clipPath id="c"><rect width="{width}" height="20" rx="3"/></clipPath>'
        f'<g clip-path="url(#c)"><rect width="{width}" height="20" fill="{INK}"/>'
        f'<rect x="{split:.1f}" width="{width}" height="20" fill="{background}"/></g>'
        f'<rect x=".5" y=".5" width="{width - 1}" height="19" rx="2.5" fill="none" stroke="#8B8A84" stroke-opacity=".55"/>'
        f'<path d="{left}" fill="{PAPER}"/><path d="{right}" fill="{INK}"/></svg>\n'
    )


FILES = {
    "brand/startin-banner.svg": banner,
    "brand/startin-mark.svg": icon,
    "brand/startin-wordmark-dark.svg": lambda: wordmark(PAPER),
    "brand/startin-wordmark-light.svg": lambda: wordmark(INK),
    # The source of every value is in docs/badges.md. Change both together.
    "badges/status.svg": lambda: badge("status", "pre-alpha", CORAL),
    "badges/status.pt-BR.svg": lambda: badge("status", "pré-alfa", CORAL),
    "badges/python.svg": lambda: badge("Python", "3.11 | 3.12"),
    "badges/nextjs.svg": lambda: badge("Next.js", "16"),
    "badges/license.svg": lambda: badge("license", "MIT"),
    "badges/license.pt-BR.svg": lambda: badge("licença", "MIT"),
    "badges/docs.svg": lambda: badge("documentation", "docs/"),
    "badges/docs.pt-BR.svg": lambda: badge("documentação", "docs/"),
    "badges/security.svg": lambda: badge("security", "policy"),
    "badges/security.pt-BR.svg": lambda: badge("segurança", "política"),
}

if __name__ == "__main__":
    for name, draw in FILES.items():
        path = ASSETS / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(draw(), encoding="utf-8")
        print(path.relative_to(ASSETS.parent))
