"""Draw the button icons (icon.png + icon.dark.png, 96 px) for every
panel schedule pushbutton, in both the extension and the stand-alone
folders. Run from the repository root: python tools/build_icons.py"""
import os
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 4                      # supersampling
N = 96                     # final size

THEMES = {
    "icon.png": {"ink": (32, 36, 44), "paper": (255, 255, 255),
                 "line": (150, 158, 170)},
    "icon.dark.png": {"ink": (225, 230, 238), "paper": (52, 58, 68),
                      "line": (130, 140, 155)},
}
BLUE = (10, 92, 255)
ORANGE = (196, 98, 45)
RED = (224, 40, 34)
GREEN = (0, 150, 85)
AMBER = (255, 180, 0)


def px(v):
    return int(round(v * S))


def box(d, x0, y0, x1, y1, fill=None, outline=None, w=0, r=0):
    d.rounded_rectangle([px(x0), px(y0), px(x1), px(y1)], radius=px(r),
                        fill=fill, outline=outline, width=px(w))


def line(d, pts, color, w):
    d.line([(px(x), px(y)) for x, y in pts], fill=color, width=px(w),
           joint="curve")
    for x, y in (pts[0], pts[-1]):
        rr = w / 2.0
        d.ellipse([px(x - rr), px(y - rr), px(x + rr), px(y + rr)],
                  fill=color)


def sheet(d, t, x0, y0, x1, y1, cols, rows, orange_col=None, header=True):
    """A small panel schedule: header bar, grid, optional orange column."""
    box(d, x0, y0, x1, y1, fill=t["paper"], outline=t["ink"], w=3, r=3)
    if header:
        box(d, x0, y0, x1, y0 + 12, fill=BLUE, r=3)
        d.rectangle([px(x0), px(y0 + 8), px(x1), px(y0 + 12)], fill=BLUE)
    top = y0 + (12 if header else 0)
    cw = (x1 - x0) / float(cols)
    rh = (y1 - top) / float(rows)
    if orange_col is not None:
        cx = x0 + cw * orange_col
        d.rectangle([px(cx + 1.5), px(top + 1.5), px(cx + cw - 1.5),
                     px(y1 - 1.5)], fill=ORANGE)
    for i in range(1, cols):
        x = x0 + cw * i
        d.line([px(x), px(top), px(x), px(y1)], fill=t["line"], width=px(1.5))
    for j in range(1, rows):
        y = top + rh * j
        d.line([px(x0), px(y), px(x1), px(y)], fill=t["line"], width=px(1.5))
    box(d, x0, y0, x1, y1, outline=t["ink"], w=3, r=3)


def icon_panel_tools(d, t):
    # window with three tabs, schedule inside
    box(d, 14, 14, 36, 26, fill=BLUE, r=3)
    box(d, 38, 16, 58, 26, fill=t["line"], r=3)
    box(d, 60, 16, 80, 26, fill=t["line"], r=3)
    sheet(d, t, 8, 24, 88, 86, cols=4, rows=4, orange_col=2, header=False)
    box(d, 8, 24, 88, 34, fill=BLUE)
    box(d, 8, 24, 88, 86, outline=t["ink"], w=3, r=3)


def icon_template_editor(d, t):
    sheet(d, t, 8, 10, 70, 80, cols=3, rows=5, orange_col=1)
    # pencil
    line(d, [(46, 84), (84, 46)], t["ink"], 13)
    line(d, [(47, 83), (83, 47)], AMBER, 8)
    d.polygon([(px(38), px(92)), (px(42), px(78)), (px(52), px(88))],
              fill=t["ink"])
    line(d, [(78, 40), (90, 52)], RED, 9)


def icon_schedule_manager(d, t):
    # panel board with breakers, arrow to a schedule
    box(d, 6, 10, 40, 86, fill=t["paper"], outline=t["ink"], w=3, r=4)
    for k in range(5):
        y = 20 + k * 13
        box(d, 12, y, 34, y + 8, fill=ORANGE if k % 2 == 0 else t["line"],
            r=2)
    line(d, [(44, 48), (58, 48)], GREEN, 5)
    d.polygon([(px(56), px(40)), (px(66), px(48)), (px(56), px(56))],
              fill=GREEN)
    sheet(d, t, 62, 22, 92, 74, cols=2, rows=4, orange_col=1)


