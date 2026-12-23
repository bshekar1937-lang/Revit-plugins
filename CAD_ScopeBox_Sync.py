# -*- coding: utf-8 -*-
__title__ = "CAD Scope Box Sync"
__doc__ = (
    "Repairs a schematic after its linked CAD file was moved, re-arranged or "
    "re-scaled. Finds and reloads the CAD file, moves every scope box onto "
    "its sheet frame in the CAD, scales the CAD back to the size of the "
    "scope boxes and checks the view scales against the sheet sizes. "
    "Everything is previewed before the model is changed."
)

# =============================================================================
# CAD SCOPE BOX SYNC
# -----------------------------------------------------------------------------
# HOW TO USE - run from a schematic plan view. From a dependent (sheet) view
# the tool switches to its parent view, where the whole CAD can be seen.
#   AUTOMATIC: the tool takes the scope boxes of this view, finds the sheet
#   frames, building labels and scale in the CAD, and opens a preview panel
#   with a map. Check it and press Apply. It only asks which CAD when the
#   view shows more than one, and where the file is when the link is broken.
#   MANUAL: Shift+click the button, or choose it in the preview. You choose
#   the file, the scope boxes and what moves (boxes to the CAD, or the CAD
#   back to the boxes) and click the frame of one sample sheet.
#
# HOW IT WORKS
#   - Automatic scale: every rectangle size in the CAD with the proportions of
#     a scope box is tried as the sheet frame. The size that gives the most
#     scope boxes a frame with their building and sheet number wins.
#   - Notes or tags drawn in Revit on top of the CAD do not move with the
#     scope boxes. If there are many, move the CAD back (manual mode).
#   - Revit's API can move a scope box but CANNOT RESIZE one. If the CAD was
#     drawn smaller, the CAD is scaled back up to the scope boxes; views,
#     crops and sheets then keep their size. The sample frame stays in place.
#   - Each scope box is matched to its frame BY NAME: scope box
#     "C2 LC SHEET 1" goes to sheet 1 of the building labelled "C2" in the
#     CAD. A label belongs to the nearest big box, and the sheets are the
#     frames inside that box. Sheets are numbered by a "SHEET n" text inside
#     each frame, otherwise left to right, top to bottom.
#     Revit's API cannot read CAD text, so AutoCAD on this PC converts a COPY
#     of the DWG to DXF in the background. Without AutoCAD, choose a DXF that
#     was saved from the same DWG.
#   - Without the text, sheets are matched by position instead:
#       "same place"    frame found where the old layout expects it
#       "sheet order"   matched left to right, top to bottom - CHECK THESE
#       "clicked"       you clicked the frame
#   - Viewports are put back at the same place on the sheet afterwards.
#
# MODIFIES THE MODEL - CAD type scale factor, CAD position, scope box
# positions, and (only if you agree) view scales: one transaction, one Undo.
# RELOADING a CAD link is a separate step that Undo may not reverse, so try
# the tool on a detached copy first.
#
# LIMITS: frames must be horizontal/vertical rectangles; scope boxes must not
# be rotated. Labels inside xrefs of the DWG are not read.
#
# Revit 2023 - 2027, pyRevit (IronPython engine). Lengths are decimal feet.
# =============================================================================

import io
import math
import os
import re
import shutil
import tempfile
from bisect import bisect_left

TITLE = "CAD Scope Box Sync"
AUTO_ASPECT_TOL = 0.06      # frame / scope box proportions, automatic mode
FRAME_SIZE_TOL = 0.015      # frame side may differ this much from expected
SAME_PLACE_TOL = 0.10       # share of the box size a frame may be off by
SCALE_CHECK_TOL = 0.002     # scale achieved by Revit must be this accurate
LABEL_HEIGHT_SHARE = 0.4    # building labels vs. the tallest such text
DXF_TIMEOUT_MS = 300000     # longest wait for AutoCAD to write the DXF
CAD_EXTENSIONS = (".dwg", ".dxf", ".dgn")


# =============================================================================
# GEOMETRY - plain numbers only, no Revit calls.
# A rectangle is (centre x, centre y, width, height).
# A segment is (x1, y1, x2, y2).
# =============================================================================

def rect_from_corners(first, second):
    return ((first[0] + second[0]) / 2.0, (first[1] + second[1]) / 2.0,
            abs(first[0] - second[0]), abs(first[1] - second[1]))


def is_close(value, target, tolerance):
    return abs(value - target) <= tolerance * abs(target)


def suggest_scale(measured):
    """The usual CAD factor within 1.5 % of the measured one, else measured.
    Scope boxes are drawn by hand, so the raw ratio is rarely exact."""
    options = []
    for power in range(-4, 5):
        for base in (1.0, 1.25, math.sqrt(2.0), 1.5, 2.0, 2.5, 2.54, 3.0,
                     3.048, 4.0, 5.0, 6.0, 7.5, 8.0):
            factor = base * 10.0 ** power
            options.extend((factor, 1.0 / factor))
    best = min(options, key=lambda option: abs(option - measured) / measured)
    return best if is_close(best, measured, 0.015) else measured


def parse_scale(text):
    """A scale factor typed by the user, or None."""
    try:
        factor = float(text.replace(",", "."))
    except ValueError:
        return None
    return factor if 0.0 < factor < 1e9 else None


def segments_extents(segments):
    if not segments:
        return None
    return (min(min(s[0], s[2]) for s in segments),
            min(min(s[1], s[3]) for s in segments),
            max(max(s[0], s[2]) for s in segments),
            max(max(s[1], s[3]) for s in segments))


def extents_scale(before, after):
    """Scale between two extents, taken along the longer side."""
    width, height = before[2] - before[0], before[3] - before[1]
    if width >= height:
        return (after[2] - after[0]) / width
    return (after[3] - after[1]) / height


def find_frames(segments, width, height):
    """Rectangles of about width x height formed by the CAD linework."""
    tol_x, tol_y = width * FRAME_SIZE_TOL, height * FRAME_SIZE_TOL
    join = min(width, height) * 0.002
    rows, columns = [], []
    for x1, y1, x2, y2 in segments:
        if abs(y1 - y2) <= join and abs(abs(x1 - x2) - width) <= tol_x:
            rows.append(((y1 + y2) / 2.0, min(x1, x2), max(x1, x2)))
        elif abs(x1 - x2) <= join and abs(abs(y1 - y2) - height) <= tol_y:
            columns.append(((x1 + x2) / 2.0, min(y1, y2), max(y1, y2)))
    rows.sort()
    columns.sort()
    row_keys = [row[0] for row in rows]
    column_keys = [column[0] for column in columns]

    def has_column(x, low, high):
        for column in columns[bisect_left(column_keys, x - join):]:
            if column[0] > x + join:
                return False
            if (abs(column[1] - low) <= join
                    and abs(column[2] - high) <= join):
                return True
        return False

    found = []
    for low, left, right in rows:
        for top in rows[bisect_left(row_keys, low + height - tol_y):]:
            if top[0] > low + height + tol_y:
                break
            if (abs(top[1] - left) <= join and abs(top[2] - right) <= join
                    and has_column(left, low, top[0])
                    and has_column(right, low, top[0])):
                found.append(rect_from_corners((left, low), (right, top[0])))

    # Double borders give several rectangles per sheet: keep the best sized.
    found.sort(key=lambda r: abs(r[2] - width) / width
               + abs(r[3] - height) / height)
    unique = []
    for rect in found:
        if not any(abs(rect[0] - other[0]) < width * 0.05
                   and abs(rect[1] - other[1]) < height * 0.05
                   for other in unique):
            unique.append(rect)
    return unique


def transform_rect(rect, source, target, factor):
    """Where a rect ends up once the CAD is scaled and source is on target."""
    return (target[0] + factor * (rect[0] - source[0]),
            target[1] + factor * (rect[1] - source[1]),
            rect[2] * factor, rect[3] * factor)


def reading_order(indices, rects):
    """Indices sorted top row first, left to right inside each row."""
    remaining = sorted(indices, key=lambda i: -rects[i][1])
    ordered = []
    while remaining:
        first = rects[remaining[0]]
        row = [i for i in remaining
               if first[1] - rects[i][1] <= first[3] / 2.0]
        remaining = [i for i in remaining if i not in row]
        ordered.extend(sorted(row, key=lambda i: rects[i][0]))
    return ordered


def same_size(first, second, tolerance):
    return (is_close(first[2], second[2], tolerance)
            and is_close(first[3], second[3], tolerance))


def match_same_place(expected, frames):
    """{box index: frame index} for frames lying where they are expected.
    expected holds, per box, the frame rect that belongs to it."""
    pairs = []
    for b, want in enumerate(expected):
        for f, frame in enumerate(frames):
            distance = math.hypot(want[0] - frame[0], want[1] - frame[1])
            if (same_size(frame, want, 2 * FRAME_SIZE_TOL) and
                    distance <= SAME_PLACE_TOL * min(want[2], want[3])):
                pairs.append((distance, b, f))
    matches = {}
    used = set()
    for _, b, f in sorted(pairs):
        if b not in matches and f not in used:
            matches[b] = f
            used.add(f)
    return matches


def match_sheet_order(expected, frames, matches):
    """Extra matches for the leftovers, per sheet size, in reading order.
    A size is only matched when its box and frame counts are equal."""
    used = set(matches.values())
    boxes_left = [b for b in range(len(expected)) if b not in matches]
    extra = {}
    while boxes_left:
        sample = expected[boxes_left[0]]
        group = [b for b in boxes_left
                 if same_size(expected[b], sample, 2 * FRAME_SIZE_TOL)]
        boxes_left = [b for b in boxes_left if b not in group]
        candidates = [f for f in range(len(frames)) if f not in used
                      and same_size(frames[f], sample, 2 * FRAME_SIZE_TOL)]
        if len(candidates) == len(group):
            extra.update(zip(reading_order(group, expected),
                             reading_order(candidates, frames)))
            used.update(candidates)
    return extra


def needed_view_scale(box_size, sheet_size, scale, only_view):
    """New view scale (1:n), or None when the current one suits the sheet.
    Views that share a sheet are never enlarged."""
    ratio = max(box_size[0] / sheet_size[0], box_size[1] / sheet_size[1])
    fill = ratio / scale
    if fill <= 1.02 and not (only_view and fill < 0.6):
        return None
    needed = max(1, int(math.ceil(ratio / 1.02)))
    return needed if needed != scale else None


