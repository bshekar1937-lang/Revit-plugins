# -*- coding: utf-8 -*-
__title__ = "Panel Cable Route Pro"
__doc__ = (
    "Measure the cable length from a source panel to each destination "
    "(panels it feeds, equipment, isolators) along the modelled cable trays. "
    "Where a tray does not reach the equipment, the detail lines you draw in "
    "plan are followed for the last leg. No allowance and no voltage drop: "
    "just the measured length."
)

# =============================================================================
# PANEL CABLE ROUTE PRO  -  source panel to destination, along the trays
# -----------------------------------------------------------------------------
# What it measures
#   Total length = tray route + riser + branch + drops
#
#   riser        : going to another level, the route rises / drops through
#                  the nearest shaft (shaft opening, or a room / space named
#                  shaft / riser, or a modelled vertical tray). The level
#                  difference is added.
#   branch       : where the cable leaves the tray. By default it leaves the
#                  nearest tray on the equipment's level at the point nearest
#                  the equipment and runs straight to it. A detail line drawn
#                  to the equipment overrides that, and is followed instead.
#
#   tray route   : along the cable tray centre lines and through the tray
#                  fittings (elbows and tees measured to their corner point).
#   detail line  : where the tray does not go all the way, the detail lines
#                  drawn in plan views carry the route on. A detail line joins
#                  a tray when its end touches the tray (within half the tray
#                  width + the connection tolerance) and joins the equipment
#                  when its end is at / near the equipment in plan.
#   drops        : at each end, the vertical run between the equipment's
#                  connector and the tray height, plus any short horizontal
#                  step from the equipment to the tray when the tray passes
#                  right beside it.
#
#   The route is the true shortest path through trays + detail lines. There
#   is no cable allowance, no tray "preference" weighting and no voltage drop
#   calculation - those made the old figures longer than the real route.
#
# What it connects
#   Source      : each panel in scope (electrical equipment).
#   Destination : what that panel feeds through its Revit circuits - the
#                 panels / boards it feeds, equipment, isolators - and
#                 optionally lights and devices. Or pick one source and the
#                 destinations yourself in the model.
#
# MODIFIES THE MODEL only when you ask it to draw, like a mark-up: the run
# along the tray as red "Auto Cable Route - Red" lines, and the branch from
# the tray to the equipment (where the tray stops short) as "Auto Cable
# Branch" lines, each in the plan view of its own level. A previous run's
# lines in those views are replaced, and these lines are never used as a
# route by later runs. One transaction: a single Undo removes them all.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import math
import heapq
import os
import re
import shutil
import tempfile
import time
import zipfile

from Autodesk.Revit import DB
from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, Color, CurveElement, ElementId,
    FilteredElementCollector, GraphicsStyleType, Level, Line,
    LocationCurve, LocationPoint, Transaction, ViewPlan, XYZ
)
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from Autodesk.Revit.UI.Selection import ObjectType
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Collections.Generic import List
from System.Windows import (
    Clipboard, GridLength, GridUnitType, HorizontalAlignment,
    SystemParameters, TextWrapping, VerticalAlignment
)
from System.Windows.Controls import (
    Border, Button, CheckBox, ColumnDefinition, ComboBoxItem, Grid,
    Orientation, StackPanel, TextBlock
)


doc = revit.doc
uidoc = revit.uidoc
view = doc.ActiveView
output = script.get_output()

TITLE = "Panel Cable Route Pro"
# shown in the window titles, so a screenshot tells which version ran
SCRIPT_VERSION = "v2026.12.17m"


# =============================================================================
# Run log: every step is written (and flushed to disk) as it starts, so if
# Revit closes, the next run can say at which step it happened.
# =============================================================================
RUN_LOG = os.path.join(tempfile.gettempdir(), "PanelCableRoute_Pro_log.txt")
CRASH_LOG = os.path.join(tempfile.gettempdir(),
                         "PanelCableRoute_Pro_last_crash.txt")
_LOG = {"file": None, "start": None}


def _memory_mb():
    try:
        from System.Diagnostics import Process
        process = Process.GetCurrentProcess()
        process.Refresh()
        return int(process.PrivateMemorySize64 / 1048576)
    except Exception:
        return -1


def log_step(text):
    """One line in the run log: time, Revit's memory, the step."""
    handle = _LOG["file"]
    if handle is None:
        return
    try:
        handle.write(u"{:7.1f} s  {:6d} MB  {}\n".format(
            time.time() - _LOG["start"], _memory_mb(),
            u"{}".format(text)).encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())
    except Exception:
        pass


def log_open():
    """Start the run log. Returns the last lines of the previous run's log
    if that run never finished (Revit closed during it), else None."""
    unfinished = None
    try:
        if os.path.exists(RUN_LOG):
            with open(RUN_LOG, "rb") as previous:
                lines = [line.decode("utf-8", "replace").rstrip()
                         for line in previous.readlines()]
            if lines and lines[-1].strip() != u"END":
                unfinished = lines
                shutil.copyfile(RUN_LOG, CRASH_LOG)
    except Exception:
        unfinished = None
    try:
        _LOG["file"] = open(RUN_LOG, "wb")
        _LOG["start"] = time.time()
    except Exception:
        _LOG["file"] = None
    return unfinished


def log_close():
    handle = _LOG["file"]
    if handle is None:
        return
    try:
        handle.write(b"END\n")
        handle.close()
    except Exception:
        pass
    _LOG["file"] = None


def _describe(value):
    """Short words for a logged argument."""
    try:
        if isinstance(value, (list, tuple, set, dict)):
            return u"{} item(s)".format(len(value))
        if isinstance(value, (bool, int, float)) or value is None:
            return u"{}".format(value)
        if isinstance(value, (str, type(u""))):
            return value[:60]
        count = getattr(value, "tray_count", None)
        if count is not None:
            return u"network of {} tray(s)".format(count)
    except Exception:
        pass
    return type(value).__name__


def logged(name, function):
    """function, writing its start and end to the run log."""
    def wrapper(*args, **kwargs):
        parts = [_describe(arg) for arg in args[:4]]
        parts += [u"{}={}".format(key, _describe(value))
                  for key, value in sorted(kwargs.items())]
        log_step(u"{}({})".format(name, u", ".join(parts)))
        result = function(*args, **kwargs)
        log_step(u"  done {}".format(name))
        return result
    wrapper.__name__ = getattr(function, "__name__", name)
    return wrapper


LOGGED_STEPS = (
    "collect_panels", "collect_isolators", "collect_detail_lines",
    "collect_circuits", "plan_connections", "pick_connections",
    "quick_check_connections", "find_main_boards", "build_tree",
    "busbar_info", "busbar_lengths", "build_network", "build_busbar_network",
    "measure_all", "measure_tree", "measure_connections", "busbar_diagnosis",
    "write_xlsx", "write_routes_xlsx", "write_tree_pdf", "draw_sld_view",
    "draw_routes", "report_lines",
)


def show_crash_report(lines):
    """The previous run stopped half way: say where."""
    tail = [line for line in lines if line.strip()][-14:]
    text = (u"The last run did not finish - Revit closed during it.\n\n"
            u"Last steps (time, Revit memory, step):\n{}\n\n"
            u"The whole log is saved in:\n{}\n\nPlease send a screenshot "
            u"of this message (or that file) so the cause can be fixed."
            .format(u"\n".join(tail), CRASH_LOG))
    try:
        Clipboard.SetText(u"\n".join(lines))
        text += u"\n\n(The log is also copied to the clipboard.)"
    except Exception:
        pass
    try:
        forms.alert(text, title=TITLE + u" - last run", warn_icon=True)
    except Exception:
        pass
FT_TO_M = 0.3048
MM_TO_FT = 1.0 / 304.8
EPSILON = 1e-9

PLAN_VIEW_TYPES = ("FloorPlan", "CeilingPlan", "EngineeringPlan")
ROUTE_STYLE_NAME = "Auto Cable Route - Red"       # along the trays
BRANCH_STYLE_NAME = "Auto Cable Branch"           # tray to equipment
BUSBAR_STYLE_NAME = "Auto Cable Busbar"           # along the busbar
TOOL_STYLE_NAMES = (ROUTE_STYLE_NAME, BRANCH_STYLE_NAME, BUSBAR_STYLE_NAME)
ANY_STYLE = "<Any line style>"
# A tray up to this height above the equipment connector, though past the
# next level's height, feeds it from the top (its own ceiling).
TOP_ENTRY_MM = 4000.0
BACKUP_WEIGHT = 1.0e5       # feet: a backup branch is used only if nothing else
# A rise through a named shaft / opening counts at its real length, like one
# up a modelled riser tray, so the NEAREST shaft is taken. The small extra
# only decides between a shaft and a riser tray in the same place.
SHAFT_WEIGHT = 1.0
SHAFT_PENALTY = 3.28        # feet (1 m)
# A shaft / riser tray piece shorter than this is not a change of level.
RISE_MIN_MM = 500.0
# Riser trays: cable trays whose Service Type has one of these words (e.g.
# "RISER TO B1"). Where there are any, the levels are changed on them; other
# vertical trays and named shafts are used only where they are the only way.
DEFAULT_RISER_WORDS = u"RISER"
OTHER_RISER_PENALTY_MM = 50000.0
# Conduits to the final equipment: conduits whose Comments have one of these
# words (e.g. "LV CONDUIT"). The cable leaves the tray into the conduit and
# runs in it to the equipment.
DEFAULT_CONDUIT_WORDS = u"LV"
# ... only for equipment on these levels (level name has one of the words):
# in the basements the cable goes along the trays from the riser.
DEFAULT_CONDUIT_LEVELS = u"GF, GROUND"
CONDUIT_TO_TRAY_MM = 1500.0     # a conduit end this close to a tray joins it
CONDUIT_REACH_MM = 1500.0       # a conduit end this close (plan) feeds equipment
CONDUIT_HEIGHT_MM = 5000.0      # ... and this close in height
# Source and destination close in plan (within the branch limit): if the
# route along the trays is a long way round (over 1.5 times the direct
# length and this much longer), the cable goes straight up / down and across.
DIRECT_EXTRA_MM = 5000.0
# With "<Any line style>", a detail line longer than this is not taken as a
# cable route (outlines, markups); pick the cable route line style to use
# longer ones.
DETAIL_ANY_MAX_MM = 30000.0
DIRECT_FACTOR = 1.5

# A level's band runs from a little below it up to the next level: trays and
# detail lines in that band serve equipment on that level.
LEVEL_BELOW_MM = 100.0      # a level serves trays from just under its floor: lower ones belong to the level below
TOP_LEVEL_HEIGHT_MM = 10000.0

TRAY_SPACE = "T"            # trays and fittings live in 3D

# The branch leaves the NEAREST tray. Trays up to this much further away are
# offered too, so a route can use the main tray run when the nearest tray is
# a short stub that does not connect to anything.
BRANCH_SLACK_MM = 3000.0
# When choosing the route, a metre of branch off the tray costs this many
# metres of tray, so the cable stays on the tray and leaves it at the point
# nearest the equipment instead of cutting across rooms to another tray.
# Only the choice is weighted - the lengths reported are the real ones.
BRANCH_WEIGHT = 3.0
# ... but the first metres of a branch count at their real length, so the
# cable leaves the tray at the point nearest the equipment instead of riding
# past it to the end of the tray and coming back.
BRANCH_FREE_MM = 5000.0
# Two layers of cable trays: where one tray crosses over (or runs over)
# another up to this far above it, the cable drops straight from one to the
# other there, instead of staying on its layer to a fitting far away.
TIER_GAP_MM = 1500.0
TIER_PLAN_MM = 100.0        # plan slack beyond the two trays' half widths
TIER_LAYER_MM = 500.0       # trays this much apart in height: two layers
# Equipment whose Revit level disagrees with where it really is (more than
# this outside its level's heights) is taken as on the level it is at.
LEVEL_MISMATCH_MM = 300.0
# Same level: nothing (riser, tray, drop) more than this beyond the level's
# heights - the route keeps to the level's own trays.
SAME_LEVEL_SLACK_MM = 1500.0
# The imaginary vertical line: to the trays this many nearest the equipment
# on each other level, searched this far (then anywhere).
STRAIGHT_OPTIONS = 8
STRAIGHT_FAR_MM = 60000.0


def ceiling_tray(tray_point, point):
    """A tray up to TOP_ENTRY_MM above the equipment is in its own ceiling,
    even where it is just past the next level's height."""
    rise = tray_point[2] - point[2]
    return 0.0 < rise <= feet(TOP_ENTRY_MM)


def branch_cost(plan):
    """What a branch of this plan length costs when the route is chosen."""
    free = feet(BRANCH_FREE_MM)
    if plan <= free:
        return plan
    return free + (plan - free) * BRANCH_WEIGHT

# Rooms / spaces whose name contains one of these are treated as shafts.
SHAFT_WORDS = ("shaft", "riser")
# ... unless the name says the shaft is for another service.
NOT_CABLE_SHAFT_WORDS = ("hvac", "lift", "duct", "plumb", "drain", "garbage",
                         "linen", "smoke", "exhaust", "kitchen")

# Cable tray types / fittings with these words in the family or type name are
# busbar (bus duct) runs, not cable trays. Short words match whole words only.
# (busbars here: cable tray type ELE-CTF-Busbar-CH2, Service Type "BUD",
# ELE_SequenceNumber "BB-A1-02")
DEFAULT_BUSBAR_WORDS = ("busbar, bus bar, BUD, BB-A, bus duct, busduct, "
                        "busway, BBT")
# word lists saved by earlier versions: brought up to date when loaded
OLD_BUSBAR_WORDS = ("BB, BUD, busbar, bus bar, bus duct, busduct, busway, "
                    "BBT",
                    "BUD, busbar, bus bar, bus duct, busduct, busway, BBT")
# Busbar runs closer than this are joined (a fitting left out or a short
# gap at an elbow), so the busbar is one run from the MDB to the riser.
BUSBAR_BRIDGE_MM = 2000.0
# A board is fed off the busbar (tap-off box) only if it is this close to it;
# further away, no busbar joins it and the feeder runs on the cable trays.
BUSBAR_TAP_MM = 5000.0
# Where the busbar does not reach the board, the feeder leaves it at a tap-off
# point and runs on the cable trays: a tray within this distance of the
# busbar can take it. Cable tray costs this much more than busbar when
# choosing the path, so the feeder stays on the busbar as far as it can.
BUSBAR_TO_TRAY_MM = 3000.0
CABLE_AFTER_BUSBAR_WEIGHT = 4.0
# The parameter naming each busbar (ELE_SequenceNumber "BB-A1-02"): every
# parameter whose name has one of these words (spaces, _ and - left out) is
# read. Each busbar is measured on its own, so two busbars side by side in a
# shaft are never mixed up, and a board with that name (the busbar as it is
# in the Revit circuits) feeds the boards along that busbar.
BUSBAR_TAG_WORDS = ("sequencenumber",)
# Busbar names are used only when a name is shared by this many busbar runs
# on average (a number on every piece would say nothing about the busbar).
BUSBAR_RUNS_PER_NAME = 2.5
ANY_BUSBAR = u"*"           # a board named as a busbar, but not which one
# Boards whose name starts with one of these stand for the busbar in the
# circuits (BB-A1-01, BB-A1-02): every circuit from them runs along the
# busbar, and on along the cable trays where the busbar does not reach.
DEFAULT_BUSBAR_BOARDS = "BB-"
# On every level a busbar riser passes, and at the end of a busbar, a
# tap-off box can feed a cable tray up to this far away (along a straight
# busbar run the tap-off goes only to a tray within BUSBAR_TO_TRAY_MM).
BUSBAR_FLOOR_TAP_MM = 10000.0

DEFAULT_SETTINGS = {
    "dest_feeds": "1",          # panels / boards fed by the source panel
    "dest_equipment": "1",      # mechanical, specialty, generic equipment
    "dest_isolators": "1",      # isolators
    "dest_other": "0",          # lights, sockets and other devices
    "tolerance": "100",         # tray ends this close are joined, mm
    "bridge_gap": "500",        # small gaps between tray runs closed, mm
    "branch_max": "15000",      # longest branch from tray to equipment, mm
    "shaft_reach": "2000",      # trays this close to a shaft rise through it
    "detail_reach": "500",      # detail line end this close to equipment
    "detail_style": ANY_STYLE,  # which detail lines are cable routes
    "draw_lines": "1",
    "add_drops": "0",           # vertical tray-to-equipment drops, same level
    "branch_only": "0",         # draw only the branch lines, not the tray run
    "tree_view": "1",           # distribution tree: also a drafting view
    "busbar": "1",              # MDB / busbar -> board feeders on the busbar
    "busbar_words": DEFAULT_BUSBAR_WORDS,
    "busbar_boards": DEFAULT_BUSBAR_BOARDS,
    "riser_words": DEFAULT_RISER_WORDS,
    "conduit_words": DEFAULT_CONDUIT_WORDS,
    "conduit_levels": DEFAULT_CONDUIT_LEVELS,
    "straight_up": "1",         # level change: straight up from the source
    "debug": "0",               # save the network for checking (support)
}


def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        config = script.get_config()
    except Exception:
        return settings, None
    for key in DEFAULT_SETTINGS:
        try:
            stored = config.get_option(key, None)
        except Exception:
            stored = None
        if stored is not None and str(stored).strip() != "":
            settings[key] = str(stored)
    if settings["busbar_words"].strip() in OLD_BUSBAR_WORDS:
        settings["busbar_words"] = DEFAULT_BUSBAR_WORDS
    return settings, config


def save_settings(config, settings):
    if config is None or not settings:
        return
    try:
        for key, value in settings.items():
            setattr(config, key, value)
        script.save_config()
    except Exception:
        pass


# =============================================================================
# Units, ids and plain geometry (points are (x, y, z) tuples, in feet)
# =============================================================================
def metres(length_feet):
    return length_feet * FT_TO_M


def feet(millimetres):
    return millimetres * MM_TO_FT


def element_id_value(element_id):
    """ElementId.IntegerValue was removed in Revit 2026; .Value is 2024+."""
    if element_id is None:
        return None
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def to_tuple(point):
    return (point.X, point.Y, point.Z)


def to_xyz(point):
    return XYZ(point[0], point[1], point[2])


def distance3(first, second):
    return math.sqrt((first[0] - second[0]) ** 2 +
                     (first[1] - second[1]) ** 2 +
                     (first[2] - second[2]) ** 2)


def plan_distance(first, second):
    return math.sqrt((first[0] - second[0]) ** 2 +
                     (first[1] - second[1]) ** 2)


def lerp(first, second, t):
    return (first[0] + (second[0] - first[0]) * t,
            first[1] + (second[1] - first[1]) * t,
            first[2] + (second[2] - first[2]) * t)


def plan_gap_to_box(point, box):
    """Plan distance from a point to a box's footprint (0 when inside)."""
    if box is None:
        return 0.0
    (low_x, low_y), (high_x, high_y) = box
    dx = max(low_x - point[0], 0.0, point[0] - high_x)
    dy = max(low_y - point[1], 0.0, point[1] - high_y)
    return math.sqrt(dx * dx + dy * dy)


def in_band(z, band):
    return band is None or band[0] - EPSILON <= z <= band[1] + EPSILON


def parameter_on(a, b, point):
    """0..1 along a -> b of the point nearest this one (3D)."""
    d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    squared = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
    if squared < 1e-12:
        return 0.0
    t = ((point[0] - a[0]) * d[0] + (point[1] - a[1]) * d[1]
         + (point[2] - a[2]) * d[2]) / squared
    return max(0.0, min(1.0, t))


def closest_on_segments(a0, a1, b0, b1):
    """(s, t): parameters of the closest points of segments a and b."""
    u = (a1[0] - a0[0], a1[1] - a0[1], a1[2] - a0[2])
    v = (b1[0] - b0[0], b1[1] - b0[1], b1[2] - b0[2])
    w = (a0[0] - b0[0], a0[1] - b0[1], a0[2] - b0[2])

    def dot(p, q):
        return p[0] * q[0] + p[1] * q[1] + p[2] * q[2]

    a, b, c, d, e = dot(u, u), dot(u, v), dot(v, v), dot(u, w), dot(v, w)
    denominator = a * c - b * b
    if a < 1e-12 and c < 1e-12:
        return 0.0, 0.0
    if a < 1e-12:
        return 0.0, max(0.0, min(1.0, e / c))
    if c < 1e-12:
        return max(0.0, min(1.0, -d / a)), 0.0
    s = (b * e - c * d) / denominator if denominator > 1e-12 else 0.0
    s = max(0.0, min(1.0, s))
    t = max(0.0, min(1.0, (b * s + e) / c))
    s = max(0.0, min(1.0, (b * t - d) / a))
    return s, t


def branch_length(tray, tray_point, point):
    """Plan length of the branch from a tray to a point, run square to the
    tray: straight out at right angles, plus any run in line with the tray
    past its end. Returns (length, corner point at tray height)."""
    a, b = tray["a"], tray["b"]
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = math.sqrt(dx * dx + dy * dy)
    if size < 1e-9:
        return plan_distance(tray_point, point), tray_point
    ux, uy = dx / size, dy / size
    ox, oy = point[0] - tray_point[0], point[1] - tray_point[1]
    along = ox * ux + oy * uy
    across = -ox * uy + oy * ux
    corner = (tray_point[0] + along * ux, tray_point[1] + along * uy,
              tray_point[2])
    return abs(along) + abs(across), corner


