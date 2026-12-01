"""Draw the ribbon icons (icon.png, 96 x 96) for every pushbutton.
Run:  python installer/make_icons.py   (needs Pillow)"""
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                    "MEPTools.extension", "MEP Tools.tab")
S = 4                     # draw 4x larger, then downsample (anti-aliasing)
SIZE = 96 * S
WHITE = (255, 255, 255, 255)


def base(colour_top, colour_bottom):
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    grad = Image.new("RGBA", (SIZE, SIZE))
    gd = ImageDraw.Draw(grad)
    for y in range(SIZE):
        t = y / float(SIZE - 1)
        c = tuple(int(a + (b - a) * t) for a, b in zip(colour_top, colour_bottom))
        gd.line([(0, y), (SIZE, y)], fill=c + (255,))
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle([4 * S, 4 * S, 92 * S, 92 * S],
                                           radius=20 * S, fill=255)
    img.paste(grad, (0, 0), mask)
    return img, ImageDraw.Draw(img)


def font(size):
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(name, size * S)
        except IOError:
            continue
    return ImageFont.load_default()


def w(v):
    return int(v * S)


def duplicate():
    img, d = base((37, 99, 235), (30, 58, 138))
    d.rounded_rectangle([w(22), w(20), w(58), w(56)], radius=w(6), outline=WHITE, width=w(5))
    d.rounded_rectangle([w(38), w(38), w(74), w(74)], radius=w(6), fill=WHITE)
    d.text((w(56), w(56)), "=", font=font(26), fill=(37, 99, 235, 255), anchor="mm")
    return img


def uncircuited():
    img, d = base((239, 68, 68), (153, 27, 27))
    d.ellipse([w(26), w(18), w(70), w(62)], outline=WHITE, width=w(5))
    d.rectangle([w(38), w(62), w(58), w(74)], fill=WHITE)
    d.line([(w(20), w(80)), (w(76), w(16))], fill=WHITE, width=w(6))
    return img


def room_name():
    img, d = base((22, 163, 74), (20, 83, 45))
    d.polygon([(w(14), w(34)), (w(30), w(22)), (w(82), w(22)), (w(82), w(74)),
               (w(30), w(74)), (w(14), w(62))], fill=WHITE)
    d.ellipse([w(22), w(44), w(30), w(52)], fill=(22, 163, 74, 255))
    d.text((w(56), w(48)), "DB", font=font(24), fill=(20, 83, 45, 255), anchor="mm")
    return img


def dimensions():
    img, d = base((124, 58, 237), (76, 29, 149))
    d.rectangle([w(30), w(30), w(66), w(76)], outline=WHITE, width=w(5))
    d.line([(w(30), w(18)), (w(66), w(18))], fill=WHITE, width=w(4))
    for x in (30, 66):
        d.line([(w(x), w(12)), (w(x), w(24))], fill=WHITE, width=w(4))
    d.line([(w(80), w(30)), (w(80), w(76))], fill=WHITE, width=w(4))
    for y in (30, 76):
        d.line([(w(74), w(y)), (w(86), w(y))], fill=WHITE, width=w(4))
    return img


def cable_tray():
    img, d = base((245, 158, 11), (180, 83, 9))
    d.line([(w(16), w(34)), (w(16), w(62)), (w(80), w(62)), (w(80), w(34))],
           fill=WHITE, width=w(6), joint="curve")
    for x in (30, 44, 58, 72):
        d.line([(w(x - 6), w(62)), (w(x - 6), w(50))], fill=WHITE, width=w(3))
    d.line([(w(22), w(46)), (w(74), w(46))], fill=WHITE, width=w(3))
    return img


ICONS = {
    "Electrical.panel/Duplicate Panel Names.pushbutton": duplicate,
    "Electrical.panel/Uncircuited Fixtures.pushbutton": uncircuited,
    "Electrical.panel/Panel Name from Room.pushbutton": room_name,
    "Electrical.panel/Panel Dimensions.pushbutton": dimensions,
    "Cable Tray.panel/Cable Tray Auto Route.pushbutton": cable_tray,
}

if __name__ == "__main__":
    for folder, draw in ICONS.items():
        path = os.path.join(ROOT, folder, "icon.png")
        draw().resize((96, 96), Image.LANCZOS).save(path)
        print("wrote", path)