def icon_bulk_delete(d, t):
    sheet(d, t, 6, 6, 56, 62, cols=3, rows=4, orange_col=None)
    sheet(d, t, 16, 16, 66, 72, cols=3, rows=4, orange_col=1)
    # red circle with X
    d.ellipse([px(52), px(52), px(92), px(92)], fill=RED)
    line(d, [(63, 63), (81, 81)], (255, 255, 255), 6)
    line(d, [(81, 63), (63, 81)], (255, 255, 255), 6)


def icon_load_calcs(d, t):
    # calculator body
    box(d, 12, 6, 76, 90, fill=t["paper"], outline=t["ink"], w=3, r=6)
    box(d, 20, 14, 68, 32, fill=BLUE, r=3)
    # keypad
    for r_ in range(3):
        for c in range(3):
            x, y = 20 + c * 17, 40 + r_ * 16
            box(d, x, y, x + 12, y + 11,
                fill=ORANGE if (r_, c) == (2, 2) else t["line"], r=2)
    # lightning bolt
    d.polygon([(px(p[0]), px(p[1])) for p in
               [(74, 40), (60, 66), (70, 66), (62, 92), (90, 58), (78, 58),
                (88, 40)]], fill=AMBER, outline=t["ink"])


def icon_review_fixes(d, t):
    # schedule with red mark-up arrows, green check circle
    sheet(d, t, 6, 8, 70, 78, cols=3, rows=5, orange_col=1)
    line(d, [(48, 30), (64, 22)], RED, 4)
    line(d, [(30, 52), (50, 46)], RED, 4)
    d.ellipse([px(50), px(50), px(92), px(92)], fill=GREEN)
    line(d, [(60, 72), (68, 80), (82, 62)], (255, 255, 255), 6)


def icon_batch_export(d, t):
    # stack of sheets with a blue export arrow and red/blue file tabs
    for k in (2, 1, 0):
        o = k * 6
        box(d, 8 + o, 6 + o, 52 + o, 66 + o, fill=t["paper"],
            outline=t["ink"], w=3, r=3)
    for y in (32, 42, 52, 62):
        line(d, [(26, y), (54, y)], t["line"], 2)
    box(d, 58, 46, 90, 62, fill=RED, r=3)
    box(d, 58, 68, 90, 84, fill=BLUE, r=3)
    line(d, [(40, 84), (52, 84)], BLUE, 5)
    line(d, [(46, 78), (52, 84), (46, 90)], BLUE, 5)


def icon_quick_print(d, t):
    # printer with a sheet coming out and a green go dot
    box(d, 22, 8, 66, 34, fill=t["paper"], outline=t["ink"], w=3, r=2)
    box(d, 8, 30, 80, 64, fill=t["line"], outline=t["ink"], w=3, r=6)
    box(d, 22, 54, 66, 88, fill=t["paper"], outline=t["ink"], w=3, r=2)
    for y in (64, 72, 80):
        line(d, [(30, y), (58, y)], t["line"], 2)
    d.ellipse([px(62), px(60), px(92), px(90)], fill=GREEN)
    d.polygon([(px(72), px(67)), (px(72), px(83)), (px(85), px(75))],
              fill=(255, 255, 255))


def icon_copy_format(d, t):
    # paint brush carrying blue/amber format from one schedule to another
    sheet(d, t, 4, 8, 44, 52, cols=2, rows=3)
    sheet(d, t, 48, 40, 92, 88, cols=2, rows=3)
    box(d, 52, 56, 88, 64, fill=AMBER, r=1)
    line(d, [(24, 62), (40, 80), (56, 84)], t["ink"], 3)
    box(d, 14, 54, 34, 66, fill=AMBER, outline=t["ink"], w=2, r=2)
    line(d, [(24, 66), (24, 84)], t["ink"], 5)


def icon_column_params(d, t):
    # schedule with three highlighted (linked) columns and a "+" tag
    sheet(d, t, 6, 12, 82, 84, cols=5, rows=4)
    for col in (1, 3, 4):
        x0 = 6 + 76 / 5.0 * col
        box(d, x0 + 2, 27, x0 + 76 / 5.0 - 2, 82, fill=GREEN)
    box(d, 62, 58, 92, 88, fill=AMBER, outline=t["ink"], w=2.5, r=15)
    line(d, [(77, 65), (77, 81)], t["ink"], 4)
    line(d, [(69, 73), (85, 73)], t["ink"], 4)