# =============================================================================
# THE ROUTE NETWORK (no Revit calls in here)
# =============================================================================
# Segments are tray centre lines (3D) and detail lines (plan, one space per
# level). Each segment carries "stations": the points along it where
# something joins - its ends, a detail line touching it, a piece of equipment
# dropping onto it. finalize() turns consecutive stations into edges, so a
# cable joining a tray part way along is measured from exactly that point.
#
# Equipment gets its own node, joined by "drop" edges to the trays / detail
# line ends it can reach. A route never passes THROUGH a piece of equipment.
# =============================================================================
class RouteNetwork(object):

    def __init__(self, tolerance_mm):
        self.tolerance = feet(max(tolerance_mm, 1.0))
        self.points = {}            # node -> (x, y, z)
        self.spaces = {}            # node -> TRAY_SPACE / ("D", level) / "E"
        self.buckets = {}
        self.graph = {}
        self.segments = []
        self.equipment_nodes = set()
        self.cell = feet(3000.0)
        self.segment_cells = {"tray": {}, "detail": {}}
        self.detail_end_cells = {}
        self.tray_count = 0
        self.detail_count = 0
        self.fitting_count = 0
        self.link_count = 0
        self.gap_edges = 0
        self.gap_length = 0.0
        self.component_count = 0
        self.shaft_count = 0
        # a busbar is tapped straight off its vertical riser; cable never
        # branches off a vertical riser tray
        self.branch_from_vertical = False
        self.edge_tag = None        # extra keys for the edges being added
        self.conduit_ends = []      # (node, point) of the LV conduits
        self.conduit_fed = set()    # equipment nodes at a conduit end
        self.service_risers = 0     # riser tray stacks named by Service Type
        self.conduit_count = 0
        self.conduit_links = 0

    # ----- debug recording: the calls that built this network ---------------
    calls = None
    _depth = 0

    def start_recording(self, tolerance_mm):
        self.calls = [["init", [tolerance_mm], {}, None]]

    def set_attr(self, name, value):
        setattr(self, name, value)
        if self.calls is not None:
            self.calls.append(["set", [name, _plain(value)], {}, None])

    def unfeed_conduit(self, node):
        self.conduit_fed.discard(node)
        if self.calls is not None:
            self.calls.append(["unfeed_conduit", [node], {}, None])

    def note(self, kind, data):
        if self.calls is not None:
            self.calls.append(["note", [kind, _plain(data)], {}, None])

    # ----- nodes and edges ---------------------------------------------------
    def _bucket(self, point, space, offset=(0, 0, 0)):
        size = self.tolerance
        key_x = int(math.floor(point[0] / size)) + offset[0]
        key_y = int(math.floor(point[1] / size)) + offset[1]
        if space == TRAY_SPACE:
            key_z = int(math.floor(point[2] / size)) + offset[2]
            return (space, key_x, key_y, key_z)
        return (space, key_x, key_y)

    def node_at(self, point, space):
        """The node at this point in this space, within the tolerance, or a
        new one. Detail line spaces match in plan only."""
        planar = space != TRAY_SPACE
        offsets_z = (0,) if planar else (-1, 0, 1)
        nearest = None
        nearest_distance = self.tolerance
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in offsets_z:
                    bucket = self._bucket(point, space, (dx, dy, dz))
                    for node in self.buckets.get(bucket, ()):
                        other = self.points[node]
                        gap = (plan_distance(point, other) if planar
                               else distance3(point, other))
                        if gap <= nearest_distance:
                            nearest = node
                            nearest_distance = gap
        if nearest is not None:
            return nearest
        node = self._new_node(point, space)
        self.buckets.setdefault(self._bucket(point, space), []).append(node)
        return node

    def _new_node(self, point, space):
        node = len(self.points)
        self.points[node] = point
        self.spaces[node] = space
        return node

    def add_edge(self, node_a, node_b, length, kind, owner_id, points,
                 **extra):
        if node_a == node_b:
            return
        forward = {"from": node_a, "to": node_b, "length": length,
                   "kind": kind, "id": owner_id, "points": list(points)}
        if self.edge_tag:
            forward.update(self.edge_tag)
        forward.update(extra)
        backward = dict(forward)
        backward["from"] = node_b
        backward["to"] = node_a
        backward["points"] = list(reversed(points))
        self.graph.setdefault(node_a, []).append(forward)
        self.graph.setdefault(node_b, []).append(backward)

    # ----- segments ----------------------------------------------------------
    def add_segment(self, kind, owner_id, start, end, space,
                    half_width=0.0, band=None, element=None, loose=False):
        """A tray centre line or one straight piece of a detail line."""
        index = len(self.segments)
        node_a = self.node_at(start, space)
        node_b = self.node_at(end, space)
        segment = {
            "kind": kind, "id": owner_id, "a": start, "b": end,
            "space": space, "half_width": half_width, "band": band,
            "element": element, "stations": [(0.0, node_a), (1.0, node_b)],
        }
        if loose:
            # a detail line of any style: maybe not drawn as a cable route,
            # so it costs like a branch when the route is chosen
            segment["loose"] = True
        self.segments.append(segment)
        pad = half_width + self.tolerance
        for cell in self._plan_cells(
                (min(start[0], end[0]) - pad, min(start[1], end[1]) - pad),
                (max(start[0], end[0]) + pad, max(start[1], end[1]) + pad)):
            self.segment_cells[kind].setdefault(cell, []).append(index)
        if kind == "tray":
            self.tray_count += 1
        else:
            self.detail_count += 1
            for node in (node_a, node_b):
                cell = self._plan_cell(self.points[node])
                self.detail_end_cells.setdefault(cell, []).append(node)
        return index

    def add_conduit(self, owner_id, start, end, half_width=0.0,
                    element=None):
        """A conduit to the final equipment: part of the network, but only
        for the equipment at its end (never a branch / shaft for others)."""
        index = self.add_segment("tray", owner_id, start, end, TRAY_SPACE,
                                 half_width=half_width, element=element)
        segment = self.segments[index]
        segment["conduit"] = True
        self.conduit_count += 1
        for _, node in segment["stations"][:2]:
            self.conduit_ends.append((node, self.points[node]))
        return index

    def link_conduits_to_trays(self, reach_mm):
        """Each conduit end near a cable tray (not the busbar) joins it at
        the tray point nearest the end."""
        reach = feet(reach_mm)
        made = 0
        for node, point in self.conduit_ends:
            best = None
            for tray_index in self.segments_near(point, reach, "tray"):
                tray = self.segments[tray_index]
                if tray.get("conduit") or tray.get("busbar"):
                    continue
                t = parameter_on(tray["a"], tray["b"], point)
                tray_point = lerp(tray["a"], tray["b"], t)
                gap = distance3(point, tray_point)
                if gap <= reach and (best is None or gap < best[0]):
                    best = (gap, tray_index, t)
            if best is None:
                continue
            tray_node = self.station(best[1], best[2])
            tray_point = self.points[tray_node]
            self.add_edge(node, tray_node, best[0], "tray", -1,
                          [point, tray_point], conduit=True)
            made += 1
        self.conduit_links = made
        return made

    def _plan_cell(self, point):
        return (int(math.floor(point[0] / self.cell)),
                int(math.floor(point[1] / self.cell)))

    def _plan_cells(self, low, high):
        first = self._plan_cell(low)
        last = self._plan_cell(high)
        return [(cx, cy) for cx in range(first[0], last[0] + 1)
                for cy in range(first[1], last[1] + 1)]

    def segments_near(self, point, radius, kind):
        found = set()
        for cell in self._plan_cells((point[0] - radius, point[1] - radius),
                                     (point[0] + radius, point[1] + radius)):
            found.update(self.segment_cells[kind].get(cell, ()))
        return sorted(found)

    def detail_ends_near(self, point, radius):
        found = set()
        for cell in self._plan_cells((point[0] - radius, point[1] - radius),
                                     (point[0] + radius, point[1] + radius)):
            found.update(self.detail_end_cells.get(cell, ()))
        return sorted(found)

    @staticmethod
    def is_vertical(segment):
        a, b = segment["a"], segment["b"]
        return plan_distance(a, b) < 1e-6

    @staticmethod
    def plan_parameter(segment, point, target_z=None):
        """Where along the segment is nearest this point in plan (0..1).
        A vertical riser has no plan length: use the target height."""
        a, b = segment["a"], segment["b"]
        dx, dy = b[0] - a[0], b[1] - a[1]
        squared = dx * dx + dy * dy
        if squared < 1e-12:
            dz = b[2] - a[2]
            if abs(dz) < 1e-9 or target_z is None:
                return 0.0
            t = (target_z - a[2]) / dz
        else:
            t = ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / squared
        return max(0.0, min(1.0, t))

    def station(self, index, t):
        """The node at parameter t on a segment, made if needed."""
        segment = self.segments[index]
        t = max(0.0, min(1.0, t))
        point = lerp(segment["a"], segment["b"], t)
        planar = segment["space"] != TRAY_SPACE
        for _, node in segment["stations"]:
            other = self.points[node]
            gap = (plan_distance(point, other) if planar
                   else distance3(point, other))
            if gap <= self.tolerance:
                return node
        node = self.node_at(point, segment["space"])
        segment["stations"].append((t, node))
        return node

    # ----- fittings ----------------------------------------------------------
    def add_fitting(self, fitting_id, connector_points, corner):
        """An elbow / tee / cross joins its connectors through its corner
        point, the way a tray run is measured centre line to centre line."""
        if len(connector_points) < 2:
            return
        if corner is None:
            corner = tuple(
                sum(point[axis] for point in connector_points)
                / len(connector_points) for axis in range(3))
        hub = self._new_node(corner, TRAY_SPACE)
        for point in connector_points:
            node = self.node_at(point, TRAY_SPACE)
            self.add_edge(node, hub, distance3(point, corner), "fitting",
                          fitting_id, [point, corner])
        self.fitting_count += 1

    # ----- detail lines meet trays and each other ------------------------------
    def join_detail_lines(self):
        """A detail line end touching a tray (in plan, on that level) joins
        the tray at that point; one touching the middle of another detail
        line joins it there."""
        detail_indices = [index for index, segment in enumerate(self.segments)
                          if segment["kind"] == "detail"]
        for index in detail_indices:
            segment = self.segments[index]
            for _, node in list(segment["stations"][:2]):
                point = self.points[node]
                # --- onto a tray ---
                best = None
                for tray_index in self.segments_near(point, feet(1500.0),
                                                     "tray"):
                    tray = self.segments[tray_index]
                    if (self.is_vertical(tray) or tray.get("busbar")
                            or tray.get("conduit")):
                        continue
                    t = self.plan_parameter(tray, point)
                    tray_point = lerp(tray["a"], tray["b"], t)
                    if not in_band(tray_point[2], segment["band"]):
                        continue
                    gap = plan_distance(point, tray_point)
                    if gap > tray["half_width"] + self.tolerance:
                        continue
                    if best is None or gap < best[0]:
                        best = (gap, tray_index, t, tray_point)
                if best is not None:
                    gap, tray_index, t, tray_point = best
                    tray_node = self.station(tray_index, t)
                    self.add_edge(node, tray_node, gap, "link", -1,
                                  [point, (point[0], point[1], tray_point[2]),
                                   self.points[tray_node]])
                    self.link_count += 1
                # --- onto the middle of another detail line ---
                for other_index in self.segments_near(point, self.tolerance,
                                                      "detail"):
                    if other_index == index:
                        continue
                    other = self.segments[other_index]
                    if other["space"] != segment["space"]:
                        continue
                    t = self.plan_parameter(other, point)
                    if t <= 0.0 or t >= 1.0:
                        continue
                    if plan_distance(point, lerp(other["a"], other["b"], t)) \
                            <= self.tolerance:
                        self.station(other_index, t)

    # ----- equipment -----------------------------------------------------------
    def attach_equipment(self, point, box, band, level_space, branch_max_mm,
                         detail_reach_mm, prefer=None):
        """Join one panel / piece of equipment to the network.

        1. A detail line drawn to the equipment wins: the route follows it.
        2. Otherwise the cable leaves the nearest tray on the equipment's
           level at the point nearest the equipment and runs straight to it
           (the branch), then drops / rises to the connector.
        3. No tray on that level, or the branch is longer than the limit:
           the nearest tray anywhere is used and the route is flagged.

        prefer: a test for the trays to leave from when one passing it is on
        the equipment's level within the branch limit (a busbar feeder
        starts on the busbar).

        Returns (equipment node, 'detail' / 'tray' / 'estimate' / None)."""
        node = self._new_node(point, "E")
        self.equipment_nodes.add(node)
        detail_reach = feet(detail_reach_mm)

        # --- 1. detail line drawn to this equipment ---
        box_radius = plan_distance(box[0], box[1]) if box is not None else 0.0
        found_detail = False
        for end_node in self.detail_ends_near(point,
                                              detail_reach + box_radius):
            space = self.spaces[end_node]
            if level_space is not None and space != level_space:
                continue
            if level_space is None and not in_band(
                    point[2], self._space_band(space)):
                continue
            end_point = self.points[end_node]
            gap = plan_gap_to_box(end_point, box)
            if gap > detail_reach:
                continue
            self.add_edge(node, end_node, gap, "drop", -1,
                          [point, (end_point[0], end_point[1], point[2]),
                           end_point],
                          attach="detail", plan=gap, vertical=0.0)
            found_detail = True
        # --- 1b. an LV conduit ending at this equipment ---
        found_conduit = False
        candidates = []
        for end_node, end_point in self.conduit_ends:
            if box is not None:
                gap = plan_gap_to_box(end_point, box)
            else:
                gap = plan_distance(end_point, point)
            vertical = abs(end_point[2] - point[2])
            if gap > feet(CONDUIT_REACH_MM) or \
                    vertical > feet(CONDUIT_HEIGHT_MM):
                continue
            candidates.append((gap + vertical, end_node, end_point, gap,
                               vertical))
        # the conduit end AT the equipment (not the far end of the conduit)
        candidates.sort(key=lambda item: item[0])
        for _, end_node, end_point, gap, vertical in candidates[:1]:
            self.add_edge(node, end_node, gap + vertical, "drop", -1,
                          [point, (point[0], point[1], end_point[2]),
                           end_point],
                          attach="conduit", plan=gap, vertical=vertical)
            found_conduit = True
        if found_conduit:
            # only used when the cable comes from another level; on the
            # same level the normal tray branch below is used
            self.conduit_fed.add(node)
        # --- 2. branch from the nearest tray on this level ---
        # (with a detail line found, this is only a backup with a heavy
        # weight: it is used only if that detail line reaches no tray)
        # Vertical riser trays are for going between levels, never for a
        # branch: they always reach the equipment's height, so they would
        # otherwise win every time and pull every route to the riser.
        options = None
        if prefer is not None:
            preferred = self._tray_options(point, band,
                                           self.branch_from_vertical, prefer)
            if preferred and min(option[1] for option in preferred) \
                    <= feet(branch_max_mm):
                options = preferred
        if options is None:
            options = self._tray_options(point, band,
                                         self.branch_from_vertical)
        attach = "tray"
        limit = feet(branch_max_mm)
        if options and min(option[1] for option in options) > limit:
            # The trays on this level are all far away. Never draw a long
            # straight line to them: look for a closer way in first.
            options = self._near_options(point, band, limit, options)
        if not options:
            # No tray on this level: the trays transfer on another level
            # (usually the one below). Follow that tray to the point nearest
            # the equipment, run under the slab to it, then rise / drop.
            options = self._transfer_options(point, band)
            attach = "transfer"
        if options and options[0] == "transfer":
            options = options[1]
            attach = "transfer"
        transfer = bool(options) and attach == "transfer"
        if not options:
            options = self._tray_options(point, None, True)
            attach = "estimate"
        joined = ("detail" if found_detail
                  else "conduit" if found_conduit else None)
        if not options:
            return node, joined
        nearest = min(option[1] for option in options)
        if nearest > limit:
            attach = "estimate"
        if found_detail:
            attach = "backup"
        if transfer:
            # nearest by plan + vertical, so the nearest level wins
            reach = min(option[0] for option in options) \
                + feet(BRANCH_SLACK_MM)
            options = [option for option in options if option[0] <= reach]
        else:
            reach = nearest + feet(BRANCH_SLACK_MM)
            options = [option for option in options if option[1] <= reach]
            if attach == "tray":
                every = self._tray_options(point, band,
                                           self.branch_from_vertical,
                                           radii=(branch_max_mm,))
                # Trays in layers at different heights: a branch from the
                # nearest tray of each layer too (within the limit), so the
                # cable can leave the layer it came along on instead of
                # riding to where the layers join and coming back.
                options.sort(key=lambda item: item[0])
                options = options[:6]
                heights = [option[4][2] for option in options]
                for option in sorted(every, key=lambda item: item[1]):
                    if option[1] > limit:
                        break
                    if all(abs(option[4][2] - height) > feet(TIER_LAYER_MM)
                           for height in heights):
                        options.append(option)
                        heights.append(option[4][2])
        options.sort(key=lambda item: item[0])
        for _, plan, tray_index, t, tray_point in options[:6 + 4]:
            self._drop_to_tray(node, point, tray_index, t, tray_point, plan,
                               attach, band)
        return node, (joined or attach)

    def _tray_options(self, point, band, allow_vertical, only=None,
                      radii=(5000.0, 20000.0, 60000.0, None)):
        """(branch + drop, plan branch, tray, t, tray point) for the trays
        nearest this point, widening the search until some turn up.
        only: a test the tray must pass (e.g. busbar only)."""
        for radius_mm in radii:
            if radius_mm is None:
                indices = [index for index, segment in enumerate(self.segments)
                           if segment["kind"] == "tray"]
            else:
                indices = self.segments_near(point, feet(radius_mm), "tray")
            options = []
            for tray_index in indices:
                tray = self.segments[tray_index]
                if tray.get("conduit"):
                    continue        # a conduit serves only its equipment
                if only is not None and not only(tray):
                    continue
                if (not allow_vertical and not tray.get("busbar")
                        and self.is_vertical(tray)):
                    continue
                t = self.plan_parameter(tray, point, point[2])
                tray_point = lerp(tray["a"], tray["b"], t)
                if band is not None and not in_band(tray_point[2], band) \
                        and not ceiling_tray(tray_point, point):
                    continue
                plan = branch_length(tray, tray_point, point)[0]
                options.append((plan + abs(tray_point[2] - point[2]), plan,
                                tray_index, t, tray_point))
            if options:
                return options
        return []

    def _near_options(self, point, band, limit, far_options):
        """The trays on the equipment's own level are all further than the
        branch limit. In order:
        1. a riser tray passing the equipment on its level, within the limit;
        2. a tray on another level (above / below) within the limit in plan:
           the cable follows it and rises / drops to the equipment;
        3. otherwise the nearest tray of any level (plan + height), so the
           straight estimate is as short as it can be (flagged CHECK).
        Returns options, or ("transfer", options) for 2."""
        reach = limit + feet(BRANCH_SLACK_MM)
        risers = [option for option in self._tray_options(point, band, True)
                  if option[1] <= limit]
        if risers:
            return risers
        other = []
        for tray_index in self.segments_near(point, reach, "tray"):
            tray = self.segments[tray_index]
            if self.is_vertical(tray) or tray.get("conduit"):
                continue
            t = self.plan_parameter(tray, point, point[2])
            tray_point = lerp(tray["a"], tray["b"], t)
            if band is not None and in_band(tray_point[2], band):
                continue
            plan = branch_length(tray, tray_point, point)[0]
            if plan > limit:
                continue
            other.append((plan + abs(tray_point[2] - point[2]), plan,
                          tray_index, t, tray_point))
        if other:
            other.sort(key=lambda item: item[0])
            return ("transfer", other)
        anywhere = self._tray_options(point, None, True)
        best_far = min(option[0] for option in far_options)
        closer = [option for option in anywhere if option[0] < best_far]
        if closer:
            closer.sort(key=lambda item: item[0])
            return closer
        return far_options

    def _transfer_options(self, point, band):
        """Trays on other levels near the equipment, any level, scored by
        plan branch + vertical distance (the nearest level wins)."""
        for radius_mm in (20000.0, 60000.0, None):
            if radius_mm is None:
                indices = [index for index, segment in enumerate(self.segments)
                           if segment["kind"] == "tray"]
            else:
                indices = self.segments_near(point, feet(radius_mm), "tray")
            options = []
            for tray_index in indices:
                tray = self.segments[tray_index]
                if self.is_vertical(tray) or tray.get("conduit"):
                    continue
                t = self.plan_parameter(tray, point, point[2])
                tray_point = lerp(tray["a"], tray["b"], t)
                if band is not None and in_band(tray_point[2], band):
                    continue
                plan = branch_length(tray, tray_point, point)[0]
                options.append((plan + abs(tray_point[2] - point[2]), plan,
                                tray_index, t, tray_point))
            if options:
                # A tray just above the equipment (the ceiling of its own
                # level, even if past the next level's height) feeds it
                # from the top, ahead of a tray on the level below: every
                # board on a level is then entered the same way.
                above = [option for option in options
                         if 0.0 < option[4][2] - point[2]
                         <= feet(TOP_ENTRY_MM)]
                if above:
                    options = above
                options.sort(key=lambda item: item[0])
                return options
        return []

    # ----- shafts: where the trays go from one level to the next ---------------
    def add_shaft(self, shaft_id, box, bands, reach_mm, z_range=None,
                  modelled=False, penalty=None):
        """Join the trays of every level at a shaft.

        On each level the tray point nearest the shaft (within its footprint
        plus the reach) is found; consecutive levels are joined by a riser
        whose length is the level difference plus any plan offset."""
        (low_x, low_y), (high_x, high_y) = box
        centre = ((low_x + high_x) / 2.0, (low_y + high_y) / 2.0, 0.0)
        reach = feet(reach_mm)
        radius = plan_distance(box[0], box[1]) / 2.0 + reach
        busbar_shaft = bool(self.edge_tag and self.edge_tag.get("busbar"))
        stops = []
        for band in sorted(bands, key=lambda item: item[0]):
            if z_range is not None and (band[1] < z_range[0]
                                        or band[0] > z_range[1]):
                continue        # a riser tray only serves the levels it spans
            best = None
            for tray_index in self.segments_near(centre, radius, "tray"):
                tray = self.segments[tray_index]
                if self.is_vertical(tray) or tray.get("conduit"):
                    continue
                if bool(tray.get("busbar")) != busbar_shaft:
                    continue    # a busbar riser joins busbars, a cable
                                # riser joins cable trays
                t = self.plan_parameter(tray, centre)
                tray_point = lerp(tray["a"], tray["b"], t)
                if not in_band(tray_point[2], band):
                    continue
                if plan_gap_to_box(tray_point, box) > reach:
                    continue
                gap = plan_distance(tray_point, centre)
                if best is None or gap < best[0]:
                    best = (gap, tray_index, t)
            if best is not None:
                stops.append(self.station(best[1], best[2]))
        joined = 0
        for lower, upper in zip(stops, stops[1:]):
            if lower == upper:
                continue
            first, second = self.points[lower], self.points[upper]
            length = abs(second[2] - first[2]) + plan_distance(first, second)
            # A shaft known only from a room name or opening is used only
            # where no modelled riser tray does the job.
            self.add_edge(lower, upper, length, "riser", shaft_id,
                          [first, (first[0], first[1], second[2]), second],
                          weight=length if modelled
                          else length * SHAFT_WEIGHT + SHAFT_PENALTY,
                          level_penalty=penalty or 0.0)
            joined += 1
        if joined:
            self.shaft_count += 1
        return joined

    def _drop_to_tray(self, node, point, tray_index, t, tray_point, plan,
                      attach, band=None):
        tray_node = self.station(tray_index, t)
        tray_point = self.points[tray_node]
        plan, corner = branch_length(self.segments[tray_index], tray_point,
                                     point)
        vertical = abs(tray_point[2] - point[2])
        cross_level = (band is not None
                       and not in_band(tray_point[2], band)
                       and not ceiling_tray(tray_point, point))
        self.add_edge(node, tray_node, plan + vertical, "drop", -1,
                      [point, (point[0], point[1], tray_point[2]), corner,
                       tray_point],
                      attach=attach, plan=plan, vertical=vertical,
                      cross_level=cross_level,
                      weight=(plan * BRANCH_WEIGHT
                              if getattr(self, "is_busbar", False)
                              or self.segments[tray_index].get("busbar")
                              else branch_cost(plan))
                      + vertical * (BRANCH_WEIGHT if cross_level else 1.0)
                      + (BACKUP_WEIGHT if attach == "backup" else 0.0))

    def _space_band(self, space):
        for segment in self.segments:
            if segment["space"] == space:
                return segment["band"]
        return None

    # ----- busbar to cable tray ---------------------------------------------------
    def link_busbar_to_trays(self, reach_mm):
        """Tap-off points: where a cable tray comes within reach of the
        busbar, a feeder can leave the busbar there and go on along the
        tray. Joined at the closest approach of each busbar / tray pair and
        at the ends of either one, square (plan run + vertical). A busbar
        riser also feeds the trays of each level it passes, and the end of
        a busbar the trays around it, up to BUSBAR_FLOOR_TAP_MM away in
        plan on the same floor: on a floor the busbar does not reach, the
        feeder goes on along the cable trays from there."""
        reach = feet(reach_mm)
        floor_reach = feet(max(reach_mm, BUSBAR_FLOOR_TAP_MM))
        busbars = [index for index, segment in enumerate(self.segments)
                   if segment["kind"] == "tray" and segment.get("busbar")]
        # where a busbar ends (no other busbar piece or fitting there)
        ends = {}
        for index in busbars:
            # the first two stations are the run's two ends
            for _, node in self.segments[index]["stations"][:2]:
                ends[node] = ends.get(node, 0) + 1
        open_ends = set(node for node, count in ends.items()
                        if count == 1 and not self.graph.get(node))
        made = 0
        for bus_index in busbars:
            bus = self.segments[bus_index]
            # a busbar riser feeds the cable trays of every level it passes,
            # and the end of a busbar the trays around it
            riser = self.is_vertical(bus)
            bus_open = [end for end, (_, node) in
                        zip((0.0, 1.0), bus["stations"][:2])
                        if node in open_ends]
            far = floor_reach if riser or bus_open else reach
            middle = lerp(bus["a"], bus["b"], 0.5)
            radius = plan_distance(bus["a"], bus["b"]) / 2.0 + far
            for tray_index in self.segments_near(middle, radius, "tray"):
                tray = self.segments[tray_index]
                if tray.get("busbar") or tray.get("conduit"):
                    continue
                pairs = [closest_on_segments(bus["a"], bus["b"],
                                             tray["a"], tray["b"])]
                for end in (tray["a"], tray["b"]):
                    pairs.append((parameter_on(bus["a"], bus["b"], end),
                                  parameter_on(tray["a"], tray["b"], end)))
                for end in (bus["a"], bus["b"]):
                    pairs.append((parameter_on(bus["a"], bus["b"], end),
                                  parameter_on(tray["a"], tray["b"], end)))
                joined = set()
                for number, (t_bus, t_tray) in enumerate(pairs):
                    p_bus = lerp(bus["a"], bus["b"], t_bus)
                    p_tray = lerp(tray["a"], tray["b"], t_tray)
                    plan = plan_distance(p_bus, p_tray)
                    vertical = abs(p_bus[2] - p_tray[2])
                    if ((riser and number == 0
                         and not self.is_vertical(tray))
                            or (number >= 3 and (number - 3.0) in bus_open)):
                        # riser to a tray of a level it passes, or the end
                        # of a busbar to a tray around it: the tray further
                        # off in plan, but on the same floor (a tap-off
                        # never feeds another floor - the cable riser does)
                        if plan > floor_reach or vertical > reach:
                            continue
                    elif plan + vertical > reach:
                        continue
                    bus_node = self.station(bus_index, t_bus)
                    tray_node = self.station(tray_index, t_tray)
                    if (bus_node, tray_node) in joined:
                        continue
                    joined.add((bus_node, tray_node))
                    first = self.points[bus_node]
                    second = self.points[tray_node]
                    length = (plan_distance(first, second)
                              + abs(first[2] - second[2]))
                    self.add_edge(bus_node, tray_node, length, "tap", -1,
                                  [first, (first[0], first[1], second[2]),
                                   second],
                                  weight=length * BRANCH_WEIGHT)
                    made += 1
        self.tap_count = made
        return made

    def weight_cable_after_busbar(self, factor):
        """Make the cable trays dearer than the busbar, so a feeder stays
        on the busbar as far as it goes."""
        for edges in self.graph.values():
            for edge in edges:
                if edge.get("busbar") or edge["kind"] in ("drop", "tap"):
                    continue
                edge["weight"] = edge.get("weight", edge["length"]) * factor

    # ----- finishing -----------------------------------------------------------
    def finalize(self):
        """Edges between consecutive stations of every segment."""
        for segment in self.segments:
            stations = sorted(set(segment["stations"]),
                              key=lambda item: item[0])
            previous = None
            for _, node in stations:
                if previous is not None and previous != node:
                    first = self.points[previous]
                    second = self.points[node]
                    kind = segment["kind"]
                    if kind == "tray":
                        length = distance3(first, second)
                        if self.is_vertical(segment):
                            kind = "riser"      # a modelled vertical tray
                    else:
                        length = plan_distance(first, second)
                    if segment.get("busbar"):
                        self.add_edge(previous, node, length, kind,
                                      segment["id"], [first, second],
                                      busbar=True)
                    elif segment.get("conduit"):
                        self.add_edge(previous, node, length, kind,
                                      segment["id"], [first, second],
                                      conduit=True)
                    elif segment.get("loose"):
                        self.add_edge(previous, node, length, kind,
                                      segment["id"], [first, second],
                                      weight=length * BRANCH_WEIGHT)
                    elif (kind == "riser" and self.service_risers
                          and not segment.get("riser_service")):
                        # another vertical tray: only where the riser
                        # trays (by Service Type) do not go
                        self.add_edge(previous, node, length, kind,
                                      segment["id"], [first, second],
                                      level_penalty=feet(
                                          OTHER_RISER_PENALTY_MM))
                    else:
                        self.add_edge(previous, node, length, kind,
                                      segment["id"], [first, second])
                previous = node
        self.finalized = True

    def busbar_nodes(self):
        """The nodes on the busbar (an end of a busbar edge)."""
        return set(node for node, edges in self.graph.items()
                   if any(edge.get("busbar") for edge in edges))

    def components(self, busbar_only=False):
        """{node: group number}, group count. busbar_only: groups joined by
        the busbar alone (its nodes only)."""
        component = {}
        count = 0
        allowed = self.busbar_nodes() if busbar_only else None
        for start in self.points:
            if start in component or start in self.equipment_nodes:
                continue
            if allowed is not None and start not in allowed:
                continue
            component[start] = count
            pending = [start]
            while pending:
                node = pending.pop()
                for edge in self.graph.get(node, ()):
                    if busbar_only and not edge.get("busbar"):
                        continue
                    target = edge["to"]
                    if target in component or target in self.equipment_nodes:
                        continue
                    component[target] = count
                    pending.append(target)
            count += 1
        return component, count

    def join_open_ends(self, max_gap_mm):
        """Before finalize: each open end of a cable tray run (or of a
        fitting) joins the nearest other tray it touches or nearly touches -
        at that tray's end OR anywhere along its side (a tray butted
        against another without a tee). Gap = distance, counted as tray.
        Only within the other tray's half width plus max_gap_mm."""
        ends = {}
        for index, segment in enumerate(self.segments):
            if segment["kind"] != "tray" or segment.get("busbar") \
                    or segment.get("conduit"):
                continue
            for _, node in segment["stations"][:2]:
                ends.setdefault(node, []).append(index)
        fitting_nodes = {}
        for node, edges in self.graph.items():
            fitting_nodes[node] = sum(1 for edge in edges
                                      if edge["kind"] == "fitting")
        gap_max = feet(max(max_gap_mm, 0.0))
        made = 0
        for node in list(ends.keys()) + [
                node for node, count in fitting_nodes.items()
                if count == 1 and node not in ends
                and self.spaces.get(node) == TRAY_SPACE]:
            own = ends.get(node, [])
            if len(own) + fitting_nodes.get(node, 0) != 1:
                continue            # joined already (or a fitting hub)
            point = self.points[node]
            best = None
            for index in self.segments_near(point, feet(1500.0), "tray"):
                if index in own:
                    continue
                other = self.segments[index]
                if other.get("busbar") or other.get("conduit"):
                    continue
                t = parameter_on(other["a"], other["b"], point)
                spot = lerp(other["a"], other["b"], t)
                gap = distance3(point, spot)
                if gap > other.get("half_width", 0.0) + gap_max:
                    continue
                if best is None or gap < best[0]:
                    best = (gap, index, t)
            if best is None:
                continue
            target = self.station(best[1], best[2])
            if target == node:
                continue
            if any(edge["to"] == target for edge in self.graph.get(node, ())):
                continue
            self.add_edge(node, target, best[0], "gap", -1,
                          [point, self.points[target]])
            made += 1
        self.end_joins = made
        return made

    def link_crossings(self, max_rise_mm):
        """Before finalize: where two cable trays cross (or pass) one above
        the other - two layers of trays - the cable drops straight from one
        to the other there (up to max_rise_mm apart, counted as tray).
        Without this a route keeps to its layer as far as a fitting that
        joins them, which can be at the far end of the building."""
        rise_max = feet(max(max_rise_mm, 0.0))
        slack = feet(TIER_PLAN_MM)
        # two trays on the same level are joined where they cross at any
        # height difference: the cable drops from one to the other there
        level_bands = [tuple(level)
                       for level in (getattr(self, "level_bands", None) or ())]

        def usable(segment):
            return (segment["kind"] == "tray" and not segment.get("busbar")
                    and not segment.get("conduit")
                    and not self.is_vertical(segment))

        def flat(point):
            return (point[0], point[1], 0.0)

        done = set()
        made = 0
        for index, tray in enumerate(self.segments):
            if not usable(tray):
                continue
            middle = lerp(tray["a"], tray["b"], 0.5)
            radius = plan_distance(tray["a"], tray["b"]) / 2.0 + feet(1000.0)
            for other_index in self.segments_near(middle, radius, "tray"):
                pair = (min(index, other_index), max(index, other_index))
                if other_index == index or pair in done:
                    continue
                done.add(pair)
                other = self.segments[other_index]
                if not usable(other):
                    continue
                s, t = closest_on_segments(flat(tray["a"]), flat(tray["b"]),
                                           flat(other["a"]), flat(other["b"]))
                p = lerp(tray["a"], tray["b"], s)
                q = lerp(other["a"], other["b"], t)
                plan = plan_distance(p, q)
                if plan > (tray.get("half_width", 0.0)
                           + other.get("half_width", 0.0) + slack):
                    continue
                rise = abs(p[2] - q[2])
                if rise > rise_max and not any(
                        in_band(p[2], level) and in_band(q[2], level)
                        for level in level_bands):
                    continue        # far apart, and not on the same level
                first = self.station(index, s)
                second = self.station(other_index, t)
                if first == second or any(
                        edge["to"] == second
                        for edge in self.graph.get(first, ())):
                    continue
                a, b = self.points[first], self.points[second]
                self.add_edge(first, second,
                              plan_distance(a, b) + abs(a[2] - b[2]), "tray",
                              -1, [a, (a[0], a[1], b[2]), b], crossing=True)
                made += 1
        self.crossings = made
        return made

    def attach_straight(self, node, point, band, other_bands, limit_mm):
        """An imaginary vertical line from the equipment straight up / down
        to the trays of each of the other levels, at the points nearest it
        in plan (several trays, so one joined to the rest is among them:
        the nearest may be a loose piece). Searched within STRAIGHT_FAR_MM
        (or limit_mm if more), then anywhere."""
        made = 0
        found = {}          # radius -> [(plan, tray, t, tray height)]

        def candidates(radius_mm):
            if radius_mm in found:
                return found[radius_mm]
            if radius_mm is None:
                indices = [index for index, segment in enumerate(self.segments)
                           if segment["kind"] == "tray"]
            else:
                indices = self.segments_near(point, feet(radius_mm), "tray")
            result = []
            for tray_index in indices:
                tray = self.segments[tray_index]
                if (self.is_vertical(tray) or tray.get("conduit")
                        or tray.get("busbar")):
                    continue
                t = self.plan_parameter(tray, point, point[2])
                tray_point = lerp(tray["a"], tray["b"], t)
                if band is not None and in_band(tray_point[2], band):
                    continue
                if ceiling_tray(tray_point, point):
                    continue            # its own ceiling: the normal branch
                plan = branch_length(tray, tray_point, point)[0]
                if radius_mm is not None and plan > feet(radius_mm):
                    continue
                result.append((plan, tray_index, t, tray_point[2]))
            found[radius_mm] = result
            return result

        for other_band in other_bands:
            if band is not None and tuple(other_band) == tuple(band):
                continue
            options = []
            for radius_mm in (max(limit_mm, STRAIGHT_FAR_MM), None):
                options = [(plan, tray_index, t) for plan, tray_index, t, z
                           in candidates(radius_mm) if in_band(z, other_band)]
                if options:
                    break
            options.sort()
            for plan, tray_index, t in options[:STRAIGHT_OPTIONS]:
                tray_node = self.station(tray_index, t)
                tray_point = self.points[tray_node]
                plan, corner = branch_length(self.segments[tray_index],
                                             tray_point, point)
                vertical = abs(tray_point[2] - point[2])
                self.add_edge(node, tray_node, plan + vertical, "drop", -1,
                              [point, (point[0], point[1], tray_point[2]),
                               corner, tray_point],
                              attach="straight", plan=plan, vertical=vertical,
                              cross_level=True,
                              weight=branch_cost(plan) + vertical)
                made += 1
        return made

    def open_end_direction(self, node):
        """Pointing out of an open end of a run (a node with one edge), or
        None where the node is not an open end."""
        edges = [edge for edge in self.graph.get(node, ())
                 if edge["to"] not in self.equipment_nodes]
        if len(edges) != 1:
            return None
        start = self.points[node]
        for point in edges[0]["points"][1:]:
            if distance3(start, point) > 1e-6:
                return tuple(start[axis] - point[axis] for axis in range(3))
        return None

    def bridge_gaps(self, max_gap_mm, busbar_only=False, facing=False):
        """Close small modelling gaps between tray runs (real length, no
        weighting). Bigger gaps are for a detail line to close.
        busbar_only: gaps in the busbar only (busbar end to busbar).
        facing: only from an open end of a run to what lies ahead of it
        (a left-out piece or fitting), never sideways across to a run
        alongside (two busbars side by side)."""
        component, count = self.components(busbar_only)
        if not busbar_only:
            self.component_count = count
        if count <= 1 or max_gap_mm <= 0.0:
            return
        directions = {}

        def faces(node, other):
            if node not in directions:
                directions[node] = self.open_end_direction(node)
            outward = directions[node]
            if outward is None:
                return False
            a, b = self.points[node], self.points[other]
            ahead = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            size = (math.sqrt(sum(value * value for value in ahead))
                    * math.sqrt(sum(value * value for value in outward)))
            if size < 1e-12:
                return True
            return sum(ahead[axis] * outward[axis]
                       for axis in range(3)) / size >= 0.5
        max_gap = feet(max_gap_mm)
        size = max(max_gap, feet(300.0))
        buckets = {}
        tray_nodes = [node for node, space in self.spaces.items()
                      if space == TRAY_SPACE and node in component]

        def key_of(point):
            return (int(math.floor(point[0] / size)),
                    int(math.floor(point[1] / size)),
                    int(math.floor(point[2] / size)))

        for node in tray_nodes:
            buckets.setdefault(key_of(self.points[node]), []).append(node)
        added = set()
        for node in tray_nodes:
            point = self.points[node]
            home = key_of(point)
            best = None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for other in buckets.get(
                                (home[0] + dx, home[1] + dy, home[2] + dz),
                                ()):
                            if component[other] == component[node]:
                                continue
                            gap = distance3(point, self.points[other])
                            if gap > max_gap or (best is not None
                                                 and gap >= best[0]):
                                continue
                            if facing and not (faces(node, other)
                                               or faces(other, node)):
                                continue
                            best = (gap, other)
            if best is None:
                continue
            gap, other = best
            key = (min(node, other), max(node, other))
            if key in added:
                continue
            added.add(key)
            self.add_edge(node, other, gap, "gap", -1,
                          [point, self.points[other]])
            self.gap_edges += 1
            self.gap_length += gap
        _, self.component_count = self.components()

    # ----- shortest paths ------------------------------------------------------
    @staticmethod
    def rise_direction(edge):
        """+1 / -1 for a cable riser (shaft or riser tray) going up / down,
        0 for anything else. Busbar risers are left out: a feeder may come
        down from a tap-off on the busbar."""
        if edge["kind"] != "riser" or edge.get("busbar"):
            return 0
        points = edge["points"]
        dz = points[-1][2] - points[0][2]
        if abs(dz) < feet(RISE_MIN_MM):
            return 0
        return 1 if dz > 0 else -1

    def skip_edge(self, edge, mode):
        """mode "plain" (source and destination on the same level): the
        trays as always - no LV conduits, no riser preference.
        mode "level" (another level): the riser trays by Service Type are
        preferred, and equipment fed by an LV conduit is entered only
        through it.
        mode "straight" (levels set as close together): straight up / down
        from the equipment (the imaginary vertical line), no riser trays or
        shafts; those vertical lines are used in this mode only."""
        if edge.get("attach") == "straight":
            return mode not in ("straight", "straight_any")
        if mode in ("straight", "straight_any") and edge["kind"] == "riser" \
                and not edge.get("busbar") and not edge.get("conduit"):
            return True         # an LV conduit going up is still used
        if not self.conduit_count:
            return False
        if mode in ("level", "straight"):
            if edge.get("attach") == "conduit":
                # only equipment on a conduit level is fed by a conduit
                return (edge["to"] not in self.conduit_fed
                        and edge["from"] not in self.conduit_fed)
            return (edge["kind"] == "drop" and edge["to"] in self.conduit_fed
                    and edge.get("attach") not in ("conduit", "detail"))
        return bool(edge.get("conduit")) or edge.get("attach") == "conduit"

    def leaves_level(self, edge, band):
        """True for a piece of the network beyond this level's heights (a
        riser, a tray of another level, a drop to such a tray): a cable
        between two pieces of equipment on the same level stays on that
        level's trays. A short step in the level's own trays, and its
        ceiling trays, are kept. Busbar and LV conduit are left alone."""
        if band is None or edge.get("busbar") or edge.get("conduit") \
                or edge["kind"] in ("detail", "link", "tap"):
            return False
        low = band[0]           # below the floor: the level below's trays
        high = band[1] + feet(SAME_LEVEL_SLACK_MM)  # its ceiling trays
        if edge["kind"] == "drop":
            # only the tray end counts (the equipment is on the level)
            ends = [node for node in (edge["from"], edge["to"])
                    if node not in self.equipment_nodes]
            heights = [self.points[node][2] for node in ends]
        else:
            heights = [point[2] for point in edge["points"]]
        return any(height < low or height > high for height in heights)

    def shortest_from(self, source, one_way=True, mode="plain", band=None):
        """Dijkstra on real lengths. Other equipment is never passed through.

        one_way: once the cable has gone up (or down) a shaft it never comes
        back the other way, so it is not taken up one shaft and down another
        - it takes the shaft that goes straight to the destination's level,
        and every metre is counted once."""
        if mode != "plain":
            band = None         # the level band only keeps same-level routes
        if not one_way:
            return self._shortest_free(source, mode, band)
        start = (source, 0)
        best = {start: 0.0}
        previous = {}           # state -> (edge, state before)
        queue = [(0.0, source, 0)]
        while queue:
            current, node, way = heapq.heappop(queue)
            if current > best.get((node, way), float("inf")) + EPSILON:
                continue
            if node != source and node in self.equipment_nodes:
                continue
            for edge in self.graph.get(node, ()):
                if self.skip_edge(edge, mode):
                    continue
                if (edge.get("attach") == "straight" and node != source
                        and edge["to"] not in self.equipment_nodes):
                    continue        # the imaginary line ends at equipment
                if band is not None and self.leaves_level(edge, band):
                    continue        # same level: never via another level
                step = self.rise_direction(edge)
                if step and way and step != way:
                    continue        # up then down again (or down then up)
                state = (edge["to"], step or way)
                cost = current + edge.get("weight", edge["length"])
                if mode == "level":
                    cost += edge.get("level_penalty", 0.0)
                if cost < best.get(state, float("inf")) - EPSILON:
                    best[state] = cost
                    previous[state] = (edge, (node, way))
                    heapq.heappush(queue, (cost, state[0], state[1]))
        distances = {}
        chosen = {}
        for (node, way), cost in best.items():
            if cost < distances.get(node, float("inf")):
                distances[node] = cost
                chosen[node] = (node, way)
        return {"distances": distances, "states": chosen,
                "state_previous": previous, "source": source,
                "one_way": True, "mode": mode, "band": band}

    def _shortest_free(self, source, mode="plain", band=None):
        distances = {source: 0.0}
        previous = {}
        queue = [(0.0, source)]
        while queue:
            current, node = heapq.heappop(queue)
            if current > distances.get(node, float("inf")) + EPSILON:
                continue
            if node != source and node in self.equipment_nodes:
                continue
            for edge in self.graph.get(node, ()):
                if self.skip_edge(edge, mode):
                    continue
                if (edge.get("attach") == "straight" and node != source
                        and edge["to"] not in self.equipment_nodes):
                    continue
                if band is not None and self.leaves_level(edge, band):
                    continue
                cost = current + edge.get("weight", edge["length"])
                if mode == "level":
                    cost += edge.get("level_penalty", 0.0)
                if cost < distances.get(edge["to"], float("inf")) - EPSILON:
                    distances[edge["to"]] = cost
                    previous[edge["to"]] = edge
                    heapq.heappush(queue, (cost, edge["to"]))
        return {"distances": distances, "previous": previous, "mode": mode,
                "band": band}

    @staticmethod
    def path_to(reach, node):
        if "state_previous" in reach:
            edges = []
            state = reach["states"].get(node)
            guard = 0
            while state is not None and state in reach["state_previous"]:
                edge, state = reach["state_previous"][state]
                edges.append(edge)
                guard += 1
                if guard > 1000000:
                    break
            edges.reverse()
            return edges
        edges = []
        cursor = node
        guard = 0
        while cursor in reach["previous"]:
            edge = reach["previous"][cursor]
            edges.append(edge)
            cursor = edge["from"]
            guard += 1
            if guard > 1000000:
                break
        edges.reverse()
        return edges


def _plain(value):
    """JSON-safe copy: tuples as lists, floats rounded, other objects
    (Revit elements, tests) as markers."""
    if value is None or isinstance(value, (bool, int, type(2 ** 64))):
        return value
    if isinstance(value, float):
        return round(value, 5)
    if isinstance(value, (str, type(u""))):
        return value
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return dict((u"{}".format(key), _plain(item))
                    for key, item in value.items())
    if callable(value):
        return u"<prefer_busbar>"
    return None


def _recorded(name, method):
    def wrapper(self, *args, **kwargs):
        if self.calls is None or self._depth:
            return method(self, *args, **kwargs)
        self._depth += 1
        try:
            result = method(self, *args, **kwargs)
        finally:
            self._depth -= 1
        kwargs = dict(kwargs)
        kwargs.pop("element", None)
        self.calls.append([name, _plain(list(args)), _plain(kwargs),
                           _plain(result)])
        return result
    wrapper.__name__ = name
    return wrapper


for _name in ("add_segment", "add_conduit", "link_conduits_to_trays",
              "join_open_ends", "link_crossings", "attach_straight",
              "add_fitting", "join_detail_lines", "attach_equipment",
              "add_shaft", "link_busbar_to_trays",
              "weight_cable_after_busbar", "finalize", "bridge_gaps"):
    setattr(RouteNetwork, _name,
            _recorded(_name, getattr(RouteNetwork, _name).__func__
                      if hasattr(getattr(RouteNetwork, _name), "__func__")
                      else getattr(RouteNetwork, _name)))

DEBUG_DUMPS = []
DEBUG_FILE = os.path.join(tempfile.gettempdir(),
                          "PanelCableRoute_Pro_debug.json")


def save_debug(network, busbar):
    """Write every network recorded in this run to DEBUG_FILE."""
    if network.calls is None:
        return
    DEBUG_DUMPS.append({"busbar": bool(busbar), "calls": network.calls})
    try:
        import json
        stream = open(DEBUG_FILE, "w")
        try:
            json.dump({"version": SCRIPT_VERSION, "networks": DEBUG_DUMPS},
                      stream, separators=(",", ":"))
        finally:
            stream.close()
        log_step(u"debug data saved: {}".format(DEBUG_FILE))
    except Exception as error:
        log_step(u"debug data not saved: {}".format(error))


def measure(network, reach, source_node, destination_node, add_drops=False):
    """Tray, detail line and drop lengths of the shortest route."""
    if destination_node not in reach["distances"] and reach.get("one_way"):
        # no way there without going up and down again: allow it
        if "free" not in reach:
            reach["free"] = network.shortest_from(
                reach["source"], False, reach.get("mode", "plain"),
                reach.get("band"))
        reach = reach["free"]
    if destination_node not in reach["distances"]:
        return None
    edges = network.path_to(reach, destination_node)
    if not edges:
        return None
    tray = riser = branch = drops = gap = detail = busbar = tap = 0.0
    busbar_run = conduit = 0.0
    legs = []           # (kind, length, z from, z to): the route leg by leg
    for edge in edges:
        kind = edge["kind"]
        edge_points = edge["points"]
        if edge.get("conduit"):
            conduit += edge["length"]
        if edge.get("busbar") and kind in ("tray", "fitting", "gap"):
            busbar += edge["length"]
            busbar_run += edge["length"]
            middle = sum(point[2] for point in edge_points) / len(edge_points)
            legs.append(("busbar", edge["length"], middle, middle))
        elif edge.get("busbar") and kind == "riser":
            busbar += edge["length"]
            legs.append(("rise", edge["length"], edge_points[0][2],
                         edge_points[-1][2]))
        elif kind == "tap":
            legs.append(("tap", edge["length"], edge_points[0][2],
                         edge_points[-1][2]))
        elif kind in ("tray", "fitting", "gap"):
            middle = sum(point[2] for point in edge_points) / len(edge_points)
            legs.append(("tray", edge["length"], middle, middle))
        elif kind == "riser":
            legs.append(("rise", edge["length"], edge_points[0][2],
                         edge_points[-1][2]))
        elif kind in ("detail", "link"):
            legs.append(("branch", edge["length"], 0.0, 0.0))
        elif kind == "drop":
            for a, b in zip(edge_points, edge_points[1:]):
                if plan_distance(a, b) < 1e-6:
                    if edge.get("cross_level") and abs(a[2] - b[2]) > 1e-6:
                        legs.append(("rise", abs(a[2] - b[2]), a[2], b[2]))
                else:
                    legs.append(("branch", plan_distance(a, b), 0.0, 0.0))
        if kind in ("tray", "fitting"):
            tray += edge["length"]
        elif kind == "gap":
            tray += edge["length"]
            gap += edge["length"]
        elif kind == "riser":
            riser += edge["length"]
        elif kind in ("detail", "link"):
            branch += edge["length"]
            detail += edge["length"]
        elif kind == "tap":
            branch += edge["length"]
            tap += edge["length"]
        elif kind == "drop":
            branch += edge.get("plan", 0.0)
            if edge.get("cross_level"):
                # a tray on another level: going up / down to it is a level
                # difference, always counted
                riser += edge.get("vertical", 0.0)
            else:
                drops += edge.get("vertical", 0.0)

    # A detail line is drawn on the floor plan: the cable still has to come
    # down from (or go up to) the tray it left. Count that vertical run.
    source_point = network.points[source_node]
    destination_point = network.points[destination_node]
    nodes = [edge["from"] for edge in edges] + [edges[-1]["to"]]
    tray_heights = [network.points[node][2] for node in nodes
                    if network.spaces.get(node) == TRAY_SPACE]
    first, last = edges[0], edges[-1]
    if tray_heights:
        if first.get("attach") == "detail":
            drops += abs(source_point[2] - tray_heights[0])
        if last.get("attach") == "detail":
            drops += abs(destination_point[2] - tray_heights[-1])
    else:
        drops += abs(source_point[2] - destination_point[2])
    if not add_drops:
        drops = 0.0

    points = []
    pieces = []         # [(group, [points])]: the parts drawn in the model
    for edge in edges:
        for point in edge["points"]:
            if not points or distance3(points[-1], point) > 1e-6:
                points.append(point)
        group = ("branch" if edge["kind"] in ("drop", "detail", "link", "tap")
                 else "riser" if edge["kind"] == "riser"
                 else "busbar" if edge.get("busbar") else "tray")
        if edge.get("cross_level"):
            # the run under the slab is drawn on the tray's level, the rise
            # through the slab is vertical
            parts = []
            edge_points = edge["points"]
            for a, b in zip(edge_points, edge_points[1:]):
                part = ("riser" if plan_distance(a, b) < 1e-6
                        and abs(a[2] - b[2]) > 1e-6 else "branch")
                if parts and parts[-1][0] == part:
                    parts[-1][1].append(b)
                else:
                    parts.append((part, [a, b]))
        else:
            parts = [(group, list(edge["points"]))]
        for part, part_points in parts:
            if pieces and pieces[-1][0] == part:
                pieces[-1][1].extend(part_points[1:])
            else:
                pieces.append((part, list(part_points)))
    # on and off the busbar: the cable before and after it, and the heights
    # where the route joins and leaves it
    on_busbar = [index for index, edge in enumerate(edges)
                 if edge.get("busbar")]
    cable_before = cable_after = 0.0
    busbar_entry = busbar_exit = None
    if on_busbar:
        cable_kinds = ("tray", "fitting", "gap", "riser", "tap")
        cable_before = sum(edge["length"] for edge in edges[:on_busbar[0]]
                           if edge["kind"] in cable_kinds)
        cable_after = sum(edge["length"] for edge in edges[on_busbar[-1] + 1:]
                          if edge["kind"] in cable_kinds)
        busbar_entry = edges[on_busbar[0]]["points"][0][2]
        busbar_exit = edges[on_busbar[-1]]["points"][-1][2]
    estimated = any(edge.get("attach") == "estimate"
                    for edge in (first, last))
    backup = any(edge.get("attach") == "backup" for edge in (first, last))
    transfers = []      # (end, equipment height above the tray it uses)
    straights = []      # (end, tray height above the equipment): the
                        # imaginary vertical line to another level
    if first.get("cross_level"):
        rise = first["points"][0][2] - first["points"][-1][2]
        if first.get("attach") == "straight":
            straights.append(("source", -rise))
        else:
            transfers.append(("source", rise))
    if last.get("cross_level") and (last is not first or len(edges) > 1):
        rise = last["points"][-1][2] - last["points"][0][2]
        if last.get("attach") == "straight":
            straights.append(("destination", -rise))
        else:
            transfers.append(("destination", rise))
    return {
        "tray": tray, "riser": riser, "branch": branch, "drops": drops,
        "gap": gap, "detail": detail,
        "total": tray + riser + branch + drops, "points": points,
        "pieces": pieces, "estimated": estimated, "backup": backup,
        "transfers": transfers, "straights": straights, "legs": legs,
        "busbar": busbar, "tap": tap,
        "busbar_run": busbar_run, "cable_before": cable_before,
        "cable_after": cable_after, "busbar_entry": busbar_entry,
        "busbar_exit": busbar_exit, "conduit": conduit,
    }


