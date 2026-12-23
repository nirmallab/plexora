"""Draw the macOS disk image's window background: background.tiff.

The window is 660x400 points with Plexora.app centred at (180, 170) and the
Applications link at (480, 170) -- Tauri's dmg defaults, which
tauri.conf.json's bundle.macOS.dmg spells out. This draws an arrow between
the two and one line saying what to do, at 1x and 2x, and joins them into
one TIFF so Finder picks the sharp one on a Retina screen.

    python desktop/src-tauri/dmg/make_background.py   (needs Pillow, macOS)
"""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
W, H = 660, 400
APP_X, LINK_X, ICON_Y = 180, 480, 170
BG = (245, 246, 248)
INK = (152, 160, 172)
TEXT = (96, 104, 116)
FONT = "/System/Library/Fonts/SFNS.ttf"


def draw(scale: int) -> Image.Image:
    s = scale
    im = Image.new("RGB", (W * s, H * s), BG)
    d = ImageDraw.Draw(im)
    # The arrow: from just right of the app icon to just left of Applications.
    x0, x1, y = (APP_X + 84) * s, (LINK_X - 84) * s, ICON_Y * s
    d.line([(x0, y), (x1 - 2 * s, y)], fill=INK, width=3 * s)
    head = 11 * s
    d.line([(x1 - head, y - head), (x1, y), (x1 - head, y + head)], fill=INK, width=3 * s, joint="curve")
    font = ImageFont.truetype(FONT, 15 * s)
    msg = "Drag Plexora into Applications"
    tw = d.textlength(msg, font=font)
    d.text(((W * s - tw) / 2, 300 * s), msg, fill=TEXT, font=font)
    return im


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        one, two = Path(tmp, "bg.png"), Path(tmp, "bg@2x.png")
        draw(1).save(one, dpi=(72, 72))
        draw(2).save(two, dpi=(144, 144))
        out = HERE / "background.tiff"
        subprocess.run(["tiffutil", "-cathidpicheck", str(one), str(two), "-out", str(out)], check=True)
        print(out)


if __name__ == "__main__":
    main()