# =============================================================================
# CAD TEXT - building labels and sheet numbers, read from a DXF file.
# A text is (content, x, y, height).
# =============================================================================

PREFIXES = r"(?:(?:HOTEL|BUILDING|BLDG|BLOCK|CLUSTER|PLOT|TYPE)[\s\-_:]*)*"
BUILDING_TEXT = re.compile(PREFIXES + r"([A-Z])[\s\-]?(\d{0,2})$")
BUILDING_NAME = re.compile(PREFIXES + r"([A-Z]\d{0,2})(?![A-Z0-9])")
SHEET_NUMBER = re.compile(r"\bSHEET[\s\-_:]*(?:NO\b\.?)?[\s\-_:]*0*(\d+)")


def box_key(name):
    """(building, sheet number) from a scope box name; parts may be None."""
    name = name.strip().upper()
    building = BUILDING_NAME.match(name)
    sheet = SHEET_NUMBER.search(name)
    return (building.group(1) if building else None,
            int(sheet.group(1)) if sheet else None)


def name_pattern(name):
    """'C2 LC SHEET 1' -> 'LC SHEET': the same for all sheets of a series."""
    name = BUILDING_NAME.sub("", name.strip().upper(), count=1)
    return " ".join(re.sub(r"\d+", " ", name).split())


def plain_text(content):
    """DXF text without its formatting codes, upper case."""
    content = re.sub(r"\\[ACFHQTWcfp][^;\\]*;", "", content)
    content = re.sub(r"\\[PN~]", " ", content)
    content = re.sub(r"\\[LlOoKk]|[{}]|%%[UuOoKk]", "", content)
    return " ".join(content.upper().split())


def dxf_entities(path):
    """Yield (block name or None, entity type, [(code, value)]).
    Paper space is skipped. The file is streamed: DXF files can be huge."""
    with open(path, "rb") as stream:
        head = stream.read(4096)
    if head.startswith(b"AutoCAD Binary DXF"):
        raise ValueError("binary DXF files are not supported")
    # R2007 and later are UTF-8.
    version = re.search(br"\$ACADVER\s+1\s+AC(\d+)", head)
    modern = version is None or int(version.group(1)) >= 1021
    section, block, kind, data = None, None, None, []
    with io.open(path, "r", encoding="utf-8" if modern else "cp1252",
                 errors="replace") as lines:
        while True:
            code_line, value = lines.readline(), lines.readline()
            if not code_line or not value:
                return
            code, value = int(code_line), value.rstrip("\r\n")
            if code != 0:
                data.append((code, value))
                continue
            fields = dict(reversed(data))       # first value of each code
            if kind == "SECTION":
                section = fields.get(2)
            elif kind == "BLOCK":
                block = fields.get(2)
                yield block, "BLOCK", data
            elif kind == "ENDBLK":
                block = None
            elif (kind and fields.get(67, "0").strip() != "1"
                  and (section == "ENTITIES" or block is not None)):
                yield block, kind, data
            kind, data = value.strip(), []


def read_dxf(path):
    """(texts, segments) of model space, blocks included. Only texts that can
    be a label and the longest lines of each block are kept."""
    blocks = {}

    def content(name):
        return blocks.setdefault(
            name, {"base": (0.0, 0.0), "texts": [], "lines": [],
                   "inserts": []})

    for name, kind, data in dxf_entities(path):
        target = content(name)
        fields = dict(reversed(data))

        def number(code, default=0.0):
            return float(fields.get(code, default))

        if kind == "BLOCK":
            target["base"] = (number(10), number(20))
        elif kind in ("TEXT", "ATTRIB", "MTEXT"):
            text = plain_text("".join(
                value for code, value in data
                if code == 1 or (code == 3 and kind == "MTEXT")))
            if BUILDING_TEXT.match(text) or SHEET_NUMBER.search(text):
                aligned = kind != "MTEXT" and 11 in fields and (
                    number(72) or number(73) or number(74))
                x = number(11 if aligned else 10)
                y, height = number(21 if aligned else 20), number(40)
                # Use the middle of left-aligned text: its start point can
                # be nearer to the neighbouring building.
                if kind == "MTEXT":
                    left = int(number(71, 1)) in (1, 4, 7)
                else:
                    left = not number(72)
                if left:
                    x += 0.4 * height * len(text)
                target["texts"].append((text, x, y, height))
        elif kind == "LINE":
            target["lines"].append(
                (number(10), number(20), number(11), number(21)))
        elif kind == "LWPOLYLINE":
            xs = [float(value) for code, value in data if code == 10]
            ys = [float(value) for code, value in data if code == 20]
            points = list(zip(xs, ys))
            if int(number(70)) & 1:
                points.append(points[0])
            target["lines"].extend(
                a + b for a, b in zip(points, points[1:]))
        elif kind == "INSERT":
            target["inserts"].append(
                (fields.get(2), number(10), number(20), number(41, 1.0),
                 number(42, 1.0), math.radians(number(50))))

    flat = {}

    def flatten(name, parents):
        if name in flat:
            return flat[name]
        if name not in blocks or name in parents:
            return [], []
        block = blocks[name]
        texts, lines = list(block["texts"]), list(block["lines"])
        for child, x, y, scale_x, scale_y, angle in block["inserts"]:
            child_texts, child_lines = flatten(child, parents + (name,))
            if not child_texts and not child_lines:
                continue
            base = blocks[child]["base"]
            cos, sin = math.cos(angle), math.sin(angle)

            def move(px, py):
                px = (px - base[0]) * scale_x
                py = (py - base[1]) * scale_y
                return (x + px * cos - py * sin, y + px * sin + py * cos)

            texts.extend((t[0],) + move(t[1], t[2]) + (t[3] * abs(scale_y),)
                         for t in child_texts)
            lines.extend(move(l[0], l[1]) + move(l[2], l[3])
                         for l in child_lines)
        flat[name] = texts, longest_axis_lines(lines, 300)
        return flat[name]

    return flatten(None, ())


def longest_axis_lines(segments, count):
    """The longest horizontal and vertical lines, each kept once, drawn from
    left to right or bottom to top."""
    unique = set()
    for x1, y1, x2, y2 in segments:
        across, up = abs(x1 - x2), abs(y1 - y2)
        if max(across, up) > 0 and min(across, up) < 1e-4 * max(across, up):
            unique.add((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)))
    return sorted(unique, key=lambda s: (
        -max(s[2] - s[0], s[3] - s[1]), s))[:count]