def _gap_candidates(network, reach, own_node):
    """The best-reached network node in each 3 m cell (plan and height):
    where a route from this end could leave the trays to cross a gap."""
    size = feet(3000.0)
    best = {}
    for node, cost in reach["distances"].items():
        if node in network.equipment_nodes:
            continue
        point = network.points[node]
        key = (int(math.floor(point[0] / size)),
               int(math.floor(point[1] / size)),
               int(math.floor(point[2] / size)))
        if key not in best or cost < best[key][0]:
            best[key] = (cost, node)
    found = sorted(best.values())
    # only when this end reaches no tray at all does the gap start here
    return found or [(0.0, own_node)]


def _empty_measurement(point):
    return {"tray": 0.0, "riser": 0.0, "branch": 0.0, "drops": 0.0,
            "gap": 0.0, "detail": 0.0, "total": 0.0, "points": [point],
            "pieces": [], "estimated": False}


def direct_measurement(source_point, destination_point):
    """Straight up / down from the source to the destination's height, then
    a straight (imaginary) line across to it."""
    up = (source_point[0], source_point[1], destination_point[2])
    vertical = abs(destination_point[2] - source_point[2])
    plan = plan_distance(source_point, destination_point)
    result = _empty_measurement(source_point)
    result.update({
        "riser": vertical, "branch": plan, "total": vertical + plan,
        "points": [source_point, up, destination_point],
        "pieces": [("riser", [source_point, up]),
                   ("branch", [up, destination_point])],
        "backup": False, "transfers": [], "busbar": 0.0, "tap": 0.0,
        "busbar_run": 0.0, "cable_before": 0.0, "cable_after": 0.0,
        "busbar_entry": None, "busbar_exit": None, "conduit": 0.0,
        "legs": [("rise", vertical, source_point[2], destination_point[2]),
                 ("branch", plan, 0.0, 0.0)],
        "direct": True,
    })
    return result


def take_direct(measurement, source_point, destination_point, limit_mm):
    """The direct measurement instead, when source and destination are close
    in plan (within the branch limit) and the route found is a long way
    round: more than DIRECT_FACTOR times the direct length and over
    DIRECT_EXTRA_MM longer. Else None."""
    if source_point is None or destination_point is None:
        return None
    if plan_distance(source_point, destination_point) > feet(limit_mm):
        return None
    direct = direct_measurement(source_point, destination_point)
    if measurement is not None and (
            measurement["total"] <= DIRECT_FACTOR * direct["total"]
            or measurement["total"] - direct["total"]
            <= feet(DIRECT_EXTRA_MM)):
        return None
    return direct


def measure_across_gap(network, source_reach, source_node, destination_node,
                       add_drops=False):
    """No continuous tray path: follow the trays from each end as far as
    they help, and cross the shortest gap between the two networks in a
    straight line (plan, then up / down). The gap is reported so it can be
    checked or closed with a detail line."""
    destination_reach = network.shortest_from(
        destination_node, mode=source_reach.get("mode", "plain"),
        band=source_reach.get("band"))
    from_source = _gap_candidates(network, source_reach, source_node)
    from_destination = _gap_candidates(network, destination_reach,
                                       destination_node)
    if not from_source or not from_destination:
        return None
    directions = {}

    def direction_at(node):
        """Plan direction of the tray (or line) the route leaves at node."""
        if node not in directions:
            found = (1.0, 0.0)
            for edge in network.graph.get(node, ()):
                if edge["kind"] not in ("tray", "fitting", "gap", "detail",
                                        "link"):
                    continue
                a, b = edge["points"][0], edge["points"][-1]
                length = plan_distance(a, b)
                if length > feet(50.0):
                    found = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
                    break
            directions[node] = found
        return directions[node]

    def square_crossing(point_a, point_b, node_a):
        """Along the tray at a, then square to it - never diagonal.
        Returns (along, across, corner)."""
        ux, uy = direction_at(node_a)
        dx, dy = point_b[0] - point_a[0], point_b[1] - point_a[1]
        along = dx * ux + dy * uy
        across = abs(-dx * uy + dy * ux)
        corner = (point_a[0] + ux * along, point_a[1] + uy * along,
                  point_a[2])
        return abs(along), across, corner

    best = None
    lowest_source = from_source[0][0]
    for cost_b, node_b in from_destination:
        if best is not None and cost_b + lowest_source >= best[0]:
            break
        point_b = network.points[node_b]
        for cost_a, node_a in from_source:
            if best is not None and cost_a + cost_b >= best[0]:
                break
            point_a = network.points[node_a]
            vertical = abs(point_a[2] - point_b[2])
            if best is not None and (
                    cost_a + cost_b + (vertical
                                       + plan_distance(point_a, point_b))
                    * BRANCH_WEIGHT >= best[0]):
                continue        # cannot win even in a straight line
            along, across, _ = square_crossing(point_a, point_b, node_a)
            # weighted like a branch, so the trays and real shafts are used
            # as far as they go
            total = cost_a + cost_b + (along + across + vertical) \
                * BRANCH_WEIGHT
            if best is None or total < best[0]:
                best = (total, node_a, node_b, along + across, vertical)
    if best is None:
        return None
    _, node_a, node_b, jump, jump_vertical = best
    first = (measure(network, source_reach, source_node, node_a, add_drops)
             if node_a != source_node else None) or \
        _empty_measurement(network.points[source_node])
    second = (measure(network, destination_reach, destination_node, node_b,
                      add_drops) if node_b != destination_node else None) or \
        _empty_measurement(network.points[destination_node])
    point_a, point_b = network.points[node_a], network.points[node_b]
    _, _, corner = square_crossing(point_a, point_b, node_a)
    above_b = (point_b[0], point_b[1], point_a[2])
    result = {}
    for key in ("tray", "riser", "branch", "drops", "detail", "gap"):
        result[key] = first[key] + second[key]
    result["jump"] = jump                       # across, in plan
    result["jump_vertical"] = jump_vertical     # up / down with no shaft
    result["gap"] += jump
    result["tray"] += jump              # counted with the run, like a gap
    result["riser"] += jump_vertical    # a level difference, always counted
    result["total"] = first["total"] + second["total"] + jump + jump_vertical
    result["points"] = (list(first["points"]) + [corner, above_b] +
                        list(reversed(second["points"])))
    result["pieces"] = (list(first["pieces"]) +
                        [("branch", [point_a, corner, above_b, point_b])] +
                        [(group, list(reversed(points)))
                         for group, points in reversed(second["pieces"])])
    result["estimated"] = first["estimated"] or second["estimated"]
    result["backup"] = first.get("backup") or second.get("backup")
    result["conduit"] = first.get("conduit", 0.0) + second.get("conduit", 0.0)
    result["legs"] = (list(first.get("legs", [])) +
                      [("gap", jump, point_a[2], point_a[2])] +
                      ([("rise", jump_vertical, point_a[2], point_b[2])]
                       if jump_vertical > EPSILON else []) +
                      [(kind, length, z1, z0) for kind, length, z0, z1
                       in reversed(second.get("legs", []))])
    result["transfers"] = list(first.get("transfers", [])) + [
        ("destination", rise) for _, rise in second.get("transfers", [])]
    result["straights"] = list(first.get("straights", [])) + [
        ("destination", up) for _, up in second.get("straights", [])]
    return result


# =============================================================================
# Reading the Revit elements
# =============================================================================
NAME_PARAMETERS = ("Panel Name", "Mark", "Equipment Name", "Type Mark")


def _named_parameter(element, name):
    try:
        return element.LookupParameter(name)
    except Exception:
        return None


def _builtin_parameter(element, parameter_id):
    try:
        return element.get_Parameter(parameter_id)
    except Exception:
        return None


def _parameter_text(parameter):
    if parameter is None:
        return ""
    try:
        return parameter.AsString() or parameter.AsValueString() or ""
    except Exception:
        return ""


def get_name(element):
    for name in NAME_PARAMETERS:
        value = _parameter_text(_named_parameter(element, name))
        if value:
            return value
    try:
        if element.Name:
            return element.Name
    except Exception:
        pass
    return "Element {}".format(element_id_value(element.Id))


def get_comments(element):
    for parameter in (_builtin_parameter(
            element, BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS),
            _named_parameter(element, "Comments")):
        value = _parameter_text(parameter)
        if value:
            return value
    return ""


def get_symbol(element):
    try:
        return doc.GetElement(element.GetTypeId())
    except Exception:
        return None


def get_type_comments(element):
    symbol = get_symbol(element)
    if symbol is None:
        return ""
    for parameter in (_builtin_parameter(
            symbol, BuiltInParameter.ALL_MODEL_TYPE_COMMENTS),
            _named_parameter(symbol, "Comments")):
        value = _parameter_text(parameter)
        if value:
            return value
    return ""


def get_isolator_rating(element):
    parameter = _named_parameter(element, "JAC-EL-Rating")
    if parameter is None:
        symbol = get_symbol(element)
        if symbol is not None:
            parameter = _named_parameter(symbol, "JAC-EL-Rating")
    return _parameter_text(parameter)


def get_type_name_text(element):
    names = []
    try:
        if element.Name:
            names.append(element.Name)
    except Exception:
        pass
    symbol = get_symbol(element)
    try:
        if symbol is not None:
            if symbol.Name:
                names.append(symbol.Name)
            family = getattr(symbol, "Family", None)
            if family is not None and family.Name:
                names.append(family.Name)
    except Exception:
        pass
    return " ".join(names).lower()


def category_id_value(element):
    try:
        return element_id_value(element.Category.Id)
    except Exception:
        return None


def is_category(element, builtin):
    try:
        return category_id_value(element) == int(builtin)
    except Exception:
        return False


def category_name(element):
    try:
        return element.Category.Name
    except Exception:
        return "Element"


def is_isolator(element):
    text = u"{} {} {}".format(get_comments(element),
                              get_type_comments(element),
                              get_isolator_rating(element)).lower()
    if "isolator" in text:
        return True
    return "isolator" in get_type_name_text(element)


EQUIPMENT_CATEGORIES = (
    BuiltInCategory.OST_MechanicalEquipment,
    BuiltInCategory.OST_SpecialityEquipment,
    BuiltInCategory.OST_GenericModel,
    BuiltInCategory.OST_PlumbingFixtures,
)


def destination_type(element):
    """'isolator', 'panel', 'equipment' or 'other'."""
    if is_isolator(element):
        return "isolator"
    if is_category(element, BuiltInCategory.OST_ElectricalEquipment):
        return "panel"
    try:
        if is_dummy_load(element):
            return "panel"      # stands for a board, none found near it
    except Exception:
        pass
    for builtin in EQUIPMENT_CATEGORIES:
        if is_category(element, builtin):
            return "equipment"
    return "other"


TYPE_LABELS = {"isolator": "Isolator", "panel": "Panel / board",
               "equipment": "Equipment", "other": "Device"}


def get_element_level_id(element):
    try:
        level_id = element.LevelId
        if level_id is not None and level_id != ElementId.InvalidElementId:
            return element_id_value(level_id)
    except Exception:
        pass
    for parameter_id in (BuiltInParameter.FAMILY_LEVEL_PARAM,
                         BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM):
        parameter = _builtin_parameter(element, parameter_id)
        if parameter is None:
            continue
        try:
            level_id = parameter.AsElementId()
            if level_id is not None and level_id != ElementId.InvalidElementId:
                return element_id_value(level_id)
        except Exception:
            pass
    return None


def get_connectors(element):
    for getter in (lambda: element.MEPModel.ConnectorManager.Connectors,
                   lambda: element.ConnectorManager.Connectors):
        try:
            return list(getter())
        except Exception:
            continue
    return []


def equipment_point(element):
    """Where the cable enters: the electrical connector if there is one,
    else the insertion point, else the middle of the element."""
    electrical = []
    others = []
    for connector in get_connectors(element):
        try:
            origin = to_tuple(connector.Origin)
        except Exception:
            continue
        try:
            if connector.Domain == DB.Domain.DomainElectrical:
                electrical.append(origin)
                continue
        except Exception:
            pass
        others.append(origin)
    if electrical:
        return electrical[0]
    try:
        if isinstance(element.Location, LocationPoint):
            return to_tuple(element.Location.Point)
    except Exception:
        pass
    if others:
        return others[0]
    try:
        if isinstance(element.Location, LocationCurve):
            curve = element.Location.Curve
            return to_tuple(curve.Evaluate(0.5, True))
    except Exception:
        pass
    box = element_box(element)
    if box is not None:
        return tuple((box[0][axis] + box[1][axis]) / 2.0 for axis in range(3))
    return None


def element_box(element):
    try:
        box = element.get_BoundingBox(None)
    except Exception:
        box = None
    if box is None:
        return None
    return (to_tuple(box.Min), to_tuple(box.Max))


def plan_box(element):
    box = element_box(element)
    if box is None:
        return None
    return ((box[0][0], box[0][1]), (box[1][0], box[1][1]))


# ----- levels ----------------------------------------------------------------
def elevation_of_level(level):
    try:
        return level.ProjectElevation
    except Exception:
        return level.Elevation


def model_levels():
    """Every level of the model, lowest first."""
    try:
        levels = list(FilteredElementCollector(doc).OfClass(Level))
    except Exception:
        return []
    levels.sort(key=elevation_of_level)
    return levels


class LevelBands(object):
    """Each level's height and the band of heights that serve it."""

    def __init__(self, detail_heights):
        levels = []
        self.names = {}
        for level in FilteredElementCollector(doc).OfClass(Level):
            key = element_id_value(level.Id)
            try:
                self.names[key] = level.Name
            except Exception:
                pass
            # A detail line lies on its view's level plane, so its height is
            # the most reliable figure for the level in model coordinates.
            if key in detail_heights:
                height = detail_heights[key]
            else:
                try:
                    height = level.ProjectElevation
                except Exception:
                    height = level.Elevation
            levels.append((height, key))
        levels.sort()
        self.height = {}
        self.band = {}
        for index, (height, key) in enumerate(levels):
            upper = None
            for other_height, _ in levels[index + 1:]:
                if other_height > height + feet(1000.0):
                    upper = other_height
                    break
            if upper is None:
                upper = height + feet(TOP_LEVEL_HEIGHT_MM)
            self.height[key] = height
            self.band[key] = (height - feet(LEVEL_BELOW_MM), upper)

    def band_of_height(self, z):
        best = None
        for key, band in self.band.items():
            if band[0] <= z <= band[1]:
                if best is None or self.height[key] > self.height[best]:
                    best = key
        return best


# ----- trays, fittings, detail lines -----------------------------------------
def tray_half_width(tray):
    try:
        parameter = tray.get_Parameter(
            BuiltInParameter.RBS_CABLETRAY_WIDTH_PARAM)
        if parameter is not None:
            return parameter.AsDouble() / 2.0
    except Exception:
        pass
    return feet(150.0)


def collect_trays():
    return list(FilteredElementCollector(doc)
                .OfCategory(BuiltInCategory.OST_CableTray)
                .WhereElementIsNotElementType())


def collect_fittings():
    return list(FilteredElementCollector(doc)
                .OfCategory(BuiltInCategory.OST_CableTrayFitting)
                .WhereElementIsNotElementType())


def collect_detail_lines():
    """Detail lines in plan views, except the red ones this tool draws."""
    plan_levels = {}
    for plan_view in FilteredElementCollector(doc).OfClass(ViewPlan):
        try:
            if plan_view.IsTemplate or plan_view.GenLevel is None:
                continue
            plan_levels[element_id_value(plan_view.Id)] = element_id_value(
                plan_view.GenLevel.Id)
        except Exception:
            continue
    found = []
    for element in (FilteredElementCollector(doc).OfClass(CurveElement)
                    .WhereElementIsNotElementType()):
        try:
            if not element.ViewSpecific:
                continue
            if element.CurveElementType != DB.CurveElementType.DetailCurve:
                continue
            level_id = plan_levels.get(element_id_value(element.OwnerViewId))
            if level_id is None:
                continue
            style = element.LineStyle.Name if element.LineStyle else ""
            if style in TOOL_STYLE_NAMES:
                continue
            curve = element.GeometryCurve
        except Exception:
            continue
        found.append({"element": element, "level_id": level_id,
                      "style": style, "curve": curve,
                      "dashed": is_dashed_style(element.LineStyle)})
    return found


_DASHED_STYLES = {}


def is_dashed_style(line_style):
    """True for a dashed / dotted / hidden line style: those are outlines
    and hidden edges, never cable branches."""
    if line_style is None:
        return False
    key = element_id_value(line_style.Id)
    if key in _DASHED_STYLES:
        return _DASHED_STYLES[key]
    dashed = False
    try:
        pattern_id = line_style.GraphicsStyleCategory.GetLinePatternId(
            GraphicsStyleType.Projection)
        if (pattern_id is not None
                and pattern_id != ElementId.InvalidElementId
                and pattern_id != DB.LinePatternElement.GetSolidPatternId()):
            dashed = True
    except Exception:
        dashed = False
    _DASHED_STYLES[key] = dashed
    return dashed


def detail_line_heights(detail_lines):
    """The height each level's detail lines are drawn at."""
    heights = {}
    for item in detail_lines:
        if item["level_id"] in heights:
            continue
        try:
            heights[item["level_id"]] = item["curve"].GetEndPoint(0).Z
        except Exception:
            continue
    return heights


def curve_pieces(curve):
    """A detail curve as straight pieces (arcs and splines tessellated)."""
    try:
        if isinstance(curve, Line):
            return [(to_tuple(curve.GetEndPoint(0)),
                     to_tuple(curve.GetEndPoint(1)))]
    except Exception:
        pass
    try:
        points = [to_tuple(point) for point in curve.Tessellate()]
    except Exception:
        return []
    return [(points[index], points[index + 1])
            for index in range(len(points) - 1)]


_MATCHERS = {}


def busbar_matcher(words_text):
    """A test 'is this name a busbar' from the comma-separated words (one
    test per word list, so results can be cached against it)."""
    if words_text not in _MATCHERS:
        _MATCHERS[words_text] = _make_busbar_matcher(words_text)
    return _MATCHERS[words_text]


def _make_busbar_matcher(words_text):
    patterns = []
    for word in re.split(r"[,;]", words_text or ""):
        word = word.strip().lower()
        if not word:
            continue
        text = r"[\s_\-]*".join(re.escape(part) for part in word.split())
        if len(word) <= 4:
            text = r"(?<![a-z])" + text + r"(?![a-z])"
        patterns.append(text)
    if not patterns:
        return lambda name: False
    pattern = re.compile(u"|".join(patterns), re.IGNORECASE)
    return lambda name: bool(name) and pattern.search(name) is not None


def element_type_names(element):
    """Family name, type name and 'family : type' of an element's type."""
    names = []
    symbol = get_symbol(element)
    for getter in (lambda: family_name_of(symbol),
                   lambda: type_name_of(symbol),
                   lambda: family_type_name(element)):
        try:
            name = getter()
        except Exception:
            name = None
        if name:
            names.append(name)
    return names


# Parameters a busbar is usually marked with (a tag reading 'BUD 200x225'
# shows one of them): service type, comments, mark, description.
BUSBAR_PARAMETERS = ("RBS_CTC_SERVICE_TYPE", "ALL_MODEL_INSTANCE_COMMENTS",
                     "ALL_MODEL_MARK", "ALL_MODEL_TYPE_COMMENTS",
                     "ALL_MODEL_DESCRIPTION", "ALL_MODEL_TYPE_MARK",
                     "WINDOW_TYPE_ID")
_BUSBAR_CACHE = {}
_TEXT_CACHE = {}


def string_parameter_values(element):
    """Every text parameter value of an element."""
    values = []
    try:
        parameters = list(element.Parameters)
    except Exception:
        return values
    for parameter in parameters:
        try:
            if str(parameter.StorageType) != "String":
                continue
            value = parameter.AsString()
        except Exception:
            continue
        if value:
            values.append(value)
    return values


def busbar_texts(element):
    """Names and text parameters of an element and its type: where a busbar
    is told apart from a cable tray."""
    texts = list(element_type_names(element))
    for name in BUSBAR_PARAMETERS:
        builtin = getattr(BuiltInParameter, name, None)
        if builtin is None:
            continue
        value = _parameter_text(_builtin_parameter(element, builtin))
        if value:
            texts.append(value)
    texts.append(_parameter_text(_named_parameter(element, "Service Type")))
    texts.extend(string_parameter_values(element))
    symbol = get_symbol(element)
    if symbol is not None:
        try:
            key = element_id_value(symbol.Id)
        except Exception:
            key = id(symbol)
        if key not in _TEXT_CACHE:
            _TEXT_CACHE[key] = string_parameter_values(symbol)
        texts.extend(_TEXT_CACHE[key])
    return [text for text in texts if text]


def is_busbar(element, matcher):
    """A busbar (bus duct) run or fitting: its family / type name, service
    type, comments, mark or another text parameter has a busbar word. A
    fitting is also busbar when it joins a busbar run."""
    try:
        key = (id(matcher), element_id_value(element.Id))
    except Exception:
        key = None
    if key is not None and key in _BUSBAR_CACHE:
        return _BUSBAR_CACHE[key]
    if key is not None:
        _BUSBAR_CACHE[key] = False      # no loops through fittings
    found = any(matcher(text) for text in busbar_texts(element))
    if not found and not is_category(element, BuiltInCategory.OST_CableTray):
        for connector in get_connectors(element):
            try:
                owners = [ref.Owner for ref in connector.AllRefs]
            except Exception:
                continue
            for owner in owners:
                if (owner is not None
                        and is_category(owner, BuiltInCategory.OST_CableTray)
                        and is_busbar(owner, matcher)):
                    found = True
                    break
            if found:
                break
    if key is not None:
        _BUSBAR_CACHE[key] = found
    return found


def busbar_settings(values):
    """(use the busbar for MDB feeders, name test)."""
    return (bool(values.get("busbar", False)),
            busbar_matcher(values.get("busbar_words", DEFAULT_BUSBAR_WORDS)))


_TAG_CACHE = {}
_BUSBAR_INFO = {}


def reset_busbar_caches():
    for cache in (_BUSBAR_CACHE, _TEXT_CACHE, _TAG_CACHE, _BUSBAR_INFO):
        cache.clear()


def busbar_key(text):
    """A name as compared: trimmed, single spaces, upper case."""
    return re.sub(r"\s+", u" ", u"{}".format(text or u"").strip()).upper()


def busbar_tag(element):
    """The name a busbar run carries (ELE_SequenceNumber, e.g. BB-A1-02),
    as busbar_key gives it; u"" if it has none."""
    try:
        key = element_id_value(element.Id)
    except Exception:
        key = None
    if key is not None and key in _TAG_CACHE:
        return _TAG_CACHE[key]
    tag = u""
    for owner in (element, get_symbol(element)):
        if owner is None or tag:
            continue
        try:
            parameters = list(owner.Parameters)
        except Exception:
            continue
        for parameter in parameters:
            try:
                name = parameter.Definition.Name or u""
            except Exception:
                continue
            flat = re.sub(r"[\s_\-]", u"", name).lower()
            if not any(word in flat for word in BUSBAR_TAG_WORDS):
                continue
            tag = busbar_key(_parameter_text(parameter))
            if tag:
                break
    if key is not None:
        _TAG_CACHE[key] = tag
    return tag


def busbar_info(values):
    """The busbars in the model, from the busbar runs:
    {"trays": busbar run count, "names": {family : type: count},
     "groups": {busbar name: run count}, "named": True if the runs are
     told apart by their names (ELE_SequenceNumber), "boards": {},
     "prefixes": names of busbar boards start with these}.
    Worked out once per setting (reset_busbar_caches starts again)."""
    words = values.get("busbar_words", DEFAULT_BUSBAR_WORDS)
    boards = values.get("busbar_boards", DEFAULT_BUSBAR_BOARDS)
    cache_key = (words, boards)
    if cache_key in _BUSBAR_INFO:
        return _BUSBAR_INFO[cache_key]
    matcher = busbar_matcher(words)
    trays = 0
    names = {}
    groups = {}
    tagged = 0
    for tray in collect_trays():
        try:
            if not is_busbar(tray, matcher):
                continue
        except Exception:
            continue
        trays += 1
        name = family_type_name(tray)
        names[name] = names.get(name, 0) + 1
        tag = busbar_tag(tray)
        if tag:
            tagged += 1
            groups[tag] = groups.get(tag, 0) + 1
    named = bool(groups) and tagged >= BUSBAR_RUNS_PER_NAME * len(groups)
    prefixes = [busbar_key(prefix) for prefix in re.split(r"[,;]",
                                                          boards or u"")
                if busbar_key(prefix)]
    info = {"trays": trays, "names": names, "groups": groups,
            "named": named, "matcher": matcher, "boards": {},
            "prefixes": prefixes}
    _BUSBAR_INFO[cache_key] = info
    return info


def busbar_group(element, info):
    """The busbar a run or fitting belongs to (its name), or None: no name,
    or the busbars are not told apart by name. A fitting with no name of
    its own belongs to the busbar run it joins."""
    if not info or not info.get("named"):
        return None
    tag = busbar_tag(element)
    if tag:
        return tag
    try:
        is_run = is_category(element, BuiltInCategory.OST_CableTray)
    except Exception:
        is_run = True
    if is_run:
        return None
    for connector in get_connectors(element):
        try:
            owners = [ref.Owner for ref in connector.AllRefs]
        except Exception:
            continue
        for owner in owners:
            try:
                if owner is None or not is_category(
                        owner, BuiltInCategory.OST_CableTray):
                    continue
            except Exception:
                continue
            other = busbar_tag(owner)
            if other:
                return other
    return None


def board_busbar(element, info):
    """The busbar a board stands for in the Revit circuits (a board placed
    for the busbar, its tap-offs circuited from it): the busbar's name when
    the board's name is one (BB-A1-02), ANY_BUSBAR when its name only says
    busbar (starts with a busbar board prefix such as BB-, or has a busbar
    word), None for an ordinary board."""
    if not info:
        return None
    try:
        key = element_id_value(element.Id)
    except Exception:
        key = None
    cache = info["boards"]
    if key is not None and key in cache:
        return cache[key]
    try:
        name = busbar_key(get_name(element))
    except Exception:
        name = u""
    found = None
    if name and not MDB_PATTERN.search(name):
        matches = []
        for group in info.get("groups", {}):
            if (re.match(re.escape(group) + u"(?![A-Z0-9])", name)
                    or re.match(re.escape(name) + u"(?![A-Z0-9])", group)):
                matches.append(group)
        if len(matches) == 1 and info.get("named"):
            found = matches[0]
        elif (matches or info["matcher"](name)
              or any(name.startswith(prefix)
                     for prefix in info.get("prefixes", ()))):
            found = ANY_BUSBAR
    if key is not None:
        cache[key] = found
    return found


def busbar_keep(matcher, info, group):
    """Test for the busbar runs and fittings of one busbar (runs with no
    name belong to every busbar); group None: every busbar."""
    if group is None or not info or not info.get("named"):
        return lambda element: is_busbar(element, matcher)
    return lambda element: (is_busbar(element, matcher)
                            and busbar_group(element, info) in (group, None))


def feeder_busbars(source, destination, info):
    """The busbars a feeder may run on: the one its source board (or its
    destination) is, else every busbar. [None]: the busbars are not told
    apart, all of them are one network."""
    if not info or not info.get("named"):
        return [None]
    for element in (source, destination):
        group = board_busbar(element, info)
        if group and group != ANY_BUSBAR:
            return [group]
    return sorted(info["groups"])


def busbar_lengths(values, bands, info):
    """[(busbar name or u"", [(level name, length)], vertical length, runs)]
    - the busbar runs level by level, added up the way a schedule of their
    lengths would (fittings not included)."""
    matcher = busbar_settings(values)[1]
    found = {}
    for tray in collect_trays():
        try:
            if not is_busbar(tray, matcher):
                continue
            curve = tray.Location.Curve
            start = to_tuple(curve.GetEndPoint(0))
            end = to_tuple(curve.GetEndPoint(1))
        except Exception:
            continue
        entry = found.setdefault(busbar_group(tray, info) or u"",
                                 {"levels": {}, "vertical": 0.0, "runs": 0})
        entry["runs"] += 1
        length = distance3(start, end)
        if (plan_distance(start, end) < feet(50.0)
                and abs(start[2] - end[2]) > feet(50.0)):
            entry["vertical"] += length
            continue
        level_id = bands.band_of_height((start[2] + end[2]) / 2.0)
        entry["levels"][level_id] = entry["levels"].get(level_id, 0.0) \
            + length
    result = []
    for name in sorted(found):
        entry = found[name]
        levels = sorted(entry["levels"].items(),
                        key=lambda item: bands.height.get(item[0], 0.0))
        result.append((name, [(level_name_of_id(level_id)
                               if level_id is not None else u"?", length)
                              for level_id, length in levels],
                       entry["vertical"], entry["runs"]))
    return result


def busbar_length_text(item):
    """'BB-A1-02: B02 5.7 m, MEZZ 83.0 m, vertical 31.0 m (34 runs)'."""
    name, levels, vertical, runs = item
    parts = [u"{} {:.1f} m".format(level, metres(length))
             for level, length in levels]
    if vertical > EPSILON:
        parts.append(u"vertical {:.1f} m".format(metres(vertical)))
    return u"{}: {} ({} run{})".format(
        name or u"busbar", u", ".join(parts) or u"-", runs,
        u"" if runs == 1 else u"s")


def service_type(element):
    for parameter in (_builtin_parameter(
            element, getattr(BuiltInParameter, "RBS_CTC_SERVICE_TYPE", None)),
            _named_parameter(element, "Service Type")):
        text = _parameter_text(parameter)
        if text:
            return text
    return u""


def add_trays_and_fittings(network, keep, busbar=False, riser_test=None):
    """Cable trays and their fittings for which keep(element) is True
    (busbar: they are busbar runs, marked so on the network).
    riser_test: Service Type test for the riser trays."""
    network.set_attr("edge_tag", {"busbar": True} if busbar else None)
    for tray in collect_trays():
        if not keep(tray):
            continue
        try:
            curve = tray.Location.Curve
            start = to_tuple(curve.GetEndPoint(0))
            end = to_tuple(curve.GetEndPoint(1))
        except Exception:
            continue
        tray_id = element_id_value(tray.Id)
        index = network.add_segment("tray", tray_id, start, end, TRAY_SPACE,
                                    half_width=tray_half_width(tray),
                                    element=tray)
        if riser_test is not None and not busbar:
            try:
                if riser_test(service_type(tray)) or riser_test(
                        get_comments(tray)):
                    network.segments[index]["riser_service"] = True
            except Exception:
                pass
        if busbar:
            network.segments[index]["busbar"] = True
            network.busbar_count = getattr(network, "busbar_count", 0) + 1
            if not hasattr(network, "busbar_names"):
                network.busbar_names = {}
            name = family_type_name(tray)
            network.busbar_names[name] = network.busbar_names.get(name, 0) + 1
        network.tray_elements[tray_id] = (tray, start, end)

    for fitting in collect_fittings():
        if not keep(fitting):
            continue
        points = []
        for connector in get_connectors(fitting):
            try:
                points.append(to_tuple(connector.Origin))
            except Exception:
                continue
        corner = None
        try:
            if isinstance(fitting.Location, LocationPoint):
                corner = to_tuple(fitting.Location.Point)
        except Exception:
            corner = None
        network.add_fitting(element_id_value(fitting.Id), points, corner)
    network.set_attr("edge_tag", None)


def straight_targets(connections, element_levels, bands):
    """{element key: level ids} - for each end of a cable to another level,
    the levels it can go straight up / down to (the imaginary vertical
    line): every level from its own (left out) to the other end's. At the
    source the cable then follows that level's trays; at the destination it
    follows its own level's trays to below / above the destination and goes
    straight up / down there - whichever is shorter."""
    targets = {}
    for source, destination, _ in connections:
        keys = (element_id_value(source.Id),
                element_id_value(destination.Id))
        levels = [element_levels.get(key) for key in keys]
        if (None in levels or levels[0] == levels[1]
                or levels[0] not in bands.height
                or levels[1] not in bands.height):
            continue
        low, high = sorted(bands.height[level] for level in levels)
        for key, own in zip(keys, levels):
            for other, height in bands.height.items():
                if other != own and other in bands.band and \
                        low - 1e-6 <= height <= high + 1e-6:
                    targets.setdefault(key, set()).add(other)
    return targets


def conduit_level(level_name, values):
    """True if equipment on this level is fed through the LV conduits."""
    words = values.get("conduit_levels", DEFAULT_CONDUIT_LEVELS)
    if not (words or u"").strip():
        return True             # no level names given: every level
    return busbar_matcher(words)(level_name or u"")


def add_conduits(network, words):
    """Conduits (and their fittings) whose Comments have one of the words:
    the LV conduits to the final equipment."""
    test = busbar_matcher(words)
    kept = set()
    try:
        conduits = list(FilteredElementCollector(doc)
                        .OfCategory(BuiltInCategory.OST_Conduit)
                        .WhereElementIsNotElementType())
    except Exception:
        conduits = []
    for conduit in conduits:
        if not test(get_comments(conduit)):
            continue
        try:
            curve = conduit.Location.Curve
            start = to_tuple(curve.GetEndPoint(0))
            end = to_tuple(curve.GetEndPoint(1))
        except Exception:
            continue
        key = element_id_value(conduit.Id)
        kept.add(key)
        network.add_conduit(key, start, end, feet(25.0), conduit)
    if not kept:
        return 0
    try:
        fittings = list(FilteredElementCollector(doc)
                        .OfCategory(BuiltInCategory.OST_ConduitFitting)
                        .WhereElementIsNotElementType())
    except Exception:
        fittings = []
    for fitting in fittings:
        points = []
        joined = test(get_comments(fitting))
        for connector in get_connectors(fitting):
            try:
                points.append(to_tuple(connector.Origin))
            except Exception:
                continue
            try:
                for reference in connector.AllRefs:
                    if element_id_value(reference.Owner.Id) in kept:
                        joined = True
            except Exception:
                pass
        if not joined or len(points) < 2:
            continue
        # a bend in the conduit: its ends are joined like conduit
        hub = tuple(sum(point[axis] for point in points) / len(points)
                    for axis in range(3))
        for point in points:
            network.add_conduit(element_id_value(fitting.Id), point, hub)
    return len(kept)


def add_busbar_risers(network, values, bands):
    """Vertical busbar runs join the busbars of every level they pass."""
    level_bands = list(bands.band.values())
    stacks = vertical_tray_stacks(network, busbar=True)
    network.busbar_riser_count = len(stacks)
    network.set_attr("edge_tag", {"busbar": True})
    for key, stack in stacks.items():
        half = max(stack["half"], feet(150.0))
        box = ((stack["x"] - half, stack["y"] - half),
               (stack["x"] + half, stack["y"] + half))
        network.add_shaft(("busbar riser", key), box, level_bands,
                          values["shaft_reach"],
                          (stack["low"] - feet(1500.0),
                           stack["high"] + feet(1500.0)), modelled=True)
    network.set_attr("edge_tag", None)


def build_busbar_network(values, bands, group=None, info=None):
    """Only the busbar (bus duct) runs: the horizontal busbars, their
    fittings and the vertical busbar risers. Boards are tapped straight off
    the busbar, the riser included. group: only that busbar (by name)."""
    use_busbar, matcher = busbar_settings(values)
    network = RouteNetwork(values["tolerance"])
    if values.get("debug"):
        network.start_recording(values["tolerance"])
    network.tray_elements = {}
    network.set_attr("is_busbar", True)
    network.set_attr("busbar_name", group)
    add_trays_and_fittings(network, busbar_keep(matcher, info, group),
                           busbar=True)
    add_busbar_risers(network, values, bands)
    network.riser_tray_count = network.busbar_riser_count
    return network


def build_network(values, detail_lines, bands, with_busbar=False,
                  busbar_group=None, info=None):
    """The cable trays (never the busbar), detail lines and risers.

    with_busbar: also the busbar (busbar_group: only that one) and its
    risers, joined to the cable trays at tap-off points, for feeders that
    run on the busbar as far as it goes and on the cable trays from
    there."""
    network = RouteNetwork(values["tolerance"])
    if values.get("debug"):
        network.start_recording(values["tolerance"])
    network.tray_elements = {}
    use_busbar, matcher = busbar_settings(values)
    riser_test = busbar_matcher(values.get("riser_words",
                                           DEFAULT_RISER_WORDS))
    if use_busbar:
        # cables never run inside a busbar
        add_trays_and_fittings(network,
                               lambda element: not is_busbar(element, matcher),
                               riser_test=riser_test)
    else:
        add_trays_and_fittings(network, lambda element: True,
                               riser_test=riser_test)
    # LV conduits to the final equipment (used only from another level)
    network.conduit_runs = add_conduits(
        network, values.get("conduit_words", DEFAULT_CONDUIT_WORDS))
    if network.conduit_runs:
        network.link_conduits_to_trays(CONDUIT_TO_TRAY_MM)

    style = values["detail_style"]
    for item in detail_lines:
        if style != ANY_STYLE and item["style"] != style:
            continue
        if style == ANY_STYLE and item.get("dashed"):
            continue        # dashed outlines / hidden lines are not cables
        level_id = item["level_id"]
        band = bands.band.get(level_id)
        space = ("D", level_id)
        pieces = [(start, end) for start, end in curve_pieces(item["curve"])
                  if plan_distance(start, end) >= 1e-6]
        loose = style == ANY_STYLE
        if loose and sum(plan_distance(start, end) for start, end
                         in pieces) > feet(DETAIL_ANY_MAX_MM):
            continue        # a long line of any style: an outline, not a
                            # cable route drawn to a piece of equipment
        for start, end in pieces:
            network.add_segment("detail", element_id_value(item["element"].Id),
                                start, end, space, band=band,
                                element=item["element"], loose=loose)
    network.join_detail_lines()

    # Shafts: where the cables go from one level to the next.
    level_bands = list(bands.band.values())
    stacks = vertical_tray_stacks(network)
    network.riser_tray_count = len(stacks)
    # riser trays named by Service Type (RISER TO B1): the levels are
    # changed on them; other risers / shafts only where nothing else goes
    network.set_attr("service_risers", sum(1 for stack in stacks.values()
                                           if stack.get("service")))
    other_penalty = (feet(OTHER_RISER_PENALTY_MM)
                     if network.service_risers else None)
    network.named_shafts_used = 0
    network.named_shafts_ignored = 0
    for shaft_id, box in collect_shafts():
        # Only a riser that carries electrical cable trays: a named shaft or
        # opening counts only if a vertical cable tray runs up inside it.
        # (With no vertical cable tray in the whole model, every named
        # shaft is used, so levels can still be joined.)
        if stacks and not riser_trays_inside(stacks, box,
                                             feet(values["shaft_reach"])):
            network.named_shafts_ignored += 1
            continue
        if network.add_shaft(shaft_id, box, level_bands,
                             values["shaft_reach"], penalty=other_penalty):
            network.named_shafts_used += 1
    # Vertical cable trays (riser trays in a shaft) join every level they
    # pass: the horizontal tray on each level comes off the riser near it,
    # even where the two were not modelled touching.
    for key, stack in stacks.items():
        half = max(stack["half"], feet(150.0))
        box = ((stack["x"] - half, stack["y"] - half),
               (stack["x"] + half, stack["y"] + half))
        network.add_shaft(("riser tray", key), box, level_bands,
                          values["shaft_reach"],
                          (stack["low"] - feet(1500.0),
                           stack["high"] + feet(1500.0)), modelled=True,
                          penalty=(None if stack.get("service")
                                   else other_penalty))
    if with_busbar and use_busbar:
        add_trays_and_fittings(network,
                               busbar_keep(matcher, info, busbar_group),
                               busbar=True)
        add_busbar_risers(network, values, bands)
        network.link_busbar_to_trays(BUSBAR_TO_TRAY_MM)
        network.set_attr("prefer_busbar", True)
        network.set_attr("busbar_name", busbar_group)
    return network