def icon_cable_data(d, t):
    # green Excel sheet, arrow -> cable cross-section (three cores + earth)
    box(d, 4, 6, 60, 60, fill=t["paper"], outline=t["ink"], w=3, r=3)
    box(d, 4, 6, 60, 19, fill=GREEN, r=3)
    d.rectangle([px(4), px(15), px(60), px(19)], fill=GREEN)
    for x in (22, 41):
        d.line([px(x), px(19), px(x), px(60)], fill=t["line"], width=px(1.5))
    for y in (33, 47):
        d.line([px(4), px(y), px(60), px(y)], fill=t["line"], width=px(1.5))
    box(d, 4, 6, 60, 60, outline=t["ink"], w=3, r=3)
    line(d, [(10, 78), (44, 78)], AMBER, 6)
    d.polygon([(px(57), px(78)), (px(43), px(69)), (px(43), px(87))],
              fill=AMBER)
    d.ellipse([px(60), px(58), px(94), px(92)], fill=t["paper"],
              outline=t["ink"], width=px(3))
    for cx, cy, color in ((71, 69, ORANGE), (83, 69, t["ink"]),
                          (71, 81, t["line"]), (83, 81, GREEN)):
        d.ellipse([px(cx - 5), px(cy - 5), px(cx + 5), px(cy + 5)],
                  fill=color)


def icon_schematics(d, t):
    # single-line diagram: busbar, three feeders with breaker and load box
    for x in (18, 48, 78):
        line(d, [(x, 70), (x, 64)], t["ink"], 3)
        d.arc([px(x - 6), px(52), px(x + 6), px(64)], 270, 90,
              fill=t["ink"], width=px(3))
        line(d, [(x, 52), (x, 33)], t["ink"], 3)
        box(d, x - 10, 10, x + 10, 33, fill=t["paper"], outline=t["ink"],
            w=2.5)
        d.line([px(x - 8), px(12), px(x + 8), px(31)], fill=t["ink"],
               width=px(2))
        d.line([px(x - 8), px(31), px(x + 8), px(12)], fill=t["ink"],
               width=px(2))
    line(d, [(6, 72), (90, 72)], BLUE, 7)
    box(d, 8, 80, 52, 93, fill=t["paper"], outline=t["ink"], w=2.5)
    line(d, [(13, 86.5), (44, 86.5)], GREEN, 3)


def eye(d, t, cx, cy, w, h, color):
    """an eye: almond outline (two arcs) with a round pupil"""
    import math
    top = [(cx + w * math.cos(math.pi * k / 16.0),
            cy - h * math.sin(math.pi * k / 16.0)) for k in range(17)]
    low = [(x, 2 * cy - y) for x, y in reversed(top)]
    d.polygon([(px(x), px(y)) for x, y in top + low], fill=t["paper"],
              outline=color, width=px(3))
    r = h * 0.62
    d.ellipse([px(cx - r), px(cy - r), px(cx + r), px(cy + r)], fill=color)


def icon_hide_matchlines(d, t):
    # two plan halves split by a dashed red matchline, eye crossed out
    box(d, 6, 6, 74, 74, fill=t["paper"], outline=t["ink"], w=3, r=3)
    for x0, y0, x1, y1 in ((14, 14, 34, 34), (46, 14, 66, 30),
                           (14, 46, 30, 66), (46, 42, 66, 66)):
        box(d, x0, y0, x1, y1, outline=t["line"], w=2)
    for k in range(5):                      # dashed matchline
        y = 8 + k * 14
        line(d, [(40, y), (40, y + 8)], RED, 4)
    d.ellipse([px(48), px(48), px(94), px(94)], fill=t["paper"],
              outline=t["ink"], width=px(3))
    eye(d, t, 71, 71, 17, 10, BLUE)
    line(d, [(56, 86), (86, 56)], RED, 5)


