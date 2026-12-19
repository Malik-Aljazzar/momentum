"""Cover pictures of the shipped extensions (the background of their cards in the catalog, server/extensions.py).

    python ext_covers.py        # writes server/shipped_extensions/<id>/cover.png (+ out/_ext_covers.png, 4x preview)

A cover is drawn at its native size (W x H) and shown scaled up without smoothing. The apps crop it to fit: the card in
the catalog is wider (about 3:1, top and bottom go), an extension's own banner narrower (about 2:1, the left goes) -
so the subject sits right of the middle with room above and below. A page that shows its cover itself (offline, no
network) gets it as a data: address between the markers `/* cover:start */` and `/* cover:end */` in its index.html.
"""
import base64
import io
import os
import random
import re

from PIL import Image

W, H = 200, 80
HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(HERE, "..", "server", "shipped_extensions")


def hexc(s):
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4)) + (255,)


class Pic:
    def __init__(self, w=W, h=H):
        self.im = Image.new("RGBA", (w, h), (0, 0, 0, 255))
        self.w, self.h = w, h

    def set(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.im.putpixel((x, y), hexc(c))

    def rect(self, x0, y0, x1, y1, c):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.set(x, y, c)

    def circle(self, cx, cy, r, c):
        for y in range(int(cy - r - 1), int(cy + r + 2)):
            for x in range(int(cx - r - 1), int(cx + r + 2)):
                if (x + .5 - cx) ** 2 + (y + .5 - cy) ** 2 <= r * r:
                    self.set(x, y, c)

    def bands(self, colors):
        """Stepped sky bands, top to bottom (like the app's scenes)."""
        n = len(colors)
        for i, c in enumerate(colors):
            self.rect(0, self.h * i // n, self.w - 1, self.h * (i + 1) // n - 1, c)

    def sparkle(self, x, y, c, big=False):
        self.set(x, y, c)
        for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            self.set(x + d[0], y + d[1], c)
        if big:
            for d in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                self.set(x + d[0], y + d[1], c)


def hills(p, base, amp, period, phase, c):
    """A row of soft hills: every column filled from its height down."""
    import math
    for x in range(p.w):
        top = int(base - amp * (0.5 + 0.5 * math.sin((x + phase) * 2 * math.pi / period))
                  - amp * 0.35 * (0.5 + 0.5 * math.sin((x + phase * 3) * 2 * math.pi / (period * 0.43))))
        p.rect(x, top, x, p.h - 1, c)


def check_mark(p, x, y, c):
    """A 7x6 tick with its corner at (x, y + 5)."""
    for i, (dx, dy) in enumerate(((0, 2), (1, 3), (2, 4), (3, 3), (4, 2), (5, 1), (6, 0))):
        p.set(x + dx, y + dy, c)
        p.set(x + dx, y + dy + 1, c)


def todo():
    """The to-do list: a clipboard with ticked boxes under a dusk sky, a pencil, sparkles."""
    p = Pic()
    p.bands(["#1a1c2c", "#232a4f", "#2e2b55", "#48295a", "#6f2f57", "#96435a", "#b86455"])
    rnd = random.Random(7)
    for _ in range(46):                          # stars, fewer towards the glow
        x, y = rnd.randrange(W), rnd.randrange(int(H * .55))
        p.set(x, y, "#f4f4f4" if rnd.random() < .35 else "#94b0c2")
    p.circle(28, 16, 6, "#ffcd75")               # the moon, bitten
    p.circle(31, 14, 5.5, "#232a4f")
    hills(p, 70, 9, 90, 10, "#5d275d")
    hills(p, 76, 7, 64, 40, "#33203f")
    p.rect(0, 77, W - 1, H - 1, "#1a1c2c")

    # the clipboard (board, paper, clip), right of the middle
    bx0, by0, bx1, by1 = 120, 9, 170, 78
    p.rect(bx0 + 2, by0 + 2, bx1 + 2, by1, "#1a1c2c")                     # shadow
    p.rect(bx0, by0, bx1, by1, "#8a4b38")
    p.rect(bx0, by0, bx0, by1, "#a8603f")                                 # lit left edge
    p.rect(bx1, by0, bx1, by1, "#5e2f2a")
    px0, py0, px1, py1 = bx0 + 4, by0 + 6, bx1 - 4, by1 - 4
    p.rect(px0, py0, px1, py1, "#f4f4f4")
    p.rect(px1, py0, px1, py1, "#94b0c2")                                 # paper shade on the right
    p.rect(px0, py1, px1, py1, "#94b0c2")
    p.rect(138, 5, 152, 12, "#566c86")                                     # the clip
    p.rect(139, 5, 151, 6, "#94b0c2")
    p.rect(142, 3, 148, 5, "#566c86")
    p.rect(143, 3, 147, 3, "#94b0c2")
    # four rows: three done, the fourth waiting
    for i in range(4):
        y = py0 + 7 + i * 14
        done = i < 3
        p.rect(px0 + 4, y, px0 + 11, y + 7, "#333c57")
        p.rect(px0 + 5, y + 1, px0 + 10, y + 6, "#f4f4f4" if not done else "#38b764")
        if done:
            check_mark(p, px0 + 5, y + 1, "#a7f070")
        else:
            p.rect(px0 + 4, y, px0 + 11, y, "#ffcd75")
            p.rect(px0 + 4, y + 7, px0 + 11, y + 7, "#ffcd75")
            p.rect(px0 + 4, y, px0 + 4, y + 7, "#ffcd75")
            p.rect(px0 + 11, y, px0 + 11, y + 7, "#ffcd75")
        line_c = "#94b0c2" if done else "#566c86"
        p.rect(px0 + 15, y + 2, px1 - 5 - (i * 5) % 11, y + 3, line_c)
        p.rect(px0 + 15, y + 5, px0 + 22 + (i * 7) % 9, y + 5, "#c2d3dc" if done else "#94b0c2")
        if done:                                                           # struck through
            p.rect(px0 + 15, y + 2, px1 - 5 - (i * 5) % 11, y + 2, "#73eff7" if i == 2 else "#94b0c2")

    # a pencil leaning on the board
    for k in range(26):
        x, y = 176 + k // 3, 72 - k
        p.rect(x, y, x + 2, y, "#ffcd75")
        p.set(x + 2, y, "#ef7d57")
    for k in range(3):
        p.rect(176 - 1 + k // 2, 73 + k, 178 - k, 73 + k, "#f4d6b0")
    p.set(176, 75, "#333c57")
    p.rect(184, 46, 187, 47, "#b13e53")                                   # eraser
    p.rect(184, 48, 187, 48, "#94b0c2")

    # sparkles: the satisfaction of a ticked box
    p.sparkle(110, 22, "#ffcd75", big=True)
    p.sparkle(182, 18, "#73eff7")
    p.sparkle(104, 50, "#a7f070")
    p.sparkle(191, 36, "#ffcd75")
    p.sparkle(78, 30, "#94b0c2")
    return p.im


COVERS = {"todo": todo}


def data_url(im):
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def main():
    previews = []
    for key, fn in COVERS.items():
        im = fn()
        folder = os.path.join(EXT, key)
        im.save(os.path.join(folder, "cover.png"), "PNG", optimize=True)
        page = os.path.join(folder, "index.html")
        if os.path.exists(page):
            text = open(page, encoding="utf-8").read()
            new = re.sub(r"/\* cover:start \*/.*?/\* cover:end \*/",
                         lambda _: f'/* cover:start */url("{data_url(im)}")/* cover:end */', text, flags=re.S)
            if new != text:
                open(page, "w", encoding="utf-8", newline="\n").write(new)
        previews.append(im.resize((W * 4, H * 4), Image.NEAREST))
        print(key, os.path.getsize(os.path.join(folder, "cover.png")), "bytes")
    os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
    sheet = Image.new("RGBA", (W * 4, H * 4 * len(previews) + 8 * (len(previews) - 1)), (0, 0, 0, 0))
    for i, im in enumerate(previews):
        sheet.paste(im, (0, i * (H * 4 + 8)))
    sheet.save(os.path.join(HERE, "out", "_ext_covers.png"))


if __name__ == "__main__":
    main()