def riser_trays_inside(stacks, box, reach):
    """True if a vertical cable tray stack stands in (or within reach of)
    this shaft's plan box."""
    (low_x, low_y), (high_x, high_y) = box
    for stack in stacks.values():
        if (low_x - reach <= stack["x"] <= high_x + reach
                and low_y - reach <= stack["y"] <= high_y + reach):
            return True
    return False


def vertical_tray_stacks(network, busbar=False):
    """Vertical tray segments grouped by plan position (300 mm grid):
    {key: {"x", "y", "low", "high", "half"}}. busbar: the vertical busbar
    runs instead of the cable trays."""
    stacks = {}
    size = feet(300.0)
    for segment in network.segments:
        if segment["kind"] != "tray" or segment.get("conduit"):
            continue
        if bool(segment.get("busbar")) != busbar:
            continue
        a, b = segment["a"], segment["b"]
        if plan_distance(a, b) > feet(50.0) or abs(a[2] - b[2]) < feet(500.0):
            continue
        x, y = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
        key = (int(round(x / size)), int(round(y / size)))
        stack = stacks.get(key)
        low, high = min(a[2], b[2]), max(a[2], b[2])
        if stack is None:
            stacks[key] = {"x": x, "y": y, "low": low, "high": high,
                           "half": segment.get("half_width", 0.0),
                           "service": bool(segment.get("riser_service"))}
        else:
            if segment.get("riser_service"):
                stack["service"] = True
            stack["low"] = min(stack["low"], low)
            stack["high"] = max(stack["high"], high)
            stack["half"] = max(stack["half"], segment.get("half_width", 0.0))
    return stacks


def collect_shafts():
    """(id, plan box) of every shaft opening, and of every room / space
    named as a shaft or riser."""
    found = []
    seen = set()
    for builtin in (BuiltInCategory.OST_ShaftOpening,
                    BuiltInCategory.OST_Rooms, BuiltInCategory.OST_MEPSpaces):
        try:
            elements = (FilteredElementCollector(doc).OfCategory(builtin)
                        .WhereElementIsNotElementType().ToElements())
        except Exception:
            continue
        for element in elements:
            if builtin != BuiltInCategory.OST_ShaftOpening:
                try:
                    name = u"{} {}".format(
                        _parameter_text(_builtin_parameter(
                            element, BuiltInParameter.ROOM_NAME)),
                        element.Name or "").lower()
                except Exception:
                    name = ""
                if not any(word in name for word in SHAFT_WORDS):
                    continue
                if any(word in name for word in NOT_CABLE_SHAFT_WORDS):
                    continue
            box = plan_box(element)
            if box is None:
                continue
            key = (round(box[0][0], 1), round(box[0][1], 1),
                   round(box[1][0], 1), round(box[1][1], 1))
            if key in seen:
                continue        # the same shaft as a room on every level
            seen.add(key)
            found.append((element_id_value(element.Id), box))
    return found


def get_level_name(element):
    level_id = get_element_level_id(element)
    if level_id is None:
        return ""
    try:
        level = doc.GetElement(ElementId(level_id))
        return level.Name if level is not None else ""
    except Exception:
        return ""


def type_name_of(symbol):
    """An element type's name. (In IronPython symbol.Name fails for some
    types, cable tray types among them: read it other ways too.)"""
    if symbol is None:
        return u""
    for getter in (lambda: DB.Element.Name.GetValue(symbol),
                   lambda: symbol.Name,
                   lambda: _parameter_text(_builtin_parameter(
                       symbol, BuiltInParameter.SYMBOL_NAME_PARAM)),
                   lambda: _parameter_text(_builtin_parameter(
                       symbol, BuiltInParameter.ALL_MODEL_TYPE_NAME))):
        try:
            name = getter()
        except Exception:
            name = None
        if name:
            return name
    return u""


def family_name_of(symbol):
    """The family name of a type (system families: FamilyName)."""
    if symbol is None:
        return u""
    for getter in (lambda: symbol.Family.Name, lambda: symbol.FamilyName,
                   lambda: _parameter_text(_builtin_parameter(
                       symbol, BuiltInParameter.ALL_MODEL_FAMILY_NAME))):
        try:
            name = getter()
        except Exception:
            name = None
        if name:
            return name
    return u""


def family_type_name(element):
    symbol = get_symbol(element)
    family = family_name_of(symbol)
    type_name = type_name_of(symbol)
    if family and type_name:
        return u"{} : {}".format(family, type_name)
    return family or type_name or category_name(element)


# =============================================================================
# Panels, circuits and destinations
# =============================================================================
def collect_panels():
    panels = list(FilteredElementCollector(doc)
                  .OfCategory(BuiltInCategory.OST_ElectricalEquipment)
                  .WhereElementIsNotElementType())
    panels.sort(key=lambda item: get_name(item).lower())
    return panels


def collect_isolators():
    found = {}
    for builtin in (BuiltInCategory.OST_ElectricalFixtures,
                    BuiltInCategory.OST_ElectricalEquipment,
                    BuiltInCategory.OST_GenericModel,
                    BuiltInCategory.OST_SpecialityEquipment,
                    BuiltInCategory.OST_MechanicalEquipment):
        try:
            elements = (FilteredElementCollector(doc).OfCategory(builtin)
                        .WhereElementIsNotElementType().ToElements())
        except Exception:
            continue
        for element in elements:
            key = element_id_value(element.Id)
            if key not in found and is_isolator(element):
                found[key] = element
    return found


LOAD_NAMES = {}                 # element id -> Load Name of its circuit


def _circuit_load_name(system):
    try:
        name = system.LoadName
        if name:
            return u"{}".format(name)
    except Exception:
        pass
    try:
        parameter = system.get_Parameter(
            BuiltInParameter.RBS_ELEC_CIRCUIT_NAME)
        return _parameter_text(parameter)
    except Exception:
        return u""


def get_load_name(element):
    """The Load Name of the circuit feeding it (an isolator: of the
    equipment behind it), else its own Load Name parameter."""
    try:
        name = LOAD_NAMES.get(element_id_value(element.Id))
    except Exception:
        name = None
    if name:
        return name
    return _parameter_text(_named_parameter(element, "Load Name")) or u""


def identity_text(element):
    """Load name and comments, for telling fixtures apart."""
    parts = []
    for text in (get_load_name(element), get_comments(element)):
        text = (text or u"").strip()
        if text and text not in parts:
            parts.append(text)
    return u" - ".join(parts)


def collect_circuits():
    """panel id -> [(circuit number, member element)]."""
    by_panel = {}
    for system in (FilteredElementCollector(doc).OfClass(ElectricalSystem)
                   .WhereElementIsNotElementType()):
        try:
            base = system.BaseEquipment
        except Exception:
            base = None
        if base is None:
            continue
        base_id = element_id_value(base.Id)
        try:
            number = system.CircuitNumber or ""
        except Exception:
            number = ""
        try:
            members = list(system.Elements)
        except Exception:
            members = []
        load_name = _circuit_load_name(system)
        for member in members:
            if element_id_value(member.Id) == base_id:
                continue
            if load_name:
                LOAD_NAMES.setdefault(element_id_value(member.Id), load_name)
            by_panel.setdefault(base_id, []).append((number, member))
    return substitute_dummy_loads(by_panel)


# A dummy load placed at a board and circuited from the MDB stands for that
# board (typical levels): the MDB feeds the board there.
DUMMY_WORDS = ("dummy",)
DUMMY_REACH_MM = 15000.0        # board this close to the dummy load, in plan
DUMMY_LEVEL_MM = 3000.0         # ... and this close in height
DUMMY_LINKS = {}                # board id -> name of the dummy load


_DUMMY_TYPES = {}


def is_dummy_load(element):
    """Its name, comments or family / type name says dummy (load)."""
    try:
        type_key = element_id_value(element.GetTypeId())
    except Exception:
        type_key = None
    if type_key is None or type_key not in _DUMMY_TYPES:
        texts = [family_type_name(element) or u""]
        texts.extend(element_type_names(element))
        joined = u" ".join(texts).lower()
        found = any(word in joined for word in DUMMY_WORDS)
        if type_key is None:
            if found:
                return True
        else:
            _DUMMY_TYPES[type_key] = found
    if type_key is not None and _DUMMY_TYPES[type_key]:
        return True
    joined = u"{} {}".format(get_name(element) or u"",
                             get_comments(element) or u"").lower()
    return any(word in joined for word in DUMMY_WORDS)


def board_for_dummy(dummy, boards):
    """The board a dummy load stands for: the nearest board (not a dummy)
    on its level, within reach. None if there is none."""
    point = equipment_point(dummy)
    if point is None:
        return None
    level_id = get_element_level_id(dummy)
    best = None
    for board, board_point, board_level in boards:
        if board_point is None:
            continue
        if level_id is not None and board_level is not None:
            if board_level != level_id:
                continue
        elif abs(board_point[2] - point[2]) > feet(DUMMY_LEVEL_MM):
            continue
        gap = plan_distance(point, board_point)
        if gap > feet(DUMMY_REACH_MM):
            continue
        if best is None or gap < best[0]:
            best = (gap, board)
    return best[1] if best is not None else None


def substitute_dummy_loads(by_panel):
    """Put the board in place of each dummy load on a circuit. A board
    that is fed by a real circuit already keeps that; the dummy load is
    then left out."""
    DUMMY_LINKS.clear()
    _DUMMY_TYPES.clear()
    dummies = []
    for members in by_panel.values():
        for _, member in members:
            try:
                if is_dummy_load(member):
                    dummies.append(member)
            except Exception:
                continue
    if not dummies:
        return by_panel
    dummy_ids = set(element_id_value(dummy.Id) for dummy in dummies)
    boards = []
    for board in collect_panels():
        if element_id_value(board.Id) in dummy_ids or is_dummy_load(board):
            continue
        boards.append((board, equipment_point(board),
                       get_element_level_id(board)))
    fed = set()
    for members in by_panel.values():
        for _, member in members:
            key = element_id_value(member.Id)
            if key not in dummy_ids and is_category(
                    member, BuiltInCategory.OST_ElectricalEquipment):
                fed.add(key)
    result = {}
    for base_id, members in by_panel.items():
        kept = []
        for number, member in members:
            if element_id_value(member.Id) not in dummy_ids:
                kept.append((number, member))
                continue
            board = board_for_dummy(member, boards)
            if board is None:
                kept.append((number, member))   # stays a dummy load
                continue
            board_id = element_id_value(board.Id)
            if board_id in fed or board_id == base_id:
                continue        # the board is fed by a real circuit
            fed.add(board_id)
            DUMMY_LINKS[board_id] = get_name(member)
            kept.append((number, board))
        result[base_id] = kept
    return result


def isolators_behind(elements, isolators_by_id):
    """Isolators wired (by connectors) to these elements."""
    found = {}
    checked = set()
    pending = list(elements)
    while pending:
        element = pending.pop()
        key = element_id_value(element.Id)
        if key in checked:
            continue
        checked.add(key)
        for connector in get_connectors(element):
            try:
                references = list(connector.AllRefs)
            except Exception:
                continue
            for reference in references:
                try:
                    owner = reference.Owner
                    owner_id = element_id_value(owner.Id)
                except Exception:
                    continue
                if owner_id in isolators_by_id and owner_id not in found:
                    found[owner_id] = isolators_by_id[owner_id]
                    pending.append(owner)
                    if key in LOAD_NAMES:   # the load it isolates
                        LOAD_NAMES.setdefault(owner_id, LOAD_NAMES[key])
    return list(found.values())


def wanted(values, kind):
    return values.get({"panel": "dest_feeds", "equipment": "dest_equipment",
                       "isolator": "dest_isolators",
                       "other": "dest_other"}[kind], False)


def plan_connections(values, panels, isolators_by_id):
    """[(source panel, destination, circuit number)] for the scope."""
    by_panel = collect_circuits()
    connections = []
    for panel in panels:
        panel_id = element_id_value(panel.Id)
        seen = set()
        members = []
        for number, member in by_panel.get(panel_id, []):
            members.append(member)
            key = element_id_value(member.Id)
            if key in seen or not wanted(values, destination_type(member)):
                continue
            seen.add(key)
            connections.append((panel, member, number))
        if values["dest_isolators"] and isolators_by_id:
            for isolator in isolators_behind(members, isolators_by_id):
                key = element_id_value(isolator.Id)
                if key in seen:
                    continue
                seen.add(key)
                connections.append((panel, isolator, ""))
    return connections


# =============================================================================
# Measuring
# =============================================================================
def make_route(source, destination, circuit, measurement, joins):
    notes = []
    if measurement["estimated"]:
        notes.append("CHECK - no tray on its level / very long branch at {}".format(
            " and ".join(name for name, how in
                         (("source", joins[0]), ("destination", joins[1]))
                         if how == "estimate") or "an end"))
    for end, rise in measurement.get("transfers", ()):
        notes.append(u"{}: no tray on its level - follows the tray on the "
                     u"level {} and {} {:.2f} m to it".format(
                         end, u"below" if rise > 0 else u"above",
                         u"rises" if rise > 0 else u"drops",
                         metres(abs(rise))))
    if measurement.get("backup"):
        notes.append("CHECK - the detail line drawn to it reaches no tray: "
                     "measured as a branch from the nearest tray instead")
    jump = measurement.get("jump", 0.0)
    jump_vertical = measurement.get("jump_vertical", 0.0)
    if jump > EPSILON:
        notes.append("CHECK - trays not connected: includes {:.2f} m across "
                     "the gap (close it with a detail line or tray)".format(
                         metres(jump)))
    if jump_vertical > EPSILON:
        notes.append("CHECK - no shaft or riser tray found between these "
                     "levels: {:.2f} m level difference taken straight up / "
                     "down (add a shaft opening, or connect the riser tray)"
                     .format(metres(jump_vertical)))
    if measurement["gap"] - jump > EPSILON:
        notes.append("includes {:.2f} m tray gap".format(
            metres(measurement["gap"] - jump)))
    if measurement["detail"] > EPSILON:
        notes.append("follows detail lines")
    if measurement.get("direct"):
        notes.append(u"close by: straight up / down and across (direct "
                     u"line) - the tray route was a long way round")
    if measurement.get("conduit", 0.0) > EPSILON:
        notes.append(u"includes {:.2f} m in the LV conduit".format(
            metres(measurement["conduit"])))
    try:
        dummy = DUMMY_LINKS.get(element_id_value(destination.Id))
    except Exception:
        dummy = None
    if dummy:
        notes.append(u"fed through dummy load {} (circuit to the dummy "
                     u"load at this board)".format(dummy))
    straight = 0.0
    for end, up in measurement.get("straights", ()):
        straight += abs(up)
        if end == "source":
            notes.append(u"source: straight {} {:.2f} m to the tray on the "
                         u"level {} (imaginary line, no riser)".format(
                             u"up" if up > 0 else u"down", metres(abs(up)),
                             u"above" if up > 0 else u"below"))
        else:
            notes.append(u"destination: straight {} {:.2f} m from the tray "
                         u"on the level {} (imaginary line, no riser)".format(
                             u"down" if up > 0 else u"up", metres(abs(up)),
                             u"above" if up > 0 else u"below"))
    if measurement["riser"] - straight > EPSILON \
            and not measurement.get("direct"):
        notes.append("through shaft")
    return {
        "source": source,
        "source_name": get_name(source),
        "destination": destination,
        "destination_name": get_name(destination),
        "type": TYPE_LABELS.get(destination_type(destination), "Device"),
        "circuit": circuit or "",
        "source_level": get_level_name(source),
        "destination_level": get_level_name(destination),
        "comments": get_comments(destination),
        "load_name": get_load_name(destination),
        "type_comments": get_type_comments(destination),
        "family_type": family_type_name(destination),
        "tray": measurement["tray"],
        "riser": measurement["riser"],
        "branch": measurement["branch"],
        "detail": measurement["detail"],
        "drops": measurement["drops"],
        "total": measurement["total"],
        "points": measurement["points"],
        "pieces": measurement["pieces"],
        "estimated": measurement["estimated"],
        "note": "; ".join(notes),
        "include": True,
    }


def route_title(route):
    return u"{}  ->  {}".format(route["source_name"],
                                route["destination_name"])


def open_progress(title):
    """A pyRevit progress bar with a Cancel button (None if there is
    none). Updating it also keeps Revit answering Windows while a long
    step runs."""
    try:
        bar = forms.ProgressBar(title=title, cancellable=True)
        bar.__enter__()
        return bar
    except Exception:
        return None


def close_progress(bar):
    if bar is not None:
        try:
            bar.__exit__(None, None, None)
        except Exception:
            pass


def collect_garbage():
    """Let go of what a finished step held (a whole route network, a batch
    of plan images) before the next one starts."""
    try:
        import gc
        gc.collect()
    except Exception:
        pass


def measure_connections(network, values, bands, connections, busbar=False,
                        busbar_sources=None):
    """Attach every element, then one shortest-path pass per source.

    busbar: the network is the busbar only; a route counts only if it runs
    on the busbar from board to board (no gap crossing, no estimate, no
    jump to the busbar on another floor). The board fed must be within
    BUSBAR_TAP_MM of the busbar; the source (the MDB or busbar board the
    busbar starts at) within the branch limit.
    busbar_sources: ids of the boards whose feeders start on the busbar
    (busbar + cable tray network): they leave from the busbar where one is
    on their level within the branch limit."""
    attached = {}
    elements = {}
    sources = set(element_id_value(source.Id)
                  for source, _, _ in connections)

    element_levels = {}
    element_points = {}

    def element_band(element, point):
        level_id = get_element_level_id(element)
        if level_id is None or level_id not in bands.band:
            return bands.band_of_height(point[2])
        low, high = bands.band[level_id]
        slack = feet(LEVEL_MISMATCH_MM)
        if point[2] < low - slack or point[2] > high + slack:
            # its Level parameter says another floor than where it is (e.g.
            # hosted on the level above with a negative offset): the floor
            # it is really on decides same level / level change
            physical = bands.band_of_height(point[2])
            if physical is not None:
                return physical
        return level_id

    for source, destination, _ in connections:
        for element in (source, destination):
            elements[element_id_value(element.Id)] = element

    unreachable = []
    for key, element in elements.items():
        point = equipment_point(element)
        if point is None:
            unreachable.append((element, "no location in the model"))
            continue
        level_id = element_band(element, point)
        element_levels[key] = level_id
        element_points[key] = point
        band = bands.band.get(level_id)
        if band is None:
            band = (point[2] - feet(LEVEL_BELOW_MM),
                    point[2] + feet(TOP_LEVEL_HEIGHT_MM))
        space = ("D", level_id) if level_id is not None else None
        limit = values["branch_max"]
        if busbar and key not in sources:
            limit = min(limit, BUSBAR_TAP_MM)   # tapped off the busbar
        prefer = None
        if busbar_sources and key in busbar_sources and getattr(
                network, "prefer_busbar", False):
            prefer = lambda segment: bool(segment.get("busbar"))
        node, how = network.attach_equipment(
            point, plan_box(element), band, space, limit,
            values["detail_reach"], prefer)
        if node in network.conduit_fed and not conduit_level(
                get_level_name(element), values):
            network.unfeed_conduit(node)    # basement: along the trays
        network.note("equipment", {"key": key, "name": get_name(element),
                                   "level": get_level_name(element),
                                   "node": node, "how": how})
        if how is None:
            unreachable.append((element, "no cable tray in the model"))
            continue
        attached[key] = (node, how)

    straight_up = not busbar and values.get("straight_up", True)
    on_busbar = set()
    if busbar_sources and getattr(network, "prefer_busbar", False):
        # feeders from the busbar boards keep to the busbar between levels
        on_busbar = set(busbar_sources)
    if straight_up:
        # another level: an imaginary vertical line from the source (or the
        # destination) straight up / down to the trays of the levels between
        targets = straight_targets(
            [item for item in connections
             if element_id_value(item[0].Id) not in on_busbar],
            element_levels, bands)
        for key in sorted(targets):
            if key not in attached:
                continue
            network.attach_straight(
                attached[key][0], element_points[key],
                bands.band.get(element_levels[key]),
                [bands.band[other] for other in sorted(
                    targets[key], key=lambda item: bands.height[item])],
                values["branch_max"])
    if not busbar:
        # tray ends butted against the side of another tray, small gaps
        network.join_open_ends(values["bridge_gap"])
        # two layers of trays: drop from one to the other where they cross
        network.set_attr("level_bands",
                         [list(level) for level in bands.band.values()])
        network.link_crossings(TIER_GAP_MM)
    network.finalize()
    # A gap in a busbar (a piece or fitting left out) is joined end on only,
    # never sideways across to another busbar running alongside it.
    if busbar:
        network.set_attr("edge_tag", {"busbar": True})     # a gap in the busbar
        network.bridge_gaps(max(values["bridge_gap"], BUSBAR_BRIDGE_MM),
                            facing=True)
        network.set_attr("edge_tag", None)
    else:
        if getattr(network, "prefer_busbar", False):
            # the busbar's own gaps first, as on the busbar alone
            network.set_attr("edge_tag", {"busbar": True})
            network.bridge_gaps(max(values["bridge_gap"], BUSBAR_BRIDGE_MM),
                                busbar_only=True, facing=True)
            network.set_attr("edge_tag", None)
        network.bridge_gaps(values["bridge_gap"])
    if getattr(network, "prefer_busbar", False):
        network.weight_cable_after_busbar(CABLE_AFTER_BUSBAR_WEIGHT)

    by_source = {}
    for source, destination, circuit in connections:
        by_source.setdefault(element_id_value(source.Id), []).append(
            (source, destination, circuit))

    routes = []
    cancelled = False
    progress = open_progress(
        u"Measuring busbar routes  ({value} of {max_value} boards)"
        if busbar else
        u"Measuring cable routes  ({value} of {max_value} panels)")
    try:
        total = max(len(by_source), 1)
        for index, (source_key, items) in enumerate(sorted(by_source.items())):
            if progress is not None:
                try:
                    progress.update_progress(index + 1, total)
                    if progress.cancelled:
                        cancelled = True
                        break
                except Exception:
                    pass
            if source_key not in attached:
                continue
            log_step(u"    from {} ({} route(s))".format(
                get_name(items[0][0]), len(items)))
            source_node, source_how = attached[source_key]
            reaches = {}
            for source, destination, circuit in items:
                destination_key = element_id_value(destination.Id)
                if destination_key not in attached:
                    continue
                destination_node, destination_how = attached[destination_key]
                # Same level: the shortest way along the trays. Another
                # level: straight up / down from the source (imaginary line)
                # to that level's trays and along them, into an LV conduit
                # where one goes to the equipment; the riser trays only if
                # there is no such way.
                source_level = element_levels.get(source_key)
                destination_level = element_levels.get(destination_key)
                mode = ("level" if source_level != destination_level
                        else "plain")
                if mode == "level" and straight_up \
                        and source_key not in on_busbar:
                    mode = "straight"
                # Another level: the imaginary line (into the LV conduit
                # where there is one, else straight to the equipment) -
                # never the risers. The first that is not an estimate, else
                # the shortest.
                attempts = (("straight", "straight_any") if mode == "straight"
                            else (mode,))
                found = []
                for attempt in attempts:
                    if attempt not in reaches:
                        reaches[attempt] = network.shortest_from(
                            source_node, mode=attempt,
                            band=None if busbar
                            else bands.band.get(source_level))
                    reach = reaches[attempt]
                    measurement = measure(network, reach, source_node,
                                          destination_node,
                                          values.get("add_drops", False))
                    if measurement is None:
                        continue
                    found.append((measurement["estimated"],
                                  measurement["total"], len(found), attempt,
                                  reach, measurement))
                    if not measurement["estimated"]:
                        break
                if found:
                    _, _, _, mode, reach, measurement = min(found)
                else:
                    mode = attempts[-1]
                    reach = reaches[mode]
                    measurement = None
                if busbar:
                    # a board on a floor the busbar does not reach is fed
                    # along the cable trays there, not straight up / down
                    jump = measurement is not None and any(
                        abs(rise) > feet(TOP_ENTRY_MM)
                        for _, rise in measurement.get("transfers", ()))
                    if (measurement is None or measurement["estimated"]
                            or measurement.get("backup") or jump):
                        unreachable.append((destination,
                                            u"no busbar path"))
                        continue
                if measurement is None:
                    measurement = measure_across_gap(
                        network, reach, source_node, destination_node,
                        values.get("add_drops", False))
                if not busbar:
                    # close together: never a long way round - straight
                    # up / down to its height and across
                    direct = take_direct(measurement,
                                         element_points.get(source_key),
                                         element_points.get(destination_key),
                                         values["branch_max"])
                    if direct is not None:
                        measurement = direct
                if measurement is None:
                    unreachable.append((
                        destination,
                        u"no continuous path from {} along the trays. If it "
                        u"is on another level: put a shaft opening (or a "
                        u"room / space named shaft or riser) where the trays "
                        u"rise, or model the vertical tray. Otherwise draw a "
                        u"detail line across the gap".format(
                            get_name(source))))
                    continue
                route = make_route(source, destination, circuit,
                                   measurement, (source_how, destination_how))
                # the cost the path was chosen by: the busbar giving the
                # cheapest route wins where several could feed a board
                route["weight"] = reach["distances"].get(destination_node,
                                                         route["total"])
                route["jump"] = (measurement.get("jump", 0.0)
                                 + measurement.get("jump_vertical", 0.0))
                if measurement.get("busbar", 0.0) > EPSILON:
                    mark_busbar_route(route, measurement,
                                      getattr(network, "busbar_name", None),
                                      bands)
                route["legs"] = legs_text(measurement.get("legs", []), bands)
                route["leg_list"] = measurement.get("legs", [])
                route["level_marks"] = level_marks(bands, measurement)
                network.note("route", {
                    "source": route["source_name"],
                    "destination": route["destination_name"],
                    "source_node": source_node,
                    "destination_node": destination_node, "mode": mode,
                    "total_m": round(metres(route["total"]), 2),
                    "legs": route["legs"], "note": route["note"]})
                routes.append(route)
            reach = None
    finally:
        close_progress(progress)
    routes.sort(key=lambda item: (item["source_name"].lower(),
                                  item["destination_name"].lower()))
    if network.calls is not None:
        network.note("bands", {"bands": bands.band,
                               "names": getattr(bands, "names", None)})
        save_debug(network, busbar)
    return {"routes": routes, "unreachable": unreachable, "bands": bands,
            "cancelled": cancelled}


def mark_busbar_route(route, measurement, name=None, bands=None):
    """A feeder on the busbar: all the way, or on the busbar where it is
    and along the cable trays where it is not (to the busbar on another
    floor, or from the tap-off to the board). name: the busbar's name
    (BB-A1-02)."""
    busbar = measurement.get("busbar", 0.0)
    run = measurement.get("busbar_run", 0.0)
    cable_tray = max(measurement["tray"] - run, 0.0)
    cable_rise = max(measurement["riser"] - (busbar - run), 0.0)
    route["busbar"] = busbar
    route["busbar_run"] = run
    route["busbar_name"] = name or u""
    label = u"busbar {} (bus duct)".format(name) if name else \
        u"busbar (bus duct)"
    notes = [note for note in route["note"].split("; ")
             if note and note != "through shaft"]

    def level_of(z):
        if z is None or bands is None:
            return u""
        try:
            return u" on " + level_name_of_height(bands, z)
        except Exception:
            return u""

    before = measurement.get("cable_before", 0.0)
    after = measurement.get("cable_after", 0.0)
    if cable_tray + cable_rise > feet(100.0) or measurement.get("tap", 0.0) \
            > EPSILON:
        route["via"] = "busbar + tray"
        first = u"{} {:.2f} m".format(label, metres(busbar))
        if after > feet(100.0):
            first += (u" to the tap-off{}, then cable {:.2f} m along the "
                      u"cable trays to the board".format(
                          level_of(measurement.get("busbar_exit")),
                          metres(after)))
        elif before > feet(100.0):
            first += u" to the board"
        else:
            first += u" (with {:.2f} m of cable along the cable trays)" \
                .format(metres(cable_tray + cable_rise
                               + measurement.get("tap", 0.0)))
        if before > feet(100.0):
            first = (u"cable {:.2f} m along the cable trays to the busbar{}, "
                     u"then {}".format(
                         metres(before),
                         level_of(measurement.get("busbar_entry")), first))
    else:
        route["via"] = "busbar"
        first = u"along the " + label
        if busbar - run > EPSILON:
            first += u", up the busbar riser"
    route["note"] = u"; ".join([first] + notes)


def nearest_busbar(network, point):
    """(distance plan + vertical, segment index) of the busbar nearest
    this point, or None."""
    best = None
    for index, segment in enumerate(network.segments):
        if segment["kind"] != "tray":
            continue
        t = parameter_on(segment["a"], segment["b"], point)
        near = lerp(segment["a"], segment["b"], t)
        gap = plan_distance(near, point) + abs(near[2] - point[2])
        if best is None or gap < best[0]:
            best = (gap, index)
    return best


def busbar_diagnosis(networks, source, destination):
    """Why a feeder found no busbar path, in words. networks: the busbar
    network(s) it could run on; the busbar nearest the destination board
    is the one looked at."""
    if not isinstance(networks, (list, tuple)):
        networks = [networks]
    networks = [network for network in networks
                if network is not None and network.tray_count]
    if not networks:
        return u"no busbar near the boards"
    target = equipment_point(destination)

    def nearness(network):
        found = (nearest_busbar(network, target) if target is not None
                 else None)
        return found[0] if found is not None else float("inf")

    network = min(networks, key=nearness)
    if not getattr(network, "finalized", False):
        network.finalize()
    try:
        component = network.components()[0]
    except Exception:
        component = {}
    name = getattr(network, "busbar_name", None)
    parts = []
    groups = []
    for element in (source, destination):
        point = equipment_point(element)
        found = nearest_busbar(network, point) if point is not None else None
        if found is None:
            return u"no busbar near the boards"
        gap, index = found
        groups.append(component.get(network.segments[index]["stations"][0][1]))
        parts.append(u"{} is {:.1f} m from the nearest busbar{}{}".format(
            get_name(element), metres(gap), u" " + name if name else u"",
            u" (more than {:g} m: not taken as fed off it)".format(
                BUSBAR_TAP_MM / 1000.0)
            if gap > feet(BUSBAR_TAP_MM) else u""))
    if groups[0] is None or groups[0] != groups[1]:
        parts.append(u"the busbar near {} is not joined to the busbar near "
                     u"{} - a gap, a missing fitting or a riser not reaching "
                     u"the level".format(get_name(source),
                                         get_name(destination)))
    return u", ".join(parts)


def is_board_feeder(source, destination, info=None):
    """Runs on the busbar: every circuit from a busbar as it is in the Revit
    circuits (a board named BB-A1-02 - its tap-offs), and a feeder from the
    main board (MDB) to a board."""
    try:
        if board_busbar(source, info) is not None:
            return True
        return (MDB_PATTERN.search(get_name(source) or u"") is not None
                and destination_type(destination) == "panel")
    except Exception:
        return False


def measure_all(values, detail_lines, bands, connections, info=None):
    """Feeders to boards from the MDB, or from a busbar board (BB-A1-02),
    run on the busbar (bus duct) where one joins the two. Each busbar
    (named by ELE_SequenceNumber) is measured on its own: a busbar board's
    feeders on its own busbar, an MDB's feeders on the busbar giving the
    best route. Every other cable, and a feeder no busbar reaches, runs on
    the cable trays. info: busbar_info, if already worked out. Returns
    (cable tray network, result)."""
    use_busbar = busbar_settings(values)[0]
    if info is None:
        reset_busbar_caches()
        if use_busbar:
            info = busbar_info(values)
    if not use_busbar:
        info = None
    network = build_network(values, detail_lines, bands)
    feeders = []
    others = []
    for item in connections:
        if use_busbar and is_board_feeder(item[0], item[1], info):
            feeders.append(item)
        else:
            others.append(item)

    def key(source, destination, circuit):
        return (element_id_value(source.Id),
                element_id_value(destination.Id), circuit)

    def keep_best(best, routes, only_busbar=False):
        for route in routes:
            # a route that uses no busbar, or gets there only by jumping a
            # gap or with a branch too long, is not a busbar route
            if only_busbar and (not route.get("via")
                                or route.get("jump", 0.0) > EPSILON
                                or route["estimated"]):
                continue
            item_key = key(route["source"], route["destination"],
                           route["circuit"])
            if (item_key not in best
                    or route["weight"] < best[item_key]["weight"]):
                best[item_key] = route

    candidates = {}
    groups = []
    for item in feeders:
        candidates[key(*item)] = feeder_busbars(item[0], item[1], info)
        for group in candidates[key(*item)]:
            if group not in groups:
                groups.append(group)
    busbar_networks = {}
    best = {}
    cancelled = False
    if feeders and info and info["trays"]:
        for group in groups:
            subset = [item for item in feeders
                      if group in candidates[key(*item)]]
            busbar_network = build_busbar_network(values, bands, group, info)
            busbar_networks[group] = busbar_network
            if not busbar_network.tray_count:
                continue
            found = measure_connections(busbar_network, values, bands,
                                        subset, busbar=True)
            if found["cancelled"]:
                cancelled = True
                break
            keep_best(best, found["routes"])
    missed = [item for item in feeders if key(*item) not in best]
    # A board the busbar does not reach: the feeder runs on the busbar to
    # the tap-off nearest the board, then along the cable trays.
    if missed and not cancelled:
        # a feeder that could run on several busbars tries the two that
        # come nearest its board (each try is a whole cable tray network)
        nearest = {}
        for item in missed:
            options = [group for group in candidates[key(*item)]
                       if getattr(busbar_networks.get(group), "tray_count",
                                  0)]
            point = equipment_point(item[1]) if len(options) > 2 else None
            if point is not None:
                options.sort(key=lambda group: (nearest_busbar(
                    busbar_networks[group], point) or (float("inf"),))[0])
                options = options[:2]
            nearest[key(*item)] = options
        partly = {}
        for group in groups:
            subset = [item for item in missed
                      if group in nearest[key(*item)]]
            if not subset or not getattr(busbar_networks.get(group),
                                         "tray_count", 0):
                continue
            feeder_network = build_network(values, detail_lines, bands,
                                           with_busbar=True,
                                           busbar_group=group, info=info)
            found = measure_connections(
                feeder_network, values, bands, subset,
                busbar_sources=set(element_id_value(item[0].Id)
                                   for item in subset))
            # a whole cable tray network for each busbar: let it go before
            # the next one is built
            feeder_network = None
            collect_garbage()
            if found["cancelled"]:
                cancelled = True
                break
            keep_best(partly, found["routes"], only_busbar=True)
        best.update(partly)
        missed = [item for item in missed if key(*item) not in best]
    busbar_routes = list(best.values())
    if cancelled:
        result = {"routes": busbar_routes, "unreachable": [], "bands": bands,
                  "cancelled": True}
    else:
        result = measure_connections(network, values, bands, others + missed)
        if any(busbar_network.tray_count
               for busbar_network in busbar_networks.values()):
            missed_keys = set(key(*item) for item in missed)
            for route in result["routes"]:
                item_key = key(route["source"], route["destination"],
                               route["circuit"])
                if item_key not in missed_keys:
                    continue
                route["note"] = u"; ".join(
                    note for note in (
                        u"CHECK - no busbar path, measured along the "
                        u"cable trays: " + busbar_diagnosis(
                            [busbar_networks[group]
                             for group in candidates.get(item_key, [])
                             if group in busbar_networks],
                            route["source"], route["destination"]),
                        route["note"]) if note)
        result["routes"] = sorted(
            busbar_routes + result["routes"],
            key=lambda item: (item["source_name"].lower(),
                              item["destination_name"].lower()))
    # the busbar network with the most runs stands for all of them where a
    # single one is asked for
    result["busbar_networks"] = busbar_networks
    result["busbar_network"] = max(
        busbar_networks.values(), key=lambda item: item.tray_count) \
        if busbar_networks else None
    result["busbar_info"] = info
    result["busbar_lengths"] = (busbar_lengths(values, bands, info)
                                if info and info["trays"] else [])
    boards = set()
    for source, destination, _ in feeders:
        for element in (source, destination):
            if board_busbar(element, info) is not None:
                boards.add(get_name(element))
    result["busbar_boards"] = sorted(boards)
    result["busbar_routes"] = len(busbar_routes)
    result["busbar_partly"] = len([route for route in busbar_routes
                                   if route.get("via") == "busbar + tray"])
    result["busbar_feeders"] = len(feeders)
    return network, result


_LEVEL_NAMES = {}


def level_name_of_height(bands, z):
    level_id = bands.band_of_height(z)
    if level_id is None:
        return u"?"
    if level_id not in _LEVEL_NAMES:
        try:
            _LEVEL_NAMES[level_id] = doc.GetElement(ElementId(level_id)).Name
        except Exception:
            _LEVEL_NAMES[level_id] = u"?"
    return _LEVEL_NAMES[level_id]


def level_name_of_id(level_id):
    if level_id not in _LEVEL_NAMES:
        try:
            _LEVEL_NAMES[level_id] = doc.GetElement(ElementId(level_id)).Name
        except Exception:
            _LEVEL_NAMES[level_id] = u"?"
    return _LEVEL_NAMES[level_id]