def align_dxf(dxf_lines, cad_lines):
    """(scale, dx, dy) that takes DXF coordinates to where the same linework
    is in Revit, or None. Every pairing of long lines is tried and the one
    that makes most of the lines coincide wins."""
    moving = longest_axis_lines(dxf_lines, 60)
    fixed = longest_axis_lines(cad_lines, 3000)
    if len(moving) < 4 or len(fixed) < 4:
        return None

    def is_flat(line):
        return line[2] - line[0] > line[3] - line[1]

    def length(line):
        return max(line[2] - line[0], line[3] - line[1])

    tolerance = 0.002 * length(fixed[0])
    cells = {}
    for line in fixed:
        cells.setdefault((int(line[0] // tolerance),
                          int(line[1] // tolerance)), []).append(line)

    def hit(line):
        cx, cy = int(line[0] // tolerance), int(line[1] // tolerance)
        for ix in (cx - 1, cx, cx + 1):
            for iy in (cy - 1, cy, cy + 1):
                for other in cells.get((ix, iy), ()):
                    if (abs(line[2] - other[2]) <= tolerance
                            and abs(line[3] - other[3]) <= tolerance):
                        return True
        return False

    best, best_score = None, 0
    for source in moving:
        for target in fixed[:60]:
            if is_flat(source) != is_flat(target):
                continue
            scale = length(target) / length(source)
            dx = target[0] - scale * source[0]
            dy = target[1] - scale * source[1]
            score = 0
            for index, line in enumerate(moving):
                if hit((scale * line[0] + dx, scale * line[1] + dy,
                        scale * line[2] + dx, scale * line[3] + dy)):
                    score += 1
                if score + len(moving) - index - 1 <= best_score:
                    break
            if score > best_score:
                best, best_score = (scale, dx, dy), score
        if best_score >= 0.95 * len(moving):
            break
    return best if best_score >= 0.6 * len(moving) else None


def find_groups(segments, frame):
    """Rectangles larger than a sheet frame: the boxes round a building."""
    join = min(frame[2], frame[3]) * 0.01
    rows, columns = [], []
    for x1, y1, x2, y2 in set(segments):
        if abs(y1 - y2) <= join and abs(x1 - x2) > frame[2] * 1.03:
            rows.append((y1, min(x1, x2), max(x1, x2)))
        elif abs(x1 - x2) <= join and abs(y1 - y2) > frame[3] * 1.03:
            columns.append((x1, min(y1, y2), max(y1, y2)))
    rows.sort()
    groups = []
    for index, (low, left, right) in enumerate(rows):
        for high, other_left, other_right in rows[index + 1:]:
            if (abs(left - other_left) <= join
                    and abs(right - other_right) <= join and all(
                        any(abs(c[0] - x) <= join and abs(c[1] - low) <= join
                            and abs(c[2] - high) <= join for c in columns)
                        for x in (left, right))):
                groups.append(rect_from_corners((left, low), (right, high)))
    return groups


def all_rects(segments):
    """Every rectangle in the CAD that could be a sheet frame or a building
    box. Line ends are looked up in a grid, so large CADs stay fast."""
    low_x, low_y, high_x, high_y = segments_extents(segments)
    extent = max(high_x - low_x, high_y - low_y)
    join, shortest = extent * 2e-5, extent * 0.003
    if extent <= 0.0:
        return []

    def cell(x, y):
        return int(x // join), int(y // join)

    rows, columns = {}, {}
    for x1, y1, x2, y2 in set(segments):
        if abs(y1 - y2) <= join and abs(x1 - x2) >= shortest:
            line = (min(x1, x2), y1, max(x1, x2))
            rows.setdefault(cell(line[0], y1), []).append(line)
        elif abs(x1 - x2) <= join and abs(y1 - y2) >= shortest:
            line = (x1, min(y1, y2), max(y1, y2))
            columns.setdefault(cell(x1, line[1]), []).append(line)

    def starting_at(lines, x, y):
        cx, cy = cell(x, y)
        return [line for ix in (cx - 1, cx, cx + 1)
                for iy in (cy - 1, cy, cy + 1)
                for line in lines.get((ix, iy), ())]

    found = {}
    for lines in list(rows.values()):
        for left, low, right in lines:
            for _, _, high in starting_at(columns, left, low):
                if (any(abs(c[2] - high) <= join
                        for c in starting_at(columns, right, low))
                        and any(abs(t[2] - right) <= join
                                for t in starting_at(rows, left, high))):
                    rect = rect_from_corners((left, low), (right, high))
                    key = tuple(int(round(v / (2 * join))) for v in rect)
                    found.setdefault(key, rect)
    return list(found.values())


def auto_match(rects, keys, boxes, texts):
    """Find the sheet frame size without any help.
    rects: all CAD rectangles; keys / boxes: name key and rect per scope box.
    Returns (frames, {box index: frame index}, named, by_order) for the size
    that names the most scope boxes, or None. On a tie the larger size wins,
    which is the outer line of a double border."""
    sizes = []                              # distinct (width, height), big ->
    for rect in sorted(rects, key=lambda rect: -rect[2] * rect[3]):
        if not any(same_size(rect, (0, 0) + size, FRAME_SIZE_TOL)
                   for size in sizes[-30:]):
            sizes.append(rect[2:])
    box_sizes = []
    for box in boxes:
        if not any(same_size(box, other, FRAME_SIZE_TOL)
                   for other in box_sizes):
            box_sizes.append(box)

    best, best_score, tried = None, 0, 0
    for size in sizes:
        for box in box_sizes:
            ratio_x, ratio_y = size[0] / box[2], size[1] / box[3]
            if not is_close(ratio_x, ratio_y, AUTO_ASPECT_TOL):
                continue
            wanted = [(0, 0, b[2] * ratio_x, b[3] * ratio_y)
                      for b in box_sizes]
            frames, groups = [], []
            smallest = min(w[2] * w[3] for w in wanted)
            for rect in rects:
                if any(same_size(rect, w, 2 * FRAME_SIZE_TOL)
                       for w in wanted):
                    if not any(abs(rect[0] - f[0]) < rect[2] * 0.05
                               and abs(rect[1] - f[1]) < rect[3] * 0.05
                               for f in frames):
                        frames.append(rect)
                elif rect[2] * rect[3] > smallest * 1.06:
                    groups.append(rect)
            named, by_order = name_frames(frames, groups, texts)
            matches, used = {}, set()
            for b, key in enumerate(keys):
                f = named.get(key)
                if (f is not None and f not in used and same_size(
                        frames[f], (0, 0, boxes[b][2] * ratio_x,
                                    boxes[b][3] * ratio_y),
                        3 * FRAME_SIZE_TOL)):
                    matches[b] = f
                    used.add(f)
            if len(matches) > best_score:
                best = (frames, matches, named, by_order)
                best_score = len(matches)
            tried += 1
            if best_score == len(boxes) or tried >= 40:
                return best
    return best


def distance_to_rect(x, y, rect):
    return math.hypot(max(abs(x - rect[0]) - rect[2] / 2.0, 0.0),
                      max(abs(y - rect[1]) - rect[3] / 2.0, 0.0))


def name_frames(frames, groups, texts):
    """({(building, sheet): frame index}, set of buildings numbered by order)
    from the CAD labels. Rects and texts share the same coordinates."""
    labels = []
    for content, x, y, height in texts:
        found = BUILDING_TEXT.match(content)
        if found:
            labels.append((found.group(1) + found.group(2), x, y, height))
    if not labels:
        return {}, set()
    # Device tags such as "C1" inside the schematic are much smaller.
    tallest = max(label[3] for label in labels)
    labels = [label for label in labels
              if label[3] >= LABEL_HEIGHT_SHARE * tallest]

    owners = {}                             # rect -> (distance, building)
    rects = groups + frames
    for building, x, y, _ in labels:
        distance, _, rect = min(
            (distance_to_rect(x, y, rect), -rect[2] * rect[3], rect)
            for rect in rects)
        if rect not in owners or distance < owners[rect][0]:
            owners[rect] = (distance, building)

    members = {}
    for index, frame in enumerate(frames):
        around = [rect for rect in owners
                  if distance_to_rect(frame[0], frame[1], rect) == 0.0]
        if around:
            smallest = min(around, key=lambda rect: rect[2] * rect[3])
            members.setdefault(owners[smallest][1], []).append(index)

    named, by_order = {}, set()
    for building, indices in members.items():
        numbers = {}
        for index in indices:
            inside = set(
                int(SHEET_NUMBER.search(content).group(1))
                for content, x, y, _ in texts if SHEET_NUMBER.search(content)
                and distance_to_rect(x, y, frames[index]) == 0.0)
            if len(inside) == 1:
                numbers[inside.pop()] = index
        if len(numbers) != len(indices):
            by_order.add(building)
            numbers = dict((n + 1, index) for n, index in enumerate(
                reading_order(indices, frames)))
        for number, index in numbers.items():
            named[(building, number)] = index
    return named, by_order


# =============================================================================
# REVIT
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.Exceptions import (
    ModificationOutsideTransactionException, OperationCanceledException
)
from Autodesk.Revit.UI.Selection import (
    ObjectSnapTypes
)
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Windows import (
    CornerRadius, FontWeights, Point, Size, SystemParameters, TextTrimming,
    TextWrapping, Thickness, VerticalAlignment, Visibility
)
from System.Windows.Controls import (
    Border, Canvas, CheckBox, Dock, DockPanel, ListBoxItem, StackPanel,
    TextBlock
)
from System.Windows.Input import Cursors
from System.Windows.Media import (
    ColorConverter, MatrixTransform, SolidColorBrush, StreamGeometry
)
from System.Windows.Shapes import Rectangle

doc = revit.doc
uidoc = revit.uidoc


class SyncError(Exception):
    """A problem the user can fix: shown as a message, never a traceback."""


def id_value(element_id):
    # ElementId.IntegerValue was removed in Revit 2026.
    if hasattr(element_id, "Value"):
        return element_id.Value
    return element_id.IntegerValue


def name_of(element):
    return DB.Element.Name.__get__(element)


def mm(value):
    return "{:,.0f}".format(value * 304.8)


# --- CAD link file -----------------------------------------------------------

def link_path(cad_type):
    """Path stored in the link, or None (imports and cloud links)."""
    try:
        reference = cad_type.GetExternalFileReference()
        return DB.ModelPathUtils.ConvertModelPathToUserVisiblePath(
            reference.GetAbsolutePath()) or None
    except Exception:
        return None


def load_link(cad_type, path=None):
    """Reload a CAD link, from path when given. Raises SyncError."""
    def load():
        return cad_type.LoadFrom(path) if path else cad_type.Reload()

    label = name_of(cad_type)
    try:
        try:
            result = load()
        except ModificationOutsideTransactionException:
            transaction = DB.Transaction(doc, "Reload CAD link")
            transaction.Start()
            try:
                result = load()
                transaction.Commit()
            finally:
                if transaction.GetStatus() == DB.TransactionStatus.Started:
                    transaction.RollBack()
    except Exception as error:
        raise SyncError("'{}' could not be reloaded:\n{}".format(
            label, error))
    if not DB.LinkLoadResult.IsCodeSuccess(result.LoadResult):
        raise SyncError("'{}' could not be reloaded: {}".format(
            label, result.LoadResult))


def relink_from_folder(cad_types):
    """Find every CAD link by file name below a folder and reload it."""
    folder = forms.pick_folder(title="Folder that now holds the CAD files")
    if not folder:
        script.exit()
    files = {}
    for root, _, names in os.walk(folder):
        for name in names:
            if name.lower().endswith(CAD_EXTENSIONS):
                files.setdefault(name.lower(), []).append(
                    os.path.join(root, name))
    report = []
    for cad_type in cad_types:
        old = link_path(cad_type)
        name = os.path.basename(old or name_of(cad_type))
        paths = files.get(name.lower(), [])
        if len(paths) > 1:
            path = forms.SelectFromList.show(
                sorted(paths), title="Several files named " + name,
                button_name="Use this file")
        else:
            path = paths[0] if paths else None
        if not path:
            report.append("NOT FOUND  " + name)
            continue
        try:
            load_link(cad_type, path)
            report.append("OK  " + path)
        except SyncError as error:
            report.append("FAILED  {}".format(error))
    forms.alert("CAD links:\n\n" + "\n".join(report), title=TITLE)


def update_cad_file(cad_type):
    path = link_path(cad_type)
    exists = bool(path) and os.path.isfile(path)
    keep = "Use the CAD as it is loaded now"
    reload_same = "Reload from the same location"
    browse = "Browse to the new CAD file"
    folder = "Find ALL CAD links in a folder (by file name)"
    choice = forms.alert(
        "CAD file:\n{}\n\n{}".format(
            path or "(path not available)",
            "The file exists at this location." if exists
            else "The file was NOT found at this location."),
        title=TITLE,
        options=([keep, reload_same] if exists else [keep])
        + [browse, folder])
    if not choice:
        script.exit()
    if choice == reload_same:
        load_link(cad_type)
    elif choice == browse:
        new_path = forms.pick_file(
            files_filter="CAD files (*.dwg;*.dxf;*.dgn)|*.dwg;*.dxf;*.dgn")
        if not new_path:
            script.exit()
        load_link(cad_type, new_path)
    elif choice == folder:
        relink_from_folder([
            t for t in DB.FilteredElementCollector(doc).OfClass(
                DB.CADLinkType)
            if t.IsExternalFileReference()])


# --- CAD text ----------------------------------------------------------------

def convert_to_dxf(dwg_path, folder):
    """DXF written by AutoCAD's own console from a copy of the DWG, or None
    when AutoCAD is missing or fails."""
    root = os.path.join(os.environ.get("ProgramFiles", "C:\\Program Files"),
                        "Autodesk")
    consoles = []
    if os.path.isdir(root):
        for name in sorted(os.listdir(root), reverse=True):
            console = os.path.join(root, name, "accoreconsole.exe")
            if name.startswith("AutoCAD 20") and os.path.isfile(console):
                consoles.append(console)
    if not consoles:
        return None
    from System.Diagnostics import Process, ProcessStartInfo
    copy = os.path.join(folder, "source.dwg")
    result = os.path.join(folder, "result.dxf")
    commands = os.path.join(folder, "export.scr")
    shutil.copyfile(dwg_path, copy)
    with open(commands, "w") as stream:
        stream.write('FILEDIA\n0\n_.DXFOUT\n"{}"\n16\n'.format(result))
    start = ProcessStartInfo(
        consoles[0], '/i "{}" /s "{}"'.format(copy, commands))
    start.UseShellExecute = False
    start.CreateNoWindow = True
    process = Process.Start(start)
    if not process.WaitForExit(DXF_TIMEOUT_MS):
        process.Kill()
        return None
    return result if os.path.isfile(result) else None


def read_cad_text(cad, segments):
    """Label texts at their place in the Revit model, or None to go on
    without them."""
    path = link_path(doc.GetElement(cad.GetTypeId()))
    folder = tempfile.mkdtemp()
    problem = "AutoCAD could not read the text of this CAD automatically."
    try:
        dxf = None
        if path and os.path.isfile(path):
            if path.lower().endswith(".dxf"):
                dxf = path
            elif path.lower().endswith(".dwg"):
                try:
                    dxf = convert_to_dxf(path, folder)
                except Exception as error:
                    problem += "\n({})".format(error)
        while True:
            if dxf:
                try:
                    texts, lines = read_dxf(dxf)
                    fit = align_dxf(lines, segments)
                    if fit:
                        scale, dx, dy = fit
                        return [(t[0], scale * t[1] + dx, scale * t[2] + dy,
                                 scale * t[3]) for t in texts]
                    problem = ("The linework of the DXF does not match the "
                               "CAD that is loaded in Revit. Reload the CAD, "
                               "or save the DXF again from the same file.")
                except (ValueError, IndexError, IOError) as error:
                    problem = "The DXF could not be read: {}".format(error)
            choose = "Choose a DXF file"
            without = "Continue without text (match by position)"
            choice = forms.alert(
                problem + "\n\nThe building names (C1, C2, A1 ...) are needed "
                "to match the sheets by name. In AutoCAD, open the same DWG, "
                "use SAVEAS > AutoCAD DXF, then choose that file here.",
                title=TITLE, options=[choose, without])
            if not choice:
                script.exit()
            if choice == without:
                return None
            dxf = forms.pick_file(files_filter="DXF files (*.dxf)|*.dxf")
            problem = "No DXF file was chosen."
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# --- reading the model -------------------------------------------------------

def choose_cad(view):
    options = {}
    for cad in DB.FilteredElementCollector(doc, view.Id).OfClass(
            DB.ImportInstance):
        cad_type = doc.GetElement(cad.GetTypeId())
        if cad_type is not None:
            options["{}  [{}, id {}]".format(
                name_of(cad_type), "link" if cad.IsLinked else "import",
                id_value(cad.Id))] = cad
    if not options:
        raise SyncError("No CAD file is visible in this view.")
    if len(options) == 1:
        return list(options.values())[0]
    choice = forms.SelectFromList.show(
        sorted(options), title="Which CAD file?", button_name="Select")
    if not choice:
        script.exit()
    return options[choice]


def cad_segments(cad, view):
    """All straight CAD linework in model coordinates (plan)."""
    options = DB.Options()
    options.View = view
    segments = []

    def walk(geometry, transform):
        for item in geometry or ():
            if isinstance(item, DB.GeometryInstance):
                walk(item.GetSymbolGeometry(),
                     transform.Multiply(item.Transform))
                continue
            if isinstance(item, DB.PolyLine):
                points = item.GetCoordinates()
            elif isinstance(item, DB.Line) and item.IsBound:
                points = (item.GetEndPoint(0), item.GetEndPoint(1))
            else:
                continue
            points = [transform.OfPoint(p) for p in points]
            for first, second in zip(points, points[1:]):
                segments.append((first.X, first.Y, second.X, second.Y))

    walk(cad.get_Geometry(options), DB.Transform.Identity)
    if not segments:
        raise SyncError("No linework can be read from this CAD file. Is it "
                        "loaded, and are its layers visible in this view?")
    return segments


def scope_box_rect(box, view):
    """Plan rectangle of a scope box; None when it is rotated."""
    lines = []
    for item in box.get_Geometry(DB.Options()) or ():
        if isinstance(item, DB.Line):
            first, second = item.GetEndPoint(0), item.GetEndPoint(1)
            lines.append((first.X, first.Y, second.X, second.Y))
    if lines:
        for x1, y1, x2, y2 in lines:
            if min(abs(x1 - x2), abs(y1 - y2)) > 0.001:
                return None
        low_x, low_y, high_x, high_y = segments_extents(lines)
    else:
        bounds = box.get_BoundingBox(view) or box.get_BoundingBox(None)
        if bounds is None:
            return None
        low_x, low_y = bounds.Min.X, bounds.Min.Y
        high_x, high_y = bounds.Max.X, bounds.Max.Y
    if high_x - low_x < 1e-6 or high_y - low_y < 1e-6:
        return None
    return rect_from_corners((low_x, low_y), (high_x, high_y))


def schematic_view():
    """The active plan view, or its parent when it is a dependent view.
    Dependent views are cropped to one sheet, so the CAD may be outside."""
    view = doc.ActiveView
    if not isinstance(view, DB.ViewPlan):
        raise SyncError("Open a schematic plan view, then run the tool "
                        "again.")
    parent = doc.GetElement(view.GetPrimaryViewId())
    if parent is not None:
        uidoc.ActiveView = parent
        view = parent
    if view.CropBoxActive:
        raise SyncError(
            "The view '{}' is cropped, so the CAD may be hidden.\n\nSet its "
            "Scope Box to None, untick 'Crop View' and run the tool "
            "again.".format(name_of(view)))
    return view


def view_scope_box_ids(view):
    """Scope boxes used by a view and its dependent (sheet) views."""
    ids = set()
    for view_id in [view.Id] + list(view.GetDependentViewIds()):
        parameter = doc.GetElement(view_id).get_Parameter(
            DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
        if parameter is not None:
            ids.add(id_value(parameter.AsElementId()))
    return ids


def zoom_to(view, extents):
    for ui_view in uidoc.GetOpenUIViews():
        if id_value(ui_view.ViewId) == id_value(view.Id):
            ui_view.ZoomAndCenterRectangle(
                DB.XYZ(extents[0], extents[1], 0.0),
                DB.XYZ(extents[2], extents[3], 0.0))


def check_not_owned_by_others(elements):
    """Stop early when a colleague holds something that must change."""
    if not doc.IsWorkshared:
        return
    blocked = []
    for element in elements:
        if (DB.WorksharingUtils.GetCheckoutStatus(doc, element.Id)
                == DB.CheckoutStatus.OwnedByOtherUser):
            owner = DB.WorksharingUtils.GetWorksharingTooltipInfo(
                doc, element.Id).Owner
            blocked.append("{} (id {}) - {}".format(
                name_of(element), id_value(element.Id), owner))
    if blocked:
        raise SyncError(
            "Nothing was changed. These elements are being edited by "
            "someone else. Ask them to synchronise and relinquish:\n\n"
            + "\n".join(blocked[:15]))


def pick_frame(sheet_name):
    snaps = ObjectSnapTypes.Endpoints | ObjectSnapTypes.Intersections
    first = uidoc.Selection.PickPoint(
        snaps, "CAD frame of '{}': click one corner".format(sheet_name))
    second = uidoc.Selection.PickPoint(
        snaps, "CAD frame of '{}': click the opposite corner".format(
            sheet_name))
    rect = rect_from_corners((first.X, first.Y), (second.X, second.Y))
    if min(rect[2], rect[3]) < 1e-6:
        raise SyncError("The two points must be opposite corners.")
    return rect


def ask_scale(box, frame):
    ratio_x, ratio_y = box[2] / frame[2], box[3] / frame[3]
    if not is_close(ratio_x, ratio_y, 0.05):
        if not forms.alert(
                "The scope box and the CAD frame have different "
                "proportions ({:.4g} across, {:.4g} up). They may not be "
                "the same sheet, or the sheet size has changed.\n\n"
                "Continue?".format(ratio_x, ratio_y),
                title=TITLE, yes=True, no=True):
            script.exit()
    measured = min(ratio_x, ratio_y)
    suggested = suggest_scale(measured)
    text = forms.ask_for_string(
        default="{:.6g}".format(suggested),
        prompt="Scale the CAD by this factor (measured {:.5g}). "
               "1 = leave the CAD size alone.".format(measured),
        title=TITLE)
    if not text:
        script.exit()
    factor = parse_scale(text)
    if factor is None:
        raise SyncError("'{}' is not a valid scale factor.".format(text))
    return factor


# --- changing the model ------------------------------------------------------

def scale_cad(cad, factor, view, before):
    """Multiply the CAD scale factor, then measure that Revit applied it."""
    cad_type = doc.GetElement(cad.GetTypeId())
    parameter = cad_type.get_Parameter(DB.BuiltInParameter.IMPORT_SCALE)
    if (parameter is None or parameter.IsReadOnly
            or parameter.StorageType != DB.StorageType.Double):
        raise SyncError(
            "Revit does not allow the scale of this CAD to be set here.\n\n"
            "Select the CAD > Edit Type, set 'Import Units' to Custom and "
            "multiply 'Scale Factor' by {:.6g}. Then run this tool again "
            "and use the scale 1.".format(factor))
    old_value = parameter.AsDouble()
    parameter.Set(old_value * factor)
    doc.Regenerate()
    achieved = extents_scale(
        before, segments_extents(cad_segments(cad, view)))
    if not is_close(achieved, factor, SCALE_CHECK_TOL):
        raise SyncError(
            "Revit scaled the CAD by {:.5g} instead of {:.5g}, so nothing "
            "was changed.\n\nIn the CAD's Edit Type, set 'Import Units' to "
            "Custom and run the tool again.".format(achieved, factor))


def move_element(element, dx, dy):
    if math.hypot(dx, dy) < 1e-6:
        return
    pinned = element.Pinned
    if pinned:
        element.Pinned = False
    DB.ElementTransformUtils.MoveElement(
        doc, element.Id, DB.XYZ(dx, dy, 0.0))
    if pinned:
        element.Pinned = True


def align_cad(cad, view, source, target, factor):
    """Scale and move the CAD so source (a frame centre) lands on target."""
    before = segments_extents(cad_segments(cad, view))
    if abs(factor - 1.0) > 1e-9:
        scale_cad(cad, factor, view, before)

    # Revit decides which point stays fixed while scaling, so the position
    # is measured rather than assumed.
    def offset():
        now = segments_extents(cad_segments(cad, view))
        return (target[0] - (now[0] + factor * (source[0] - before[0])),
                target[1] - (now[1] + factor * (source[1] - before[1])))

    dx, dy = offset()
    move_element(cad, dx, dy)
    doc.Regenerate()
    if math.hypot(*offset()) > 0.002 * target[2]:
        raise SyncError("The CAD could not be moved into place, so nothing "
                        "was changed. Is it constrained or in a group?")


def scope_box_viewports(box_ids):
    """[(viewport, view, scope box id value)] for views on sheets."""
    found = []
    for viewport in DB.FilteredElementCollector(doc).OfClass(DB.Viewport):
        view = doc.GetElement(viewport.ViewId)
        parameter = view.get_Parameter(
            DB.BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
        if parameter is not None:
            box_id = id_value(parameter.AsElementId())
            if box_id in box_ids:
                found.append((viewport, view, box_id))
    return found


def sheet_size(sheet_id):
    """(width, height) of the only title block on a sheet, else None."""
    blocks = list(DB.FilteredElementCollector(doc, sheet_id).OfCategory(
        DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType())
    if len(blocks) != 1:
        return None
    sizes = []
    for item in (DB.BuiltInParameter.SHEET_WIDTH,
                 DB.BuiltInParameter.SHEET_HEIGHT):
        parameter = blocks[0].get_Parameter(item)
        size = parameter.AsDouble() if parameter is not None else 0.0
        if size <= 0.0:
            return None
        sizes.append(size)
    return tuple(sizes)


def plan_view_scales(placed, rects_by_id):
    """([(view, new scale)], [notes]) for views that do not suit the sheet."""
    changes, notes = [], []
    for viewport, view, box_id in placed:
        if not isinstance(view, DB.ViewPlan):
            continue
        sheet = doc.GetElement(viewport.SheetId)
        size = sheet_size(viewport.SheetId)
        if size is None:
            notes.append("Sheet {}: title block size not readable, view "
                         "scale not checked.".format(sheet.SheetNumber))
            continue
        needed = needed_view_scale(
            rects_by_id[box_id][2:], size, view.Scale,
            len(list(sheet.GetAllViewports())) == 1)
        if needed is None:
            continue
        parameter = view.get_Parameter(DB.BuiltInParameter.VIEW_SCALE)
        if parameter is None or parameter.IsReadOnly:
            notes.append(
                "Sheet {}: view '{}' should be 1:{} but its scale is locked "
                "(view template or parent view).".format(
                    sheet.SheetNumber, name_of(view), needed))
        else:
            changes.append((view, needed))
    return changes, notes


# =============================================================================
# PREVIEW PANEL (WPF)
# =============================================================================
PREVIEW_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="CAD Scope Box Sync" Width="1240" Height="820"
        MinWidth="980" MinHeight="640"
        ResizeMode="CanResize" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" Background="#F1F4F9"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B"
        UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="18,16"/>
      <Setter Property="Margin" Value="0,0,0,14"/>
    </Style>
    <Style x:Key="CardTitle" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,0,0,5"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,5,0,0"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="TextBox">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="1" CornerRadius="6">
              <ScrollViewer x:Name="PART_ContentHost"
                            Margin="{TemplateBinding Padding}"
                            VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
              </Trigger>
              <Trigger Property="IsKeyboardFocused" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
                <Setter Property="Foreground" Value="#94A3B8"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="PrimaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="20,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1D4ED8"/>
              </Trigger>
              <Trigger Property="IsPressed" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1E40AF"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Background" Value="#94A3B8"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="SecondaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="20,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="#CBD5E1" BorderThickness="1"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Segment" TargetType="RadioButton">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="RadioButton">
            <Border x:Name="bd" Background="White" BorderBrush="#CBD5E1"
                    BorderThickness="1" CornerRadius="8" Padding="8,8">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
              </Trigger>
              <Trigger Property="IsChecked" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#EFF6FF"/>
                <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.5"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="ListBoxItem">
      <Setter Property="HorizontalContentAlignment" Value="Stretch"/>
      <Setter Property="Margin" Value="0,0,0,6"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ListBoxItem">
            <Border x:Name="bd" Background="White" BorderBrush="#E2E8F0"
                    BorderThickness="1" CornerRadius="8" Padding="10,8">
              <ContentPresenter/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
              </Trigger>
              <Trigger Property="IsSelected" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#EFF6FF"/>
                <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>

  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- ===== Header ===== -->
    <Border Grid.Row="0" Padding="24,16">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,0">
          <GradientStop Color="#1E3A8A" Offset="0"/>
          <GradientStop Color="#2563EB" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <DockPanel>
        <Border DockPanel.Dock="Left" Width="46" Height="46" CornerRadius="10"
                Background="#33FFFFFF" Margin="0,0,14,0">
          <Path Stroke="White" StrokeThickness="2.4" StrokeLineJoin="Round"
                StrokeStartLineCap="Round" StrokeEndLineCap="Round"
                HorizontalAlignment="Center" VerticalAlignment="Center"
                Data="M 2,8 L 2,2 L 8,2 M 20,2 L 26,2 L 26,8 M 26,16 L 26,22 L 20,22 M 8,22 L 2,22 L 2,16 M 8,8 L 20,8 L 20,16 L 8,16 Z"/>
        </Border>
        <StackPanel VerticalAlignment="Center">
          <TextBlock Text="CAD Scope Box Sync" FontSize="20"
                     FontWeight="SemiBold" Foreground="White"/>
          <TextBlock x:Name="tbSubtitle" FontSize="12" Foreground="#DBEAFE"
                     Margin="0,2,0,0" TextTrimming="CharacterEllipsis"/>
        </StackPanel>
      </DockPanel>
    </Border>

    <!-- ===== Totals ===== -->
    <UniformGrid Grid.Row="1" Columns="4" Margin="20,16,8,14">
        <Border Background="#DCFCE7" CornerRadius="10" Padding="16,10" Margin="0,0,12,0">
          <StackPanel>
            <TextBlock x:Name="tbOk" Text="0" FontSize="24" FontWeight="Bold" Foreground="#166534"/>
            <TextBlock Text="scope boxes matched" FontSize="11.5" Foreground="#166534"/>
          </StackPanel>
        </Border>
        <Border Background="#FEF3C7" CornerRadius="10" Padding="16,10" Margin="0,0,12,0">
          <StackPanel>
            <TextBlock x:Name="tbCheck" Text="0" FontSize="24" FontWeight="Bold" Foreground="#92400E"/>
            <TextBlock Text="matched - please check" FontSize="11.5" Foreground="#92400E"/>
          </StackPanel>
        </Border>
        <Border Background="#FEE2E2" CornerRadius="10" Padding="16,10" Margin="0,0,12,0">
          <StackPanel>
            <TextBlock x:Name="tbMissing" Text="0" FontSize="24" FontWeight="Bold" Foreground="#991B1B"/>
            <TextBlock Text="not matched - stay where they are" FontSize="11.5" Foreground="#991B1B"/>
          </StackPanel>
        </Border>
        <Border Background="#DBEAFE" CornerRadius="10" Padding="16,10" Margin="0,0,12,0">
          <StackPanel>
            <TextBlock x:Name="tbFactor" Text="0" FontSize="24" FontWeight="Bold" Foreground="#1D4ED8"/>
            <TextBlock Text="CAD scale" FontSize="11.5" Foreground="#1D4ED8"/>
          </StackPanel>
        </Border>
    </UniformGrid>

    <Grid Grid.Row="2" Margin="20,0,20,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="14"/>
        <ColumnDefinition Width="380"/>
      </Grid.ColumnDefinitions>

      <!-- ===== Map ===== -->
      <Border Grid.Column="0" Style="{StaticResource Card}">
        <DockPanel>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,10">
            <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
              <Button x:Name="btnSheets" Content="All sheets"
                      Style="{StaticResource SecondaryButton}" Height="28"
                      Padding="12,0" Margin="0,0,8,0"/>
              <Button x:Name="btnCad" Content="Whole CAD"
                      Style="{StaticResource SecondaryButton}" Height="28"
                      Padding="12,0"/>
            </StackPanel>
            <TextBlock x:Name="tbMapTitle" Text="Scope boxes on the CAD"
                       Style="{StaticResource CardTitle}"
                       TextTrimming="CharacterEllipsis"/>
          </DockPanel>
          <TextBlock DockPanel.Dock="Bottom" Style="{StaticResource Hint}"
                     Text="Coloured boxes show where each scope box will be. Click a box or a row to look at that sheet. Mouse wheel = zoom, drag = move."/>
          <Border BorderBrush="#E2E8F0" BorderThickness="1" CornerRadius="6"
                  Background="#FBFCFE">
            <Canvas x:Name="map" ClipToBounds="True" Background="#FBFCFE">
              <Path x:Name="cadLines" Stroke="#94A3B8" StrokeThickness="1"/>
              <Path x:Name="cadDetail" Stroke="#334155" StrokeThickness="1"/>
            </Canvas>
          </Border>
        </DockPanel>
      </Border>

      <!-- ===== List ===== -->
      <Border Grid.Column="2" Style="{StaticResource Card}">
        <DockPanel>
          <UniformGrid DockPanel.Dock="Top" Columns="3" Margin="0,0,-6,10">
            <RadioButton x:Name="rbAll" Style="{StaticResource Segment}"
                         Content="All" IsChecked="True" GroupName="filter"
                         Margin="0,0,6,0"/>
            <RadioButton x:Name="rbCheck" Style="{StaticResource Segment}"
                         Content="Check" GroupName="filter" Margin="0,0,6,0"/>
            <RadioButton x:Name="rbMissing" Style="{StaticResource Segment}"
                         Content="Not matched" GroupName="filter"
                         Margin="0,0,6,0"/>
          </UniformGrid>
          <StackPanel DockPanel.Dock="Bottom" Margin="0,12,0,0">
            <TextBlock Text="What moves" Style="{StaticResource Label}"/>
            <UniformGrid Columns="2" Margin="0,0,-6,10">
              <RadioButton x:Name="rbBoxes" Content="Scope boxes to CAD"
                           Style="{StaticResource Segment}" GroupName="move"
                           Margin="0,0,6,0"
                           ToolTip="The CAD stays where it is."/>
              <RadioButton x:Name="rbCad" Content="CAD to scope boxes"
                           Style="{StaticResource Segment}" GroupName="move"
                           Margin="0,0,6,0"
                           ToolTip="Use this when notes or tags were drawn in Revit on top of the CAD."/>
            </UniformGrid>
            <DockPanel>
              <TextBox x:Name="tbScale" DockPanel.Dock="Right" Width="110"
                       ToolTip="1 = leave the CAD size alone. Revit cannot resize scope boxes, so the CAD is scaled to fit them."/>
              <TextBlock Text="Scale the CAD by" VerticalAlignment="Center"
                         Foreground="#334155" FontWeight="SemiBold"/>
            </DockPanel>
            <CheckBox x:Name="cbViews" Margin="0,10,0,0" Foreground="#334155"/>
            <Border x:Name="notesBox" Background="#FFFBEB" CornerRadius="6"
                    Padding="10,8" Margin="0,10,0,0">
              <ScrollViewer MaxHeight="70" VerticalScrollBarVisibility="Auto">
                <TextBlock x:Name="tbNotes" TextWrapping="Wrap" FontSize="11"
                           Foreground="#92400E"/>
              </ScrollViewer>
            </Border>
          </StackPanel>
          <ListBox x:Name="list" BorderThickness="0" Background="Transparent"
                   ScrollViewer.HorizontalScrollBarVisibility="Disabled"/>
        </DockPanel>
      </Border>
    </Grid>

    <!-- ===== Footer ===== -->
    <Border Grid.Row="3" Background="White" BorderBrush="#E2E8F0"
            BorderThickness="0,1,0,0" Padding="20,14">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal"
                    VerticalAlignment="Center">
          <Button x:Name="btnCancel" Content="Cancel" IsCancel="True"
                  Style="{StaticResource SecondaryButton}" Margin="0,0,10,0"/>
          <Button x:Name="btnSample" Content="Not right - show a sample sheet"
                  Style="{StaticResource SecondaryButton}" Margin="0,0,10,0"/>
          <Button x:Name="btnApply" Style="{StaticResource PrimaryButton}"
                  IsDefault="True"/>
        </StackPanel>
        <TextBlock VerticalAlignment="Center" TextWrapping="Wrap"
                   Foreground="#64748B" FontSize="11" Margin="0,0,16,0"
                   Text="Nothing has been changed yet. Apply makes all changes in one step, and one Undo reverses it."/>
      </DockPanel>
    </Border>
  </Grid>
</Window>
"""

STATUS = {                      # chip text, text colour, background
    "ok": ("Matched", "#166534", "#DCFCE7"),
    "check": ("Check", "#92400E", "#FEF3C7"),
    "missing": ("Not matched", "#991B1B", "#FEE2E2"),
}
OVERVIEW_LINES = 8000           # longest CAD lines drawn on the map
DETAIL_LINES = 20000            # most CAD lines drawn for a selected sheet


def brush(color):
    return SolidColorBrush(ColorConverter.ConvertFromString(color))


def text_block(text, color, size=12.0, bold=False):
    block = TextBlock()
    block.Text = text
    block.FontSize = size
    block.Foreground = brush(color)
    if bold:
        block.FontWeight = FontWeights.SemiBold
    return block


def line_geometry(segments):
    geometry = StreamGeometry()
    context = geometry.Open()
    for x1, y1, x2, y2 in segments:
        context.BeginFigure(Point(x1, y1), False, False)
        context.LineTo(Point(x2, y2), True, False)
    context.Close()
    return geometry


class PreviewWindow(forms.WPFWindow):
    """Shows a plan on a map of the CAD and lets the user adjust it.
    After ShowDialog, result is "apply", "sample" or None. The map uses the
    CAD as it is now; the scope boxes are drawn at their size on that CAD."""

    def __init__(self, title, names, rects, segments, texts, plan,
                 scale_changes, notes, allow_sample):
        forms.WPFWindow.__init__(self, PREVIEW_XAML, literal_string=True)
        self.plan = plan
        self.rects = rects
        self.segments = segments
        self.result = None
        self.zoom = 1.0                 # screen units per model unit
        self.centre = (0.0, 0.0)        # model point in the map centre
        self.drag = None
        self.shapes = {}                # box index: (Rectangle, TextBlock)
        self.items = {}                 # box index: (ListBoxItem, status)
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height
        except Exception:
            pass

        self.tbSubtitle.Text = title
        self.rbBoxes.IsChecked = plan.boxes_to_cad
        self.rbCad.IsChecked = not plan.boxes_to_cad
        self.tbScale.Text = "{:.6g}".format(plan.factor)
        self.cbViews.Content = (
            "Also correct {} view scale(s)".format(len(scale_changes))
            if scale_changes else "View scales suit the sheets")
        self.cbViews.IsChecked = False
        self.cbViews.IsEnabled = bool(scale_changes)
        self.cbViews.ToolTip = "\n".join(
            "{}: 1:{} -> 1:{}".format(name_of(view), view.Scale, scale)
            for view, scale in scale_changes) or None
        self.tbNotes.Text = "\n".join(notes)
        if not notes:
            self.notesBox.Visibility = Visibility.Collapsed
        if not allow_sample:
            self.btnSample.Visibility = Visibility.Collapsed

        # Map
        extents = segments_extents(segments)
        self.cad_area = extents
        placed = [frame for frame, _ in plan.frames.values()]
        self.sheet_area = (
            min(f[0] - f[2] for f in placed), min(f[1] - f[3] for f in placed),
            max(f[0] + f[2] for f in placed), max(f[1] + f[3] for f in placed))
        overview = sorted(segments, key=lambda s: -(
            abs(s[2] - s[0]) + abs(s[3] - s[1])))[:OVERVIEW_LINES]
        self.cadLines.Data = line_geometry(overview)
        self.labels = []
        found = [t for t in texts or [] if BUILDING_TEXT.match(t[0])]
        tallest = max([t[3] for t in found] or [0.0])
        for content, x, y, height in found:
            if height >= LABEL_HEIGHT_SHARE * tallest:
                block = text_block(content, "#1E3A8A", bold=True)
                self.map.Children.Add(block)
                self.labels.append((block, x, y, height))
        for b, name in enumerate(names):
            self.add_box(b, name)

        self.map.SizeChanged += self.on_resize
        self.map.MouseWheel += self.on_wheel
        self.map.MouseLeftButtonDown += self.on_press
        self.map.MouseMove += self.on_drag
        self.map.MouseLeftButtonUp += self.on_release
        self.list.SelectionChanged += self.on_select
        self.btnSheets.Click += self.on_all_sheets
        self.btnCad.Click += self.on_whole_cad
        for button in (self.rbAll, self.rbCheck, self.rbMissing):
            button.Checked += self.on_filter
        for button in (self.rbBoxes, self.rbCad):
            button.Checked += self.on_move_choice
        self.tbScale.TextChanged += self.on_scale
        self.btnApply.Click += self.on_apply
        self.btnSample.Click += self.on_sample
        self.area = self.sheet_area
        self.update_totals()

    # --- list and totals ---

    def add_box(self, b, name):
        method = "No sheet with this name was found in the CAD"
        status = "missing"
        if b in self.plan.frames:
            method = self.plan.frames[b][1]
            status = "check" if "CHECK" in method else "ok"
            method = method.replace(" - CHECK", "")
        chip_text, color, background = STATUS[status]

        row = DockPanel()
        tick = CheckBox()
        tick.Tag = b
        tick.IsChecked = status != "missing"
        tick.IsEnabled = status != "missing"
        tick.VerticalAlignment = VerticalAlignment.Center
        tick.Margin = Thickness(0, 0, 10, 0)
        tick.ToolTip = "Untick to leave this scope box where it is"
        tick.Click += self.on_tick
        row.Children.Add(tick)
        chip = Border()
        chip.Background = brush(background)
        chip.CornerRadius = CornerRadius(9)
        chip.Padding = Thickness(9, 2, 9, 2)
        chip.VerticalAlignment = VerticalAlignment.Center
        chip.Child = text_block(chip_text, color, 10.5, True)
        DockPanel.SetDock(chip, Dock.Right)
        row.Children.Add(chip)
        words = StackPanel()
        words.Children.Add(text_block(name, "#0F172A", 12.5, True))
        detail = text_block(method, "#64748B", 11)
        detail.TextWrapping = TextWrapping.Wrap
        detail.Margin = Thickness(0, 1, 8, 0)
        words.Children.Add(detail)
        row.Children.Add(words)
        item = ListBoxItem()
        item.Content = row
        item.Tag = b
        self.list.Items.Add(item)
        self.items[b] = (item, status)

        if status != "missing":
            shape = Rectangle()
            shape.Tag = b
            shape.StrokeThickness = 2
            shape.Stroke = brush(color)
            shape.Fill = brush(background)
            shape.Fill.Opacity = 0.35
            shape.ToolTip = name
            shape.Cursor = Cursors.Hand
            label = text_block(name, color, 11, True)
            label.IsHitTestVisible = False
            label.TextTrimming = TextTrimming.CharacterEllipsis
            self.map.Children.Add(shape)
            self.map.Children.Add(label)
            self.shapes[b] = (shape, label)

    def update_totals(self):
        statuses = [status for _, status in self.items.values()]
        self.tbOk.Text = str(statuses.count("ok"))
        self.tbCheck.Text = str(statuses.count("check"))
        self.tbMissing.Text = str(statuses.count("missing"))
        factor = self.scale_value()
        self.tbFactor.Text = "?" if factor is None else (
            "No change" if factor == 1.0 else "x {:.6g}".format(factor))
        count = len(self.plan.targets)
        self.btnApply.Content = "Apply to {} scope box{}".format(
            count, "" if count == 1 else "es")
        self.btnApply.IsEnabled = count > 0 and factor is not None

    def scale_value(self):
        return parse_scale(self.tbScale.Text)

    def on_tick(self, sender, args):
        b = int(sender.Tag)
        if sender.IsChecked:
            self.plan.skipped.discard(b)
        else:
            self.plan.skipped.add(b)
        for part in self.shapes[b]:
            part.Opacity = 1.0 if sender.IsChecked else 0.25
        self.update_totals()

    def on_filter(self, sender, args):
        wanted = ("check" if self.rbCheck.IsChecked else
                  "missing" if self.rbMissing.IsChecked else None)
        for item, status in self.items.values():
            item.Visibility = (
                Visibility.Visible if wanted in (None, status)
                else Visibility.Collapsed)

    def on_move_choice(self, sender, args):
        self.plan.boxes_to_cad = bool(self.rbBoxes.IsChecked)

    def on_scale(self, sender, args):
        factor = self.scale_value()
        if factor is not None:
            self.plan.factor = factor
        self.update_totals()
        self.draw()

    def on_apply(self, sender, args):
        self.result = "apply"
        self.Close()

    def on_sample(self, sender, args):
        self.result = "sample"
        self.Close()

    # --- map ---

    def show_area(self, area):
        """Fit (min x, min y, max x, max y) in the map."""
        self.area = area
        width, height = self.map.ActualWidth, self.map.ActualHeight
        if width <= 0 or height <= 0:
            return
        self.zoom = 0.94 * min(width / max(area[2] - area[0], 1e-9),
                               height / max(area[3] - area[1], 1e-9))
        self.centre = ((area[0] + area[2]) / 2.0, (area[1] + area[3]) / 2.0)
        self.draw()

    def to_screen(self, x, y):
        return (self.map.ActualWidth / 2.0 + (x - self.centre[0]) * self.zoom,
                self.map.ActualHeight / 2.0 - (y - self.centre[1]) * self.zoom)

    def draw(self):
        zero_x, zero_y = self.to_screen(0.0, 0.0)
        for path in (self.cadLines, self.cadDetail):
            if path.Data is not None:
                path.Data.Transform = MatrixTransform(
                    self.zoom, 0.0, 0.0, -self.zoom, zero_x, zero_y)
        for block, x, y, height in self.labels:
            block.FontSize = min(max(height * self.zoom, 9.0), 60.0)
            block.Measure(Size(1e4, 1e4))
            left, top = self.to_screen(x, y)
            Canvas.SetLeft(block, left - block.DesiredSize.Width / 2.0)
            Canvas.SetTop(block, top - block.DesiredSize.Height / 2.0)
        for b, (shape, label) in self.shapes.items():
            frame = self.plan.frames[b][0]
            width = self.rects[b][2] / self.plan.factor * self.zoom
            height = self.rects[b][3] / self.plan.factor * self.zoom
            left, top = self.to_screen(frame[0], frame[1])
            left -= width / 2.0
            top -= height / 2.0
            shape.Width, shape.Height = width, height
            Canvas.SetLeft(shape, left)
            Canvas.SetTop(shape, top)
            label.MaxWidth = max(width, 0.0)
            label.Visibility = (Visibility.Visible if width > 45
                                else Visibility.Collapsed)
            Canvas.SetLeft(label, left + 1)
            Canvas.SetTop(label, top - 17)

    def on_resize(self, sender, args):
        self.show_area(self.area)

    def on_wheel(self, sender, args):
        factor = 1.25 if args.Delta > 0 else 0.8
        point = args.GetPosition(self.map)
        offset_x = (point.X - self.map.ActualWidth / 2.0) / self.zoom
        offset_y = (self.map.ActualHeight / 2.0 - point.Y) / self.zoom
        self.zoom *= factor
        self.centre = (self.centre[0] + offset_x * (1.0 - 1.0 / factor),
                       self.centre[1] + offset_y * (1.0 - 1.0 / factor))
        self.draw()

    def on_press(self, sender, args):
        point = args.GetPosition(self.map)
        self.drag = (point.X, point.Y, self.centre, args.OriginalSource)
        self.map.CaptureMouse()

    def on_drag(self, sender, args):
        if self.drag is None:
            return
        point = args.GetPosition(self.map)
        start_x, start_y, centre, _ = self.drag
        self.centre = (centre[0] - (point.X - start_x) / self.zoom,
                       centre[1] + (point.Y - start_y) / self.zoom)
        self.draw()

    def on_release(self, sender, args):
        self.map.ReleaseMouseCapture()
        if self.drag is None:
            return
        start_x, start_y, _, source = self.drag
        self.drag = None
        point = args.GetPosition(self.map)
        moved = abs(point.X - start_x) + abs(point.Y - start_y)
        if moved < 4 and isinstance(source, Rectangle):
            item = self.items[int(source.Tag)][0]
            if self.list.SelectedItem == item:
                self.on_select(None, None)
            else:
                self.list.SelectedItem = item
                self.list.ScrollIntoView(item)

    def on_select(self, sender, args):
        item = self.list.SelectedItem
        if item is None:
            return
        b = int(item.Tag)
        if b not in self.plan.frames:
            return
        x, y, width, height = self.plan.frames[b][0]
        area = (x - width * 0.65, y - height * 0.65,
                x + width * 0.65, y + height * 0.65)
        inside = []
        for s in self.segments:
            if (min(s[0], s[2]) <= area[2] and max(s[0], s[2]) >= area[0]
                    and min(s[1], s[3]) <= area[3]
                    and max(s[1], s[3]) >= area[1]):
                inside.append(s)
                if len(inside) >= DETAIL_LINES:
                    break
        self.cadDetail.Data = line_geometry(inside)
        self.tbMapTitle.Text = self.shapes[b][0].ToolTip
        self.show_area(area)

    def on_all_sheets(self, sender, args):
        self.overview(self.sheet_area)

    def on_whole_cad(self, sender, args):
        self.overview(self.cad_area)

    def overview(self, area):
        self.list.SelectedItem = None
        self.cadDetail.Data = None
        self.tbMapTitle.Text = "Scope boxes on the CAD"
        self.show_area(area)


# --- main --------------------------------------------------------------------

def match_by_name(boxes, frames, texts, groups, sample, sample_frame,
                  place):
    """{box index: (target rect, method)} from the CAD labels, or None when
    they cannot be used. Boxes without a frame can be clicked."""
    named, by_order = name_frames(frames, groups, texts)
    if not named:
        forms.alert("No building label (C1, C2, A1 ...) was found next to "
                    "the sheet frames, so sheets are matched by position.",
                    title=TITLE)
        return None
    keys = [box_key(name_of(box)) for box in boxes]
    read_as = [key for key, f in named.items() if f == sample_frame]
    if read_as != [keys[sample]]:
        if not forms.alert(
                "Please check: the frame you clicked reads as {}, but the "
                "scope box is '{}'.\n\nContinue anyway?".format(
                    "{} sheet {}".format(*read_as[0]) if read_as
                    else "no known sheet", name_of(boxes[sample])),
                title=TITLE, yes=True, no=True):
            script.exit()
    result = {}
    used = set([sample_frame])
    for b, key in enumerate(keys):
        frame = named.get(key)
        if b != sample and frame is not None and frame not in used:
            used.add(frame)
            result[b] = (place(frames[frame]), "{} sheet {}{}".format(
                key[0], key[1], " (by order)" if key[0] in by_order else ""))
    missing = [b for b in range(len(boxes))
               if b not in result and b != sample]
    if missing:
        by_click = "I will click each frame"
        choice = forms.alert(
            "No frame with the same building and sheet number was found "
            "for:\n\n{}\n\nFound in the CAD:\n{}".format(
                ", ".join(name_of(boxes[b]) for b in missing),
                ", ".join("{} sheet {}".format(*key)
                          for key in sorted(named))),
            title=TITLE,
            options=[by_click, "Leave these scope boxes where they are"])
        if not choice:
            script.exit()
        if choice == by_click:
            click_frames(boxes, missing, place, result)
    return result


def click_frames(boxes, missing, place, result):
    for b in missing:
        try:
            rect = pick_frame(name_of(boxes[b]) + " (Esc = skip)")
        except OperationCanceledException:
            continue
        result[b] = (place(rect), "clicked")


def match_leftovers(boxes, expected, frames, place, sample):
    """Ask how to match boxes whose frame is not where it should be.
    Returns {box index: (target rect, method)}."""
    matches = match_same_place(expected, frames)
    result = dict((b, (frames[f], "same place"))
                  for b, f in matches.items())
    missing = [b for b in range(len(boxes)) if b not in matches]
    if not missing:
        return result
    ordered = match_sheet_order(expected, frames, matches)
    # In a re-arranged grid an old place can hold a DIFFERENT sheet now, so
    # ordering everything is offered too - if it agrees with the sample.
    all_ordered = match_sheet_order(expected, frames, {})
    if (len(all_ordered) != len(boxes)
            or all_ordered[sample] != matches.get(sample)):
        all_ordered = {}
    by_order = "Match only these by sheet order"
    by_order_all = "Sheets were re-arranged: match ALL by sheet order"
    by_click = "I will click each frame"
    leave = "Leave these scope boxes where they are"
    choice = forms.alert(
        "{} of {} scope boxes have no CAD frame at the expected place:\n\n"
        "{}\n\n{}".format(
            len(missing), len(boxes),
            ", ".join(name_of(boxes[b]) for b in missing),
            "Sheet order (left to right, top to bottom) is a guess - check "
            "the preview." if ordered or all_ordered else
            "Sheet order cannot be used: the number of frames and scope "
            "boxes differs."),
        title=TITLE,
        options=([by_order_all] if all_ordered else [])
        + ([by_order] if ordered else []) + [by_click, leave])
    if not choice:
        script.exit()
    if choice == by_order_all:
        return dict((b, (frames[f], "sheet order - CHECK"))
                    for b, f in all_ordered.items())
    if choice == by_order:
        for b, f in ordered.items():
            result[b] = (frames[f], "sheet order - CHECK")
    elif choice == by_click:
        click_frames(boxes, missing, place, result)
    return result


class Plan(object):
    """One synchronisation: which CAD frame belongs to which scope box, the
    CAD scale and what moves. The preview panel may change it."""

    def __init__(self, source, home, factor, frames, boxes_to_cad=True):
        self.source = source            # sample frame in the CAD now
        self.home = home                # scope box of that sample now
        self.factor = factor            # CAD scale multiplier
        self.frames = frames            # {box index: (CAD rect now, method)}
        self.boxes_to_cad = boxes_to_cad
        self.skipped = set()            # boxes the user unticked

    @property
    def anchor(self):
        """Where the sample frame has to end up."""
        if self.boxes_to_cad:
            return self.source[:2] + self.home[2:]
        return self.home

    @property
    def targets(self):
        """{box index: final frame rect}"""
        return dict(
            (b, transform_rect(frame, self.source, self.anchor, self.factor))
            for b, (frame, _) in self.frames.items()
            if b not in self.skipped)

    @property
    def change_cad(self):
        return not self.boxes_to_cad or self.factor != 1.0


def collect_scope_boxes(view, ask):
    """(boxes, rects, skipped names) of the series this view uses. The user
    is asked in manual mode, or when the view uses no scope box."""
    boxes, rects, skipped = [], [], []
    for box in DB.FilteredElementCollector(doc).OfCategory(
            DB.BuiltInCategory.OST_VolumeOfInterest
            ).WhereElementIsNotElementType():
        rect = scope_box_rect(box, view)
        if rect is None:
            skipped.append(name_of(box))
        else:
            boxes.append(box)
            rects.append(rect)
    if not boxes:
        raise SyncError("No usable scope boxes were found in this model.")
    names = dict((name_of(box), i) for i, box in enumerate(boxes))
    # The boxes this view uses, and the rest of the same series.
    used = view_scope_box_ids(view)
    series = set(name_pattern(name) for name, i in names.items()
                 if id_value(boxes[i].Id) in used)
    chosen = [name for name in names if name_pattern(name) in series]
    if ask or not chosen:
        chosen = forms.SelectFromList.show(
            [forms.TemplateListItem(name, checked=name in chosen)
             for name in sorted(names)],
            title="Scope boxes that belong to this CAD file",
            button_name="Continue", multiselect=True)
    if not chosen:
        script.exit()
    indices = [names[str(name)] for name in sorted(chosen)]
    return [boxes[i] for i in indices], [rects[i] for i in indices], skipped


def automatic_plan(boxes, rects, segments, texts):
    """Plan made from the CAD labels alone, or None. The CAD stays; when it
    needs scaling, the first matched frame keeps its place."""
    keys = [box_key(name_of(box)) for box in boxes]
    match = auto_match(all_rects(segments), keys, rects, texts)
    if match is None:
        return None
    frames, matches, named, by_order = match
    first = min(matches)
    source, box = frames[matches[first]], rects[first]
    factor = suggest_scale(min(box[2] / source[2], box[3] / source[3]))
    placed = {}
    for b, f in matches.items():
        building, sheet = keys[b]
        method = "{} sheet {}".format(building, sheet)
        if building in by_order:
            method += " (by order)"
            in_cad = len([key for key in named if key[0] == building])
            in_revit = len([key for key in keys if key[0] == building])
            if in_cad != in_revit:
                method += " - CHECK: {} frames, {} boxes".format(
                    in_cad, in_revit)
        placed[b] = (frames[f], method)
    return Plan(source, box, factor, placed)


def manual_plan(view, boxes, rects, segments, texts):
    """Plan made from one sample sheet that the user clicks."""
    # What moves
    boxes_to_cad = "Move the SCOPE BOXES to the CAD (CAD stays)"
    cad_to_boxes = "Move the CAD back to the scope boxes"
    move_choice = forms.alert(
        "What should move?\n\nNotes and tags drawn in Revit on top of the "
        "CAD do not move with the scope boxes. If there are many, move the "
        "CAD back instead.", title=TITLE,
        options=[boxes_to_cad, cad_to_boxes])
    if not move_choice:
        script.exit()

    # One sample sheet
    box_names = [name_of(box) for box in boxes]
    sample_name = forms.SelectFromList.show(
        sorted(box_names), title="Choose ONE sheet as the sample",
        button_name="Use this scope box")
    if not sample_name:
        script.exit()
    sample = box_names.index(sample_name)
    sample_box = rects[sample]
    zoom_to(view, segments_extents(segments))
    forms.alert(
        "The view now shows the whole CAD.\n\nFind the drawing that belongs "
        "to '{}' and click two opposite corners of its sheet frame. You can "
        "zoom and pan between clicks.".format(sample_name), title=TITLE)
    source = pick_frame(sample_name)

    # Every frame in the CAD, for each size of scope box
    ratio_x = source[2] / sample_box[2]
    ratio_y = source[3] / sample_box[3]
    sizes = []
    for rect in rects:
        size = (0, 0, rect[2] * ratio_x, rect[3] * ratio_y)
        if not any(same_size(size, other, FRAME_SIZE_TOL)
                   for other in sizes):
            sizes.append(size)
    raw_frames = []
    for _, _, width, height in sizes:
        for frame in find_frames(segments, width, height):
            if not any(math.hypot(frame[0] - other[0], frame[1] - other[1])
                       < 1e-6 for other in raw_frames):
                raw_frames.append(frame)
    sample_frame = None
    for index, frame in enumerate(raw_frames):  # exact corners if available
        if (abs(frame[0] - source[0]) < source[2] * 0.02
                and abs(frame[1] - source[1]) < source[3] * 0.02):
            source, sample_frame = frame, index
            break

    factor = ask_scale(sample_box, source)

    # Final place of the sample sheet; every other sheet follows from it.
    if move_choice == boxes_to_cad:
        anchor = source[:2] + sample_box[2:]
    else:
        anchor = sample_box
    shift_x = anchor[0] - sample_box[0]
    shift_y = anchor[1] - sample_box[1]

    def place(rect):
        return transform_rect(rect, source, anchor, factor)

    frames = [place(frame) for frame in raw_frames]
    expected = [(r[0] + shift_x, r[1] + shift_y, r[2] * ratio_x * factor,
                 r[3] * ratio_y * factor) for r in rects]
    targets = None
    if texts is not None:
        smallest = min(sizes, key=lambda size: size[2] * size[3])
        targets = match_by_name(
            boxes, raw_frames, texts, find_groups(segments, smallest),
            sample, sample_frame, place)
    if targets is None:
        targets = match_leftovers(boxes, expected, frames, place, sample)
    targets[sample] = (anchor, "sample")
    # Targets are where frames end up; the plan keeps where they are now.
    back = 1.0 / factor
    return Plan(source, sample_box, factor, dict(
        (b, (transform_rect(rect, anchor, source, back), method))
        for b, (rect, method) in targets.items()),
        move_choice == boxes_to_cad)


def check_views(cad, boxes, rects, skipped):
    """(viewports, view scale changes, notes) for the preview."""
    ids = [id_value(box.Id) for box in boxes]
    placed = scope_box_viewports(set(ids))
    scale_changes, notes = plan_view_scales(placed, dict(zip(ids, rects)))
    if skipped:
        notes.append("Rotated or unreadable scope boxes ignored: "
                     + ", ".join(skipped))
    type_id = id_value(cad.GetTypeId())
    copies = len([c for c in DB.FilteredElementCollector(doc).OfClass(
        DB.ImportInstance) if id_value(c.GetTypeId()) == type_id])
    if copies > 1:
        notes.append("This CAD is placed {} times. A new scale changes all "
                     "of them; only the selected one is moved.".format(
                         copies))
    return placed, scale_changes, notes


def apply_plan(cad, view, boxes, rects, plan, placed, scale_changes,
               with_scales):
    targets = plan.targets
    targets = plan.targets
    to_change = [boxes[b] for b in targets] + [item[0] for item in placed]
    if plan.change_cad:
        to_change += [cad, doc.GetElement(cad.GetTypeId())]
    if with_scales:
        to_change += [item[0] for item in scale_changes]
    check_not_owned_by_others(to_change)

    # Apply. Any error rolls back the whole transaction.
    transaction = DB.Transaction(doc, TITLE)
    transaction.Start()
    try:
        if plan.change_cad:
            align_cad(cad, view, plan.source, plan.anchor,
                      plan.factor)
        centres = [(viewport, viewport.GetBoxCenter())
                   for viewport, _, _ in placed]
        for b, target in targets.items():
            move_element(boxes[b], target[0] - rects[b][0],
                         target[1] - rects[b][1])
        if with_scales:
            for changed_view, new_scale in scale_changes:
                changed_view.Scale = new_scale
        doc.Regenerate()
        for viewport, centre in centres:
            viewport.SetBoxCenter(centre)
        if transaction.Commit() != DB.TransactionStatus.Committed:
            raise SyncError("Revit refused the changes. Nothing was changed.")
    finally:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()

    unmatched = [name_of(box) for b, box in enumerate(boxes)
                 if b not in targets]
    forms.alert(
        "Done. {} scope box(es) aligned with the CAD.{}\n\nCheck a few "
        "sheets before printing. One Undo reverses this step.".format(
            len(targets),
            "\n\nNot moved: "
            + ", ".join(unmatched) if unmatched else ""), title=TITLE)


def main():
    manual = bool(globals().get("__shiftclick__"))
    view = schematic_view()
    cad = choose_cad(view)
    cad_id = cad.Id
    if cad.IsLinked:
        cad_type = doc.GetElement(cad.GetTypeId())
        path = link_path(cad_type)
        if manual or (path and not os.path.isfile(path)):
            update_cad_file(cad_type)
            cad = doc.GetElement(cad_id)
            if cad is None:
                raise SyncError("The CAD link was replaced while reloading. "
                                "Run the tool again.")

    boxes, rects, skipped = collect_scope_boxes(view, manual)
    segments = cad_segments(cad, view)
    texts = read_cad_text(cad, segments)
    plan = None
    if not manual and texts is not None:
        plan = automatic_plan(boxes, rects, segments, texts)
    if plan is None:
        if not manual:
            forms.alert(
                "The sheets could not be recognised automatically. Please "
                "show the tool one sample sheet.", title=TITLE)
        plan = manual_plan(view, boxes, rects, segments, texts)
        manual = True

    placed, scale_changes, notes = check_views(cad, boxes, rects, skipped)
    title = "{}  -  {}".format(
        name_of(view), name_of(doc.GetElement(cad.GetTypeId())))
    while True:
        window = PreviewWindow(
            title, [name_of(box) for box in boxes], rects, segments, texts,
            plan, scale_changes, notes, not manual)
        window.ShowDialog()
        if window.result != "sample":
            break
        plan = manual_plan(view, boxes, rects, segments, texts)
        manual = True
    if window.result == "apply":
        apply_plan(cad, view, boxes, rects, plan, placed, scale_changes,
                   bool(window.cbViews.IsChecked))


if __name__ == "__main__":
    try:
        main()
    except OperationCanceledException:
        pass                                    # Esc while picking
    except SyncError as sync_error:
        forms.alert(str(sync_error), title=TITLE)
