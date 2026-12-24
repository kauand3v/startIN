"""Draws the architectural backdrops in public/scene.

The concrete shapes behind the agents are generated, not photographed: cast
planes with a noise texture, a light from the left and soft shadows. Run it
again only to change them:

    python3 tools/render_backdrops.py   # needs numpy and Pillow
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "public" / "scene"
SS = 2  # supersampling
WARM = np.array([1.0, 0.955, 0.895])  # ivory under neutral light
rng = np.random.default_rng(7)

Point = tuple[float, float]


def noise(w: int, h: int, cell_x: float, cell_y: float) -> np.ndarray:
    grid = rng.random((max(2, int(h / cell_y) + 2), max(2, int(w / cell_x) + 2)))
    image = Image.fromarray((grid * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC)
    return np.asarray(image, dtype=np.float32) / 255 - 0.5


def concrete(w: int, h: int) -> np.ndarray:
    """Relative brightness of cast concrete, around 1."""
    t = np.ones((h, w), dtype=np.float32)
    for cell, gain in ((220, 0.20), (90, 0.12), (34, 0.09), (12, 0.06)):
        t += noise(w, h, cell, cell) * gain
    t += noise(w, h, 9, 260) * 0.10  # streaks of the formwork
    t += (rng.random((h, w)) - 0.5) * 0.11  # grain
    pits = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(pits)
    for _ in range(int(w * h / 5200)):
        x, y, r = rng.random() * w, rng.random() * h, rng.random() ** 3 * 3.0 + 0.5
        draw.ellipse((x - r, y - r, x + r, y + r), fill=int(60 + rng.random() * 120))
    t -= np.asarray(pits.filter(ImageFilter.GaussianBlur(0.8)), dtype=np.float32) / 255 * 0.32
    return t


class Scene:
    def __init__(self, w: int, h: int):
        self.w, self.h = w * SS, h * SS
        self.rgb = np.zeros((self.h, self.w, 3), dtype=np.float32)
        self.alpha = np.zeros((self.h, self.w), dtype=np.float32)
        self.yy, self.xx = np.mgrid[0 : self.h, 0 : self.w].astype(np.float32) / SS

    def mask(self, points: list[Point], blur: float = 0) -> np.ndarray:
        image = Image.new("L", (self.w, self.h), 0)
        ImageDraw.Draw(image).polygon([(x * SS, y * SS) for x, y in points], fill=255)
        image = image.filter(ImageFilter.GaussianBlur(max(0.6, blur * SS)))
        return np.asarray(image, dtype=np.float32) / 255

    def ramp(self, start: Point, end: Point, a: float, b: float) -> np.ndarray:
        """Brightness going from ``a`` at ``start`` to ``b`` at ``end``."""
        dx, dy = end[0] - start[0], end[1] - start[1]
        t = ((self.xx - start[0]) * dx + (self.yy - start[1]) * dy) / (dx * dx + dy * dy)
        t = np.clip(t, 0, 1)
        t = t * t * (3 - 2 * t)
        return a + (b - a) * t

    def plane(self, points: list[Point], light: np.ndarray, shadows: list[np.ndarray] = ()) -> None:
        mask = self.mask(points)
        shade = light * concrete(self.w, self.h)
        for shadow in shadows:
            shade = shade * (1 - 0.72 * shadow)
        colour = np.clip(shade, 0, 1)[..., None] * WARM
        self.rgb = self.rgb * (1 - mask[..., None]) + colour * mask[..., None]
        self.alpha = np.maximum(self.alpha, mask)

    def line(self, points: list[Point], strength: float) -> None:
        """A lit edge."""
        image = Image.new("L", (self.w, self.h), 0)
        ImageDraw.Draw(image).line([(x * SS, y * SS) for x, y in points], fill=255, width=SS)
        mask = np.asarray(image.filter(ImageFilter.GaussianBlur(0.7)), dtype=np.float32) / 255
        self.rgb += (mask * strength)[..., None] * WARM

    def save(self, name: str, fade: np.ndarray | None = None) -> None:
        alpha = self.alpha if fade is None else self.alpha * fade
        data = np.dstack([np.clip(self.rgb, 0, 1), np.clip(alpha, 0, 1)])
        image = Image.fromarray((data * 255).astype(np.uint8), "RGBA")
        # 1.5 times the size it is shown at: enough for dense screens, small to load.
        size = (round(self.w / SS * 1.5), round(self.h / SS * 1.5))
        image.resize(size, Image.LANCZOS).save(OUT / name, quality=74, method=6, alpha_quality=80)


def arc(cx: float, cy: float, rx: float, ry: float, a0: float, a1: float, n: int = 90) -> list[Point]:
    return [
        (cx + rx * math.cos(math.radians(a)), cy + ry * math.sin(math.radians(a)))
        for a in np.linspace(a0, a1, n)
    ]


def disc() -> None:
    """Top right: a disc cut by a wall, and the walls that rise behind it."""
    s = Scene(620, 620)
    s.plane([(330, 640), (640, 300), (640, 640)], s.ramp((640, 340), (380, 640), 0.10, 0.0))
    s.plane([(200, 300), (640, 60), (640, 236), (262, 420)], s.ramp((330, 320), (640, 120), 0.03, 0.42))
    s.plane([(262, 420), (640, 236), (640, 300), (330, 640), (300, 560)], s.ramp((640, 250), (320, 560), 0.24, 0.02))
    s.line([(452, 162), (640, 60)], 0.18)
    face = [*arc(430, 128, 232, 232, 90, 270), (430, -110)]
    diagonal = s.mask([(120, 420), (200, 262), (440, 120), (440, 420)], blur=16)
    s.plane(face, s.ramp((200, 40), (440, 330), 0.98, 0.62), [diagonal * 0.75])
    s.plane([(430, -20), (452, -20), (452, 366), (430, 360)], s.ramp((430, 0), (452, 0), 0.10, 0.05))
    fade = s.ramp((0, 640), (0, 330), 0.0, 1.0)
    s.save("disc.webp", np.minimum(fade, 1))


def arches() -> None:
    """Left: a slab with one rounded corner, and a ramp that sweeps below it."""
    s = Scene(420, 620)
    slab = [(28, 60), (74, 60), *arc(74, 150, 60, 90, 270, 360), (134, 330), (28, 330)]
    s.plane([(0, 40), (28, 60), (28, 330), (0, 330)], s.ramp((0, 0), (28, 0), 0.05, 0.16))
    fold = s.mask([(94, 60), (160, 60), (160, 340), (62, 340)], blur=9)
    s.plane(slab, s.ramp((28, 60), (134, 330), 0.96, 0.66), [fold * 0.35])
    outer = arc(0, 720, 330, 400, 270, 360)
    inner = arc(0, 760, 250, 300, 360, 270)
    s.plane([*outer, *inner], s.ramp((0, 330), (330, 640), 0.44, 0.16))
    s.plane([(0, 320), *arc(0, 720, 330, 400, 270, 338), *arc(-38, 700, 312, 340, 332, 270)], s.ramp((0, 330), (250, 470), 0.70, 0.34))
    s.line(arc(0, 720, 330, 400, 270, 345), 0.20)
    fade = s.ramp((0, 620), (0, 520), 0.0, 1.0)
    s.save("arches.webp", fade)


def wedge() -> None:
    """Bottom right: a quarter arch and a beam of light on the floor."""
    s = Scene(560, 460)
    s.plane([(560, 40), *arc(560, 330, 300, 270, 270, 180), (260, 470), (560, 470)], s.ramp((300, 440), (560, 60), 0.02, 0.52))
    s.plane([(560, 122), *arc(560, 330, 214, 198, 270, 180), (346, 470), (560, 470)], s.ramp((560, 130), (360, 330), 0.12, 0.03))
    s.plane([(120, 460), (470, 296), (560, 312), (560, 372), (380, 460)], s.ramp((560, 310), (140, 460), 0.95, 0.44))
    s.plane([(380, 460), (560, 372), (560, 460)], s.ramp((560, 380), (420, 460), 0.18, 0.05))
    s.line([(120, 460), (470, 296), (560, 312)], 0.25)
    fade = s.ramp((60, 460), (300, 380), 0.25, 1.0)
    s.save("wedge.webp", fade)


def monolith() -> None:
    """The picture in the sidebar: a tower against a pale sky."""
    s = Scene(400, 290)
    s.plane([(0, 0), (400, 0), (400, 290), (0, 290)], s.ramp((0, 0), (60, 290), 0.60, 0.80))
    s.plane([(330, 176), (400, 158), (400, 290), (330, 290)], s.ramp((330, 180), (400, 290), 0.94, 0.80))
    s.plane([(352, 206), (400, 196), (400, 290), (352, 290)], s.ramp((352, 206), (400, 290), 0.36, 0.22))
    s.plane([(140, 184), (312, 34), (312, 290), (140, 290)], s.ramp((140, 220), (312, 80), 0.16, 0.07))
    s.plane([(312, 34), (330, 62), (330, 290), (312, 290)], s.ramp((312, 40), (330, 290), 0.30, 0.18))
    for x in range(168, 312, 28):
        top = 184 - (x - 140) * 150 / 172
        s.line([(x, top), (x, 290)], 0.05)
    s.line([(140, 184), (312, 34)], 0.35)
    s.plane([(0, 214), (74, 262), (74, 290), (0, 290)], s.ramp((0, 214), (74, 290), 0.10, 0.05))
    s.save("monolith.webp")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for draw_scene in (disc, arches, wedge, monolith):
        draw_scene()
    for file in sorted(OUT.glob("*.webp")):
        print(file.name, file.stat().st_size // 1024, "KB")