def level_marks(bands, measurement):
    """(height, level name) of the levels a route passes, for its sketch."""
    heights = [z for _, _, z_from, z_to in measurement.get("legs", [])
               for z in (z_from, z_to) if z]
    heights += [point[2] for _, points in measurement.get("pieces", [])
                for point in points]
    if not heights:
        return []
    low, high = min(heights), max(heights)
    marks = []
    for level_id, height in bands.height.items():
        if low - feet(4500.0) <= height <= high + feet(500.0):
            marks.append((height, level_name_of_id(level_id)))
    marks.sort()
    # several levels at almost the same height: keep the first name
    kept = []
    for height, name in marks:
        if kept and height - kept[-1][0] < feet(1000.0):
            continue
        kept.append((height, name))
    return kept


def legs_text(legs, bands, run_word=u"tray"):
    """'B02: tray 35.2 m > up 9.5 m to MEZZ > MEZZ: tray 62.0 m > ...'."""
    merged = []         # [kind, length, z from, z to, level]
    for kind, length, z_from, z_to in legs:
        level = (level_name_of_height(bands, z_from)
                 if kind in ("tray", "busbar") else None)
        if merged:
            last = merged[-1]
            same_way = kind == "rise" and last[0] == "rise" and (
                (z_to - z_from) * (last[3] - last[2]) >= 0)
            if last[0] == kind and (kind in ("branch", "gap", "tap")
                                    or same_way
                                    or (kind in ("tray", "busbar")
                                        and last[4] == level)):
                last[1] += length
                last[3] = z_to
                continue
        merged.append([kind, length, z_from, z_to, level])
    parts = []
    for kind, length, z_from, z_to, level in merged:
        if metres(length) < 0.05:
            continue
        if kind in ("tray", "busbar"):
            parts.append(u"{}: {} {:.1f} m".format(
                level, u"busbar" if kind == "busbar" else run_word,
                metres(length)))
        elif kind == "tap":
            parts.append(u"tap-off to cable tray {:.1f} m".format(
                metres(length)))
        elif kind == "rise":
            parts.append(u"{} {:.1f} m to {}".format(
                u"up" if z_to > z_from else u"down", metres(length),
                level_name_of_height(bands, z_to)))
        elif kind == "gap":
            parts.append(u"GAP {:.1f} m".format(metres(length)))
        else:
            parts.append(u"branch {:.1f} m".format(metres(length)))
    return u" > ".join(parts)


# =============================================================================
# Export
# =============================================================================
EXPORT_HEADER = (
    "Source panel", "Source level", "Destination", "Load name",
    "Destination level", "Type", "Destination comments", "Destination type comments",
    "Destination family : type", "Circuit", "Tray route (m)",
    "Level difference / riser (m)", "Branch to equipment (m)",
    "Vertical drops (m)",
    "Total length (m)", "Note", "Route (level by level)",
)


def export_rows(routes):
    rows = []
    for route in routes:
        rows.append((
            route["source_name"], route["source_level"],
            route["destination_name"], route.get("load_name", u""),
            route["destination_level"],
            route["type"], route["comments"], route["type_comments"],
            route["family_type"], route["circuit"],
            round(metres(route["tray"]), 2),
            round(metres(route["riser"]), 2),
            round(metres(route["branch"]), 2),
            round(metres(route["drops"]), 2),
            round(metres(route["total"]), 2),
            route["note"],
            route.get("legs", u""),
        ))
    return rows


def csv_value(value):
    if value is None:
        text = u""
    elif isinstance(value, float):
        text = u"{:.2f}".format(value)
    else:
        text = u"{}".format(value)
    if any(character in text for character in (u",", u'"', u"\n", u"\r")):
        return u'"{}"'.format(text.replace(u'"', u'""'))
    return text


def write_csv(path, header, rows):
    import codecs
    lines = [u",".join(csv_value(item) for item in header)]
    for row in rows:
        lines.append(u",".join(csv_value(item) for item in row))
    stream = codecs.open(path, "w", "utf-8-sig")
    try:
        stream.write(u"\r\n".join(lines) + u"\r\n")
    finally:
        stream.close()
    return path


def default_export_name():
    name = "Panel cable routes"
    try:
        if doc.Title:
            name = "{} - panel cable routes".format(doc.Title)
    except Exception:
        pass
    return "{}.csv".format(name.replace(":", "-"))


def ask_export_path():
    try:
        return forms.save_file(file_ext="csv",
                               default_name=default_export_name())
    except Exception:
        return None


def open_in_excel(path):
    from System import Activator, Type
    excel_type = Type.GetTypeFromProgID("Excel.Application")
    if excel_type is None:
        raise Exception("Excel is not installed on this machine.")
    excel = Activator.CreateInstance(excel_type)
    excel.Visible = True
    workbook = excel.Workbooks.Open(path)
    sheet = workbook.ActiveSheet
    for step in (
            lambda: sheet.Rows[1].Font.__setattr__("Bold", True),
            lambda: sheet.UsedRange.AutoFilter(),
            lambda: sheet.Columns.AutoFit(),
            lambda: excel.ActiveWindow.__setattr__("SplitRow", 1),
            lambda: excel.ActiveWindow.__setattr__("FreezePanes", True)):
        try:
            step()
        except Exception:
            pass
    try:
        xlsx_path = path[:-4] + ".xlsx" if path.lower().endswith(".csv") \
            else path + ".xlsx"
        workbook.SaveAs(xlsx_path, 51)
        return xlsx_path
    except Exception:
        return None


def report_lines(result, values, network):
    routes = result["routes"]
    estimated = [route for route in routes if route["estimated"]]
    with_detail = [route for route in routes if route["detail"] > EPSILON]
    lines = [
        "Routes measured: {}".format(len(routes)),
        "  {} follow detail lines for part of the way".format(
            len(with_detail)),
        "  {} to CHECK (no tray on the level / branch over {:g} mm)".format(
            len(estimated), values["branch_max"]),
        "  {} go through a shaft to another level".format(
            len([route for route in routes if route["riser"] > EPSILON])),
        "",
        "Total = tray route + riser (shaft) + branch from tray to equipment "
        "+ vertical drops. No allowance is added.",
        "",
        "Network: {} tray(s), {} fitting(s), {} detail line piece(s), "
        "{} detail line end(s) joined to a tray.".format(
            network.tray_count, network.fitting_count, network.detail_count,
            network.link_count),
        "Connection tolerance {:g} mm; tray gaps up to {:g} mm closed "
        "({} closed, {:.2f} m in all).".format(
            values["tolerance"], values["bridge_gap"], network.gap_edges,
            metres(network.gap_length)),
        "Branch from the nearest tray on the equipment's level (flagged over "
        "{:g} mm), unless a detail line ends within {:g} mm of it.".format(
            values["branch_max"], values["detail_reach"]),
        "Risers joining the levels: {} vertical cable tray stack(s); {} "
        "named shaft(s) / opening(s) with cable trays used{}".format(
            getattr(network, "riser_tray_count", 0),
            getattr(network, "named_shafts_used", 0),
            u"; {} without cable trays ignored".format(
                network.named_shafts_ignored)
            if getattr(network, "named_shafts_ignored", 0) else u""),
        "Detail lines used: {}".format(
            "all styles" if values["detail_style"] == ANY_STYLE
            else values["detail_style"]),
    ]
    busbar_line = busbar_summary(result, values)
    if busbar_line:
        lines.append(busbar_line)
    return _finish_report_lines(lines, result, network, routes)


def busbar_summary(result, values):
    """One line on the busbar: what was found (each busbar level by level,
    to check against the model), and the feeders on it."""
    if not values.get("busbar"):
        return u""
    info = result.get("busbar_info") or {}
    if not info.get("trays"):
        return (u"Busbar: NO BUSBAR FOUND - no cable tray whose name, "
                u"service type, comments or other text has: {}. Feeders "
                u"from the MDB measured along the cable trays.".format(
                    values.get("busbar_words", DEFAULT_BUSBAR_WORDS)))
    names = info.get("names", {})
    shown = u", ".join(u"{} ({})".format(name, count) for name, count in
                       sorted(names.items(), key=lambda item: -item[1])[:3])
    lengths = result.get("busbar_lengths") or []
    text = u"Busbar: {} busbar run(s) [{}]{}".format(
        info["trays"], shown,
        u", told apart by their ELE_SequenceNumber" if info.get("named")
        and len(info.get("groups", {})) > 1 else u"")
    if lengths:
        text += u" - " + u";  ".join(busbar_length_text(item)
                                    for item in lengths)
    text += u"."
    boards = result.get("busbar_boards") or []
    if boards:
        text += u" Busbar board(s) in the circuits: {}.".format(
            u", ".join(boards[:6]) + (u" +{}".format(len(boards) - 6)
                                       if len(boards) > 6 else u""))
    feeders = result.get("busbar_feeders", 0)
    if not feeders:
        text += u" No feeder from the MDB or a busbar board to a board here."
    else:
        text += (u" {} of {} feeder(s) from the MDB / busbar board(s) on the "
                 u"busbar ({} of them on to the board along the cable trays "
                 u"from a tap-off){}.".format(
                     result.get("busbar_routes", 0), feeders,
                     result.get("busbar_partly", 0),
                     u"; the rest along the cable trays (flagged CHECK)"
                     if result.get("busbar_routes", 0) < feeders else u""))
    return text


def _finish_report_lines(lines, result, network, routes):
    if network.component_count > 1:
        lines.append(
            "Note: the trays + detail lines form {} separate groups. Routes "
            "cannot cross between groups - draw a detail line across each "
            "gap.".format(network.component_count))
    if routes:
        longest = max(routes, key=lambda item: item["total"])
        lines.append("")
        lines.append("Longest route: {:.2f} m  {}".format(
            metres(longest["total"]), route_title(longest)))
    lines.append("Not reached: {}".format(
        len(result["unreachable"]) or "none"))
    if result["cancelled"]:
        lines.append("The run was cancelled - this is a partial set.")
    return lines


# =============================================================================
# SETUP DIALOG
# =============================================================================
COMMON_STYLES = """
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="16,14"/>
    </Style>
    <Style x:Key="CardTitle" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
      <Setter Property="Margin" Value="0,0,0,12"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,0,0,5"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,4,0,0"/>
    </Style>
    <Style TargetType="CheckBox">
      <Setter Property="Margin" Value="0,0,0,8"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style x:Key="PrimaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="18,0"/>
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
      <Setter Property="Padding" Value="14,0"/>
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
"""

SETUP_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Cable Route Pro" Width="860" SizeToContent="Height"
        ResizeMode="NoResize" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" Background="#F1F4F9"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B">
  <Window.Resources>
""" + COMMON_STYLES + """
  </Window.Resources>
  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <Border Grid.Row="0" Padding="24,16" Background="#1E3A8A">
      <StackPanel>
        <TextBlock Text="Panel Cable Route Pro" FontSize="20"
                   FontWeight="SemiBold" Foreground="White"/>
        <TextBlock Text="Cable length from source panel to destination, along the cable trays and your detail lines"
                   FontSize="12" Foreground="#DBEAFE" Margin="0,2,0,0"/>
      </StackPanel>
    </Border>

    <Grid Grid.Row="1" Margin="20,16,20,8">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="14"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <StackPanel Grid.Column="0">
        <Border Style="{StaticResource Card}" Margin="0,0,0,14">
          <StackPanel>
            <TextBlock Text="1  Source panels" Style="{StaticResource CardTitle}"/>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="Auto"/>
              </Grid.ColumnDefinitions>
              <Border Background="#F8FAFC" BorderBrush="#E2E8F0"
                      BorderThickness="1" CornerRadius="6" Padding="10,8">
                <TextBlock x:Name="tbPanelScope" TextWrapping="Wrap"/>
              </Border>
              <Button x:Name="btnChoosePanels" Grid.Column="2"
                      Content="Choose..." Style="{StaticResource SecondaryButton}"/>
            </Grid>
            <TextBlock Text="2  Destinations (from each panel's circuits)"
                       Style="{StaticResource CardTitle}" Margin="0,16,0,10"/>
            <CheckBox x:Name="cbFeeds" Content="Panels / boards it feeds"/>
            <CheckBox x:Name="cbEquipment" Content="Equipment (mechanical, specialty, generic models)"/>
            <CheckBox x:Name="cbIsolators" Content="Isolators"/>
            <CheckBox x:Name="cbOther" Content="Lights, sockets and other devices (many rows)"/>
            <Border Background="#EFF6FF" CornerRadius="6" Padding="10,8"
                    Margin="0,6,0,0">
              <StackPanel>
                <TextBlock TextWrapping="Wrap" Foreground="#1E3A8A"
                           Text="Just one route? Pick the source panel, then the destination(s), in the model."/>
                <Button x:Name="btnPick" Content="Pick in model..."
                        HorizontalAlignment="Left" Margin="0,8,0,0"
                        Style="{StaticResource SecondaryButton}"/>
              </StackPanel>
            </Border>
            <Border Background="#F5F3FF" CornerRadius="6" Padding="10,8"
                    Margin="0,6,0,0">
              <StackPanel>
                <TextBlock TextWrapping="Wrap" Foreground="#4C1D95"
                           Text="Whole distribution from the MDB: every SMDB, DB and isolator it feeds (no lights or sockets), with cable lengths, to Excel and a PDF with the single-line diagram."/>
                <Grid Margin="0,8,0,0">
                  <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="*"/>
                    <ColumnDefinition Width="10"/>
                    <ColumnDefinition Width="Auto"/>
                  </Grid.ColumnDefinitions>
                  <Border Background="White" BorderBrush="#DDD6FE"
                          BorderThickness="1" CornerRadius="6" Padding="10,6">
                    <TextBlock x:Name="tbTreeLevels" TextWrapping="Wrap"
                               ToolTip="Only the boards and isolators on these levels are reported, with the boards that feed them (so each route from the MDB stays complete)."/>
                  </Border>
                  <Button x:Name="btnTreeLevels" Grid.Column="2"
                          Content="Levels..." Style="{StaticResource SecondaryButton}"/>
                </Grid>
                <Grid Margin="0,6,0,0">
                  <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="*"/>
                    <ColumnDefinition Width="10"/>
                    <ColumnDefinition Width="Auto"/>
                  </Grid.ColumnDefinitions>
                  <Border Background="White" BorderBrush="#DDD6FE"
                          BorderThickness="1" CornerRadius="6" Padding="10,6">
                    <TextBlock x:Name="tbTreeBoards" TextWrapping="Wrap"
                               ToolTip="Only these boards are reported, with the route to each from the MDB (the boards feeding it)."/>
                  </Border>
                  <Button x:Name="btnTreeBoards" Grid.Column="2"
                          Content="Boards..." Style="{StaticResource SecondaryButton}"/>
                </Grid>
                <CheckBox x:Name="cbTreeDownstream" Margin="0,6,0,0"
                          IsChecked="True"
                          Content="Also what the chosen boards feed (their DBs and isolators)"/>
                <CheckBox x:Name="cbTreeMdbOnly" Margin="0,6,0,0"
                          Content="MDB and its directly connected elements only"
                          ToolTip="Only what is on the MDB's own circuits: SMDBs / DBs (along the busbar), isolators, chillers, pumps and any other load - and the boards on a busbar board (BB-A1-02) it feeds. Nothing further down."/>
                <CheckBox x:Name="cbTreeView" Margin="0,8,0,0"
                          Content="Also draw the single-line diagram in a Revit drafting view"/>
                <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                  <Button x:Name="btnTree" Content="Distribution tree from MDB..."
                          Style="{StaticResource SecondaryButton}"/>
                  <Button x:Name="btnQuick" Content="Quick check..."
                          Margin="8,0,0,0" Style="{StaticResource SecondaryButton}"
                          ToolTip="Pick a board (or the MDB / a busbar board, for every board it feeds): its feeder lengths are measured and shown at once - no file is written unless you ask."/>
                </StackPanel>
              </StackPanel>
            </Border>
          </StackPanel>
        </Border>
      </StackPanel>

      <StackPanel Grid.Column="2">
        <Border Style="{StaticResource Card}" Margin="0,0,0,14">
          <StackPanel>
            <TextBlock Text="3  Trays and detail lines" Style="{StaticResource CardTitle}"/>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <Grid.RowDefinitions>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="Auto"/>
              </Grid.RowDefinitions>
              <StackPanel Grid.Column="0" Grid.Row="0" Margin="0,0,0,10">
                <TextBlock Text="Connection tolerance (mm)" Style="{StaticResource Label}"/>
                <TextBox x:Name="tbTolerance"
                         ToolTip="Tray ends and detail line ends this close count as joined."/>
              </StackPanel>
              <StackPanel Grid.Column="2" Grid.Row="0" Margin="0,0,0,10">
                <TextBlock Text="Close tray gaps up to (mm)" Style="{StaticResource Label}"/>
                <TextBox x:Name="tbBridge"
                         ToolTip="Small modelling gaps between tray runs are closed (at their real length). Larger gaps need a detail line. 0 = off."/>
              </StackPanel>
              <StackPanel Grid.Column="0" Grid.Row="1" Margin="0,0,0,10">
                <TextBlock Text="Longest branch from tray (mm)" Style="{StaticResource Label}"/>
                <TextBox x:Name="tbBranchMax"
                         ToolTip="The cable leaves the nearest tray on the equipment's level and runs straight to it. Branches longer than this are still measured but flagged CHECK."/>
              </StackPanel>
              <StackPanel Grid.Column="2" Grid.Row="1" Margin="0,0,0,10">
                <TextBlock Text="Detail line to equipment (mm)" Style="{StaticResource Label}"/>
                <TextBox x:Name="tbDetailReach"
                         ToolTip="A detail line ending within this distance of the equipment (in plan) connects to it, and the route follows the detail line instead of the straight branch."/>
              </StackPanel>
              <StackPanel Grid.Column="0" Grid.Row="2">
                <TextBlock Text="Tray to shaft (mm)" Style="{StaticResource Label}"/>
                <TextBox x:Name="tbShaftReach"
                         ToolTip="On each level, the tray within this distance of a shaft (shaft opening, or a room / space named shaft or riser) rises through it to the next level."/>
              </StackPanel>
            </Grid>
            <TextBlock Text="Detail lines to follow (line style)"
                       Style="{StaticResource Label}" Margin="0,10,0,5"/>
            <ComboBox x:Name="cmbStyle"
                      ToolTip="Pick the line style you draw cable routes with, so other detail lines are ignored."/>
            <TextBlock Style="{StaticResource Hint}"
                       Text="Without detail lines the cable branches straight off the nearest tray to each item. To force a different path, draw a detail line in plan: start it ON the tray, end it AT the equipment. The red lines this tool draws are never used. With &lt;Any line style&gt;, lines over 30 m are ignored and the trays are preferred - pick your cable route line style to use every line of it."/>
            <CheckBox x:Name="cbBusbar" Margin="0,12,0,0"
                      Content="Feeders from the MDB / busbar board to boards follow the busbar (bus duct)"
                      ToolTip="Every circuit from a busbar board (name starting with BB-, e.g. BB-A1-02), and feeders to SMDBs / DBs from the MDB, are measured along the busbar runs and busbar risers - each busbar (its ELE_SequenceNumber) on its own. On a floor the busbar does not reach, the route leaves the busbar at a tap-off and goes on along the cable trays. Where the busbar cannot be used at all, the cable trays are used and the row is flagged CHECK. Other cables never run in a busbar."/>
            <TextBlock Text="Busbar family / type names contain (comma separated)"
                       Style="{StaticResource Label}" Margin="20,6,0,5"
                       IsEnabled="{Binding IsChecked, ElementName=cbBusbar}"/>
            <TextBox x:Name="tbBusbarWords" Margin="20,0,0,0"
                     IsEnabled="{Binding IsChecked, ElementName=cbBusbar}"
                     ToolTip="Cable trays whose type name (or Service Type, comments, mark, ELE_SequenceNumber) has one of these words are busbar, e.g. type ELE-CTF-Busbar-CH2 or Service Type BUD. Fittings joined to them are busbar too. Words of 4 letters or less match whole words only."/>
            <TextBlock Text="Busbar boards - names start with (comma separated)"
                       Style="{StaticResource Label}" Margin="20,6,0,5"
                       IsEnabled="{Binding IsChecked, ElementName=cbBusbar}"/>
            <TextBox x:Name="tbBusbarBoards" Margin="20,0,0,0"
                     IsEnabled="{Binding IsChecked, ElementName=cbBusbar}"
                     ToolTip="A board standing for the busbar in the Revit circuits, e.g. BB-A1-02: every circuit from it runs along the busbar (its own busbar, by ELE_SequenceNumber) to the tap-off, and along the cable trays on a floor the busbar does not reach."/>
            <TextBlock Text="Level changes - riser tray Service Type or Comments contain (comma separated)"
                       Style="{StaticResource Label}" Margin="0,12,0,5"/>
            <TextBox x:Name="tbRiserWords"
                     ToolTip="Only for a cable going to another level. Vertical cable trays whose Service Type has one of these words (e.g. RISER TO B1) are the risers: the cable goes up / down on them. Other vertical trays and shafts are used only where these do not go. Same-level cables follow the trays as before."/>
            <TextBlock Text="Level changes - LV conduit Comments contain (comma separated)"
                       Style="{StaticResource Label}" Margin="0,6,0,5"/>
            <TextBox x:Name="tbConduitWords"
                     ToolTip="Only for a cable going to another level. Conduits whose Comments have one of these words run from the tray to the final equipment: the cable leaves the tray into the conduit and follows it to the equipment. Same-level cables branch off the tray as before. Words of 4 letters or less match whole words only."/>
            <TextBlock Text="Level changes - LV conduits only for equipment on levels named (comma separated)"
                       Style="{StaticResource Label}" Margin="0,6,0,5"/>
            <TextBox x:Name="tbConduitLevels"
                     ToolTip="The LV conduits are used only for equipment on these levels (e.g. GF, GROUND). On the other levels (basements) the cable goes from the riser along the trays. Empty: every level."/>
            <CheckBox x:Name="cbStraight" Margin="0,8,0,0"
                      Content="Level changes - straight up / down at the source or destination (imaginary line), not the risers"
                      ToolTip="On: a cable to another level follows the trays and goes straight up / down once (an imaginary vertical line) - at the source to the trays of the other level, or under / over the destination - whichever is shorter. Ground-floor equipment with an LV conduit is entered through the conduit (straight to it if the conduit is not joined to a tray). The riser trays are never used. Same-level cables follow the trays and never go to another level. Off: level changes along the riser trays."/>
            <CheckBox x:Name="cbDebug" Margin="0,12,0,0"
                      Content="Save debug data (tray layout and routes, to send for checking wrong lengths)"
                      ToolTip="Writes PanelCableRoute_Pro_debug.json in your TEMP folder: tray and conduit centre lines, levels, equipment points and the routes found. Names of boards and equipment are included. Leave off normally."/>
            <CheckBox x:Name="cbDrops" Margin="0,12,0,0"
                      Content="Also add the vertical drop from tray to each panel / equipment"
                      ToolTip="Off: vertical length is added only for the level difference when the destination is on another level. On: the drop from tray height down to the panel / equipment connector is added at both ends too."/>
            <CheckBox x:Name="cbDraw"
                      Content="Offer to draw the routes as detail lines"
                      ToolTip="Along the tray: red 'Auto Cable Route - Red'. From the tray to the equipment, where there is no tray: 'Auto Cable Branch'. Each part is drawn in the plan view of its own level."/>
            <CheckBox x:Name="cbBranchOnly" Margin="20,0,0,8"
                      IsEnabled="{Binding IsChecked, ElementName=cbDraw}"
                      Content="Draw only the branch lines (where there is no tray)"/>
          </StackPanel>
        </Border>
        <Border Style="{StaticResource Card}">
          <StackPanel>
            <TextBlock Text="How the length is measured" Style="{StaticResource CardTitle}"/>
            <TextBlock TextWrapping="Wrap" Foreground="#334155"
                       Text="Total = tray route + level difference + branch (+ drops if ticked). The cable stays on the tray and leaves it at the point nearest the destination, then runs square to the tray to it (or along your detail line). Level difference is added only when the destination is on another level: the route rises through the risers that carry electrical cable trays (vertical cable trays) and follows any transfer trays on the way. Named shafts without cable trays are ignored. No allowance."/>
            <TextBlock x:Name="tbModelSummary" Style="{StaticResource Hint}"
                       Margin="0,10,0,0"/>
          </StackPanel>
        </Border>
      </StackPanel>
    </Grid>

    <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0"
            BorderThickness="0,1,0,0" Padding="20,12">
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="btnCancel" Content="Cancel" IsCancel="True"
                Style="{StaticResource SecondaryButton}" Margin="0,0,10,0"/>
        <Button x:Name="btnRun" Content="Measure routes" IsDefault="True"
                Style="{StaticResource PrimaryButton}"/>
      </StackPanel>
    </Border>
  </Grid>
</Window>
"""


class SetupWindow(forms.WPFWindow):

    def __init__(self, settings, panels, styles, summary):
        forms.WPFWindow.__init__(self, SETUP_XAML, literal_string=True)
        try:
            self.Title = u"{}   [{}]".format(self.Title, SCRIPT_VERSION)
        except Exception:
            pass
        self.panels = panels
        self.panel_ids = None
        self.tree_level_ids = None      # None: every level
        self.tree_board_ids = None      # None: every board
        self.values = None
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass
        self.cbFeeds.IsChecked = settings["dest_feeds"] == "1"
        self.cbEquipment.IsChecked = settings["dest_equipment"] == "1"
        self.cbIsolators.IsChecked = settings["dest_isolators"] == "1"
        self.cbOther.IsChecked = settings["dest_other"] == "1"
        self.cbDraw.IsChecked = settings["draw_lines"] == "1"
        self.cbDrops.IsChecked = settings["add_drops"] == "1"
        self.cbBranchOnly.IsChecked = settings["branch_only"] == "1"
        self.cbTreeView.IsChecked = settings["tree_view"] == "1"
        self.cbDebug.IsChecked = settings["debug"] == "1"
        self.cbBusbar.IsChecked = settings["busbar"] == "1"
        self.tbBusbarWords.Text = settings["busbar_words"]
        self.tbBusbarBoards.Text = settings["busbar_boards"]
        self.tbRiserWords.Text = settings["riser_words"]
        self.tbConduitWords.Text = settings["conduit_words"]
        self.tbConduitLevels.Text = settings["conduit_levels"]
        self.cbStraight.IsChecked = settings["straight_up"] == "1"
        self.tbTolerance.Text = settings["tolerance"]
        self.tbBridge.Text = settings["bridge_gap"]
        self.tbBranchMax.Text = settings["branch_max"]
        self.tbShaftReach.Text = settings["shaft_reach"]
        self.tbDetailReach.Text = settings["detail_reach"]
        selected = 0
        for index, name in enumerate([ANY_STYLE] + styles):
            item = ComboBoxItem()
            item.Content = name
            self.cmbStyle.Items.Add(item)
            if name == settings["detail_style"]:
                selected = index
        self.cmbStyle.SelectedIndex = selected
        self.tbModelSummary.Text = summary
        self.btnChoosePanels.Click += self.on_choose_panels
        self.btnTreeLevels.Click += self.on_tree_levels
        self.update_tree_levels_text()
        self.btnTreeBoards.Click += self.on_tree_boards
        self.update_tree_boards_text()
        self.btnPick.Click += self.on_pick
        self.btnTree.Click += self.on_tree
        self.btnQuick.Click += self.on_quick
        self.btnRun.Click += self.on_run
        self.btnCancel.Click += self.on_cancel
        self.update_scope_text()

    def update_scope_text(self):
        if self.panel_ids is None:
            self.tbPanelScope.Text = "All {} panel(s)".format(len(self.panels))
            return
        names = sorted(get_name(panel) for panel in self.panels
                       if element_id_value(panel.Id) in self.panel_ids)
        shown = ", ".join(names[:6])
        if len(names) > 6:
            shown += " and {} more".format(len(names) - 6)
        self.tbPanelScope.Text = "{} panel(s): {}".format(len(names), shown)

    def update_tree_levels_text(self):
        if not self.tree_level_ids:
            self.tbTreeLevels.Text = u"Levels: all"
            return
        names = [level.Name for level in model_levels()
                 if element_id_value(level.Id) in self.tree_level_ids]
        self.tbTreeLevels.Text = u"Levels: " + u", ".join(names)

    def update_tree_boards_text(self):
        if not self.tree_board_ids:
            self.tbTreeBoards.Text = u"Boards: all"
            self.cbTreeDownstream.IsEnabled = False
            return
        self.cbTreeDownstream.IsEnabled = True
        names = sorted(get_name(panel) for panel in self.panels
                       if element_id_value(panel.Id) in self.tree_board_ids)
        shown = u", ".join(names[:6])
        if len(names) > 6:
            shown += u" and {} more".format(len(names) - 6)
        self.tbTreeBoards.Text = u"Boards: " + shown

    def on_tree_boards(self, sender, args):
        labels = {}
        for panel in self.panels:
            label = u"{}   |   {}".format(get_name(panel),
                                         get_level_name(panel) or u"-")
            if label in labels:
                label += u"   |   ID {}".format(element_id_value(panel.Id))
            labels[label] = element_id_value(panel.Id)
        chosen = forms.SelectFromList.show(
            sorted(labels, key=lambda text: text.lower()),
            title="Distribution tree: boards to report (MDB, SMDB, DB)",
            button_name="Use these boards", multiselect=True)
        if chosen is not None:
            self.tree_board_ids = set(labels[label] for label in chosen) \
                or None
        self.update_tree_boards_text()

    def on_tree_levels(self, sender, args):
        labels = {}
        order = []
        for level in model_levels():
            label = u"{}   ({:+.2f} m)".format(level.Name,
                                              metres(elevation_of_level(level)))
            labels[label] = element_id_value(level.Id)
            order.append(label)
        chosen = forms.SelectFromList.show(
            order, title="Distribution tree: levels to report",
            button_name="Use these levels", multiselect=True)
        if chosen is not None:
            picked = set(labels[label] for label in chosen)
            self.tree_level_ids = (picked if picked
                                   and len(picked) < len(order) else None)
        self.update_tree_levels_text()

    def on_choose_panels(self, sender, args):
        labels = {}
        for panel in self.panels:
            label = u"{}  |  ID {}".format(get_name(panel),
                                          element_id_value(panel.Id))
            labels[label] = element_id_value(panel.Id)
        chosen = forms.SelectFromList.show(
            sorted(labels), title="Source panels", button_name="Use these",
            multiselect=True)
        if chosen:
            self.panel_ids = set(labels[label] for label in chosen) or None
        self.update_scope_text()

    @staticmethod
    def read_number(text, label, minimum=0.0):
        try:
            value = float(str(text).strip())
        except ValueError:
            raise ValueError("{} must be a number.".format(label))
        if math.isnan(value) or math.isinf(value) or value < minimum:
            raise ValueError("{} must be {:g} or more.".format(label, minimum))
        return value

    def collect(self, pick, tree=False):
        item = self.cmbStyle.SelectedItem
        values = {
            "pick": pick,
            "tree": tree,
            "dest_feeds": self.cbFeeds.IsChecked == True,
            "dest_equipment": self.cbEquipment.IsChecked == True,
            "dest_isolators": self.cbIsolators.IsChecked == True,
            "dest_other": self.cbOther.IsChecked == True,
            "draw_lines": self.cbDraw.IsChecked == True,
            "add_drops": self.cbDrops.IsChecked == True,
            "branch_only": self.cbBranchOnly.IsChecked == True,
            "tree_view": self.cbTreeView.IsChecked == True,
            "debug": self.cbDebug.IsChecked == True,
            "busbar": self.cbBusbar.IsChecked == True,
            "busbar_words": (self.tbBusbarWords.Text or u"").strip()
            or DEFAULT_BUSBAR_WORDS,
            "busbar_boards": (self.tbBusbarBoards.Text or u"").strip(),
            "riser_words": (self.tbRiserWords.Text or u"").strip(),
            "conduit_words": (self.tbConduitWords.Text or u"").strip(),
            "conduit_levels": (self.tbConduitLevels.Text or u"").strip(),
            "straight_up": bool(self.cbStraight.IsChecked),
            "panel_ids": self.panel_ids,
            "tree_levels": self.tree_level_ids,
            "tree_boards": self.tree_board_ids,
            "tree_downstream": self.cbTreeDownstream.IsChecked == True,
            "tree_mdb_only": self.cbTreeMdbOnly.IsChecked == True,
            "tolerance": self.read_number(self.tbTolerance.Text,
                                          "Connection tolerance", 1.0),
            "bridge_gap": self.read_number(self.tbBridge.Text,
                                           "Close tray gaps"),
            "branch_max": self.read_number(self.tbBranchMax.Text,
                                           "Longest branch from tray"),
            "shaft_reach": self.read_number(self.tbShaftReach.Text,
                                            "Tray to shaft"),
            "detail_reach": self.read_number(self.tbDetailReach.Text,
                                             "Detail line to equipment"),
            "detail_style": str(item.Content) if item is not None
            else ANY_STYLE,
        }
        if not pick and not tree and not (values["dest_feeds"] or values["dest_equipment"]
                             or values["dest_isolators"]
                             or values["dest_other"]):
            raise ValueError("Tick at least one kind of destination.")
        return values

    def on_run(self, sender, args):
        try:
            self.values = self.collect(False)
            self.Close()
        except ValueError as error:
            forms.alert(str(error), title=TITLE, warn_icon=True)

    def on_pick(self, sender, args):
        try:
            self.values = self.collect(True)
            self.Close()
        except ValueError as error:
            forms.alert(str(error), title=TITLE, warn_icon=True)

    def on_tree(self, sender, args):
        try:
            self.values = self.collect(False, True)
            self.Close()
        except ValueError as error:
            forms.alert(str(error), title=TITLE, warn_icon=True)

    def on_quick(self, sender, args):
        try:
            self.values = self.collect(False, True)
            self.values["tree"] = False
            self.values["quick"] = True
            self.Close()
        except ValueError as error:
            forms.alert(str(error), title=TITLE, warn_icon=True)

    def on_cancel(self, sender, args):
        self.values = None
        self.Close()


def values_to_settings(values):
    settings = {}
    for key in ("dest_feeds", "dest_equipment", "dest_isolators",
                "dest_other", "draw_lines", "add_drops", "branch_only",
                "tree_view", "busbar", "debug"):
        settings[key] = "1" if values.get(key) else "0"
    settings["busbar_words"] = values["busbar_words"]
    settings["busbar_boards"] = values.get("busbar_boards", u"")
    settings["riser_words"] = values.get("riser_words", u"")
    settings["conduit_words"] = values.get("conduit_words", u"")
    settings["conduit_levels"] = values.get("conduit_levels", u"")
    settings["straight_up"] = "1" if values.get("straight_up", True) else "0"
    for key in ("tolerance", "bridge_gap", "branch_max", "shaft_reach",
                "detail_reach"):
        settings[key] = "{:g}".format(values[key])
    settings["detail_style"] = values["detail_style"]
    return settings


# =============================================================================
# RESULTS WINDOW
# =============================================================================
MAX_TABLE_ROWS = 400
COLUMN_WIDTHS = (24, None, 100, 70, 70, 80, 70, 80, 112)

RESULT_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Cable Routes" Width="1120" SizeToContent="Height"
        ResizeMode="NoResize" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" Background="#F1F4F9"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B">
  <Window.Resources>
""" + COMMON_STYLES + """
    <Style x:Key="SmallButton" TargetType="Button"
           BasedOn="{StaticResource SecondaryButton}">
      <Setter Property="Height" Value="25"/>
      <Setter Property="Padding" Value="9,0"/>
      <Setter Property="FontSize" Value="10.5"/>
      <Setter Property="FontWeight" Value="Normal"/>
      <Setter Property="Margin" Value="4,0,0,0"/>
    </Style>
    <Style x:Key="RowCard" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="6"/>
      <Setter Property="Padding" Value="8,6"/>
      <Setter Property="Margin" Value="0,0,0,4"/>
      <Setter Property="Cursor" Value="Hand"/>
    </Style>
    <Style x:Key="RowCardWarn" TargetType="Border" BasedOn="{StaticResource RowCard}">
      <Setter Property="Background" Value="#FFF7ED"/>
      <Setter Property="BorderBrush" Value="#FDBA74"/>
    </Style>
    <Style x:Key="RowCardPicked" TargetType="Border" BasedOn="{StaticResource RowCard}">
      <Setter Property="Background" Value="#FEFCE8"/>
      <Setter Property="BorderBrush" Value="#FACC15"/>
      <Setter Property="BorderThickness" Value="2"/>
    </Style>
    <Style x:Key="RowTitle" TargetType="TextBlock">
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="TextTrimming" Value="CharacterEllipsis"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="RowMeta" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextTrimming" Value="CharacterEllipsis"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="RowNumber" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11.5"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="HorizontalAlignment" Value="Right"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
    </Style>
    <Style x:Key="RowTotal" TargetType="TextBlock" BasedOn="{StaticResource RowNumber}">
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
    </Style>
    <Style x:Key="HeaderText" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#475569"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
  </Window.Resources>

  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <Border Grid.Row="0" Padding="24,14" Background="#1E3A8A">
      <StackPanel>
        <TextBlock Text="Panel cable routes" FontSize="19"
                   FontWeight="SemiBold" Foreground="White"/>
        <TextBlock x:Name="tbHeadline" FontSize="12" Foreground="#DBEAFE"
                   Margin="0,2,0,0"/>
      </StackPanel>
    </Border>

    <TabControl Grid.Row="1" Margin="20,12,20,0" Background="Transparent"
                BorderThickness="0">
      <TabItem x:Name="tabRoutes">
        <Border Style="{StaticResource Card}">
          <StackPanel>
            <Grid Margin="0,0,0,8">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="Auto"/>
                <ColumnDefinition Width="Auto"/>
              </Grid.ColumnDefinitions>
              <TextBox x:Name="tbFilter" Margin="0,0,10,0"
                       ToolTip="Type part of a panel / equipment name or circuit number."/>
              <ComboBox x:Name="cbSort" Grid.Column="1" Width="180" Margin="0,0,10,0">
                <ComboBoxItem Content="Sort: source panel" Tag="source"/>
                <ComboBoxItem Content="Sort: longest first" Tag="length"/>
                <ComboBoxItem Content="Sort: destination" Tag="destination"/>
              </ComboBox>
              <StackPanel Grid.Column="2" Orientation="Horizontal">
                <Button x:Name="btnTickAll" Content="Tick all" Style="{StaticResource SmallButton}"/>
                <Button x:Name="btnTickNone" Content="Tick none" Style="{StaticResource SmallButton}"/>
              </StackPanel>
            </Grid>
            <Border Padding="8,4" Background="#F1F5F9" CornerRadius="6" Margin="0,0,0,4">
              <Grid x:Name="gridHeader"/>
            </Border>
            <ScrollViewer MaxHeight="460" VerticalScrollBarVisibility="Auto">
              <StackPanel x:Name="spRoutes"/>
            </ScrollViewer>
            <TextBlock x:Name="tbRouteStatus" Style="{StaticResource Hint}"/>
          </StackPanel>
        </Border>
      </TabItem>

      <TabItem x:Name="tabIssues">
        <Border Style="{StaticResource Card}">
          <Grid>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="16"/>
              <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <ScrollViewer MaxHeight="480" VerticalScrollBarVisibility="Auto">
              <TextBlock x:Name="tbOverview" TextWrapping="Wrap"
                         FontFamily="Consolas" FontSize="11.5"/>
            </ScrollViewer>
            <ScrollViewer Grid.Column="2" MaxHeight="480" VerticalScrollBarVisibility="Auto">
              <StackPanel x:Name="spIssues"/>
            </ScrollViewer>
          </Grid>
        </Border>
      </TabItem>
    </TabControl>

    <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0"
            BorderThickness="0,1,0,0" Padding="20,12" Margin="0,12,0,0">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button x:Name="btnCopy" Content="Copy table" Style="{StaticResource SecondaryButton}" Margin="0,0,8,0"/>
          <Button x:Name="btnCsv" Content="Export CSV" Style="{StaticResource SecondaryButton}" Margin="0,0,8,0"/>
          <Button x:Name="btn3d" Content="3D view" Style="{StaticResource SecondaryButton}" Margin="0,0,8,0"
                  ToolTip="The ticked routes in 3D: each one grows from the source board to the destination along the trays and the busbar."/>
          <Button x:Name="btnExcel" Content="Open in Excel" Style="{StaticResource SecondaryButton}" Margin="0,0,8,0"/>
          <Button x:Name="btnClose" Content="Close" IsCancel="True" Style="{StaticResource SecondaryButton}" Margin="0,0,10,0"/>
          <Button x:Name="btnDraw" Content="Draw detail lines" IsDefault="True" Style="{StaticResource PrimaryButton}"/>
        </StackPanel>
        <TextBlock x:Name="tbBanner" TextWrapping="Wrap" VerticalAlignment="Center"
                   Foreground="#334155" Margin="0,0,16,0"/>
      </DockPanel>
    </Border>
  </Grid>
</Window>
"""

