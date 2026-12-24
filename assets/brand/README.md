# startIN brand files

| File | What it is | Use it for |
|---|---|---|
| `startin-banner.svg` | Banner with the tagline *Intelligence in Motion.* | The top of the READMEs |
| `startin-wordmark-dark.svg` | Mark and name, paper on a transparent background | Dark pages |
| `startin-wordmark-light.svg` | Mark and name, ink on a transparent background | Light pages |
| `startin-mark.svg` | The mark on an ink square | Avatars and icons |
| `control-center-concept.webp` | **Visual concept** of a future Control Center. Not a screenshot. | Only where it is labelled as a concept |

The banner is an illustration: one line comes in, four agents work side by side, and the line passes a gate before it leaves. Its movement is decorative, stops when the reader asks for reduced motion, and shows nothing of the product's interface.

**The concept is not the product.** Its version number, progress figure, activity list and approvals are invented. It must not be used as proof of a feature, and it goes when real screens replace it.

## Colours

| Name | Hex | In diagrams it means |
|---|---|---|
| Ink black | `#111214` | The runtime |
| Warm paper | `#E9E7DF` | Data |
| Botanical lime | `#B7F36B` | Agents |
| Coral | `#FF765E` | A control that can stop something |
| Muted iris | `#7774E8` | Systems outside startIN |

## Type

The name and the tagline are set in [Hanken Grotesk](https://fonts.google.com/specimen/Hanken+Grotesk) (SIL Open Font License) and stored as outlines, so no font is loaded.

## Change them

The four SVG files and the [badges](../../docs/badges.md) are drawn by [`scripts/brand/build.py`](../../scripts/brand/build.py). Change the script and run it instead of editing the SVG files.