def icon_electrical_cleanup(d, t):
    # schedule being swept clean by a broom, lightning bolt
    sheet(d, t, 6, 6, 62, 66, cols=3, rows=4, orange_col=2)
    for x, y in ((50, 76), (58, 84), (44, 88)):     # dust
        d.ellipse([px(x - 2.5), px(y - 2.5), px(x + 2.5), px(y + 2.5)],
                  fill=t["line"])
    line(d, [(90, 30), (70, 64)], ORANGE, 5)        # handle
    d.polygon([(px(p[0]), px(p[1])) for p in
               [(62, 60), (78, 68), (72, 92), (52, 82)]], fill=AMBER,
              outline=t["ink"])
    for k in range(4):                              # bristles
        a = 0.2 + k * 0.2
        x0, y0 = 62 + (78 - 62) * a, 60 + (68 - 60) * a
        x1, y1 = 52 + (72 - 52) * a, 82 + (92 - 82) * a
        d.line([px(x0), px(y0), px(x1), px(y1)], fill=t["ink"],
               width=px(1.5))
    d.polygon([(px(p[0]), px(p[1])) for p in
               [(80, 4), (68, 24), (77, 24), (70, 42), (92, 18), (82, 18),
                (90, 4)]], fill=AMBER, outline=t["ink"])


def icon_restore_load_class(d, t):
    # list of load classification tags with a green restore arrow
    for k, color in enumerate((BLUE, ORANGE, GREEN, AMBER)):
        y = 8 + k * 17
        box(d, 6, y, 58, y + 12, fill=t["paper"], outline=t["ink"], w=2.5,
            r=3)
        box(d, 6, y, 18, y + 12, fill=color, r=3)
        line(d, [(24, y + 6), (50, y + 6)], t["line"], 3)
    d.arc([px(46), px(44), px(92), px(90)], 200, 520 - 360 + 360 - 30,
          fill=GREEN, width=px(7))
    d.polygon([(px(42), px(54)), (px(58), px(52)), (px(48), px(68))],
              fill=GREEN)
    d.polygon([(px(p[0]), px(p[1])) for p in
               [(72, 52), (63, 68), (70, 68), (65, 82), (80, 63), (73, 63),
                (78, 52)]], fill=AMBER, outline=t["ink"])


def icon_linked_levels(d, t):
    # stacked levels (floors with level heads), tag, chain link
    for k, y in enumerate((40, 60, 80)):
        line(d, [(6, y), (54, y)], BLUE if k == 0 else t["ink"], 3)
        d.polygon([(px(54), px(y - 6)), (px(62), px(y)), (px(54), px(y + 6)),
                   (px(46), px(y))], fill=BLUE, outline=t["ink"])
        box(d, 12, y - 12, 28, y - 2, fill=ORANGE if k == 1 else t["line"],
            r=1)
    # tag
    d.polygon([(px(p[0]), px(p[1])) for p in
               [(18, 6), (52, 6), (52, 28), (18, 28), (8, 17)]],
              fill=AMBER, outline=t["ink"])
    d.ellipse([px(15), px(15), px(19), px(19)], fill=t["ink"])
    line(d, [(26, 13), (46, 13)], t["ink"], 2.5)
    line(d, [(26, 21), (42, 21)], t["ink"], 2.5)
    # chain link
    for cx, cy in ((73, 42), (83, 62)):
        d.rounded_rectangle([px(cx - 8), px(cy - 14), px(cx + 8),
                             px(cy + 14)], radius=px(8), outline=GREEN,
                            width=px(5))



def icon_load_data(d, t):
    # green Excel sheet -> board with a kVA gauge
    box(d, 4, 6, 52, 56, fill=t["paper"], outline=t["ink"], w=3, r=3)
    box(d, 4, 6, 52, 18, fill=GREEN, r=3)
    d.rectangle([px(4), px(14), px(52), px(18)], fill=GREEN)
    for x in (20, 36):
        d.line([px(x), px(18), px(x), px(56)], fill=t["line"], width=px(1.5))
    for y in (31, 44):
        d.line([px(4), px(y), px(52), px(y)], fill=t["line"], width=px(1.5))
    box(d, 4, 6, 52, 56, outline=t["ink"], w=3, r=3)
    line(d, [(14, 72), (40, 72)], AMBER, 6)
    d.polygon([(px(52), px(72)), (px(38), px(63)), (px(38), px(81))],
              fill=AMBER)
    box(d, 56, 34, 92, 92, fill=t["paper"], outline=t["ink"], w=3, r=4)
    d.pieslice([px(60), px(46), px(88), px(74)], 180, 360,
               fill=t["line"])
    d.pieslice([px(60), px(46), px(88), px(74)], 180, 290, fill=BLUE)
    line(d, [(74, 60), (83, 51)], RED, 3)
    for k in range(2):
        y = 70 + k * 9
        box(d, 62, y, 86, y + 5, fill=ORANGE if k == 0 else t["line"], r=1)



