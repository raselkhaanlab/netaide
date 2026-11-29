"""Draw the app logo into packaging/icons and the package. Run only when the logo changes.

Needs Pillow and the Inter Display font (SIL Open Font License, https://rsms.me/inter/):

    uv run --with pillow python packaging/render_icons.py path/to/inter-folder
"""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PACKAGING = Path(__file__).resolve().parent
PACKAGE = PACKAGING.parent / "src" / "hosts_manager"
SIZES = (16, 32, 48, 64, 128, 256, 512)
PACKAGE_SIZES = (64, 128)
CANVAS = 1024
YELLOW, WHITE, TEAL = (255, 214, 10, 255), (255, 255, 255, 255), (46, 230, 176, 255)
TILE_TOP, TILE_BOTTOM = (44, 44, 48), (14, 14, 16)


def _tile():
    column = Image.new("RGBA", (1, CANVAS))
    for y in range(CANVAS):
        share = y / (CANVAS - 1)
        colour = (round(a + (b - a) * share)
                  for a, b in zip(TILE_TOP, TILE_BOTTOM, strict=True))
        column.putpixel((0, y), (*colour, 255))
    mask = Image.new("L", (CANVAS, CANVAS), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (.03 * CANVAS, .03 * CANVAS, .97 * CANVAS, .97 * CANVAS), radius=.225 * CANVAS, fill=255)
    image = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    image.paste(column.resize((CANVAS, CANVAS)), (0, 0), mask)
    return image


def _letters(fonts, m_weight, width, height):
    layer = Image.new("RGBA", (2400, 1600), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    big = ImageFont.truetype(str(fonts / "InterDisplay-Black.otf"), 700)
    small = ImageFont.truetype(str(fonts / f"InterDisplay-{m_weight}.otf"), 532)
    draw.text((300, 1000), "H", font=big, fill=YELLOW, anchor="ls")
    right = draw.textbbox((300, 1000), "H", font=big, anchor="ls")[2]
    left = draw.textbbox((0, 0), "M", font=small, anchor="ls")[0]
    draw.text((right + 30 - left, 1000), "M", font=small, fill=WHITE, anchor="ls")
    word = layer.crop(layer.getbbox())
    scale = min(width * CANVAS / word.width, height * CANVAS / word.height)
    return word.resize((round(word.width * scale), round(word.height * scale)), Image.LANCZOS)


def _writing(draw):
    """A pen stroke ending in a pencil."""
    start, first, second, end = (.27, .725), (.38, .645), (.42, .80), (.545, .705)
    for step in range(121):
        t = step / 120
        m = 1 - t
        x, y = (m ** 3 * start[i] + 3 * m * m * t * first[i] + 3 * m * t * t * second[i]
                + t ** 3 * end[i] for i in (0, 1))
        r = (.007 + .008 * math.sin(math.pi * t)) * CANVAS
        draw.ellipse((x * CANVAS - r, y * CANVAS - r, x * CANVAS + r, y * CANVAS + r), fill=TEAL)
    cos, sin, w = math.cos(-.55), math.sin(-.55), .026

    def at(u, v):
        return ((.558 + u * cos - v * sin) * CANVAS, (.715 + u * sin + v * cos) * CANVAS)

    draw.polygon([at(0, 0), at(.055, -w), at(.055, w)], fill=TEAL)
    for low, high in ((-w, -.004), (.004, w)):
        draw.polygon([at(.067, low), at(.172, low), at(.172, high), at(.067, high)], fill=TEAL)
    draw.polygon([at(.186, -w), at(.205, -w), at(.220, -w * .5), at(.220, w * .5),
                  at(.205, w), at(.186, w)], fill=TEAL)


def render(fonts, size):
    # The thin M and the pen stroke vanish at the smallest sizes, which get a simpler drawing.
    if size <= 32:
        m_weight, width, height, centre, writing = "SemiBold", .76, .50, .50, False
    else:
        m_weight, width, height, centre, writing = "Thin", .56, .40, .405, True
    image = _tile()
    word = _letters(fonts, m_weight, width, height)
    image.alpha_composite(
        word, (round(CANVAS / 2 - word.width / 2), round(centre * CANVAS - word.height / 2)))
    if writing:
        _writing(ImageDraw.Draw(image))
    return image.resize((size, size), Image.LANCZOS)


def main(fonts):
    fonts = Path(fonts)
    out = PACKAGING / "icons"
    out.mkdir(exist_ok=True)
    for size in SIZES:
        image = render(fonts, size)
        image.save(out / f"hosts-manager-{size}.png", optimize=True)
        if size in PACKAGE_SIZES:
            image.save(PACKAGE / f"icon-{size}.png", optimize=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
