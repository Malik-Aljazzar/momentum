"""Google Play store graphics from the pixel art (run after generate.py):

    .venv/Scripts/python pixelart/play_store.py      -> docs/play/icon-512.png, docs/play/feature-graphic.png

icon-512.png: the 504 px app icon (24 art px x 21) on its navy background, padded to Play's exact 512 x 512.
feature-graphic.png: 1024 x 500, no alpha - a sunset road, bicycle -> fighter jet -> spaceship climbing, the name.
"""
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
DEST = os.path.join(HERE, "..", "docs", "play")
FONT = os.path.join(HERE, "..", "android", "app", "src", "main", "res", "font", "silkscreen_bold.ttf")
NAVY = (41, 54, 111)
S = 4                                   # screen pixels per art pixel
W, H = 1024 // S, 500 // S              # 256 x 125 art pixels
# the welcome page's sunset (server/landing.html .sky-land): colour bands from the top, in percent
SKY = [(0, "#232a4f"), (22, "#2e2b55"), (36, "#48295a"), (48, "#6f2f57"), (58, "#96435a"), (66, "#b86455")]
ROAD_TOP = 105


def rgb(hex_):
    return tuple(int(hex_[i:i + 2], 16) for i in (1, 3, 5))


def sprite(*path):
    return Image.open(os.path.join(OUT, *path)).convert("RGBA")


def icon():
    src = sprite("app_icon_512.png")
    im = Image.new("RGBA", (512, 512), NAVY + (255,))
    im.paste(src, ((512 - src.width) // 2, (512 - src.height) // 2), src)
    return im


def feature():
    art = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(art)
    for i, (pct, col) in enumerate(SKY):
        end = SKY[i + 1][0] if i + 1 < len(SKY) else 100
        d.rectangle([0, round(pct * ROAD_TOP / 100), W, round(end * ROAD_TOP / 100)], fill=rgb(col))
    for x, y in [(150, 6), (171, 19), (118, 9), (226, 4), (140, 27), (247, 31), (100, 24), (205, 12), (12, 6),
                 (34, 30), (79, 4), (160, 36), (236, 46), (190, 41), (128, 40)]:      # small stars, like the welcome page
        d.point((x, y), fill=(230, 230, 255))
    for x, y in [(171, 19), (79, 4), (236, 46)]:
        d.point([(x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)], fill=(150, 150, 200))
    sun = sprite("icons", "scene_sun.png")
    art.alpha_composite(sun, (212 - sun.width // 2, ROAD_TOP - 30 - sun.height // 2))   # setting behind the mountains
    for layer in ("scene_mountains_far.png", "scene_mountains_near.png"):
        m = sprite("icons", layer)
        for x in range(0, W, m.width):
            art.alpha_composite(m, (x, ROAD_TOP - m.height))
    d.rectangle([0, ROAD_TOP, W, H], fill=(27, 30, 43))
    for x in range(0, W, 16):                                   # the dashed middle line
        d.rectangle([x, ROAD_TOP + 9, x + 7, ROAD_TOP + 10], fill=(150, 125, 85))
    # the journey: from the bicycle on the road to the spaceship in the sky
    for name, x, y in [("fahrrad", 16, ROAD_TOP - 31), ("kampfjet", 100, 50), ("raumschiff", 182, 18)]:
        art.alpha_composite(sprite(name, "frame_0.png"), (x, y))
    im = art.resize((W * S, H * S), Image.NEAREST).convert("RGB")
    d = ImageDraw.Draw(im)
    d.fontmode = "1"                                            # crisp pixel font, no smoothing
    font = ImageFont.truetype(FONT, 64)
    x, y = 56, 44
    d.text((x + S, y + S), "MOMENTUM", font=font, fill=(11, 12, 18))
    d.text((x, y), "MOMENTUM", font=font, fill=(244, 244, 244))
    return im


if __name__ == "__main__":
    os.makedirs(DEST, exist_ok=True)
    icon().save(os.path.join(DEST, "icon-512.png"))
    feature().save(os.path.join(DEST, "feature-graphic.png"))
    print("wrote", os.path.normpath(DEST))
