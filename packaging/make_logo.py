# Régénère assets/icon.png : .venv/bin/python packaging/make_logo.py assets/icon.png
# Logo BatchLabelRenamer : vinyle + étiquette sur carré arrondi indigo (grille d'icône macOS 1024, corps 824).
import sys
from PIL import Image, ImageDraw, ImageFilter
S = 2048  # sur-échantillonnage, réduit à 1024 à la fin
k = S / 1024
def box(cx, cy, r): return [cx - r, cy - r, cx + r, cy + r]
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
body = [100 * k, 100 * k, 924 * k, 924 * k]
mask = Image.new("L", (S, S), 0); ImageDraw.Draw(mask).rounded_rectangle(body, radius=185 * k, fill=255)
# ombre portée
sh = Image.new("RGBA", (S, S), (0, 0, 0, 0)); sh.putalpha(mask.point(lambda v: v * 0.35))
sh = sh.transform(sh.size, Image.AFFINE, (1, 0, 0, 0, 1, -12 * k)).filter(ImageFilter.GaussianBlur(24 * k))
img.alpha_composite(sh)
# dégradé indigo (accent de l'app #5E6AD2)
top, bot = (0x7C, 0x87, 0xF2), (0x3E, 0x47, 0xB0)
grad = Image.new("RGBA", (S, S))
gd = ImageDraw.Draw(grad)
for y in range(S):
    t = y / S
    gd.line([(0, y), (S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)) + (255,))
img.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(img)
cx, cy = 512 * k, 512 * k
# vinyle + sillons
d.ellipse(box(cx, cy, 318 * k), fill=(18, 18, 24, 255))
for r in range(150, 312, 14):
    d.ellipse(box(cx, cy, r * k), outline=(42, 42, 52, 255), width=int(2 * k))
# reflet
sheen = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(sheen).pieslice(box(cx, cy, 312 * k), 200, 250, fill=(255, 255, 255, 38))
ImageDraw.Draw(sheen).pieslice(box(cx, cy, 312 * k), 20, 70, fill=(255, 255, 255, 22))
disc = Image.new("L", (S, S), 0); ImageDraw.Draw(disc).ellipse(box(cx, cy, 312 * k), fill=255)
sheen = sheen.filter(ImageFilter.GaussianBlur(40 * k))
img.paste(Image.alpha_composite(img, sheen), (0, 0), disc)
# étiquette (orange chaud) + trou central
d.ellipse(box(cx, cy, 118 * k), fill=(0xFF, 0x8A, 0x4C, 255))
d.ellipse(box(cx, cy, 118 * k), outline=(0xE0, 0x6A, 0x30, 255), width=int(4 * k))
d.rounded_rectangle([cx - 62 * k, cy - 52 * k, cx + 62 * k, cy - 38 * k], radius=7 * k, fill=(255, 255, 255, 230))
d.rounded_rectangle([cx - 42 * k, cy + 38 * k, cx + 42 * k, cy + 50 * k], radius=6 * k, fill=(255, 255, 255, 170))
d.ellipse(box(cx, cy, 16 * k), fill=(30, 30, 38, 255))
img.resize((1024, 1024), Image.LANCZOS).save(sys.argv[1])
