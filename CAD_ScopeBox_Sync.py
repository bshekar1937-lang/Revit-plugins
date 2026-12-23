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
#   1. Choose the CAD link. If its file was moved, browse to the new file, or
#      choose a folder and let the tool find every CAD link by file name.
#   2. Choose the scope box of ONE sheet by name. The view zooms to the CAD:
#      click two opposite corners of the frame of that SAME sheet. This one
#      sample gives the scale and position of all the other sheets.
#   3. Confirm the scale factor, check the preview, press Apply.
#
# HOW IT WORKS
#   - You choose what moves: the scope boxes go to the CAD (the CAD stays), or
#     the CAD goes back to the scope boxes (use this when notes or tags were
#     drawn in Revit on top of the CAD, because those do not move).
#   - Revit's API can move a scope box but CANNOT RESIZE one. If the CAD was
#     drawn smaller, the CAD is scaled back up to the scope boxes; views,
#     crops and sheets then keep their size. The sample frame stays in place.
#   - Each scope box is matched to its frame:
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
# be rotated. CAD text is not readable through the Revit API, so frames cannot
# be matched by sheet number.
#
# Revit 2023 - 2027, pyRevit (IronPython engine). Lengths are decimal feet.
# =============================================================================

import math
import os
from bisect import bisect_left

TITLE = "CAD Scope Box Sync"
FRAME_SIZE_TOL = 0.015      # frame side may differ this much from expected
SAME_PLACE_TOL = 0.10       # share of the box size a frame may be off by
SCALE_CHECK_TOL = 0.002     # scale achieved by Revit must be this accurate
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
    try:
        factor = float(text.replace(",", "."))
    except ValueError:
        factor = 0.0
    if not 0.0 < factor < 1e9:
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


# --- main --------------------------------------------------------------------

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
        for b in missing:
            try:
                rect = pick_frame(name_of(boxes[b]) + " (Esc = skip)")
            except OperationCanceledException:
                continue
            result[b] = (place(rect), "clicked")
    return result


def main():
    view = schematic_view()
    cad = choose_cad(view)
    cad_id = cad.Id
    if cad.IsLinked:
        update_cad_file(doc.GetElement(cad.GetTypeId()))
        cad = doc.GetElement(cad_id)
        if cad is None:
            raise SyncError("The CAD link was replaced while reloading. Run "
                            "the tool again.")

    # Scope boxes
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
    used = view_scope_box_ids(view)
    chosen = forms.SelectFromList.show(
        [forms.TemplateListItem(
            name, checked=id_value(boxes[names[name]].Id) in used)
         for name in sorted(names)],
        title="Scope boxes that belong to this CAD file",
        button_name="Continue", multiselect=True)
    if not chosen:
        script.exit()
    indices = [names[str(name)] for name in chosen]
    boxes = [boxes[i] for i in indices]
    rects = [rects[i] for i in indices]
    ids = [id_value(box.Id) for box in boxes]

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
    segments = cad_segments(cad, view)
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
    for frame in raw_frames:            # use exact corners when available
        if (abs(frame[0] - source[0]) < source[2] * 0.02
                and abs(frame[1] - source[1]) < source[3] * 0.02):
            source = frame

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
    targets = match_leftovers(boxes, expected, frames, place, sample)
    targets[sample] = (anchor, "sample")

    # Preview
    placed = scope_box_viewports(set(ids))
    scale_changes, notes = plan_view_scales(placed, dict(zip(ids, rects)))
    output = script.get_output()
    output.print_md("# {} - preview".format(TITLE))
    output.print_md("CAD scale: **x {:.6g}** - sheet frames found: **{}** "
                    "- scope boxes: **{}**".format(
                        factor, len(frames), len(boxes)))
    table = []
    for b, box in enumerate(boxes):
        if b in targets:
            target, method = targets[b]
            table.append([name_of(box), method,
                          mm(target[0] - rects[b][0]),
                          mm(target[1] - rects[b][1])])
        else:
            table.append([name_of(box), "NOT MATCHED - stays", "-", "-"])
    output.print_table(table, columns=[
        "Scope box", "Matched by", "Move X (mm)", "Move Y (mm)"])
    if scale_changes:
        output.print_table(
            [[name_of(v), "1:{}".format(v.Scale), "1:{}".format(new)]
             for v, new in scale_changes],
            columns=["View does not suit its sheet", "Now", "Suggested"])
    if skipped:
        notes.append("Rotated or unreadable scope boxes ignored: "
                     + ", ".join(skipped))
    type_id = id_value(cad.GetTypeId())
    copies = len([c for c in DB.FilteredElementCollector(doc).OfClass(
        DB.ImportInstance) if id_value(c.GetTypeId()) == type_id])
    if copies > 1 and factor != 1.0:
        notes.append("This CAD is placed {} times. The scale changes on all "
                     "of them; only the selected one is moved.".format(
                         copies))
    for note in notes:
        output.print_md("- " + note)

    apply_all = "Apply, including the view scales"
    apply_boxes = "Apply CAD and scope boxes only"
    choice = forms.alert(
        "The preview is in the output window.\n\n{} of {} scope boxes "
        "matched, {} view scale(s) to correct, {} note(s).".format(
            len(targets), len(boxes), len(scale_changes), len(notes)),
        title=TITLE,
        options=([apply_all] if scale_changes else []) + [apply_boxes])
    if not choice:
        script.exit()

    change_cad = move_choice == cad_to_boxes or factor != 1.0
    to_change = [boxes[b] for b in targets] + [item[0] for item in placed]
    if change_cad:
        to_change += [cad, doc.GetElement(cad.GetTypeId())]
    if choice == apply_all:
        to_change += [item[0] for item in scale_changes]
    check_not_owned_by_others(to_change)

    # Apply. Any error rolls back the whole transaction.
    transaction = DB.Transaction(doc, TITLE)
    transaction.Start()
    try:
        if change_cad:
            align_cad(cad, view, source, anchor, factor)
        centres = [(viewport, viewport.GetBoxCenter())
                   for viewport, _, _ in placed]
        for b, (target, _) in targets.items():
            move_element(boxes[b], target[0] - rects[b][0],
                         target[1] - rects[b][1])
        if choice == apply_all:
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
            "\n\nNOT matched, still at the old place: "
            + ", ".join(unmatched) if unmatched else ""), title=TITLE)


if __name__ == "__main__":
    try:
        main()
    except OperationCanceledException:
        pass                                    # Esc while picking
    except SyncError as sync_error:
        forms.alert(str(sync_error), title=TITLE)
