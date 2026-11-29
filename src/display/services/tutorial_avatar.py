"""Generated profile pictures for the fictional people of the tutorial videos (drawn with Pillow, no files in the repository).

The site shows a person's picture in the top bar (the logged-in user's, in a 28 px circle, see `user_profile` in
display/context_processors.py) and in the live map's follow bar (the followed contestant's crew, in a portrait box of 56 to 96
px that crops a square picture to its middle). So the picture is a friendly pilot head with aviator goggles in the middle of a
square, in big flat shapes that stay readable at 32 px, with everything that matters inside the inscribed circle and the
middle 75 % of the width.

The picture of a name is always the same one (colours from the name's place in the list of pilots, or from a hash of it), so a
file is made once and shared by every fictional person of that name, whatever task or owner they were made for.
"""

import colorsys
import hashlib
import io
from typing import Optional

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, ImageDraw

SIZE = 256
SUPERSAMPLE = 4
FOLDER = "tutorial-avatars"

# The site's brand colours (tutorials/src/remotion/brand.ts): the logo's red on the dark panel colour
BRAND_RED = (225, 29, 36)
BRAND_DARK = (18, 22, 29)
WHITE = (248, 250, 252)
INK = (20, 24, 32)
SKIN_TONES = ((255, 219, 172), (241, 194, 125), (224, 172, 105), (198, 134, 66), (141, 85, 36), (255, 205, 148))


def _hsl(hue: float, saturation: float, lightness: float) -> tuple[int, int, int]:
    red, green, blue = colorsys.hls_to_rgb(hue % 1.0, lightness, saturation)
    return round(red * 255), round(green * 255), round(blue * 255)


def palette_for(index: int) -> dict:
    """The colours of the pilot with this number: a background hue that steps round the colour wheel by the golden angle (so
    neighbours in a list of thirty differ clearly), a helmet in the hue opposite it, a skin tone by turns."""
    hue = (index * 0.381966) % 1.0
    return {
        "background": _hsl(hue, 0.55, 0.42),
        "background_top": _hsl(hue, 0.60, 0.56),
        "suit": _hsl(hue + 0.08, 0.45, 0.24),
        "helmet": _hsl(hue + 0.5, 0.70, 0.52),
        "skin": SKIN_TONES[index % len(SKIN_TONES)],
    }


def brand_palette() -> dict:
    """The account's own: the brand's dark panel with the logo's red helmet."""
    return {
        "background": BRAND_DARK,
        "background_top": (44, 52, 66),
        "suit": (10, 12, 16),
        "helmet": BRAND_RED,
        "skin": SKIN_TONES[1],
    }


def _gradient(size: int, top: tuple, bottom: tuple) -> Image.Image:
    column = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / (size - 1)
        column.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return column.resize((size, size))


def draw_avatar(palette: dict, size: int = SIZE) -> Image.Image:
    """A square picture: a pilot's head with a flying cap and goggles, shoulders below, in the colours of [palette]."""
    big = size * SUPERSAMPLE
    image = _gradient(big, palette["background_top"], palette["background"])
    draw = ImageDraw.Draw(image)

    def at(x: float, y: float) -> tuple[float, float]:
        return x * big, y * big

    def box(cx: float, cy: float, rx: float, ry: Optional[float] = None) -> list[float]:
        ry = rx if ry is None else ry
        return [*at(cx - rx, cy - ry), *at(cx + rx, cy + ry)]

    skin, helmet, suit = palette["skin"], palette["helmet"], palette["suit"]
    # Shoulders in a flight suit, with a white scarf
    draw.ellipse(box(0.5, 1.02, 0.40, 0.27), fill=suit)
    draw.polygon([at(0.40, 0.76), at(0.60, 0.76), at(0.55, 0.88), at(0.45, 0.88)], fill=WHITE)
    # Neck, ears, head
    draw.rectangle([*at(0.45, 0.66), *at(0.55, 0.80)], fill=tuple(round(c * 0.9) for c in skin))
    for side in (-1, 1):
        draw.ellipse(box(0.5 + side * 0.215, 0.53, 0.04, 0.06), fill=skin)
    draw.ellipse(box(0.5, 0.50, 0.225, 0.245), fill=skin)
    # The flying cap: the upper part of the head, ear flaps, and a stripe in white
    draw.pieslice(box(0.5, 0.50, 0.24, 0.26), 180, 360, fill=helmet)
    for side in (-1, 1):
        draw.ellipse(box(0.5 + side * 0.232, 0.52, 0.045, 0.085), fill=helmet)
    draw.rectangle([*at(0.484, 0.245), *at(0.516, 0.36)], fill=WHITE)
    # Goggles: a strap across, two big lenses with a ring, a glint on each
    draw.rectangle([*at(0.255, 0.405), *at(0.745, 0.445)], fill=INK)
    for side in (-1, 1):
        cx = 0.5 + side * 0.115
        draw.ellipse(box(cx, 0.45, 0.108), fill=INK)
        draw.ellipse(box(cx, 0.45, 0.083), fill=(150, 205, 235))
        draw.ellipse(box(cx - 0.03, 0.42, 0.027, 0.022), fill=WHITE)
    draw.rectangle([*at(0.47, 0.435), *at(0.53, 0.465)], fill=INK)
    # A smile
    draw.arc(box(0.5, 0.585, 0.085, 0.06), 20, 160, fill=INK, width=round(big * 0.016))
    return image.resize((size, size), Image.LANCZOS)


def avatar_png(palette: dict, size: int = SIZE) -> bytes:
    buffer = io.BytesIO()
    draw_avatar(palette, size).save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def _slug(first_name: str, last_name: str) -> str:
    text = f"{first_name} {last_name}".lower()
    return "".join(c if c.isalnum() else "-" for c in text).strip("-")


def pilot_palette(first_name: str, last_name: str, names: tuple = ()) -> dict:
    """The colours of a fictional pilot: by the place of the name in [names] (the list of pilots) when it is there, else by a
    hash of the name."""
    pair = (first_name, last_name)
    if pair in names:
        return palette_for(names.index(pair))
    digest = hashlib.sha256(f"{first_name} {last_name}".encode()).digest()
    return palette_for(int.from_bytes(digest[:2], "big"))


def set_person_picture(person, png: bytes, name: str) -> str:
    """Gives [person] the picture [png] through the model's own storage (FileSystemStorage in development: /data/media, served
    at /media/), as `tutorial-avatars/<name>.png`. A picture of that name that is already stored is replaced (never given a
    suffix beside it), so running again fills nothing up. The person is changed with a queryset update, so
    that no signal runs (the profile of a person made for a video must not register devices or send mail). Returns the URL."""
    from display.models import Person

    path = f"{FOLDER}/{name}.png"
    if default_storage.exists(path):
        default_storage.delete(path)  # the same name again: replaced, not given a random suffix beside it
    path = default_storage.save(path, ContentFile(png))
    Person.objects.filter(pk=person.pk).update(picture=path)
    person.picture.name = path
    return default_storage.url(path)


def give_pilot_picture(person, names: tuple = ()) -> str:
    """The generated picture of a fictional pilot (see pilot_palette), stored and set on [person]."""
    palette = pilot_palette(person.first_name, person.last_name, names)
    return set_person_picture(person, avatar_png(palette), _slug(person.first_name, person.last_name))


def give_account_picture(person) -> str:
    """The brand-coloured picture of the tutorial account's profile."""
    return set_person_picture(person, avatar_png(brand_palette()), "tutorial-account")