SORT_KEYS = {
    "source": lambda route: (route["source_name"].lower(),
                             route["destination_name"].lower()),
    "length": lambda route: -route["total"],
    "destination": lambda route: (route["destination_name"].lower(),
                                  route["source_name"].lower()),
}


def columns_grid(widths):
    grid = Grid()
    for width in widths:
        column = ColumnDefinition()
        column.Width = (GridLength(1, GridUnitType.Star) if width is None
                        else GridLength(width))
        grid.ColumnDefinitions.Add(column)
    return grid


def place(grid, element, column):
    Grid.SetColumn(element, column)
    grid.Children.Add(element)


class ResultWindow(forms.WPFWindow):

    def __init__(self, result, values, network, can_draw):
        forms.WPFWindow.__init__(self, RESULT_XAML, literal_string=True)
        try:
            self.Title = u"{}   [{}]".format(self.Title, SCRIPT_VERSION)
        except Exception:
            pass
        self.result = result
        self.values = values
        self.network = network
        self.routes = result["routes"]
        self.shown = []
        self.picked = None
        self.choice = "close"
        self.exported = []
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass
        self.cbSort.SelectedIndex = 0
        self.cbSort.SelectionChanged += self.on_table_changed
        self.tbFilter.TextChanged += self.on_table_changed
        self.btnTickAll.Click += self.tick_handler(True)
        self.btnTickNone.Click += self.tick_handler(False)
        self.btnCopy.Click += self.on_copy
        self.btnCsv.Click += self.on_csv
        self.btnExcel.Click += self.on_excel
        self.btn3d.Click += self.on_3d
        self.btnDraw.Click += self.on_draw
        self.btnClose.Click += self.on_close
        self.btnDraw.IsEnabled = bool(self.routes) and can_draw
        if not can_draw:
            self.btnDraw.ToolTip = "Open a plan view to draw the routes."
        self.build_header()
        self.refresh()

    # ----- table --------------------------------------------------------------
    def build_header(self):
        grid = columns_grid(COLUMN_WIDTHS)
        for column, text in enumerate((
                "", "Source  ->  Destination", "Type", "Tray (m)",
                "Level diff (m)", "Branch (m)", "Drops (m)", "Total (m)", "")):
            label = TextBlock()
            label.Style = self.FindResource("HeaderText")
            label.Text = text
            if 3 <= column <= 7:
                label.HorizontalAlignment = HorizontalAlignment.Right
                label.Margin = System_Thickness(0, 0, 8, 0)
            place(grid, label, column)
        self.gridHeader.Children.Add(grid)

    def refresh(self):
        estimated = len([route for route in self.routes
                         if route["estimated"]])
        self.tabRoutes.Header = "Routes ({})".format(len(self.routes))
        self.tabIssues.Header = "Overview and issues ({})".format(
            len(self.result["unreachable"]) + estimated)
        self.tbHeadline.Text = (
            "{} route(s) measured along trays and detail lines{}. Nothing is "
            "drawn in the model until you ask.".format(
                len(self.routes),
                " - {} to check".format(estimated) if estimated else ""))
        self.tbOverview.Text = "\n".join(
            report_lines(self.result, self.values, self.network))
        self.show_routes()
        self.show_issues()
        self.update_banner()

    def update_banner(self, message=None):
        if message is None:
            message = "{} of {} route(s) ticked for drawing and export.".format(
                len(self.ticked_routes()), len(self.routes))
        self.tbBanner.Text = message

    def ticked_routes(self):
        return [route for route in self.routes if route["include"]]

    def filtered_routes(self):
        text = (self.tbFilter.Text or "").strip().lower()
        found = []
        for route in self.routes:
            if text:
                haystack = u" ".join((route["source_name"],
                                      route["destination_name"],
                                      route["circuit"], route["type"],
                                      route["comments"],
                                      route.get("load_name", u""),
                                      route["destination_level"])).lower()
                if text not in haystack:
                    continue
            found.append(route)
        item = self.cbSort.SelectedItem
        key = str(item.Tag) if item is not None else "source"
        found.sort(key=SORT_KEYS.get(key, SORT_KEYS["source"]))
        return found

    def show_routes(self):
        self.spRoutes.Children.Clear()
        self.shown = self.filtered_routes()
        note = "Showing {} of {} route(s). Click a row to see its lengths." \
            .format(min(len(self.shown), MAX_TABLE_ROWS), len(self.routes))
        if len(self.shown) > MAX_TABLE_ROWS:
            note += " Narrow the filter or export to see them all."
        self.tbRouteStatus.Text = note
        for route in self.shown[:MAX_TABLE_ROWS]:
            self.spRoutes.Children.Add(self.make_route_row(route))

    def make_route_row(self, route):
        card = Border()
        if route is self.picked:
            card.Style = self.FindResource("RowCardPicked")
        elif route["estimated"]:
            card.Style = self.FindResource("RowCardWarn")
        else:
            card.Style = self.FindResource("RowCard")
        grid = columns_grid(COLUMN_WIDTHS)

        tick = CheckBox()
        tick.IsChecked = route["include"]
        tick.VerticalAlignment = VerticalAlignment.Center
        tick.Margin = System_Thickness(0, 0, 0, 0)
        tick.Click += self.tick_route_handler(route, tick)

        details = StackPanel()
        title = TextBlock()
        title.Style = self.FindResource("RowTitle")
        title.Text = route_title(route)
        details.Children.Add(title)
        meta_parts = []
        if route["circuit"]:
            meta_parts.append(u"circuit {}".format(route["circuit"]))
        if route["destination_level"]:
            meta_parts.append(route["destination_level"])
        if route.get("load_name"):
            meta_parts.append(u"Load: {}".format(route["load_name"]))
        if route["comments"]:
            meta_parts.append(u"Comments: {}".format(route["comments"]))
        if route["note"]:
            meta_parts.append(route["note"])
        if meta_parts:
            meta = TextBlock()
            meta.Style = self.FindResource("RowMeta")
            meta.Text = u"  |  ".join(meta_parts)
            details.Children.Add(meta)
        if route.get("legs"):
            legs = TextBlock()
            legs.Style = self.FindResource("RowMeta")
            legs.Text = u"Route: {}".format(route["legs"])
            legs.TextWrapping = TextWrapping.Wrap
            details.Children.Add(legs)

        kind = TextBlock()
        kind.Style = self.FindResource("RowMeta")
        kind.Text = route["type"]

        numbers = []
        for key, style in (("tray", "RowNumber"), ("riser", "RowNumber"),
                           ("branch", "RowNumber"), ("drops", "RowNumber"),
                           ("total", "RowTotal")):
            label = TextBlock()
            label.Style = self.FindResource(style)
            label.Text = "{:.2f}".format(metres(route[key]))
            numbers.append(label)

        buttons = StackPanel()
        buttons.Orientation = Orientation.Horizontal
        for caption, zoom in (("Select", False), ("Zoom", True)):
            button = Button()
            button.Content = caption
            button.Style = self.FindResource("SmallButton")
            button.Click += self.focus_handler(route, zoom)
            buttons.Children.Add(button)

        for column, element in enumerate(
                [tick, details, kind] + numbers + [buttons]):
            place(grid, element, column)
        card.Child = grid
        card.MouseLeftButtonUp += self.pick_handler(route)
        return card

    def show_issues(self):
        self.spIssues.Children.Clear()
        problems = []
        for element, reason in self.result["unreachable"]:
            problems.append((get_name(element), reason, element))
        for route in self.routes:
            if route["estimated"]:
                problems.append((route_title(route), route["note"],
                                 route["destination"]))
        if not problems:
            self.spIssues.Children.Add(self.message_row(
                "Every route was measured along trays and detail lines."))
            return
        for title_text, reason, element in problems[:MAX_TABLE_ROWS]:
            card = Border()
            card.Style = self.FindResource("RowCardWarn")
            grid = columns_grid((None, 60))
            details = StackPanel()
            title = TextBlock()
            title.Style = self.FindResource("RowTitle")
            title.Text = title_text
            meta = TextBlock()
            meta.Style = self.FindResource("RowMeta")
            meta.TextWrapping = TextWrapping.Wrap
            meta.Text = reason
            details.Children.Add(title)
            details.Children.Add(meta)
            button = Button()
            button.Content = "Zoom"
            button.Style = self.FindResource("SmallButton")
            button.Click += self.element_focus_handler(element)
            place(grid, details, 0)
            place(grid, button, 1)
            card.Child = grid
            self.spIssues.Children.Add(card)

    def message_row(self, message):
        card = Border()
        card.Style = self.FindResource("RowCard")
        label = TextBlock()
        label.Text = message
        label.TextWrapping = TextWrapping.Wrap
        card.Child = label
        return card

    # ----- interaction ---------------------------------------------------------
    def tick_route_handler(self, route, checkbox):
        def handler(sender, args):
            route["include"] = checkbox.IsChecked == True
            self.update_banner()
            try:
                args.Handled = True
            except Exception:
                pass
        return handler

    def tick_handler(self, state):
        def handler(sender, args):
            for route in (self.shown or self.routes):
                route["include"] = state
            self.show_routes()
            self.update_banner()
        return handler

    def pick_handler(self, route):
        def handler(sender, args):
            self.picked = None if route is self.picked else route
            self.show_routes()
            if self.picked is not None:
                self.update_banner(
                    u"{}: tray {:.2f} + riser {:.2f} + branch {:.2f} + drops "
                    u"{:.2f} = {:.2f} m".format(
                        route_title(route), metres(route["tray"]),
                        metres(route["riser"]), metres(route["branch"]),
                        metres(route["drops"]), metres(route["total"])))
            else:
                self.update_banner()
        return handler

    def focus_handler(self, route, zoom):
        def handler(sender, args):
            self.focus_elements([route["source"], route["destination"]],
                                zoom, route_title(route))
            try:
                args.Handled = True
            except Exception:
                pass
        return handler

    def element_focus_handler(self, element):
        def handler(sender, args):
            self.focus_elements([element], True, get_name(element))
        return handler

    def focus_elements(self, elements, zoom, label):
        try:
            element_ids = List[ElementId]()
            for element in elements:
                element_ids.Add(element.Id)
            uidoc.Selection.SetElementIds(element_ids)
            if zoom:
                uidoc.ShowElements(element_ids)
            self.update_banner(u"{} selected in Revit.".format(label))
        except Exception as error:
            self.update_banner(u"Revit could not show {}: {}".format(
                label, error))

    def on_table_changed(self, sender, args):
        self.show_routes()

    # ----- export / close --------------------------------------------------------
    def on_copy(self, sender, args):
        lines = [u"\t".join(EXPORT_HEADER)]
        for row in export_rows(self.ticked_routes()):
            lines.append(u"\t".join(u"{}".format(item) for item in row))
        try:
            Clipboard.SetText(u"\n".join(lines))
            self.update_banner("{} route(s) copied - paste into Excel.".format(
                len(self.ticked_routes())))
        except Exception as error:
            self.update_banner("Could not copy: {}".format(error))

    def export_file(self):
        routes = self.ticked_routes()
        if not routes:
            self.update_banner("Tick at least one route to export.")
            return None
        path = ask_export_path()
        if not path:
            return None
        try:
            write_csv(path, EXPORT_HEADER, export_rows(routes))
        except Exception as error:
            self.update_banner("Could not write the file: {}".format(error))
            return None
        self.exported.append(path)
        return path

    def on_csv(self, sender, args):
        path = self.export_file()
        if path:
            self.update_banner(u"Exported to {}".format(path))

    def on_excel(self, sender, args):
        routes = self.ticked_routes()
        if not routes:
            self.update_banner("Tick at least one route to export.")
            return
        try:
            path = forms.save_file(
                file_ext="xlsx",
                default_name=default_export_name()[:-4] + ".xlsx")
        except Exception:
            path = None
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            write_routes_xlsx(path, routes, self.result.get("bands"))
            self.exported.append(path)
            open_file(path)
            self.update_banner(u"Saved {}.".format(path))
            return
        except Exception as error:
            self.update_banner(u"Could not write the Excel file ({}) - "
                               u"falling back to CSV.".format(error))
        path = self.export_file()
        if not path:
            return
        try:
            saved = open_in_excel(path)
        except Exception as error:
            self.update_banner(u"Excel could not be opened ({}). The CSV is "
                               u"at {}".format(error, path))
            return
        self.update_banner(u"Opened in Excel{}.".format(
            u", saved as {}".format(saved) if saved else u""))

    def on_3d(self, sender, args):
        routes = self.ticked_routes()
        if not routes:
            self.update_banner("Tick at least one route to see it in 3D.")
            return
        try:
            show_routes_3d(routes, scene_segments(
                self.network,
                (self.result.get("busbar_networks") or {}).values()),
                allow_save=False)
        except Exception as error:
            self.update_banner(u"3D view not available: {}".format(error))

    def on_draw(self, sender, args):
        if not self.ticked_routes():
            self.update_banner("Tick at least one route to draw.")
            return
        self.choice = "draw"
        self.Close()

    def on_close(self, sender, args):
        self.choice = "close"
        self.Close()


# =============================================================================
# 3D ROUTE VIEW: the route grows from the source to the destination along
# the trays and the busbar, with the trays around it (nothing is drawn in
# the model). Shown in its own window with software rendering, so the
# graphics card Revit uses is left alone.
# =============================================================================
VIEW3D_COLOURS = {
    "tray": (239, 68, 68), "busbar": (20, 184, 166), "riser": (59, 130, 246),
    "branch": (217, 70, 239), "context": (100, 116, 139),
    "context_busbar": (15, 118, 110), "source": (34, 197, 94),
    "destination": (249, 115, 22), "marker": (250, 204, 21),
    "level": (148, 163, 184),
}
VIEW3D_SECONDS = 5.0            # the route grows from source to destination
VIEW3D_CONTEXT_MM = 6000.0      # trays this far around the route are shown
VIEW3D_MAX_CONTEXT = 2500       # at most this many tray pieces around it
VIEW3D_SIZE = 10.0              # the route's extent in scene units
VIEW3D_VERTICAL = 2.5           # heights drawn this much taller (picture only)
_BOX_TRIANGLES = ((0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6), (0, 4, 5),
                  (0, 5, 1), (1, 5, 6), (1, 6, 2), (2, 6, 7), (2, 7, 3),
                  (3, 7, 4), (3, 4, 0))


def scene_segments(network, busbar_networks=()):
    """(a, b, is busbar) of every tray and busbar piece, for the view."""
    found = []
    seen = set()
    for net in [network] + list(busbar_networks or ()):
        if net is None:
            continue
        for segment in getattr(net, "segments", ()):
            if segment.get("kind") != "tray":
                continue
            key = (segment["a"], segment["b"])
            if key in seen:
                continue
            seen.add(key)
            found.append((segment["a"], segment["b"],
                          bool(segment.get("busbar"))))
    return found


def to_scene(point, centre, scale):
    """A model point (feet) in scene units, heights stretched."""
    return ((point[0] - centre[0]) * scale, (point[1] - centre[1]) * scale,
            (point[2] - centre[2]) * scale * VIEW3D_VERTICAL)


def route_frame(route):
    """(centre, scale): model feet to scene units for this route."""
    points = list(route.get("points") or [])
    for _, piece in route.get("pieces") or []:
        points.extend(piece)
    if not points:
        return (0.0, 0.0, 0.0), 1.0
    lows = [min(point[axis] for point in points) for axis in range(3)]
    highs = [max(point[axis] for point in points) for axis in range(3)]
    centre = tuple((lows[axis] + highs[axis]) / 2.0 for axis in range(3))
    extent = max([highs[axis] - lows[axis] for axis in range(3)] + [1.0])
    return centre, VIEW3D_SIZE / extent


def route_runs(route, centre, scale):
    """[(group, a, b, length so far, length)] in scene units, in order
    from the source to the destination."""
    runs = []
    done = 0.0
    for group, piece in route.get("pieces") or []:
        scene = [to_scene(point, centre, scale) for point in piece]
        for a, b in zip(scene, scene[1:]):
            length = distance3(a, b)
            if length < 1e-9:
                continue
            runs.append((group, a, b, done, length))
            done += length
    return runs


def runs_up_to(runs, length):
    """The runs as far as this length along the route, the last one cut
    there; and the tip point."""
    shown = []
    tip = runs[0][1] if runs else None
    for group, a, b, start, run_length in runs:
        if start >= length:
            break
        part = min(1.0, (length - start) / run_length)
        end = lerp(a, b, part)
        shown.append((group, a, end))
        tip = end
    return shown, tip


def context_near(segments, route, centre, scale):
    """The tray / busbar pieces near the route, in scene units."""
    points = list(route.get("points") or [])
    if not points:
        return []
    margin = feet(VIEW3D_CONTEXT_MM)
    low = [min(point[axis] for point in points) - margin for axis in range(3)]
    high = [max(point[axis] for point in points) + margin
            for axis in range(3)]
    near = []
    for a, b, busbar in segments:
        if any(max(a[axis], b[axis]) < low[axis]
               or min(a[axis], b[axis]) > high[axis] for axis in range(3)):
            continue
        near.append(((a, b, busbar), plan_distance(lerp(a, b, 0.5), centre)))
    near.sort(key=lambda item: item[1])
    return [(to_scene(a, centre, scale), to_scene(b, centre, scale), busbar)
            for (a, b, busbar), _ in near[:VIEW3D_MAX_CONTEXT]]


def _unit(vector):
    length = math.sqrt(sum(value * value for value in vector))
    if length < 1e-12:
        return None
    return tuple(value / length for value in vector)


def _cross(first, second):
    return (first[1] * second[2] - first[2] * second[1],
            first[2] * second[0] - first[0] * second[2],
            first[0] * second[1] - first[1] * second[0])


def prism_corners(a, b, half):
    """The 8 corners of a square bar from a to b, half its width wide."""
    direction = _unit(tuple(b[axis] - a[axis] for axis in range(3)))
    if direction is None:
        return None
    helper = (0.0, 0.0, 1.0) if abs(direction[2]) < 0.9 else (1.0, 0.0, 0.0)
    u = _unit(_cross(direction, helper))
    v = _cross(direction, u)
    u = tuple(value * half for value in u)
    v = tuple(value * half for value in v)
    corners = []
    for end in (a, b):
        for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            corners.append(tuple(end[axis] + su * u[axis] + sv * v[axis]
                                 for axis in range(3)))
    return corners


def _add_prism(mesh, a, b, half):
    from System.Windows.Media.Media3D import Point3D
    corners = prism_corners(a, b, half)
    if corners is None:
        return
    base = mesh.Positions.Count
    for corner in corners:
        mesh.Positions.Add(Point3D(corner[0], corner[1], corner[2]))
    for triangle in _BOX_TRIANGLES:
        for index in triangle:
            mesh.TriangleIndices.Add(base + index)


def _add_cube(mesh, centre, half):
    _add_prism(mesh, (centre[0], centre[1], centre[2] - half),
               (centre[0], centre[1], centre[2] + half), half)


ROUTE3D_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Cable routes in 3D" Width="1300" Height="840"
        WindowStartupLocation="CenterScreen" Background="#0B1220">
  <Grid Margin="12">
    <Grid.ColumnDefinitions>
      <ColumnDefinition Width="330"/>
      <ColumnDefinition Width="12"/>
      <ColumnDefinition Width="*"/>
    </Grid.ColumnDefinitions>
    <DockPanel Grid.Column="0">
      <TextBlock DockPanel.Dock="Top" Text="Routes" Foreground="#E2E8F0"
                 FontSize="15" FontWeight="Bold" Margin="0,0,0,6"/>
      <TextBox x:Name="tbSearch" DockPanel.Dock="Top" Margin="0,0,0,6"
               Padding="4,3" ToolTip="Type part of a board name"/>
      <TextBox x:Name="tbLegs" DockPanel.Dock="Bottom" Margin="0,8,0,0"
               Background="#111A2E" Foreground="#CBD5E1" BorderThickness="0"
               IsReadOnly="True" TextWrapping="Wrap" FontSize="12"
               MaxHeight="260" VerticalScrollBarVisibility="Auto"/>
      <ListBox x:Name="lbRoutes" Background="#111A2E" Foreground="#E2E8F0"
               BorderBrush="#1E293B" FontSize="12"/>
    </DockPanel>
    <Grid Grid.Column="2">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="*"/>
        <RowDefinition Height="Auto"/>
      </Grid.RowDefinitions>
      <TextBlock x:Name="tbTitle" Foreground="White" FontSize="16"
                 FontWeight="Bold" Margin="0,0,0,6"
                 TextTrimming="CharacterEllipsis"/>
      <Border x:Name="brdView" Grid.Row="1" Background="#0F172A"
              CornerRadius="8" ClipToBounds="True">
        <Grid>
          <Viewport3D x:Name="vpView" ClipToBounds="True"/>
          <TextBlock Margin="10" VerticalAlignment="Top"
                     HorizontalAlignment="Left" FontSize="12"
                     IsHitTestVisible="False">
            <Run Foreground="#22C55E" Text="&#9632; source board   "/>
            <Run Foreground="#F97316" Text="&#9632; destination   "/>
            <Run Foreground="#EF4444" Text="&#9632; cable tray   "/>
            <Run Foreground="#14B8A6" Text="&#9632; busbar   "/>
            <Run Foreground="#3B82F6" Text="&#9632; rise   "/>
            <Run Foreground="#D946EF" Text="&#9632; branch   "/>
            <Run Foreground="#94A3B8" Text="&#9632; other trays"/>
          </TextBlock>
          <TextBlock x:Name="tbLevels" Foreground="#94A3B8" Margin="10,34,10,10"
                     VerticalAlignment="Top" HorizontalAlignment="Left"
                     FontSize="12" IsHitTestVisible="False"/>
          <TextBlock Foreground="#64748B" Margin="10" FontSize="11"
                     VerticalAlignment="Bottom" HorizontalAlignment="Left"
                     IsHitTestVisible="False"
                     Text="Drag: turn   Right-drag: move   Wheel: zoom"/>
        </Grid>
      </Border>
      <DockPanel Grid.Row="2" Margin="0,8,0,0">
        <StackPanel Orientation="Horizontal">
          <Button x:Name="btnPlay" Content="Replay" Padding="14,5"
                  Margin="0,0,6,0"/>
          <Button x:Name="btnIso" Content="3D" Padding="12,5" Margin="0,0,6,0"/>
          <Button x:Name="btnTop" Content="Plan" Padding="12,5"
                  Margin="0,0,6,0"/>
          <Button x:Name="btnSide" Content="Side" Padding="12,5"
                  Margin="0,0,12,0"/>
          <CheckBox x:Name="cbRotate" Content="Turn slowly" IsChecked="True"
                    Foreground="#E2E8F0" VerticalAlignment="Center"/>
        </StackPanel>
        <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
          <Button x:Name="btnSave" Content="Save to Excel..." Padding="14,5"
                  Margin="0,0,6,0"/>
          <Button x:Name="btnClose3d" Content="Close" Padding="14,5"
                  IsCancel="True"/>
        </StackPanel>
      </DockPanel>
    </Grid>
  </Grid>
</Window>
"""


class Route3DWindow(forms.WPFWindow):
    """The routes one at a time in 3D, growing from source to destination."""

    def __init__(self, routes, segments, allow_save=True):
        forms.WPFWindow.__init__(self, ROUTE3D_XAML, literal_string=True)
        try:
            self.Title = u"{}   [{}]".format(self.Title, SCRIPT_VERSION)
        except Exception:
            pass
        from System.Windows.Media.Media3D import PerspectiveCamera
        from System.Windows.Threading import DispatcherTimer
        from System import TimeSpan
        self.routes = routes
        self.segments = segments
        self.choice = None
        self.visible = []
        self.azimuth, self.elevation = -55.0, 28.0
        self.distance = 22.0
        self.target = [0.0, 0.0, 0.0]
        self.drag_mode = None
        self.drag_origin = None
        self.runs = []
        self.total = 0.0
        self.started = None
        self.models = {}
        self.marker = None
        self.half = 0.06
        self.camera = PerspectiveCamera()
        self.camera.FieldOfView = 40.0
        self.vpView.Camera = self.camera
        if not allow_save:
            from System.Windows import Visibility
            self.btnSave.Visibility = Visibility.Collapsed
        self.SourceInitialized += self.on_source_initialized
        self.Closed += self.on_closed
        self.lbRoutes.SelectionChanged += self.on_pick
        self.tbSearch.TextChanged += self.on_search
        self.btnPlay.Click += self.on_play
        self.btnIso.Click += self.view_handler(-55.0, 28.0)
        self.btnTop.Click += self.view_handler(-90.0, 89.0)
        self.btnSide.Click += self.view_handler(-90.0, 2.0)
        self.btnSave.Click += self.on_save
        self.btnClose3d.Click += self.on_close
        self.brdView.MouseLeftButtonDown += self.on_down
        self.brdView.MouseRightButtonDown += self.on_down
        self.brdView.MouseLeftButtonUp += self.on_up
        self.brdView.MouseRightButtonUp += self.on_up
        self.brdView.MouseMove += self.on_move
        self.brdView.MouseWheel += self.on_wheel
        self.timer = DispatcherTimer()
        self.timer.Interval = TimeSpan.FromMilliseconds(40)
        self.timer.Tick += self.on_tick
        self.fill_list()
        self.timer.Start()

    # ----- window ---------------------------------------------------------
    def on_source_initialized(self, sender, args):
        """Software rendering: leaves Revit's graphics card alone."""
        try:
            from System.Windows.Interop import WindowInteropHelper, HwndSource
            from System.Windows.Interop import RenderMode
            source = HwndSource.FromHwnd(WindowInteropHelper(self).Handle)
            source.CompositionTarget.RenderMode = RenderMode.SoftwareOnly
        except Exception:
            pass

    def stop(self):
        try:
            self.timer.Stop()
        except Exception:
            pass

    def on_closed(self, sender, args):
        self.stop()

    def on_save(self, sender, args):
        self.choice = "save"
        self.stop()
        self.Close()

    def on_close(self, sender, args):
        self.stop()
        self.Close()

    # ----- list -----------------------------------------------------------
    def fill_list(self):
        words = [word.lower() for word in
                 (self.tbSearch.Text or u"").split()]
        self.visible = []
        self.lbRoutes.Items.Clear()
        for index, route in enumerate(self.routes):
            title = u"{}   {:.2f} m".format(route_title(route),
                                            metres(route["total"]))
            if any(word not in title.lower() for word in words):
                continue
            self.visible.append(index)
            self.lbRoutes.Items.Add(title)
        if self.visible:
            self.lbRoutes.SelectedIndex = 0

    def on_search(self, sender, args):
        try:
            self.fill_list()
        except Exception:
            pass

    def on_pick(self, sender, args):
        try:
            position = self.lbRoutes.SelectedIndex
            if 0 <= position < len(self.visible):
                self.show_route(self.routes[self.visible[position]])
        except Exception as error:
            self.tbTitle.Text = u"3D view not available: {}".format(error)

    # ----- scene ----------------------------------------------------------
    def _material(self, rgb, alpha=255):
        from System.Windows.Media import Color as MColor, SolidColorBrush as MB
        from System.Windows.Media.Media3D import DiffuseMaterial
        return DiffuseMaterial(MB(MColor.FromArgb(alpha, rgb[0], rgb[1],
                                                  rgb[2])))

    def _model(self, mesh, rgb, alpha=255):
        from System.Windows.Media.Media3D import GeometryModel3D
        material = self._material(rgb, alpha)
        model = GeometryModel3D(mesh, material)
        model.BackMaterial = material
        return model

    def show_route(self, route):
        from System.Windows.Media import Color as MColor
        from System.Windows.Media.Media3D import (
            AmbientLight, DirectionalLight, MeshGeometry3D, Model3DGroup,
            ModelVisual3D, Vector3D)
        self.tbTitle.Text = u"{}   {:.2f} m".format(route_title(route),
                                                    metres(route["total"]))
        self.tbLegs.Text = u"{}\n\n{}".format(
            (route.get("legs") or u"").replace(u" > ", u"\n"),
            route.get("note") or u"")
        centre, scale = route_frame(route)
        self.runs = route_runs(route, centre, scale)
        self.total = sum(run[4] for run in self.runs)
        self.half = 0.085
        group = Model3DGroup()
        group.Children.Add(AmbientLight(MColor.FromArgb(255, 120, 120, 128)))
        group.Children.Add(DirectionalLight(
            MColor.FromArgb(255, 230, 230, 235), Vector3D(-1.0, -1.4, -2.2)))
        group.Children.Add(DirectionalLight(
            MColor.FromArgb(255, 110, 110, 120), Vector3D(1.6, 1.0, 0.6)))
        # the trays and busbar around the route
        trays, busbars = MeshGeometry3D(), MeshGeometry3D()
        for a, b, busbar in context_near(self.segments, route, centre,
                                         scale):
            _add_prism(busbars if busbar else trays, a, b, 0.02)
        for mesh, key in ((trays, "context"), (busbars, "context_busbar")):
            if mesh.Positions.Count:
                group.Children.Add(self._model(mesh, VIEW3D_COLOURS[key]))
        # the levels it passes: a faint floor and its name on the side
        levels = MeshGeometry3D()
        lines = []
        for height, name in route.get("level_marks") or []:
            z = (height - centre[2]) * scale * VIEW3D_VERTICAL
            _add_prism(levels, (-6.0, 0.0, z), (6.0, 0.0, z), 0.004)
            for x in (-6.0, 6.0):
                _add_prism(levels, (x, -6.0, z), (x, 6.0, z), 0.004)
            _add_prism(levels, (-6.0, -6.0, z), (6.0, -6.0, z), 0.004)
            _add_prism(levels, (-6.0, 6.0, z), (6.0, 6.0, z), 0.004)
            lines.append(u"{}   {:+.2f} m".format(name, metres(height)))
        if levels.Positions.Count:
            group.Children.Add(self._model(levels, VIEW3D_COLOURS["level"],
                                           150))
        self.tbLevels.Text = (u"Levels: " + u",   ".join(reversed(lines))
                              if lines else u"")
        # the two boards
        ends = MeshGeometry3D(), MeshGeometry3D()
        if self.runs:
            _add_cube(ends[0], self.runs[0][1], 0.22)
            _add_cube(ends[1], self.runs[-1][2], 0.22)
        group.Children.Add(self._model(ends[0], VIEW3D_COLOURS["source"]))
        group.Children.Add(self._model(ends[1],
                                       VIEW3D_COLOURS["destination"]))
        # the route itself, grown on every tick
        self.models = {}
        for key in ("tray", "busbar", "riser", "branch"):
            self.models[key] = self._model(MeshGeometry3D(),
                                           VIEW3D_COLOURS[key])
            group.Children.Add(self.models[key])
        self.marker = self._model(MeshGeometry3D(), VIEW3D_COLOURS["marker"])
        group.Children.Add(self.marker)
        visual = ModelVisual3D()
        visual.Content = group
        self.vpView.Children.Clear()
        self.vpView.Children.Add(visual)
        self.target = [0.0, 0.0, 0.0]
        self.distance = 18.0
        self.update_camera()
        self.started = time.time()
        self.grow(0.0)

    def grow(self, fraction):
        """Show the route as far as this fraction of its length."""
        from System.Windows.Media.Media3D import MeshGeometry3D
        shown, tip = runs_up_to(self.runs, self.total * fraction)
        meshes = dict((key, MeshGeometry3D()) for key in self.models)
        for group, a, b in shown:
            _add_prism(meshes.get(group, meshes["branch"]), a, b, self.half)
        for key, mesh in meshes.items():
            self.models[key].Geometry = mesh
        marker = MeshGeometry3D()
        if tip is not None and fraction < 1.0:
            _add_cube(marker, tip, 0.14)
        self.marker.Geometry = marker

    def on_tick(self, sender, args):
        try:
            if self.started is not None:
                fraction = (time.time() - self.started) / VIEW3D_SECONDS
                if fraction >= 1.0:
                    self.grow(1.0)
                    self.started = None
                else:
                    self.grow(fraction)
            if self.cbRotate.IsChecked == True and self.drag_mode is None:
                self.azimuth = (self.azimuth + 0.35) % 360.0
                self.update_camera()
        except Exception:
            self.stop()

    def on_play(self, sender, args):
        self.started = time.time()

    # ----- camera ---------------------------------------------------------
    def update_camera(self):
        from System.Windows.Media.Media3D import Point3D, Vector3D
        azimuth = math.radians(self.azimuth)
        elevation = math.radians(max(-89.0, min(89.5, self.elevation)))
        offset = (self.distance * math.cos(elevation) * math.cos(azimuth),
                  self.distance * math.cos(elevation) * math.sin(azimuth),
                  self.distance * math.sin(elevation))
        self.camera.Position = Point3D(self.target[0] + offset[0],
                                       self.target[1] + offset[1],
                                       self.target[2] + offset[2])
        self.camera.LookDirection = Vector3D(-offset[0], -offset[1],
                                             -offset[2])
        up = (0.0, 1.0, 0.0) if self.elevation > 88.0 else (0.0, 0.0, 1.0)
        self.camera.UpDirection = Vector3D(up[0], up[1], up[2])

    def view_handler(self, azimuth, elevation):
        def handler(sender, args):
            self.azimuth, self.elevation = azimuth, elevation
            self.cbRotate.IsChecked = elevation < 80.0 and \
                self.cbRotate.IsChecked == True
            self.update_camera()
        return handler

    def on_down(self, sender, args):
        try:
            self.drag_mode = ("pan" if args.ChangedButton.ToString()
                              == "Right" else "orbit")
            self.drag_origin = args.GetPosition(self.brdView)
            self.brdView.CaptureMouse()
        except Exception:
            self.drag_mode = None

    def on_up(self, sender, args):
        self.drag_mode = None
        try:
            self.brdView.ReleaseMouseCapture()
        except Exception:
            pass

    def on_move(self, sender, args):
        try:
            if self.drag_mode is None or self.drag_origin is None:
                return
            position = args.GetPosition(self.brdView)
            dx = position.X - self.drag_origin.X
            dy = position.Y - self.drag_origin.Y
            self.drag_origin = position
            if self.drag_mode == "orbit":
                self.azimuth = (self.azimuth - dx * 0.4) % 360.0
                self.elevation = max(-89.0, min(89.5,
                                                self.elevation + dy * 0.4))
            else:
                azimuth = math.radians(self.azimuth)
                step = self.distance * 0.0016
                right = (-math.sin(azimuth), math.cos(azimuth), 0.0)
                self.target[0] -= right[0] * dx * step
                self.target[1] -= right[1] * dx * step
                self.target[2] += dy * step
            self.update_camera()
        except Exception:
            pass

    def on_wheel(self, sender, args):
        try:
            factor = 0.88 if args.Delta > 0 else 1.0 / 0.88
            self.distance = max(1.5, min(200.0, self.distance * factor))
            self.update_camera()
        except Exception:
            pass


def show_routes_3d(routes, segments, allow_save=True):
    """The 3D window; True if Save to Excel was clicked in it."""
    if not routes:
        return False
    log_step(u"3D view of {} route(s)".format(len(routes)))
    window = Route3DWindow(routes, segments, allow_save)
    try:
        window.ShowDialog()
    finally:
        window.stop()
    log_step(u"3D view closed")
    return window.choice == "save"


def System_Thickness(left, top, right, bottom):
    from System.Windows import Thickness
    return Thickness(left, top, right, bottom)


# =============================================================================
# DRAWING THE ROUTES (the only part that changes the model)
# =============================================================================
def get_line_style(name, colour, weight):
    """A line subcategory this tool draws with, made if needed."""
    lines = doc.Settings.Categories.get_Item("Lines")
    for subcategory in lines.SubCategories:
        if subcategory.Name == name:
            return subcategory.GetGraphicsStyle(GraphicsStyleType.Projection)
    subcategory = doc.Settings.Categories.NewSubcategory(lines, name)
    subcategory.LineColor = Color(*colour)
    subcategory.SetLineWeight(weight, GraphicsStyleType.Projection)
    return subcategory.GetGraphicsStyle(GraphicsStyleType.Projection)