def icon_exporter(d, t):
    # stacked sheets, blue export arrow out to a DWG / PDF / XLS file set
    for k in (1, 0):
        o = k * 7
        box(d, 6 + o, 8 + o, 46 + o, 62 + o, fill=t["paper"],
            outline=t["ink"], w=3, r=3)
    for y in (30, 40, 50, 60):
        line(d, [(20, y), (44, y)], t["line"], 2)
    line(d, [(40, 46), (62, 46)], BLUE, 6)
    d.polygon([(px(72), px(46)), (px(58), px(36)), (px(58), px(56))],
              fill=BLUE)
    for k, color in enumerate((RED, BLUE, GREEN)):
        y = 14 + k * 26
        box(d, 70, y, 92, y + 20, fill=color, outline=t["ink"], w=2, r=3)
        d.polygon([(px(84), px(y)), (px(92), px(y + 8)), (px(84), px(y + 8))],
                  fill=t["paper"])
    line(d, [(10, 86), (52, 86)], t["ink"], 3)


def icon_placement(d, t):
    # room outline with a grid of fixtures and a placing cursor (+)
    box(d, 6, 6, 74, 74, fill=t["paper"], outline=t["ink"], w=3, r=2)
    for x in (24, 56):
        for y in (24, 56):
            d.ellipse([px(x - 7), px(y - 7), px(x + 7), px(y + 7)],
                      fill=AMBER, outline=t["ink"], width=px(2))
            line(d, [(x - 4, y - 4), (x + 4, y + 4)], t["ink"], 1.5)
            line(d, [(x + 4, y - 4), (x - 4, y + 4)], t["ink"], 1.5)
    for k in range(4):                       # dashed spacing line
        x = 8 + k * 16
        line(d, [(x, 40), (x + 8, 40)], t["line"], 2)
    d.ellipse([px(56), px(56), px(94), px(94)], fill=GREEN)
    line(d, [(75, 64), (75, 86)], (255, 255, 255), 6)
    line(d, [(64, 75), (86, 75)], (255, 255, 255), 6)


ICONS = {
    "Exporter": icon_exporter,
    "Placement": icon_placement,
    "Load Data": icon_load_data,
    "Schematics": icon_schematics,
    "Cable Data": icon_cable_data,
    "Column Parameters": icon_column_params,
    "Copy Format": icon_copy_format,
    "Panel Tools": icon_panel_tools,
    "Template Editor": icon_template_editor,
    "Schedule Manager": icon_schedule_manager,
    "Bulk Delete": icon_bulk_delete,
    "Bulk Delete Templates": icon_bulk_delete,
    "Load Calcs": icon_load_calcs,
    "MDB Review Fixes": icon_review_fixes,
    "Batch Export": icon_batch_export,
    "Quick Print": icon_quick_print,
    "Hide Matchlines": icon_hide_matchlines,
    "Electrical Cleanup": icon_electrical_cleanup,
    "Restore Load Classifications": icon_restore_load_class,
    "Linked Views & Tags by Level": icon_linked_levels,
}

FOLDERS = [
    os.path.join(ROOT, "PanelTools.extension", "pyRevit.tab",
                 "Panel Schedules.panel"),
    os.path.join(ROOT, "standalone"),
    os.path.join(ROOT, "icons"),            # icons for your own buttons
    os.path.join(ROOT, "buttons"),          # complete buttons (+ pulldowns)
]


def render(func, theme):
    image = Image.new("RGBA", (N * S, N * S), (0, 0, 0, 0))
    func(ImageDraw.Draw(image), theme)
    return image.resize((N, N), Image.LANCZOS)


def main():
    for folder in FOLDERS:
        for name in sorted(os.listdir(folder)):
            base, ext = os.path.splitext(name)
            if ext not in (".pushbutton", ".pulldown"):
                continue
            func = ICONS.get(base)
            if func is None:
                continue
            for file_name, theme in THEMES.items():
                path = os.path.join(folder, name, file_name)
                render(func, theme).save(path)
                print(path)


if __name__ == "__main__":
    main()
