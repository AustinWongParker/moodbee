"""Make the app icons in web/img/icons/ from Adrian Ortiz's bee (web/img/Moodbee_Logo-01.png).

Run once after changing the logo, then commit the PNGs:
    .venv\\Scripts\\python -m pip install -r requirements-dev.txt
    .venv\\Scripts\\python scripts\\make_icons.py
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "web" / "img" / "Moodbee_Logo-01.png"
OUT = ROOT / "web" / "img" / "icons"
CREAM = (255, 250, 238, 255)  # --cream in css/base.css (also the manifest background_color)

# name: (size, share of the icon the bee fills, background)
ICONS = {
    "icon-192.png": (192, 0.86, CREAM),
    "icon-512.png": (512, 0.86, CREAM),
    # Maskable: phones crop to a circle or squircle, keeping only the middle 80%. Keep the bee well inside it.
    "icon-maskable-512.png": (512, 0.62, CREAM),
    # iOS adds its own rounded corners and ignores transparency, so a full background.
    "apple-touch-icon.png": (180, 0.80, CREAM),
}


def bee_bounds(img: Image.Image) -> Image.Image:
    """The bee cropped to its visible pixels, padded to a square so it stays centred."""
    bee = img.crop(img.getbbox())
    side = max(bee.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(bee, ((side - bee.width) // 2, (side - bee.height) // 2))
    return square


def make(size: int, fill: float, background) -> Image.Image:
    bee = bee_bounds(Image.open(SOURCE).convert("RGBA"))
    inner = round(size * fill)
    bee = bee.resize((inner, inner), Image.LANCZOS)
    icon = Image.new("RGBA", (size, size), background)
    offset = (size - inner) // 2
    icon.alpha_composite(bee, (offset, offset))
    return icon.convert("RGB")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (size, fill, background) in ICONS.items():
        make(size, fill, background).save(OUT / name, optimize=True)
        print(f"wrote web/img/icons/{name} ({size}x{size})")


if __name__ == "__main__":
    main()