def flatten(point, target_view):
    """A model point on the plane of a plan view."""
    xyz = to_xyz(point)
    origin = target_view.Origin
    normal = target_view.ViewDirection.Normalize()
    return xyz - normal.Multiply((xyz - origin).DotProduct(normal))


def clean_polyline(points, minimum_length, tolerance=0.001):
    """Drop repeated points and merge straight runs into one line."""
    cleaned = []
    for point in points:
        if not cleaned or cleaned[-1].DistanceTo(point) > minimum_length:
            cleaned.append(point)
    index = 1
    while index < len(cleaned) - 1:
        first = cleaned[index] - cleaned[index - 1]
        second = cleaned[index + 1] - cleaned[index]
        if (first.DotProduct(second) >= 0.0
                and first.CrossProduct(second).GetLength()
                <= tolerance * (first.GetLength() + second.GetLength())):
            del cleaned[index]
        else:
            index += 1
    return cleaned


class PlanViews(object):
    """The plan view each level's lines go in: the active view for its own
    level, otherwise a plan of the same kind (floor / ceiling) for that
    level."""

    def __init__(self):
        self.kind = view.ViewType
        if view.ViewType.ToString() not in PLAN_VIEW_TYPES:
            self.kind = DB.ViewType.FloorPlan
        self.by_level = {}
        self.active_level = None
        try:
            if view.ViewType.ToString() in PLAN_VIEW_TYPES and \
                    view.GenLevel is not None:
                self.active_level = element_id_value(view.GenLevel.Id)
                self.by_level[self.active_level] = view
        except Exception:
            pass
        for plan_view in sorted(FilteredElementCollector(doc).OfClass(
                ViewPlan), key=lambda item: item.Name):
            try:
                if (plan_view.IsTemplate or plan_view.ViewType != self.kind
                        or plan_view.GenLevel is None):
                    continue
                level_id = element_id_value(plan_view.GenLevel.Id)
            except Exception:
                continue
            self.by_level.setdefault(level_id, plan_view)

    def for_level(self, level_id):
        return self.by_level.get(level_id)


def draw_routes(routes, bands, branch_only):
    """Draw each route like a mark-up: the run along the tray in red, and
    the branch from the tray to the equipment as its own detail line, each
    in the plan view of its own level. Replaces a previous run's lines in
    those views. One transaction, one Undo."""
    summary = {"created": 0, "branches": 0, "deleted": 0, "errors": [],
               "committed": False, "missing_levels": set(), "views": set()}
    transaction = Transaction(doc, "Draw panel cable routes")
    transaction.Start()
    try:
        styles = {
            "tray": get_line_style(ROUTE_STYLE_NAME, (255, 0, 0), 6),
            "branch": get_line_style(BRANCH_STYLE_NAME, (255, 0, 255), 5),
            "busbar": get_line_style(BUSBAR_STYLE_NAME, (13, 148, 136), 7),
        }
        plans = PlanViews()
        jobs = []           # (route, group, view, points)
        for route in routes:
            pieces = route["pieces"]
            for index, (group, points) in enumerate(pieces):
                if group == "riser":
                    continue        # vertical: nothing to see in plan
                if branch_only and group != "branch":
                    continue
                height = sum(point[2] for point in points) / len(points)
                level_id = bands.band_of_height(height)
                if group == "branch" and index in (0, len(pieces) - 1):
                    # an end branch belongs to its equipment's level
                    end = route["source"] if index == 0 \
                        else route["destination"]
                    level_id = get_element_level_id(end) or level_id
                target_view = plans.for_level(level_id)
                if target_view is None:
                    summary["missing_levels"].add(level_id)
                    continue
                jobs.append((route, group, target_view, points))
        stale = []
        for target_view in set(job[2] for job in jobs):
            summary["views"].add(element_id_value(target_view.Id))
            stale.extend(previous_route_lines(styles.values(), target_view))
        short_curve = doc.Application.ShortCurveTolerance
        for route, group, target_view, points in jobs:
            cleaned = clean_polyline(
                [flatten(point, target_view) for point in points],
                short_curve)
            for index in range(len(cleaned) - 1):
                try:
                    detail = doc.Create.NewDetailCurve(
                        target_view,
                        Line.CreateBound(cleaned[index], cleaned[index + 1]))
                    detail.LineStyle = styles[group]
                    summary["created"] += 1
                    if group == "branch":
                        summary["branches"] += 1
                except Exception as error:
                    if len(summary["errors"]) < 10:
                        summary["errors"].append(u"{} in {}: {}".format(
                            route_title(route), target_view.Name, error))
        if summary["created"] == 0:
            raise Exception(summary["errors"][0] if summary["errors"]
                            else "There was nothing to draw (no plan view "
                                 "for the levels, or no branch lines).")
        for element_id in stale:
            try:
                doc.Delete(element_id)
                summary["deleted"] += 1
            except Exception:
                pass
        transaction.Commit()
        summary["committed"] = True
    except Exception as error:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        summary["failure"] = u"{}".format(error)
    return summary


def previous_route_lines(line_styles, target_view):
    style_ids = set(element_id_value(style.Id) for style in line_styles)
    found = []
    for detail in FilteredElementCollector(doc, target_view.Id).OfClass(
            CurveElement):
        try:
            if (detail.ViewSpecific and detail.OwnerViewId == target_view.Id
                    and detail.LineStyle is not None
                    and element_id_value(detail.LineStyle.Id) in style_ids):
                found.append(detail.Id)
        except Exception:
            continue
    return found


# =============================================================================
# MAIN
# =============================================================================
def pick_connections():
    """Pick one source panel, then one or more destinations."""
    try:
        reference = uidoc.Selection.PickObject(
            ObjectType.Element, "Pick the SOURCE panel")
        source = doc.GetElement(reference)
        references = uidoc.Selection.PickObjects(
            ObjectType.Element,
            "Pick the DESTINATION(s) - equipment, isolators, panels - then "
            "click Finish")
    except Exception:
        return []
    connections = []
    for reference in references:
        destination = doc.GetElement(reference)
        if destination is None or destination.Id == source.Id:
            continue
        connections.append((source, destination, ""))
    return connections


# =============================================================================
# DISTRIBUTION TREE: MDB -> SMDBs -> DBs -> isolators, with cable lengths
# =============================================================================
# Starts at the main board(s) in the model and follows the Revit circuits
# down: every panel / board a board feeds, and every isolator on (or wired
# behind) its circuits. Lights, sockets and other devices are left out, and
# the tree stops at isolators. Each connection is measured with the same
# route rules as the rest of the tool. The result is written to Excel (.xlsx)
# and PDF without needing Excel or any add-on installed.
# =============================================================================
MDB_PATTERN = re.compile(r"(?<![A-Z])E?MDB", re.IGNORECASE)


class TreeNode(object):
    def __init__(self, element, parent, circuit, kind):
        self.element = element
        self.parent = parent
        self.circuit = circuit or ""
        self.kind = kind                    # "main", "panel", "isolator"
        self.children = []
        self.depth = 0 if parent is None else parent.depth + 1
        self.route = None
        self.problem = ""
        self.last = True                    # last child of its parent

    @property
    def name(self):
        # fixtures / isolators: their Comments are easier to recognise
        # than a generated name (ME-ME-FCU ID : 2986670)
        if self.kind in ("isolator", "load"):
            text = identity_text(self.element)
            if text:
                return text
        return get_name(self.element)

    def ancestors(self):
        node = self.parent
        found = []
        while node is not None:
            found.append(node)
            node = node.parent
        return list(reversed(found))

    def path_text(self):
        return u" > ".join([node.name for node in self.ancestors()]
                           + [self.name])



def find_main_boards(panels, by_panel, info=None):
    """The MDB(s): boards named MDB (not SMDB) that nothing feeds; else the
    named ones; else every board that feeds others but is fed by none.
    A busbar board (BB-A1-02) that feeds boards but is fed by nothing in
    the circuits starts a tree of its own as well."""
    fed = set()
    for members in by_panel.values():
        for _, member in members:
            fed.add(element_id_value(member.Id))
    named = [panel for panel in panels if MDB_PATTERN.search(get_name(panel))]
    unfed_named = [panel for panel in named
                   if element_id_value(panel.Id) not in fed]
    busbars = [panel for panel in panels
               if element_id_value(panel.Id) not in fed
               and by_panel.get(element_id_value(panel.Id))
               and board_busbar(panel, info) is not None
               and panel not in named]
    if unfed_named:
        return unfed_named + busbars
    if named:
        return named + busbars
    return [panel for panel in panels
            if element_id_value(panel.Id) not in fed
            and by_panel.get(element_id_value(panel.Id))]


def node_level_id(node, bands):
    """The level a board / isolator is on (by its height if it has none)."""
    level_id = get_element_level_id(node.element)
    if level_id is not None and level_id in bands.band:
        return level_id
    point = equipment_point(node.element)
    return bands.band_of_height(point[2]) if point is not None else level_id


def filter_tree_mdb_feeders(nodes, info=None):
    """Only the main boards and every element on their circuits (boards,
    isolators, loads). A busbar board (BB-A1-02) on them is looked
    through: the boards it feeds along the busbar are kept too."""
    kept_set = set(node for node in nodes
                   if node.parent is None or node.depth == 1)
    pending = [node for node in kept_set
               if board_busbar(node.element, info) is not None]
    while pending:
        node = pending.pop()
        for child in node.children:
            if child in kept_set:
                continue
            kept_set.add(child)
            if board_busbar(child.element, info) is not None:
                pending.append(child)
    kept = [node for node in nodes if node in kept_set]
    for node in kept:
        node.children = [child for child in node.children
                         if child in kept_set]
        for index, child in enumerate(node.children):
            child.last = index == len(node.children) - 1
    return kept


def filter_tree_boards(nodes, board_ids, downstream=True):
    """Only the chosen boards, with the boards feeding each (the route from
    the MDB) and, with downstream, everything they feed. The tree is
    pruned in place; returns the nodes kept, in order."""
    if not board_ids:
        return nodes
    kept = set()
    for node in nodes:
        if element_id_value(node.element.Id) not in board_ids:
            continue
        kept.add(node)
        kept.update(node.ancestors())
        if downstream:
            pending = list(node.children)
            while pending:
                child = pending.pop()
                kept.add(child)
                pending.extend(child.children)
    for node in nodes:
        node.children = [child for child in node.children if child in kept]
        for index, child in enumerate(node.children):
            child.last = index == len(node.children) - 1
    return [node for node in nodes if node in kept]


def filter_tree_levels(nodes, level_ids, bands):
    """Only the boards / isolators on these levels, with the boards that
    feed them (the route from the MDB stays whole) and the main boards.
    The tree is pruned in place; returns the nodes kept, in order."""
    if not level_ids:
        return nodes
    kept = set()
    for node in nodes:
        if node.parent is None:
            kept.add(node)
        elif node_level_id(node, bands) in level_ids:
            kept.add(node)
            kept.update(node.ancestors())
    for node in nodes:
        node.children = [child for child in node.children if child in kept]
        for index, child in enumerate(node.children):
            child.last = index == len(node.children) - 1
    return [node for node in nodes if node in kept]


def build_tree(roots, by_panel, isolators_by_id):
    """TreeNodes in report order (each board followed by what it feeds)."""
    ordered = []
    placed = set()

    def children_of(node):
        panel_id = element_id_value(node.element.Id)
        boards, isolators, loads = [], [], []
        seen = set()
        for number, member in by_panel.get(panel_id, []):
            key = element_id_value(member.Id)
            if key in seen or key in placed:
                continue
            if node.kind == "main" and not is_isolator(member) and not (
                    is_category(member, BuiltInCategory.OST_ElectricalEquipment)
                    or destination_type(member) == "panel"):
                # the MDB: every element on its circuits is reported
                # (chillers, pumps, lifts, ... not only boards)
                seen.add(key)
                loads.append((member, number))
                continue
            if is_isolator(member):
                seen.add(key)
                isolators.append((member, number))
            elif (is_category(member, BuiltInCategory.OST_ElectricalEquipment)
                  or destination_type(member) == "panel"):
                seen.add(key)
                boards.append((member, number))
            elif isolators_by_id and any(
                    is_category(member, builtin)
                    for builtin in EQUIPMENT_CATEGORIES):
                # equipment on this circuit: an isolator wired behind it
                # (lights, sockets and other devices are left out)
                for isolator in isolators_behind([member], isolators_by_id):
                    other = element_id_value(isolator.Id)
                    if other not in seen and other not in placed:
                        seen.add(other)
                        isolators.append((isolator, number))
        boards.sort(key=lambda pair: get_name(pair[0]).lower())
        isolators.sort(key=lambda pair: get_name(pair[0]).lower())
        result = [TreeNode(member, node, number, "panel")
                  for member, number in boards]
        result += [TreeNode(member, node, number, "isolator")
                   for member, number in isolators]
        loads.sort(key=lambda pair: get_name(pair[0]).lower())
        result += [TreeNode(member, node, number, "load")
                   for member, number in loads]
        return result

    def walk(node):
        ordered.append(node)
        placed.add(element_id_value(node.element.Id))
        if node.kind in ("isolator", "load"):
            return              # the tree stops at isolators and loads
        node.children = children_of(node)
        for child in node.children:
            placed.add(element_id_value(child.element.Id))
        for index, child in enumerate(node.children):
            child.last = index == len(node.children) - 1
            walk(child)

    for root in roots:
        if element_id_value(root.Id) in placed:
            continue
        walk(TreeNode(root, None, "", "main"))
    return ordered


def measure_tree(nodes, values, detail_lines, bands, info=None):
    connections = [(node.parent.element, node.element, node.circuit)
                   for node in nodes if node.parent is not None]
    network, result = measure_all(values, detail_lines, bands, connections,
                                  info)
    by_pair = {}
    for route in result["routes"]:
        by_pair[(element_id_value(route["source"].Id),
                 element_id_value(route["destination"].Id))] = route
    problems = {}
    for element, reason in result["unreachable"]:
        problems.setdefault(element_id_value(element.Id), reason)
    for node in nodes:
        if node.parent is None:
            continue
        key = (element_id_value(node.parent.element.Id),
               element_id_value(node.element.Id))
        node.route = by_pair.get(key)
        if node.route is None:
            node.problem = problems.get(
                element_id_value(node.element.Id),
                problems.get(element_id_value(node.parent.element.Id),
                             "not measured"))
    return network, result


KIND_LABELS = {"main": u"Main board", "panel": u"Board / DB",
               "load": u"Load / equipment",
               "isolator": u"Isolator"}
BUSBAR_BOARD_LABEL = u"Busbar (bus duct)"


def kind_label(node):
    if getattr(node, "busbar", False):
        return BUSBAR_BOARD_LABEL
    return KIND_LABELS[node.kind]


def tree_label(node):
    return u"{}{}".format(u"    " * node.depth, node.name)


def metres_or_blank(value):
    return round(metres(value), 2) if value is not None else u""


TREE_HEADER = (
    u"Tree level", u"Board / isolator", u"Type", u"Fed from", u"Circuit",
    u"Model level", u"Load name", u"Comments", u"Family : type",
    u"Tray route (m)",
    u"Level difference / riser (m)", u"Branch (m)", u"Vertical drops (m)",
    u"Cable length (m)", u"Note",
    u"Level change", u"Route (level by level)",
)


def tree_rows(nodes):
    rows = []
    for node in nodes:
        route = node.route
        rows.append((
            node.depth,
            tree_label(node),
            kind_label(node),
            node.parent.name if node.parent is not None else u"-",
            node.circuit,
            get_level_name(node.element),
            get_load_name(node.element),
            get_comments(node.element),
            family_type_name(node.element),
            metres_or_blank(route["tray"]) if route else u"",
            metres_or_blank(route["riser"]) if route else u"",
            metres_or_blank(route["branch"]) if route else u"",
            metres_or_blank(route["drops"]) if route else u"",
            metres_or_blank(route["total"]) if route else u"",
            (route["note"] if route else node.problem) or u"",
            level_change(node) if hasattr(node, "level_name") else u"",
            route.get("legs", u"") if route else u"",
        ))
    return rows


# ----- Excel (.xlsx) without Excel --------------------------------------------
def _xml(text):
    text = u"{}".format(text)
    return (text.replace(u"&", u"&amp;").replace(u"<", u"&lt;")
            .replace(u">", u"&gt;").replace(u'"', u"&quot;"))


def _column_name(index):
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _sheet_xml(header, rows, widths, bold_rows=(), extras=None):
    extras = extras or {}
    links = extras.get("links", {})
    lines = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             u'<worksheet xmlns="http://schemas.openxmlformats.org/'
             u'spreadsheetml/2006/main" xmlns:r="http://schemas.'
             u'openxmlformats.org/officeDocument/2006/relationships">',
             u'<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" '
             u'topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
             u'</sheetView></sheetViews>', u'<cols>']
    for index, width in enumerate(widths):
        lines.append(u'<col min="{0}" max="{0}" width="{1}" customWidth="1"/>'
                     .format(index + 1, width))
    lines.append(u'</cols><sheetData>')
    for row_index, row in enumerate([header] + list(rows)):
        cells = []
        for column, value in enumerate(row):
            ref = u"{}{}".format(_column_name(column), row_index + 1)
            if row_index == 0:
                style = 1
            elif (row_index - 1) in bold_rows:
                style = 3 if isinstance(value, float) else 4
            else:
                style = 2 if isinstance(value, float) else 0
            if row_index and (row_index - 1, column) in links:
                style = 5                       # a link: blue, underlined
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(u'<c r="{}" s="{}"><v>{}</v></c>'.format(
                    ref, style, value))
            elif value in (None, u""):
                continue
            else:
                cells.append(u'<c r="{}" s="{}" t="inlineStr"><is><t '
                             u'xml:space="preserve">{}</t></is></c>'.format(
                                 ref, style, _xml(value)))
        lines.append(u'<row r="{}">{}</row>'.format(row_index + 1,
                                                     u"".join(cells)))
    lines.append(u'</sheetData>')
    if rows and extras.get("filter", True):
        lines.append(u'<autoFilter ref="A1:{}{}"/>'.format(
            _column_name(len(header) - 1), len(rows) + 1))
    if links:
        lines.append(u'<hyperlinks>')
        for (row_index, column), location in sorted(links.items()):
            lines.append(u'<hyperlink ref="{}{}" location="{}" display="view"/>'
                         .format(_column_name(column), row_index + 2,
                                 _xml(location)))
        lines.append(u'</hyperlinks>')
    if extras.get("images"):
        lines.append(u'<drawing r:id="rId1"/>')
    lines.append(u'</worksheet>')
    return u"".join(lines)


def _drawing_xml(images):
    """images: [(png, row, column, width px, height px)], 0-based cells."""
    parts = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             u'<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/'
             u'drawingml/2006/spreadsheetDrawing" xmlns:a="http://schemas.'
             u'openxmlformats.org/drawingml/2006/main" xmlns:r="http://'
             u'schemas.openxmlformats.org/officeDocument/2006/relationships">']
    for number, (_, row, column, width, height) in enumerate(images, 1):
        cx, cy = int(width * 9525), int(height * 9525)
        parts.append(
            u'<xdr:oneCellAnchor><xdr:from><xdr:col>{col}</xdr:col><xdr:colOff>'
            u'0</xdr:colOff><xdr:row>{row}</xdr:row><xdr:rowOff>0</xdr:rowOff>'
            u'</xdr:from><xdr:ext cx="{cx}" cy="{cy}"/><xdr:pic><xdr:nvPicPr>'
            u'<xdr:cNvPr id="{id}" name="Route sketch {n}"/><xdr:cNvPicPr>'
            u'<a:picLocks noChangeAspect="1"/></xdr:cNvPicPr></xdr:nvPicPr>'
            u'<xdr:blipFill><a:blip r:embed="rId{n}"/><a:stretch><a:fillRect/>'
            u'</a:stretch></xdr:blipFill><xdr:spPr><a:xfrm><a:off x="0" y="0"/>'
            u'<a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect">'
            u'<a:avLst/></a:prstGeom></xdr:spPr></xdr:pic><xdr:clientData/>'
            u'</xdr:oneCellAnchor>'.format(col=column, row=row, cx=cx, cy=cy,
                                           id=number + 1, n=number))
    parts.append(u'</xdr:wsDr>')
    return u"".join(parts)


def write_xlsx(path, sheets):
    """sheets: [(name, header, rows, widths, bold_rows[, extras])];
    extras: {"links": {(row, column): "'Sheet'!B5"},
             "images": [(png, row, column, w, h)], "filter": bool}."""
    sheets = [tuple(sheet) + (({},) if len(sheet) == 5 else ())
              for sheet in sheets]
    styles = (
        u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        u'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
        u'2006/main"><numFmts count="1"><numFmt numFmtId="164" '
        u'formatCode="0.00"/></numFmts>'
        u'<fonts count="4"><font><sz val="10"/><name val="Calibri"/></font>'
        u'<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/>'
        u'</font><font><b/><sz val="10"/><name val="Calibri"/></font>'
        u'<font><u/><sz val="10"/><color rgb="FF2563EB"/><name val="Calibri"/>'
        u'</font></fonts>'
        u'<fills count="4"><fill><patternFill patternType="none"/></fill>'
        u'<fill><patternFill patternType="gray125"/></fill>'
        u'<fill><patternFill patternType="solid"><fgColor rgb="FF1E3A8A"/>'
        u'</patternFill></fill><fill><patternFill patternType="solid">'
        u'<fgColor rgb="FFDBEAFE"/></patternFill></fill></fills>'
        u'<borders count="1"><border/></borders>'
        u'<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" '
        u'borderId="0"/></cellStyleXfs><cellXfs count="6">'
        u'<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        u'<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" '
        u'applyFont="1" applyFill="1"/>'
        u'<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" '
        u'applyNumberFormat="1"/>'
        u'<xf numFmtId="164" fontId="2" fillId="3" borderId="0" xfId="0" '
        u'applyNumberFormat="1" applyFont="1" applyFill="1"/>'
        u'<xf numFmtId="0" fontId="2" fillId="3" borderId="0" xfId="0" '
        u'applyFont="1" applyFill="1"/>'
        u'<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" '
        u'applyFont="1"/>'
        u'</cellXfs><cellStyles count="1"><cellStyle name="Normal" '
        u'xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    content_types = [
        u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        u'<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        u'content-types"><Default Extension="rels" ContentType="application/'
        u'vnd.openxmlformats-package.relationships+xml"/><Default '
        u'Extension="xml" ContentType="application/xml"/><Override '
        u'PartName="/xl/workbook.xml" ContentType="application/vnd.'
        u'openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        u'<Override PartName="/xl/styles.xml" ContentType="application/vnd.'
        u'openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    workbook = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                u'<workbook xmlns="http://schemas.openxmlformats.org/'
                u'spreadsheetml/2006/main" xmlns:r="http://schemas.'
                u'openxmlformats.org/officeDocument/2006/relationships">'
                u'<sheets>']
    relations = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 u'<Relationships xmlns="http://schemas.openxmlformats.org/'
                 u'package/2006/relationships">']
    defined = []
    media = []          # (archive name, png path)
    drawing_parts = []  # (archive name, text)
    if any(sheet[5].get("images") for sheet in sheets):
        content_types.append(u'<Default Extension="png" ContentType='
                             u'"image/png"/>')
    for index, (name, header, rows, widths, bold_rows, extras) in \
            enumerate(sheets):
        number = index + 1
        images = extras.get("images") or []
        if images:
            drawing = len([part for part in drawing_parts
                           if part[0].endswith(".rels")]) + 1
            content_types.append(
                u'<Override PartName="/xl/drawings/drawing{}.xml" ContentType='
                u'"application/vnd.openxmlformats-officedocument.drawing+xml"'
                u'/>'.format(drawing))
            drawing_parts.append((
                "xl/worksheets/_rels/sheet{}.xml.rels".format(number),
                u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                u'<Relationships xmlns="http://schemas.openxmlformats.org/'
                u'package/2006/relationships"><Relationship Id="rId1" Type='
                u'"http://schemas.openxmlformats.org/officeDocument/2006/'
                u'relationships/drawing" Target="../drawings/drawing{}.xml"/>'
                u'</Relationships>'.format(drawing)))
            drawing_parts.append(("xl/drawings/drawing{}.xml".format(drawing),
                                  _drawing_xml(images)))
            image_relations = []
            for image_number, image in enumerate(images, 1):
                media_name = "image{}.png".format(len(media) + 1)
                media.append(("xl/media/" + media_name, image[0]))
                image_relations.append(
                    u'<Relationship Id="rId{}" Type="http://schemas.'
                    u'openxmlformats.org/officeDocument/2006/relationships/'
                    u'image" Target="../media/{}"/>'.format(image_number,
                                                            media_name))
            drawing_parts.append((
                "xl/drawings/_rels/drawing{}.xml.rels".format(drawing),
                u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                u'<Relationships xmlns="http://schemas.openxmlformats.org/'
                u'package/2006/relationships">' + u"".join(image_relations)
                + u'</Relationships>'))
        content_types.append(
            u'<Override PartName="/xl/worksheets/sheet{}.xml" ContentType='
            u'"application/vnd.openxmlformats-officedocument.spreadsheetml.'
            u'worksheet+xml"/>'.format(number))
        workbook.append(u'<sheet name="{}" sheetId="{}" r:id="rId{}"/>'.format(
            _xml(name[:31]), number, number))
        relations.append(
            u'<Relationship Id="rId{0}" Type="http://schemas.openxmlformats.'
            u'org/officeDocument/2006/relationships/worksheet" Target='
            u'"worksheets/sheet{0}.xml"/>'.format(number))
        if rows and extras.get("filter", True):
            defined.append(
                u'<definedName name="_xlnm._FilterDatabase" localSheetId="{}" '
                u'hidden="1">\'{}\'!$A$1:${}${}</definedName>'.format(
                    index, _xml(name[:31]), _column_name(len(header) - 1),
                    len(rows) + 1))
    relations.append(
        u'<Relationship Id="rId{}" Type="http://schemas.openxmlformats.org/'
        u'officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        .format(len(sheets) + 1))
    workbook.append(u'</sheets>')
    if defined:
        workbook.append(u'<definedNames>{}</definedNames>'.format(
            u"".join(defined)))
    workbook.append(u'</workbook>')
    content_types.append(u'</Types>')
    relations.append(u'</Relationships>')
    root_relations = (
        u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        u'<Relationships xmlns="http://schemas.openxmlformats.org/package/'
        u'2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
        u'openxmlformats.org/officeDocument/2006/relationships/'
        u'officeDocument" Target="xl/workbook.xml"/></Relationships>')
    try:
        archive = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
    except Exception:
        archive = zipfile.ZipFile(path, "w", zipfile.ZIP_STORED)
    try:
        parts = [("[Content_Types].xml", u"".join(content_types)),
                 ("_rels/.rels", root_relations),
                 ("xl/workbook.xml", u"".join(workbook)),
                 ("xl/_rels/workbook.xml.rels", u"".join(relations)),
                 ("xl/styles.xml", styles)]
        for index, (name, header, rows, widths, bold_rows, extras) in \
                enumerate(sheets):
            parts.append(("xl/worksheets/sheet{}.xml".format(index + 1),
                          _sheet_xml(header, rows, widths, bold_rows,
                                     extras)))
        parts.extend(drawing_parts)
        for name, text in parts:
            archive.writestr(name, text.encode("utf-8"))
        for name, png in media:
            archive.write(png, name)
    finally:
        archive.close()
    return path


def write_routes_xlsx(path, routes, bands=None):
    """The routes table in an Excel file."""
    widths = [22, 10, 26, 26, 10, 12, 30, 24, 30, 9, 11, 13, 12, 11, 12, 50,
              90]
    write_xlsx(path, [(u"Cable routes", tuple(EXPORT_HEADER),
                       export_rows(routes), widths, ())])
    return None


# ----- PDF without any library --------------------------------------------------
PAGE_W, PAGE_H = 1190.55, 841.89            # A3 landscape, points
MARGIN = 36.0


def _pdf_text(text):
    text = u"{}".format(text)
    try:
        raw = text.encode("cp1252")
    except Exception:
        raw = text.encode("cp1252", "replace")
    raw = raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(") \
        .replace(b")", b"\\)")
    return raw


def _text_width(text, size):
    width = 0.0
    for character in u"{}".format(text):
        if character.isupper():
            width += 0.667
        elif character.isdigit():
            width += 0.556
        elif character in u" .,:;|!il'":
            width += 0.278
        elif character.islower():
            width += 0.52
        else:
            width += 0.58
    return width * size


def _fit(text, width, size):
    text = u"{}".format(text)
    if _text_width(text, size) <= width:
        return text
    while text and _text_width(text + u"...", size) > width:
        text = text[:-1]
    return text + u"..."


class PdfDocument(object):
    """Just enough PDF: pages of text, lines and filled boxes."""

    def __init__(self):
        self.pages = []
        self.current = None

    def new_page(self):
        self.current = []
        self.pages.append(self.current)

    def text(self, x, y, text, size=8, bold=False, colour=(0, 0, 0)):
        self.current.append(
            b"BT /" + (b"F2" if bold else b"F1") + b" " +
            ("{:.2f}".format(size)).encode("ascii") + b" Tf " +
            ("{:.3f} {:.3f} {:.3f} rg {:.2f} {:.2f} Td (".format(
                colour[0], colour[1], colour[2], x, PAGE_H - y)
             ).encode("ascii") + _pdf_text(text) + b") Tj ET")

    def line(self, x1, y1, x2, y2, width=0.5, colour=(0.6, 0.65, 0.7)):
        self.current.append((
            "{:.3f} {:.3f} {:.3f} RG {:.2f} w {:.2f} {:.2f} m {:.2f} {:.2f} "
            "l S".format(colour[0], colour[1], colour[2], width, x1,
                         PAGE_H - y1, x2, PAGE_H - y2)).encode("ascii"))

    def box(self, x, y, w, h, colour):
        self.current.append((
            "{:.3f} {:.3f} {:.3f} rg {:.2f} {:.2f} {:.2f} {:.2f} re f".format(
                colour[0], colour[1], colour[2], x, PAGE_H - y - h, w, h)
        ).encode("ascii"))

    def outline(self, x, y, w, h, colour, width=0.8):
        self.current.append((
            "{:.3f} {:.3f} {:.3f} RG {:.2f} w {:.2f} {:.2f} {:.2f} {:.2f} re S"
            .format(colour[0], colour[1], colour[2], width, x,
                    PAGE_H - y - h, w, h)).encode("ascii"))

    def circle(self, cx, cy, radius, colour, width=1.0):
        k = 0.5523 * radius             # Bezier approximation of a circle
        cy = PAGE_H - cy
        self.current.append((
            "{c[0]:.3f} {c[1]:.3f} {c[2]:.3f} RG {w:.2f} w "
            "{x1:.2f} {y:.2f} m "
            "{x1:.2f} {yk1:.2f} {xk1:.2f} {y1:.2f} {x:.2f} {y1:.2f} c "
            "{xk0:.2f} {y1:.2f} {x0:.2f} {yk1:.2f} {x0:.2f} {y:.2f} c "
            "{x0:.2f} {yk0:.2f} {xk0:.2f} {y0:.2f} {x:.2f} {y0:.2f} c "
            "{xk1:.2f} {y0:.2f} {x1:.2f} {yk0:.2f} {x1:.2f} {y:.2f} c S"
            .format(c=colour, w=width, x=cx, y=cy, x0=cx - radius,
                    x1=cx + radius, y0=cy - radius, y1=cy + radius,
                    xk0=cx - k, xk1=cx + k, yk0=cy - k, yk1=cy + k)
        ).encode("ascii"))

    def save(self, path):
        objects = []                         # bytes of objects 1..n

        def add(body):
            objects.append(body)
            return len(objects)

        font_regular = add(b"<< /Type /Font /Subtype /Type1 /BaseFont "
                           b"/Helvetica /Encoding /WinAnsiEncoding >>")
        font_bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont "
                        b"/Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        pages_id = add(b"")                  # filled in below
        page_ids = []
        for commands in self.pages:
            stream = b"\n".join(commands)
            content = add(("<< /Length {} >>\nstream\n".format(len(stream))
                           ).encode("ascii") + stream + b"\nendstream")
            page_ids.append(add((
                "<< /Type /Page /Parent {} 0 R /MediaBox [0 0 {:.2f} {:.2f}] "
                "/Resources << /Font << /F1 {} 0 R /F2 {} 0 R >> >> "
                "/Contents {} 0 R >>".format(
                    pages_id, PAGE_W, PAGE_H, font_regular, font_bold,
                    content)).encode("ascii")))
        objects[pages_id - 1] = ("<< /Type /Pages /Kids [{}] /Count {} >>"
                                 .format(" ".join("{} 0 R".format(item)
                                                  for item in page_ids),
                                         len(page_ids))).encode("ascii")
        catalog = add(("<< /Type /Catalog /Pages {} 0 R >>".format(pages_id)
                       ).encode("ascii"))
        output_bytes = [b"%PDF-1.4\n"]
        offsets = []
        position = len(output_bytes[0])
        for index, body in enumerate(objects):
            offsets.append(position)
            chunk = ("{} 0 obj\n".format(index + 1)).encode("ascii") + body \
                + b"\nendobj\n"
            output_bytes.append(chunk)
            position += len(chunk)
        xref = ["xref", "0 {}".format(len(objects) + 1),
                "0000000000 65535 f "]
        xref += ["{:010d} 00000 n ".format(offset) for offset in offsets]
        output_bytes.append(("\n".join(xref) + "\ntrailer\n<< /Size {} /Root "
                             "{} 0 R >>\nstartxref\n{}\n%%EOF\n".format(
                                 len(objects) + 1, catalog, position)
                             ).encode("ascii"))
        stream = open(path, "wb")
        try:
            stream.write(b"".join(output_bytes))
        finally:
            stream.close()
        return path


PDF_COLUMNS = (            # (title, width, align, row value index)
    (u"Board / isolator", 250.0, "left", None),
    (u"Type", 70.0, "left", 2),
    (u"Fed from", 110.0, "left", 3),
    (u"Circuit", 50.0, "left", 4),
    (u"Level", 70.0, "left", 5),
    (u"Comments", 160.0, "left", 7),
    (u"Tray", 52.0, "right", 9),
    (u"Riser", 52.0, "right", 10),
    (u"Branch", 52.0, "right", 11),
    (u"Cable (m)", 62.0, "right", 13),
    (u"Note", 0.0, "left", 14),
)
ROW_H = 13.0
INDENT = 12.0


# ----- Single-line diagram ------------------------------------------------------
# One layout, two outputs: PDF pages and (optionally) a Revit drafting view.
# Each tree node is one row. A board is a box; a vertical bus drops from the
# box and each outgoing feeder leaves it horizontally, labelled with its
# circuit and cable length; an isolator is drawn as a switch symbol.
# Units are PDF points (1/72 inch), y downwards.
SLD_ROW = 24.0
SLD_BOX_W = 132.0
SLD_BOX_H = 15.0
SLD_BUS = 12.0              # bus x offset from the left of a board box
SLD_INFO_W = 190.0          # room kept right of the deepest box
SLD_TEXT = 7.5
SLD_SMALL = 6.5

SLD_BLUE = (0.12, 0.23, 0.54)
SLD_PURPLE = (0.35, 0.2, 0.55)
SLD_GREY = (0.33, 0.37, 0.43)
SLD_RED = (0.73, 0.11, 0.11)
SLD_LEVEL_W = 86.0          # level column at the left of the diagram
LEVEL_COLOURS = (
    (0.11, 0.47, 0.71), (0.85, 0.37, 0.0), (0.17, 0.55, 0.3),
    (0.75, 0.1, 0.45), (0.45, 0.3, 0.7), (0.0, 0.5, 0.55),
    (0.6, 0.42, 0.05), (0.4, 0.4, 0.45),
)
NO_LEVEL = u"(no level)"


def level_elevation(element):
    level_id = get_element_level_id(element)
    if level_id is None:
        return None
    try:
        level = doc.GetElement(ElementId(level_id))
    except Exception:
        return None
    for name in ("ProjectElevation", "Elevation"):
        try:
            return float(getattr(level, name))
        except Exception:
            continue
    return None


def _tint(colour, amount=0.85):
    return tuple(part + (1.0 - part) * amount for part in colour)


def assign_levels(nodes):
    """Give every node its level name, height and colour (colours go up
    the building in order). Returns the levels, highest first, as
    [{"name", "colour", "boards", "isolators"}]."""
    heights = {}
    for node in nodes:
        if not hasattr(node, "level_name"):
            node.level_name = get_level_name(node.element) or NO_LEVEL
            node.level_height = level_elevation(node.element)
        known = heights.get(node.level_name)
        if node.level_height is not None and (
                known is None or node.level_height < known):
            heights[node.level_name] = node.level_height
        else:
            heights.setdefault(node.level_name, None)
    ordered = sorted(heights, key=lambda name: (
        heights[name] is None, heights[name] or 0.0, name.lower()))
    colours = {}
    levels = []
    for index, name in enumerate(ordered):
        colours[name] = LEVEL_COLOURS[index % len(LEVEL_COLOURS)]
        levels.append({"name": name, "colour": colours[name],
                       "boards": 0, "isolators": 0})
    by_name = dict((level["name"], level) for level in levels)
    for node in nodes:
        node.level_colour = colours[node.level_name]
        by_name[node.level_name]["isolators" if node.kind == "isolator"
                                 else "boards"] += 1
    levels.reverse()
    return levels


def level_change(node):
    """'up from Level 1' when the feeder comes from another level."""
    parent = node.parent
    if parent is None or parent.level_name == node.level_name:
        return u""
    if node.level_height is not None and parent.level_height is not None:
        word = u"up" if node.level_height > parent.level_height else u"down"
        return u"{} from {}".format(word, parent.level_name)
    return u"from {}".format(parent.level_name)


def sld_level_key(levels, width):
    """The level key: every level, highest first, with its colour and how
    many boards and isolators are on it. Returns (items, height)."""
    items = [("text", 0, 8, u"Levels (top to bottom):", SLD_SMALL, True,
              SLD_GREY)]
    x, y = 92.0, 0.0
    for level in levels:
        name = _fit(level["name"], 110, SLD_SMALL)
        count = u"{} board(s), {} isolator(s)".format(level["boards"],
                                                      level["isolators"])
        pill = _text_width(name, SLD_SMALL) + 10
        needed = pill + 6 + _text_width(count, SLD_SMALL) + 18
        if x + needed > width and x > 92.0:
            x, y = 92.0, y + 15
        items.append(("box", x, y, pill, 11, _tint(level["colour"]),
                      level["colour"]))
        items.append(("text", x + 5, y + 8, name, SLD_SMALL, True,
                      level["colour"]))
        items.append(("text", x + pill + 5, y + 8, count, SLD_SMALL, False,
                      SLD_GREY))
        x += needed
    return items, y + 15


def sld_column_width(nodes, page_width):
    deepest = max([node.depth for node in nodes] + [1])
    room = page_width - SLD_LEVEL_W - SLD_BOX_W - SLD_INFO_W
    return max(70.0, min(150.0, room / float(deepest)))


def sld_row(node, top, column):
    """Drawing primitives for one row:
    ("line", x1, y1, x2, y2, colour, width)
    ("box", x, y, w, h, fill, stroke)
    ("circle", cx, cy, r, colour)
    ("text", x, baseline, text, size, bold, colour)"""
    items = []
    depth = node.depth
    middle = top + SLD_ROW / 2.0
    bottom = top + SLD_ROW
    x0 = depth * column

    def bus_x(level):
        return level * column + SLD_BUS

    ancestors = node.ancestors()
    for level in range(1, depth):
        if not ancestors[level].last:          # that board's bus goes on
            items.append(("line", bus_x(level - 1), top, bus_x(level - 1),
                          bottom, SLD_BLUE, 1.0))
    if depth > 0:
        bx = bus_x(depth - 1)
        items.append(("line", bx, top, bx, middle if node.last else bottom,
                      SLD_BLUE, 1.0))
        items.append(("line", bx, middle, x0, middle, SLD_BLUE, 1.0))
        route = node.route
        if route is not None:
            label = u"{}{:.1f} m".format(
                u"Cct {}  ".format(node.circuit) if node.circuit else u"",
                metres(route["total"]))
            colour = SLD_GREY
            if u"CHECK" in (route.get("note") or u""):
                label += u" (check)"
                colour = (0.8, 0.42, 0.0)
        else:
            label = u"not measured"
            colour = SLD_RED
        label = _fit(label, x0 - bx - 6, SLD_SMALL)
        items.append(("text", bx + 4, middle - 3, label, SLD_SMALL, False,
                      colour))

    info = u""
    change = level_change(node)

    if node.kind == "isolator":
        radius = 2.2
        items.append(("circle", x0 + radius, middle, radius, SLD_PURPLE))
        items.append(("line", x0 + 2 * radius, middle, x0 + 15, middle - 6,
                      SLD_PURPLE, 1.0))         # the open switch blade
        items.append(("line", x0 + 15, middle - 2.5, x0 + 15, middle,
                      SLD_PURPLE, 1.0))
        items.append(("line", x0 + 15, middle, x0 + 20, middle,
                      SLD_PURPLE, 1.0))
        name = _fit(node.name, SLD_BOX_W - 24, SLD_TEXT)
        items.append(("text", x0 + 24, middle + 2.6, name, SLD_TEXT, True,
                      SLD_PURPLE))
        info_x = x0 + 24 + _text_width(name, SLD_TEXT) + 8
    else:
        main = node.kind == "main"
        items.append(("box", x0, middle - SLD_BOX_H / 2.0, SLD_BOX_W,
                      SLD_BOX_H, SLD_BLUE if main else (0.86, 0.92, 1.0),
                      SLD_BLUE))
        items.append(("box", x0, middle - SLD_BOX_H / 2.0, 5, SLD_BOX_H,
                      node.level_colour, node.level_colour))   # level stripe
        items.append(("text", x0 + 9, middle + 2.6,
                      _fit(node.name, SLD_BOX_W - 13, SLD_TEXT), SLD_TEXT,
                      True, (1, 1, 1) if main else (0.06, 0.09, 0.16)))
        if node.children:                       # this board's bus starts
            items.append(("line", bus_x(depth), middle + SLD_BOX_H / 2.0,
                          bus_x(depth), bottom, SLD_BLUE, 1.0))
        info_x = x0 + SLD_BOX_W + 6
    if info:
        items.append(("text", info_x, middle + 2.4, info, SLD_SMALL, False,
                      SLD_GREY))
        info_x += _text_width(info, SLD_SMALL) + 10
    if change:
        items.append(("text", info_x, middle + 2.4, change, SLD_SMALL, True,
                      node.level_colour))
    # everything moves right of the level column
    items = [(item[0],) + _shift(item, SLD_LEVEL_W, 0) for item in items]
    name = _fit(node.level_name, SLD_LEVEL_W - 20, SLD_SMALL)
    items.insert(0, ("box", 0, middle - 6, SLD_LEVEL_W - 12, 12,
                     _tint(node.level_colour), node.level_colour))
    items.insert(1, ("text", 5, middle + 2.4, name, SLD_SMALL, True,
                     node.level_colour))
    items.insert(2, ("line", SLD_LEVEL_W - 4, top, SLD_LEVEL_W - 4, bottom,
                     (0.8, 0.83, 0.87), 0.5))
    return items


def sld_legend():
    """A legend line: board box, isolator symbol and feeder label."""
    items = [("box", 0, 0, 28, 10, (0.86, 0.92, 1.0), SLD_BLUE),
             ("text", 34, 7.5, u"Board / DB", SLD_SMALL, False, SLD_GREY),
             ("circle", 102, 5, 2.2, SLD_PURPLE),
             ("line", 104.4, 5, 115, -1, SLD_PURPLE, 1.0),
             ("line", 115, 2.5, 115, 5, SLD_PURPLE, 1.0),
             ("line", 115, 5, 120, 5, SLD_PURPLE, 1.0),
             ("text", 126, 7.5, u"Isolator", SLD_SMALL, False, SLD_GREY),
             ("line", 180, 5, 240, 5, SLD_BLUE, 1.0),
             ("text", 184, 2, u"Cct 3  12.5 m", SLD_SMALL, False, SLD_GREY),
             ("text", 246, 7.5, u"Feeder: circuit and cable length (tray + "
              u"level difference + branch).   Left column and coloured "
              u"stripe: the level each board / isolator is on", SLD_SMALL,
              False, SLD_GREY)]
    return items


def _pdf_draw(pdf, items, dx, dy):
    for item in items:
        kind = item[0]
        if kind == "line":
            _, x1, y1, x2, y2, colour, width = item
            pdf.line(x1 + dx, y1 + dy, x2 + dx, y2 + dy, width, colour)
        elif kind == "box":
            _, x, y, w, h, fill, stroke = item
            pdf.box(x + dx, y + dy, w, h, fill)
            pdf.outline(x + dx, y + dy, w, h, stroke)
        elif kind == "circle":
            _, cx, cy, radius, colour = item
            pdf.circle(cx + dx, cy + dy, radius, colour)
        elif kind == "text":
            _, x, y, text, size, bold, colour = item
            pdf.text(x + dx, y + dy, text, size, bold, colour)


def add_sld_pages(pdf, nodes, title):
    """The single-line diagram, paginated by rows, appended to the PDF."""
    width = PAGE_W - 2 * MARGIN
    levels = assign_levels(nodes)
    column = sld_column_width(nodes, width)
    bottom = PAGE_H - MARGIN - 16
    index = 0
    first = True
    while index < len(nodes):
        pdf.new_page()
        y = MARGIN
        if first:
            pdf.text(MARGIN, y + 14, u"Single-line diagram - {}".format(title),
                     16, True, SLD_BLUE)
            y += 26
            _pdf_draw(pdf, sld_legend(), MARGIN, y)
            y += 20
            key, height = sld_level_key(levels, width)
            _pdf_draw(pdf, key, MARGIN, y)
            y += height + 8
        else:
            parent = nodes[index].parent
            if parent is not None:
                pdf.text(MARGIN, y + 8, u"continued:  {}".format(
                    parent.path_text()), 8, False, SLD_GREY)
            y += 16
        first = False
        while index < len(nodes) and y + SLD_ROW <= bottom:
            _pdf_draw(pdf, sld_row(nodes[index], 0, column), MARGIN, y)
            y += SLD_ROW
            index += 1
        if index < len(nodes):
            pdf.text(MARGIN, bottom + 10, u"continues on the next page",
                     7, False, SLD_GREY)
        pdf.text(PAGE_W - MARGIN - 60, PAGE_H - 18,
                 u"Page {}".format(len(pdf.pages)), 8, False,
                 (0.4, 0.45, 0.5))
        pdf.text(MARGIN, PAGE_H - 18, u"Single-line diagram - {}".format(
            title), 8, False, (0.4, 0.45, 0.5))


def sld_layout(nodes, title):
    """All rows in one continuous drawing (for a Revit drafting view)."""
    column = sld_column_width(nodes, PAGE_W - 2 * MARGIN)
    items = [("text", 0, 14, u"Single-line diagram - {}".format(title), 14,
              True, SLD_BLUE)]
    items += [(item[0],) + _shift(item, 0, 26) for item in sld_legend()]
    key, height = sld_level_key(assign_levels(nodes),
                                PAGE_W - 2 * MARGIN)
    items += [(item[0],) + _shift(item, 0, 46) for item in key]
    top = 46.0 + height + 10
    for node in nodes:
        items += [(item[0],) + _shift(item, 0, top)
                  for item in sld_row(node, 0, column)]
        top += SLD_ROW
    return items


def _shift(item, dx, dy):
    kind = item[0]
    if kind == "line":
        return (item[1] + dx, item[2] + dy, item[3] + dx, item[4] + dy) + \
            tuple(item[5:])
    if kind in ("box", "circle", "text"):
        return (item[1] + dx, item[2] + dy) + tuple(item[3:])
    return tuple(item[1:])


POINT_MM = 25.4 / 72.0


def _text_note_type():
    try:
        type_id = doc.GetDefaultElementTypeId(DB.ElementTypeGroup.TextNoteType)
        if type_id is not None and type_id != ElementId.InvalidElementId:
            return doc.GetElement(type_id)
    except Exception:
        pass
    for note_type in FilteredElementCollector(doc).OfClass(DB.TextNoteType):
        return note_type
    return None


def _text_size_mm(note_type):
    try:
        size = note_type.get_Parameter(BuiltInParameter.TEXT_SIZE).AsDouble()
        if size > 0:
            return size * 304.8
    except Exception:
        pass
    return 2.5


MAX_OUTPUT_ROWS = 300       # rows of the tree printed in the output window
SLD_BATCH = 1500            # diagram items drawn per transaction


def draw_sld_view(nodes, title):
    """A drafting view at 1:1 holding the diagram as detail lines and text
    notes (scaled so the model's default text fits the rows). Returns the
    view, or raises with the reason."""
    note_type = _text_note_type()
    if note_type is None:
        raise ValueError("the model has no text note type")
    # Text notes are drawn at their type's size, so scale the layout to it.
    scale = _text_size_mm(note_type) / (SLD_TEXT * POINT_MM * 0.72)
    factor = POINT_MM * scale / 304.8          # points -> feet

    def xyz(x, y):
        return XYZ(x * factor, -y * factor, 0)

    drafting_type = None
    for view_type in FilteredElementCollector(doc).OfClass(
            DB.ViewFamilyType):
        try:
            if view_type.ViewFamily == DB.ViewFamily.Drafting:
                drafting_type = view_type
                break
        except Exception:
            continue
    if drafting_type is None:
        raise ValueError("the model has no drafting view type")

    items = sld_layout(nodes, title)
    log_step(u"single-line diagram: {} item(s) for {} board(s) / "
             u"isolator(s)".format(len(items), len(nodes)))
    group = DB.TransactionGroup(doc, "Draw distribution single-line diagram")
    group.Start()
    transaction = Transaction(doc, "Single-line diagram view")
    transaction.Start()
    try:
        view = DB.ViewDrafting.Create(doc, drafting_type.Id)
        base = u"Single-line diagram - {}".format(
            u", ".join(node.name for node in nodes if node.parent is None))
        for attempt in range(1, 100):
            try:
                view.Name = base if attempt == 1 else u"{} ({})".format(
                    base, attempt)
                break
            except Exception:
                continue
        try:
            view.Scale = 1
        except Exception:
            pass
        styles = {}

        def style_for(colour):
            key = tuple(int(round(part * 255)) for part in colour)
            if key not in styles:
                name = (u"Auto SLD - Isolator" if colour == SLD_PURPLE
                        else u"Auto SLD - Feeder")
                try:
                    styles[key] = get_line_style(name, key, 2)
                except Exception:
                    styles[key] = None
            return styles[key]

        def curve(geometry, colour):
            detail = doc.Create.NewDetailCurve(view, geometry)
            style = style_for(colour)
            if style is not None:
                try:
                    detail.LineStyle = style
                except Exception:
                    pass

        def segment(x1, y1, x2, y2, colour):
            if abs(x1 - x2) + abs(y1 - y2) < 0.5:
                return
            curve(Line.CreateBound(xyz(x1, y1), xyz(x2, y2)), colour)

        for number, item in enumerate(items):
            if number and number % SLD_BATCH == 0:
                # a few thousand lines and texts per transaction, not all
                # of them in one
                transaction.Commit()
                log_step(u"  diagram: {} of {} drawn".format(number,
                                                              len(items)))
                transaction = Transaction(doc, "Single-line diagram")
                transaction.Start()
            kind = item[0]
            if kind == "line":
                _, x1, y1, x2, y2, colour, _ = item
                segment(x1, y1, x2, y2, colour)
            elif kind == "box":
                _, x, y, w, h, _, stroke = item
                segment(x, y, x + w, y, stroke)
                segment(x + w, y, x + w, y + h, stroke)
                segment(x + w, y + h, x, y + h, stroke)
                segment(x, y + h, x, y, stroke)
            elif kind == "circle":
                _, cx, cy, radius, colour = item
                centre = xyz(cx, cy)
                for start in (0.0, math.pi):
                    curve(DB.Arc.Create(centre, radius * factor, start,
                                        start + math.pi, XYZ.BasisX,
                                        XYZ.BasisY), colour)
            elif kind == "text":
                _, x, y, text, size, bold, _ = item
                # a text note's origin is its top-left corner
                note = DB.TextNote.Create(doc, view.Id,
                                          xyz(x, y - size * 0.8), text,
                                          note_type.Id)
                if bold:
                    try:
                        formatted = note.GetFormattedText()
                        formatted.SetBoldStatus(True)
                        note.SetFormattedText(formatted)
                    except Exception:
                        pass
        transaction.Commit()
        group.Assimilate()          # one Undo removes the whole diagram
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        try:
            group.RollBack()
        except Exception:
            pass
        raise
    return view


def write_tree_pdf(path, nodes, rows, title, summary_lines):
    pdf = PdfDocument()
    widths = []
    used = sum(column[1] for column in PDF_COLUMNS)
    for column in PDF_COLUMNS:
        widths.append(column[1] or (PAGE_W - 2 * MARGIN - used))
    page_number = [0]

    def header(first):
        pdf.new_page()
        page_number[0] += 1
        y = MARGIN
        if first:
            pdf.text(MARGIN, y + 14, title, 16, True, (0.12, 0.23, 0.54))
            y += 24
            for line in summary_lines:
                pdf.text(MARGIN, y + 10, line, 9, False, (0.2, 0.25, 0.33))
                y += 13
            y += 6
        pdf.box(MARGIN, y, PAGE_W - 2 * MARGIN, ROW_H + 3,
                (0.12, 0.23, 0.54))
        x = MARGIN
        for (name, _, align, _), width in zip(PDF_COLUMNS, widths):
            tx = x + 3 if align == "left" else \
                x + width - 3 - _text_width(name, 8)
            pdf.text(tx, y + ROW_H - 1.5, name, 8, True, (1, 1, 1))
            x += width
        pdf.text(PAGE_W - MARGIN - 60, PAGE_H - 18,
                 u"Page {}".format(page_number[0]), 8, False,
                 (0.4, 0.45, 0.5))
        pdf.text(MARGIN, PAGE_H - 18, title, 8, False, (0.4, 0.45, 0.5))
        return y + ROW_H + 3

    y = header(True)
    bottom = PAGE_H - MARGIN - 10
    for node, row in zip(nodes, rows):
        if y + ROW_H > bottom:
            y = header(False)
        if node.kind == "main":
            pdf.box(MARGIN, y, PAGE_W - 2 * MARGIN, ROW_H,
                    (0.86, 0.92, 1.0))
        elif node.kind == "panel":
            pdf.box(MARGIN, y, PAGE_W - 2 * MARGIN, ROW_H,
                    (0.95, 0.97, 1.0))
        # tree lines
        ancestors = node.ancestors()
        for depth in range(1, node.depth):
            # an ancestor with siblings still to come keeps its line going
            if not ancestors[depth].last:
                lx = MARGIN + 6 + (depth - 1) * INDENT
                pdf.line(lx, y, lx, y + ROW_H)
        if node.depth > 0:
            lx = MARGIN + 6 + (node.depth - 1) * INDENT
            pdf.line(lx, y, lx, y + (ROW_H / 2.0 if node.last else ROW_H))
            pdf.line(lx, y + ROW_H / 2.0, lx + INDENT - 3, y + ROW_H / 2.0)
        x = MARGIN
        for index, ((name, _, align, value_index), width) in enumerate(
                zip(PDF_COLUMNS, widths)):
            if value_index is None:
                tx = MARGIN + 4 + node.depth * INDENT
                text = _fit(node.name, width - (tx - x) - 4, 8)
                pdf.text(tx, y + ROW_H - 3.5, text, 8,
                         node.kind != "isolator",
                         (0.06, 0.09, 0.16) if node.kind != "isolator"
                         else (0.35, 0.2, 0.55))
            else:
                value = row[value_index]
                text = u"{:.2f}".format(value) if isinstance(value, float) \
                    else u"{}".format(value)
                text = _fit(text, width - 6, 7.5)
                tx = x + 3 if align == "left" else \
                    x + width - 3 - _text_width(text, 7.5)
                warn = name == u"Note" and text.startswith((u"CHECK", u"no "))
                pdf.text(tx, y + ROW_H - 3.5, text, 7.5,
                         name == u"Cable (m)",
                         (0.73, 0.11, 0.11) if warn else (0.12, 0.16, 0.23))
            x += width
        pdf.line(MARGIN, y + ROW_H, PAGE_W - MARGIN, y + ROW_H, 0.3,
                 (0.85, 0.88, 0.92))
        y += ROW_H
    add_sld_pages(pdf, nodes, title)
    return pdf.save(path)


def open_file(path):
    try:
        from System.Diagnostics import Process
        Process.Start(path)
    except Exception:
        pass


def run_distribution_tree(values, panels, isolators_by_id, detail_lines):
    by_panel = collect_circuits()
    reset_busbar_caches()
    info = busbar_info(values) if values.get("busbar") else None
    roots = find_main_boards(panels, by_panel, info)
    if not roots:
        forms.alert("No main board (MDB) was found: no electrical equipment "
                    "is named MDB, and no board feeds others through Revit "
                    "circuits.", title=TITLE)
        return
    nodes = build_tree(roots, by_panel, isolators_by_id)
    log_step(u"tree: {} board(s) / isolator(s) / load(s) under {} main "
             u"board(s)".format(len(nodes), len(roots)))
    for node in nodes:
        node.busbar = (node.kind in ("main", "panel")
                       and board_busbar(node.element, info) is not None)
    if len(nodes) <= len(roots):
        forms.alert(u"The main board(s) {} feed no boards or isolators "
                    u"through Revit circuits.".format(
                        u", ".join(get_name(root) for root in roots)),
                    title=TITLE)
        return
    bands = LevelBands(detail_line_heights(detail_lines))
    level_suffix = u""
    if values.get("tree_mdb_only"):
        nodes = filter_tree_mdb_feeders(nodes, info)
        level_suffix = u" - MDB feeders"
        if len(nodes) <= len(roots):
            forms.alert(u"The main board(s) feed no boards directly.",
                        title=TITLE)
            return
    board_ids = values.get("tree_boards")
    if board_ids:
        nodes = filter_tree_boards(nodes, board_ids,
                                   values.get("tree_downstream", True))
        if not nodes:
            forms.alert(u"None of the boards chosen is fed from a main board "
                        u"(MDB) through Revit circuits.", title=TITLE)
            return
        roots = [node.element for node in nodes if node.parent is None]
        chosen = [node.name for node in nodes
                  if element_id_value(node.element.Id) in board_ids]
        level_suffix += u" - " + u", ".join(chosen[:4]) + (
            u" +{}".format(len(chosen) - 4) if len(chosen) > 4 else u"")
        if len(nodes) <= len(roots):
            forms.alert(u"Only main board(s) chosen, with nothing it feeds: "
                        u"tick 'Also what the chosen boards feed', or choose "
                        u"the SMDB / DB to measure to.", title=TITLE)
            return
    level_ids = values.get("tree_levels")
    if level_ids:
        nodes = filter_tree_levels(nodes, level_ids, bands)
        level_names = [level_name_of_id(level_id)
                       for level_id in sorted(level_ids,
                                              key=lambda key: bands.height.get(
                                                  key, 0.0))]
        level_suffix += u" - " + u", ".join(level_names)
        if len(nodes) <= len(roots):
            forms.alert(u"No board or isolator fed from the main board(s) is "
                        u"on the level(s) chosen: {}.".format(
                            u", ".join(level_names)), title=TITLE)
            return
    tree_result = measure_tree(nodes, values, detail_lines, bands, info)[1]

    path = None
    try:
        path = forms.save_file(
            file_ext="xlsx",
            default_name=u"{} - distribution tree{}.xlsx".format(
                (doc.Title or u"Model").replace(u":", u"-"),
                level_suffix.replace(u":", u"-")[:60]))
    except Exception:
        path = None
    if not path:
        return
    if not path.lower().endswith(".xlsx"):
        path += ".xlsx"
    pdf_path = path[:-5] + ".pdf"

    levels = assign_levels(nodes)
    rows = tree_rows(nodes)
    boards = [node for node in nodes if node.kind == "panel"]
    isolators = [node for node in nodes if node.kind == "isolator"]
    loads = [node for node in nodes if node.kind == "load"]
    measured = [node for node in nodes if node.route is not None]
    missing = [node for node in nodes
               if node.parent is not None and node.route is None]
    total = sum(node.route["total"] for node in measured)
    summary_lines = [
        u"Model: {}    Main board(s): {}{}".format(
            doc.Title, u", ".join(get_name(root) for root in roots),
            u"    Reported: {} (with the boards feeding them)".format(
                level_suffix[3:]) if level_suffix else u""),
        u"{} board(s) / DB(s), {} isolator(s){} fed from the main board(s); "
        u"{} connection(s) measured, total cable {:.1f} m{}.".format(
            len(boards), len(isolators),
            u" and {} other load(s) on the MDB circuits".format(len(loads))
            if loads else u"", len(measured), metres(total),
            u"; {} NOT measured".format(len(missing)) if missing else u""),
        u"Levels (top to bottom): " + u";  ".join(
            u"{} - {} board(s), {} isolator(s)".format(
                level["name"], level["boards"], level["isolators"])
            for level in levels) + u".",
        u"Cable = tray route + level difference (through the nearest shaft) "
        u"+ branch from the tray{}, measured from each board to the board "
        u"or isolator it feeds. No allowance added.".format(
            u" + vertical drops" if values.get("add_drops") else u""),
    ]
    busbar_line = busbar_summary(tree_result, values)
    if busbar_line:
        summary_lines.append(busbar_line)
    widths = (8, 46, 12, 22, 9, 14, 26, 30, 30, 11, 13, 10, 10, 12, 50, 22,
              90)
    bold = set(index for index, node in enumerate(nodes)
               if node.kind != "isolator")
    sheets = [(u"Distribution tree", TREE_HEADER, rows, widths, bold)]
    if missing:
        sheets.append((u"Not measured",
                       (u"Board / isolator", u"Fed from", u"Reason"),
                       [(node.name, node.parent.name, node.problem)
                        for node in missing], (40, 30, 90), ()))
    errors = []
    try:
        write_xlsx(path, sheets)
    except Exception as error:
        errors.append(u"Excel: {}".format(error))
    try:
        write_tree_pdf(pdf_path, nodes, rows,
                       u"Distribution tree and cable lengths - {}".format(
                           doc.Title), summary_lines)
    except Exception as error:
        errors.append(u"PDF: {}".format(error))

    output.print_md(u"# Distribution tree")
    for line in summary_lines:
        output.print_md(u"- {}".format(line))
    output.print_md(u"| Board / isolator | Fed from | Type | Circuit | "
                    u"Cable (m) | Route (level by level) | Note |")
    output.print_md(u"|---|---|---|---|---:|---|---|")
    log_step(u"tree: report in the output window ({} rows)".format(
        len(nodes)))
    for number, (node, row) in enumerate(zip(nodes, rows)):
        if number >= MAX_OUTPUT_ROWS:
            # a very long table makes the output window heavy: the rest
            # is in the Excel file
            output.print_md(u"... and {} more rows - all of them are in the "
                            u"Excel file.".format(len(nodes) - number))
            break
        try:
            link = output.linkify(node.element.Id, title=node.name)
        except Exception:
            link = node.name
        output.print_md(u"| {}{} | {} | {} | {} | {} | {} | {} |".format(
            u"&nbsp;&nbsp;&nbsp;&nbsp;" * node.depth, link, row[3], row[2],
            row[4] or u"-", row[13], row[16] or u"-",
            u"{}".format(row[14]).replace(u"|", u"/")))
    view = None
    if values.get("tree_view"):
        try:
            view = draw_sld_view(nodes, doc.Title)
        except Exception as error:
            errors.append(u"Drafting view: {}".format(error))
    if not any(error.startswith(u"Excel") for error in errors):
        open_file(path)
    if not any(error.startswith(u"PDF") for error in errors):
        open_file(pdf_path)
    if view is not None:
        # opened once this command has finished (safer than switching the
        # active view while it runs)
        log_step(u"tree: open the drafting view")
        try:
            uidoc.RequestViewChange(view)
        except Exception:
            pass
    log_step(u"tree: finished")
    forms.alert(u"Distribution tree written:\n\n{}\n{}{}{}".format(
        path, pdf_path,
        u"\n\nSingle-line diagram drawn in the drafting view '{}'.".format(
            view.Name) if view is not None else u"",
        u"\n\nProblems:\n" + u"\n".join(errors) if errors else u""),
        title=TITLE)


def feeders_by_board(by_panel):
    """board id -> (feeding board id, circuit), from the Revit circuits."""
    fed = {}
    for source_id, members in by_panel.items():
        for number, member in members:
            if destination_type(member) in ("panel", "isolator"):
                fed.setdefault(element_id_value(member.Id),
                               (source_id, number))
    return fed


def is_feeding_board(board, info):
    """A main board (MDB) or a busbar board (BB-A1-02): checking it checks
    every element on its circuits."""
    return board is not None and (
        MDB_PATTERN.search(get_name(board) or u"") is not None
        or board_busbar(board, info) is not None)


def quick_check_connections(chosen_ids, panels_by_id, by_panel, mdb_only,
                            info=None):
    """(source, element, circuit) for each board chosen: the feeder into
    it. A main board (MDB, or a board fed by nothing) or a busbar board:
    every element on its circuits, and through a busbar board on them,
    every board along that busbar."""
    fed = feeders_by_board(by_panel)
    connections = []
    seen = set()
    for board_id in chosen_ids:
        pairs = []
        board = panels_by_id.get(board_id)
        if (not is_feeding_board(board, info) and board_id in fed
                and fed[board_id][0] in panels_by_id):
            source_id, number = fed[board_id]
            pairs.append((source_id, panels_by_id[board_id], number))
        else:
            # a main board / busbar: every element on its circuits, and on
            # past each busbar board it feeds
            pending = [board_id]
            expanded = set()
            while pending:
                source_id = pending.pop(0)
                if source_id in expanded:
                    continue
                expanded.add(source_id)
                for number, member in by_panel.get(source_id, []):
                    pairs.append((source_id, member, number))
                    member_id = element_id_value(member.Id)
                    if (member_id in panels_by_id
                            and board_busbar(member, info) is not None):
                        pending.append(member_id)
        for source_id, target, number in pairs:
            source = panels_by_id.get(source_id)
            if source is None:
                continue
            target_id = element_id_value(target.Id)
            if mdb_only and not is_feeding_board(source, info):
                continue
            if (source_id, target_id) in seen:
                continue
            seen.add((source_id, target_id))
            connections.append((source, target, number))
    return connections


def _ask_quick_path():
    try:
        path = forms.save_file(
            file_ext="xlsx", default_name=u"{} - quick check.xlsx".format(
                (doc.Title or u"Model").replace(u":", u"-")))
    except Exception:
        path = None
    if path and not path.lower().endswith(".xlsx"):
        path += ".xlsx"
    return path


def run_quick_check(values, panels, detail_lines):
    """One board (or a few): its feeder measured and shown at once."""
    by_panel = collect_circuits()
    reset_busbar_caches()
    info = busbar_info(values) if values.get("busbar") else None
    panels_by_id = dict((element_id_value(panel.Id), panel)
                        for panel in panels)
    fed = feeders_by_board(by_panel)
    chosen_ids = values.get("tree_boards")
    if not chosen_ids:
        labels = {}
        for panel in panels:
            key = element_id_value(panel.Id)
            source = panels_by_id.get(fed.get(key, (None,))[0])
            feeding = is_feeding_board(panel, info)
            if values.get("tree_mdb_only"):
                if not (feeding or is_feeding_board(source, info)):
                    continue
            if board_busbar(panel, info) is not None:
                what = u"busbar - checks every board along it"
            elif source is not None:
                what = u"fed from " + get_name(source)
            else:
                what = u"main board - checks every board it feeds"
            label = u"{}   |   {}   |   {}".format(
                get_name(panel), get_level_name(panel) or u"-", what)
            if label in labels:
                label += u"   |   ID {}".format(key)
            labels[label] = key
        chosen = forms.SelectFromList.show(
            sorted(labels, key=lambda text: text.lower()),
            title="Quick check: the board(s) to check",
            button_name="Check", multiselect=True)
        if not chosen:
            return
        chosen_ids = [labels[label] for label in chosen]
    connections = quick_check_connections(
        chosen_ids, panels_by_id, by_panel, values.get("tree_mdb_only"),
        info)
    if not connections:
        forms.alert(u"No feeder found for the board(s) chosen{}.".format(
            u" from an MDB or a busbar" if values.get("tree_mdb_only")
            else u""), title=TITLE)
        return
    bands = LevelBands(detail_line_heights(detail_lines))
    network, result = measure_all(values, detail_lines, bands, connections,
                                  info)
    routes = result["routes"]
    lines = [busbar_summary(result, values)] if values.get("busbar") else []
    for line in lines:
        output.print_md(line)
    for route in routes:
        output.print_md(u"**{}**  {:.2f} m  -  {}  \n{}".format(
            route_title(route), metres(route["total"]),
            route.get("legs") or u"", route.get("note") or u""))
    for element, reason in result["unreachable"]:
        lines.append(u"NOT measured: {} - {}".format(get_name(element),
                                                     reason))
    if not routes:
        forms.alert(u"No route could be measured.\n\n" + u"\n".join(lines),
                    title=TITLE)
        return
    # the lengths at once; a file only if asked
    text = u"\n\n".join(
        u"{}   {:.2f} m\n{}\n{}".format(
            route_title(route), metres(route["total"]),
            route.get("legs") or u"", route.get("note") or u"")
        for route in routes[:12])
    if len(routes) > 12:
        text += u"\n\n... and {} more (all in the output window)".format(
            len(routes) - 12)
    if lines:
        text += u"\n\n" + u"\n".join(lines)
    log_step(u"quick check: {} route(s) shown".format(len(routes)))
    answer = forms.alert(text, title=TITLE + u" - quick check",
                         options=[u"Show in 3D", u"Save to Excel...",
                                  u"Close"])
    if answer == u"Show in 3D":
        segments = scene_segments(
            network, (result.get("busbar_networks") or {}).values())
        if not show_routes_3d(routes, segments):
            return
    elif answer != u"Save to Excel...":
        return
    path = _ask_quick_path()
    if not path:
        return
    write_routes_xlsx(path, routes, bands)
    forms.alert(u"Saved: {}".format(path), title=TITLE)


def main():
    can_draw = True     # lines go in each level's plan view

    panels = collect_panels()
    trays_found = (FilteredElementCollector(doc)
                   .OfCategory(BuiltInCategory.OST_CableTray)
                   .WhereElementIsNotElementType().GetElementCount())
    if not trays_found:
        forms.alert("No cable trays were found in this model, so there is "
                    "nothing to measure along.", title=TITLE, exitscript=True)
    isolators_by_id = collect_isolators()
    detail_lines = collect_detail_lines()
    styles = sorted(set(item["style"] for item in detail_lines
                        if item["style"]))

    summary = ("In this model: {} panel(s), {} isolator(s), {} cable tray(s), "
               "{} detail line(s) in plan views.".format(
                   len(panels), len(isolators_by_id), trays_found,
                   len(detail_lines)))
    stored_settings, user_config = load_settings()
    log_step(summary)
    setup = SetupWindow(stored_settings, panels, styles, summary)
    setup.ShowDialog()
    values = setup.values
    if values is None:
        return
    log_step(u"chosen: {}".format(u", ".join(
        u"{}={}".format(key, _describe(values[key]))
        for key in sorted(values))))
    save_settings(user_config, values_to_settings(values))

    if values.get("tree"):
        run_distribution_tree(values, panels, isolators_by_id, detail_lines)
        return
    if values.get("quick"):
        run_quick_check(values, panels, detail_lines)
        return

    if values["pick"]:
        connections = pick_connections()
        if not connections:
            return
    else:
        scope = values["panel_ids"]
        in_scope = [panel for panel in panels
                    if scope is None or element_id_value(panel.Id) in scope]
        connections = plan_connections(values, in_scope, isolators_by_id)
        if not connections:
            forms.alert(
                "The chosen panels have no circuits to the destination types "
                "ticked. Use 'Pick in model...' to measure to any element.",
                title=TITLE)
            return

    bands = LevelBands(detail_line_heights(detail_lines))
    network, result = measure_all(values, detail_lines, bands, connections)
    if not result["routes"]:
        forms.alert(
            "No route could be measured.\n\n" + "\n".join(
                u"{} - {}".format(get_name(element), reason)
                for element, reason in result["unreachable"][:15]),
            title=TITLE)
        return

    log_step(u"results window ({} routes)".format(len(result["routes"])))
    window = ResultWindow(result, values, network,
                          can_draw and values["draw_lines"])
    window.tabRoutes.IsSelected = True
    window.ShowDialog()
    log_step(u"results window closed: {}".format(window.choice))

    draw_summary = None
    if window.choice == "draw":
        draw_summary = draw_routes([route for route in result["routes"]
                                    if route["include"]], bands,
                                   values.get("branch_only", False))
        if not draw_summary.get("committed"):
            forms.alert("The red lines could not be drawn - nothing was "
                        "changed:\n\n{}".format(
                            draw_summary.get("failure", "unknown reason")),
                        title=TITLE, warn_icon=True)

    # ---- report in the pyRevit output window ----
    log_step(u"report in the output window")
    routes = result["routes"]
    output.print_md("# Panel cable routes")
    for line in report_lines(result, values, network):
        if line:
            output.print_md("- {}".format(line.strip()))
    output.print_md("## Routes")
    output.print_md("| Source panel | Destination | Load name | Level | Comments | "
                    "Circuit | Tray (m) | Riser (m) | Branch (m) | Drops (m) "
                    "| **Total (m)** | Route (level by level) | Note |")
    output.print_md("|---|---|---|---|---|---|---:|---:|---:|---:|---:|---|---|")
    for number, route in enumerate(routes):
        if number >= MAX_OUTPUT_ROWS:
            output.print_md(u"... and {} more routes - export to Excel to see "
                            u"them all.".format(len(routes) - number))
            break
        try:
            source_link = output.linkify(route["source"].Id,
                                         title=route["source_name"])
            destination_link = output.linkify(
                route["destination"].Id, title=route["destination_name"])
        except Exception:
            source_link = route["source_name"]
            destination_link = route["destination_name"]
        output.print_md(
            u"| {} | {} | {} | {} | {} | {} | {:.2f} | {:.2f} | {:.2f} | "
            u"{:.2f} | **{:.2f}** | {} | {} |".format(
                source_link, destination_link,
                (route.get("load_name") or "-").replace(u"|", u"/"),
                route["destination_level"] or "-",
                (route["comments"] or "-").replace(u"|", u"/"),
                route["circuit"] or "-", metres(route["tray"]),
                metres(route["riser"]), metres(route["branch"]),
                metres(route["drops"]), metres(route["total"]),
                route.get("legs") or "-", route["note"] or ""))
    if result["unreachable"]:
        output.print_md("## Not reached")
        for element, reason in result["unreachable"]:
            try:
                link = output.linkify(element.Id, title=get_name(element))
            except Exception:
                link = get_name(element)
            output.print_md(u"- {} - {}".format(link, reason))
    if draw_summary is not None and draw_summary.get("committed"):
        output.print_md(
            "{} detail line(s) drawn in {} plan view(s) ({} branch line(s) "
            "from tray to equipment); {} from a previous run replaced.".format(
                draw_summary["created"], len(draw_summary["views"]),
                draw_summary["branches"], draw_summary["deleted"]))
        if draw_summary["missing_levels"]:
            output.print_md(
                "No plan view found for level id(s) {} - those parts were not "
                "drawn. Create a plan view for that level and run again."
                .format(", ".join(str(item) for item in
                                  draw_summary["missing_levels"])))


def run_logged():
    unfinished = log_open()
    if unfinished:
        show_crash_report(unfinished)
    for step_name in LOGGED_STEPS:
        if step_name in globals():
            globals()[step_name] = logged(step_name, globals()[step_name])
    try:
        log_step(u"start {}: {} - Revit {}".format(
            SCRIPT_VERSION, doc.Title, doc.Application.VersionNumber))
    except Exception:
        log_step(u"start")
    try:
        main()
        if DEBUG_DUMPS:
            forms.alert(u"Debug data saved:\n{}\n\nSend this file for "
                        u"checking (it can be zipped).".format(DEBUG_FILE),
                        title=TITLE)
            try:
                os.startfile(os.path.dirname(DEBUG_FILE))
            except Exception:
                pass
    except Exception as error:
        log_step(u"stopped with an error: {}".format(error))
        raise
    finally:
        log_close()


if __name__ == "__main__":
    run_logged()
