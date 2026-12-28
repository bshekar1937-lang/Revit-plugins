# -*- coding: utf-8 -*-
"""SB4 COBie Data Population - single-file version.

Everything is in this one file: the engine (all steps), the window layout and
the button code. Put it in a .pushbutton folder as script.py. Nothing else is
needed (icon.png is optional). The CSV folder is chosen with Browse... in the
window and remembered.
"""
from __future__ import print_function

__author__ = "SB4 BIM"

# =============================================================================
# ENGINE
# =============================================================================

import io
import os
import re
import csv
import math
import time
import datetime

try:
    basestring
except NameError:  # Python 3
    basestring = str

# --------------------------------------------------------------------------
# Settings that are easy to change
# --------------------------------------------------------------------------
DEFAULT_LEVEL_NAME = "G01"        # used when no level / level name > 3 chars
MAX_LEVEL_NAME_LENGTH = 3
ZONE_PARAMETERS = ["RUA_Electrical Zone", "RUA_Fire Alarm Zone",
                   "RUA_Fire Fighting Zone", "RUA_Fire Sprinkler Zone",
                   "RUA_HVAC Zone"]
ZONE_SUFFIX = "001"
PROJECT_CODE_SPLIT = "H01"
COBIE_EXCLUDE_FAMILY_TEXT = ["POINT_2D", "Dummy"]
EFFICIENCY_PARAM = "RUA_Efficiency"   # Dynamo wrote "70%" into RUA_Frequency by mistake
EFFICIENCY_VALUE = "70%"
FILL_ROOM_DEPARTMENT = True
MOVE_TOLERANCE_FT = 1.0 / 304.8       # 1 mm: larger change => level move is undone
ROOM_FLOOR_TOLERANCE_FT = 0.3         # ~90 mm below room floor still counts
TYPE_NAME_INSERT_INDEX = 4            # after "XXX-" of the 3-letter EQ Ref

# COBie location parameters, filled together with their RUA equivalents
COBIE_FLOOR_NAME_PARAM = "COBie.Floor.Name"          # = RUA_Level
COBIE_FLOOR_DESC_PARAM = "COBie.Floor.Description"   # B02 -> Basement 2
COBIE_SPACE_PARAM = "COBie.Component.Space"          # = RUA_Room Name

# Level code -> COBie.Floor.Description. Exact codes are checked first, then
# the letters in front of the number (B02 -> "Basement" + " 2").
FLOOR_DESC_EXACT = {"G01": "Ground Floor", "BM1": "Basement Mezzanine",
                    "RFU": "Roof Upper", "RUF": "Roof Upper"}
FLOOR_DESC_PREFIX = {"B": "Basement", "G": "Ground", "GF": "Ground Floor",
                     "P": "Podium", "M": "Mezzanine", "L": "Level",
                     "R": "Roof", "RF": "Roof"}
FLOOR_DESC_TWO_DIGITS = ["L"]         # L01 -> "Level 01"; others: "Basement 2"

# RUA_Parent when the element's panel name is empty: the most common panel name
# (same level first) with its last number replaced, e.g. FACP-B02-03 -> FACP-B02-XX01
PANEL_NAME_FIELDS = ["panel name", "panel"]
PANEL_PLACEHOLDER = "XX01"

# Step P: every one of these is bound to all categories in the CSV files.
# (Category and Family and Type are built into Revit.)
REQUIRED_PARAMETERS = [
    "COBie",
    "RUA_Room Name", "RUA_Room Number", "RUA_Room Department",
    "RUA_Area Name", "RUA_Finish Code", "RUA_Level",
    "RUA_Classification Code", "RUA_Classification Description",
    "RUA_Material", "RUA_Fire Rate", "RUA_Electrical Zone",
    "RUA_Fire Alarm Zone", "RUA_Fire Evacuation Zone",
    "RUA_Fire Fighting Zone", "RUA_Fire Sprinkler Zone", "RUA_HVAC Zone",
    "RUA_Security Zone", "RUA_System", "RUA_Sub System", "RUA_Function",
    "RUA_Parent", "RUA_Circuit Number", "RUA_Capacity", "RUA_Amperes",
    "RUA_Voltage", "RUA_Frequency", "RUA_Efficiency", "RUA_Air Supply",
    "RUA_Air Return", "RUA_Air Exhaust", "RUA_WP_IP Rating",
    "COBie.Type.Name", "COBie.Type.Description", "COBie.Type.NominalLength",
    "COBie.Type.NominalWidth", "COBie.Type.NominalHeight",
    "COBie.Type.Size", "COBie.Type.Material",
    "COBie.Component.Name", "COBie.Component.Description",
    "COBie.System.Description", "COBie.System.Name",
    "COBie.Floor.Description", "COBie.Floor.Name", "COBie.Component.Space",
]
TYPE_PARAMETER_PREFIX = "COBie.Type."      # these are type, the rest instance
YES_NO_PARAMETERS = ["COBie"]              # the rest are created as text

# Step S: multi-category schedule with every parameter, in this column order
SCHEDULE_NAME = "COBie All Parameters List"
SCHEDULE_FIELDS = (["Category", "COBie", "Family and Type"] +
                   [p for p in REQUIRED_PARAMETERS if p != "COBie"])
SCHEDULE_SORT = ["Category", "Family and Type"]

NEW_SHARED_FILE = "SB4 Shared Parameters.txt"   # only if creation is ticked
NEW_SHARED_GROUP = "SB4 COBie"

# Not equipment: never reported as "category missing from the CSV"
IGNORE_CATEGORIES = ["OST_Materials", "OST_ProjectInformation", "OST_Sheets",
                     "OST_RvtLinks", "OST_Rooms", "OST_Areas", "OST_MEPSpaces",
                     "OST_HVAC_Zones", "OST_Lines", "OST_PipingSystem",
                     "OST_DuctSystem", "OST_ElectricalCircuit"]

FILES = {
    "project_info": "SB4-Project Info.csv",
    "categories": "SB4 Categories.csv",
    "cat_params": "SB4 Category Based Parameters.csv",
    "na_inst_maint": "Cobie(NA) - Instance Parameters(Maint).csv",
    "na_inst_nonmaint": "Cobie(NA) - Instance Parameters(Non-Maint).csv",
    "na_type_nonmaint": "Cobie(NA) - Type Parameters(Non-Maint).csv",
    "zone": "SB4-Zone Parameter.csv",
    "system": "SB4-System Dictionary.csv",
    "subsystem": "SB4-Sub System Dictionary.csv",
}
EQ_TAG_FILE_HINT = "eq tag list"      # every CSV with this in its name is merged

STEPS = [
    ("P", "Add / assign parameters", "Bind all RUA & COBie parameters to every category"),
    ("00", "Project Information", "Client, organisation, project number & code"),
    ("01", "COBie flag", "Maintainable = Yes; Dummy / POINT_2D = No"),
    ("02", "N/A parameters", "Instance & type parameters from the N/A lists"),
    ("L", "Nearest level", "Re-host to level below, elevation unchanged"),
    ("03", "RUA Level & Zones", "RUA_Level, COBie floor name & description, zone"),
    ("R", "Room name, number & COBie Space", "From architecture link, floor-to-soffit fallback"),
    ("04", "Classification", "Uniclass code & description"),
    ("05", "System & Sub System", "From the system dictionaries"),
    ("06", "Voltage, Parent & Function", "Category based parameters"),
    ("07", "Nominal L x W x H & Size", "Type dimensions from bounding box"),
    ("08", "Type & Component Description", "Family name"),
    ("09", "Circuit, Frequency, Efficiency", "Electrical values or N/A"),
    ("10", "COBie Type Name", "EQ Ref + letter, e.g. MDB-A"),
    ("11", "COBie Component Name", "Type name + zone + level + number"),
    ("S", "Parameter schedule", "Schedule '%s' with all parameters" % SCHEDULE_NAME),
]


class CancelledError(Exception):
    pass


# ==========================================================================
# CSV data (pure Python - no Revit needed)
# ==========================================================================
def read_csv(path):
    rows = []
    for enc in ("utf-8-sig", "cp1252"):
        try:
            with io.open(path, "r", encoding=enc, newline="") as f:
                rows = [[c.strip() for c in r] for r in csv.reader(f)]
            break
        except UnicodeDecodeError:
            continue
    return [r for r in rows if any(c for c in r)]


def _col(rows, i):
    return [r[i] if len(r) > i else "" for r in rows]


def _pairs(rows):
    out = {}
    for r in rows:
        if r and r[0]:
            out[r[0]] = r[1] if len(r) > 1 else ""
    return out


class Data(object):
    """All CSV inputs, validated."""

    def __init__(self, folder):
        self.folder = folder
        self.problems = []      # blocking
        self.notes = []         # non-blocking
        self.files_found = 0
        self._load()

    @property
    def ok(self):
        return not self.problems

    def _path(self, key):
        p = os.path.join(self.folder, FILES[key])
        if not os.path.isfile(p):
            self.problems.append("Missing file: " + FILES[key])
            return None
        self.files_found += 1
        return p

    def _load(self):
        if not self.folder or not os.path.isdir(self.folder):
            self.problems.append("Data folder not found")
            return

        # Project info: "Parameter,Value" rows. Every row is used (the Dynamo
        # graph dropped the first row, so Client Name was never written).
        p = self._path("project_info")
        self.project_info = []
        if p:
            rows = read_csv(p)
            if rows and rows[0][0].lower().startswith("parameter"):
                rows = rows[1:]
            self.project_info = [(r[0], r[1] if len(r) > 1 else "")
                                 for r in rows if r[0]]

        # Categories
        p = self._path("categories")
        self.categories = []
        self.class_code_param = "RUA_Classification Code"
        self.class_desc_param = "RUA_Classification Description"
        if p:
            rows = read_csv(p)
            hdr = rows[0]
            if len(hdr) > 3:
                self.class_code_param, self.class_desc_param = hdr[2], hdr[3]
            seen = set()
            for r in rows[1:]:
                r = r + [""] * (4 - len(r))
                if not r[0]:
                    continue
                if r[0].lower() in seen:
                    self.notes.append("'%s' is listed twice in %s - used once"
                                      % (r[0], FILES["categories"]))
                    continue
                seen.add(r[0].lower())
                self.categories.append({
                    "name": r[0], "cobie": r[1].strip().lower() == "yes",
                    "code": r[2], "desc": r[3]})

        # Category based parameters (graph 06)
        p = self._path("cat_params")
        self.cat_params = []
        self.voltage_param = "RUA_Voltage"
        if p:
            rows = read_csv(p)
            hdr = rows[0]
            if len(hdr) > 4:
                self.voltage_param = hdr[4]
            seen = set()
            for r in rows[1:]:
                r = r + [""] * (5 - len(r))
                if not r[0] or r[0].lower() in seen:
                    continue
                seen.add(r[0].lower())
                self.cat_params.append({"name": r[0], "parent": r[2],
                                        "function": r[3], "voltage": r[4]})

        def first_col(key):
            path = self._path(key)
            return [c for c in _col(read_csv(path), 0) if c] if path else []

        self.na_inst_maint = first_col("na_inst_maint")
        self.na_inst_nonmaint = first_col("na_inst_nonmaint")
        self.na_type_nonmaint = first_col("na_type_nonmaint")

        def pairs(key):
            path = self._path(key)
            return _pairs(read_csv(path)) if path else {}

        self.zone = pairs("zone")
        self.system = pairs("system")
        self.subsystem = pairs("subsystem")

        # EQ tag lists: every "*Eq Tag List*.csv" in the folder, first wins
        self.eq_tags = {}
        tag_files = sorted(f for f in os.listdir(self.folder)
                           if f.lower().endswith(".csv")
                           and EQ_TAG_FILE_HINT in f.lower())
        # the ELE list first, as Dynamo graph 10 used it
        tag_files.sort(key=lambda f: 0 if "ele" in f.lower() else 1)
        if not tag_files:
            self.problems.append("Missing file: SB4-ELE Cobie Eq Tag List Dataset.csv")
        for f in tag_files:
            self.files_found += 1
            for r in read_csv(os.path.join(self.folder, f)):
                if len(r) < 2 or not r[0] or r[0].lower() == "family name":
                    continue
                self.eq_tags.setdefault(r[0], r[1])
        self._eq_loose = dict((_loose(k), v) for k, v in self.eq_tags.items())

    def eq_ref(self, family_name):
        if not family_name:
            return None
        v = self.eq_tags.get(family_name)
        if v is None:
            v = self._eq_loose.get(_loose(family_name))
        return v

    # names of every category the run touches (CSV order, unique)
    def all_category_names(self):
        out, seen = [], set()
        for c in [c["name"] for c in self.categories] + \
                 [c["name"] for c in self.cat_params]:
            if c.lower() not in seen:
                seen.add(c.lower())
                out.append(c)
        return out


def _loose(s):
    return " ".join(s.replace(" -", "-").replace("- ", "-").split()).lower()


# ==========================================================================
# Model file name tokens (graphs split the file name by "-")
# ==========================================================================
def model_name_from_path(path_name, title):
    name = path_name or ""
    if name:
        name = name.replace("\\", "/").rstrip("/").split("/")[-1]
    if not name:
        name = title or ""
    if name.lower().endswith(".rvt"):
        name = name[:-4]
    return name


class Tokens(object):
    def __init__(self, name, data=None):
        self.name = name
        self.parts = [t.strip() for t in name.split("-") if t.strip()]
        self.data = data

    def t(self, i):
        return self.parts[i] if i < len(self.parts) else ""

    @property
    def valid(self):
        return len(self.parts) >= 8

    @property
    def discipline(self):          # e.g. "EL-EL"
        return self.t(6) + "-" + self.t(7)

    @property
    def service(self):             # e.g. "EL"
        return self.t(7)

    @property
    def project_number(self):
        return self.t(0)

    @property
    def project_code(self):
        parts = [p for p in self.t(0).split(PROJECT_CODE_SPLIT) if p]
        return parts[-1] if parts else self.t(0)

    def zone_parameter(self):
        return self.data.zone.get(self.discipline) if self.data else None

    def zone_value(self, level_name):
        return "-".join([self.t(7) + "Z", self.t(0), self.t(3),
                         level_name, ZONE_SUFFIX])

    def system(self):
        return self.data.system.get(self.discipline) if self.data else None

    def subsystem(self):
        return self.data.subsystem.get(self.discipline) if self.data else None


def letters(n):
    """1 -> A, 26 -> Z, 27 -> AA (graph 10 Python node)."""
    s = ""
    while n > 0:
        n -= 1
        s = chr(65 + n % 26) + s
        n //= 26
    return s


def format_level_name(name):
    if name is None:
        return DEFAULT_LEVEL_NAME
    name = (u"%s" % name).strip()
    if not name or len(name) > MAX_LEVEL_NAME_LENGTH:
        return DEFAULT_LEVEL_NAME
    return name


def floor_description(code):
    """B02 -> Basement 2. None when the code is not recognised."""
    code = code.strip().upper()
    if code in FLOOR_DESC_EXACT:
        return FLOOR_DESC_EXACT[code]
    m = re.match(r"^([A-Z]+)[ _-]?(\d*)$", code)
    word = FLOOR_DESC_PREFIX.get(m.group(1)) if m else None
    if word is None:
        return None
    if not m.group(2):
        return word
    fmt = "%s %02d" if m.group(1) in FLOOR_DESC_TWO_DIGITS else "%s %d"
    return fmt % (word, int(m.group(2)))


def panel_placeholder(names):
    """FACP-01, FACP-02, LP-1 -> FACP-XX01. None when there are no names."""
    counts = {}
    for name in names:
        stem = re.sub(r"\d+$", "", name.strip())
        if stem == name.strip():
            stem += "-"
        counts[stem] = counts.get(stem, 0) + 1
    if not counts:
        return None
    return sorted(counts, key=lambda k: (-counts[k], k))[0] + PANEL_PLACEHOLDER


def component_name(type_name, t0, t3, level_name, number):
    i = TYPE_NAME_INSERT_INDEX
    return (type_name[:i] + t0 + "-" + t3 + "-" + level_name + "-" +
            type_name[i:] + "-" + str(number).zfill(3))


def point_in_loops(x, y, loops):
    """Even-odd rule over all boundary loops (outer + holes)."""
    inside = False
    for pts in loops:
        n = len(pts)
        j = n - 1
        for i in range(n):
            xi, yi = pts[i]
            xj, yj = pts[j]
            if (yi > y) != (yj > y):
                xc = (xj - xi) * (y - yi) / (yj - yi) + xi
                if x < xc:
                    inside = not inside
            j = i
    return inside


# ==========================================================================
# Revit part
# ==========================================================================
try:
    import clr  # noqa
    clr.AddReference("RevitAPI")
    from Autodesk.Revit.DB import (
        FilteredElementCollector, BuiltInCategory, BuiltInParameter,
        StorageType, ElementId, Level, Transaction, TransactionGroup,
        UnitUtils, LocationPoint, LocationCurve, MEPCurve, FamilyInstance,
        FamilySymbol, RevitLinkInstance, SpatialElementBoundaryOptions,
        Transform, XYZ, IFailuresPreprocessor, FailureProcessingResult,
        FailureSeverity, TypeBinding, SharedParameterElement,
        ExternalDefinitionCreationOptions, CategoryType, ViewSchedule,
        ScheduleSortGroupField)
    REVIT = True
except Exception:  # running outside Revit (tests)
    REVIT = False


def eid_int(eid):
    try:
        return eid.Value          # Revit 2024+
    except Exception:
        return eid.IntegerValue


if REVIT:
    class WarningSwallower(IFailuresPreprocessor):
        __namespace__ = "SB4Cobie"

        def PreprocessFailures(self, accessor):
            for f in list(accessor.GetFailureMessages()):
                if f.GetSeverity() == FailureSeverity.Warning:
                    accessor.DeleteWarning(f)
            return FailureProcessingResult.Continue


def find_room_sources(doc):
    """[(label, link_doc, transform, room_count, checked_by_default)]"""
    out = []
    n = _count_rooms(doc)
    if n:
        out.append(("Host model", doc, Transform.Identity, n, True))
    for li in FilteredElementCollector(doc).OfClass(RevitLinkInstance):
        ldoc = li.GetLinkDocument()
        label = li.Name.split(" : ")[0]
        if ldoc is None:
            out.append((label + "  (not loaded)", None, None, 0, False))
            continue
        n = _count_rooms(ldoc)
        out.append((label, ldoc, li.GetTotalTransform(), n, n > 0))
    return out


def _count_rooms(d):
    n = 0
    for r in FilteredElementCollector(d).OfCategory(
            BuiltInCategory.OST_Rooms).WhereElementIsNotElementType():
        try:
            if r.Area > 0 and r.Location is not None:
                n += 1
        except Exception:
            pass
    return n


class RoomIndex(object):
    """Rooms from one or more models, searchable by a host-model point."""
    CELL = 20.0  # ft

    def __init__(self, sources, fallback=True):
        self.fallback = fallback
        self.sources = []
        self.count = 0
        for label, ldoc, tf, _n, _c in sources:
            if ldoc is None:
                continue
            self.sources.append(self._build(ldoc, tf))

    def _build(self, ldoc, tf):
        levels = sorted([l.ProjectElevation for l in
                         FilteredElementCollector(ldoc).OfClass(Level)])
        opts = SpatialElementBoundaryOptions()
        rooms, grid = [], {}
        for r in FilteredElementCollector(ldoc).OfCategory(
                BuiltInCategory.OST_Rooms).WhereElementIsNotElementType():
            try:
                if not (r.Area > 0 and r.Location is not None and r.Level):
                    continue
                lvl = r.Level.ProjectElevation
                base = lvl + r.BaseOffset
                top = base + r.UnboundedHeight
                above = [e for e in levels if e > lvl + 0.01]
                soffit = max(above[0] if above else top, top)
                loops = []
                for loop in r.GetBoundarySegments(opts) or []:
                    pts = []
                    for seg in loop:
                        for p in seg.GetCurve().Tessellate():
                            pts.append((p.X, p.Y))
                    if len(pts) >= 3:
                        loops.append(pts)
                if not loops:
                    continue
                xs = [p[0] for l in loops for p in l]
                ys = [p[1] for l in loops for p in l]
                dept = ""
                dp = r.get_Parameter(BuiltInParameter.ROOM_DEPARTMENT)
                if dp:
                    dept = dp.AsString() or ""
                np_ = r.get_Parameter(BuiltInParameter.ROOM_NAME)
                rec = {"room": r, "base": base, "soffit": soffit,
                       "loops": loops,
                       "bb": (min(xs), min(ys), max(xs), max(ys)),
                       "name": (np_.AsString() if np_ else "") or "",
                       "number": r.Number or "", "dept": dept}
                rooms.append(rec)
                for cx in range(int(math.floor(rec["bb"][0] / self.CELL)),
                                int(math.floor(rec["bb"][2] / self.CELL)) + 1):
                    for cy in range(int(math.floor(rec["bb"][1] / self.CELL)),
                                    int(math.floor(rec["bb"][3] / self.CELL)) + 1):
                        grid.setdefault((cx, cy), []).append(rec)
            except Exception:
                continue
        self.count += len(rooms)
        return {"inv": tf.Inverse, "grid": grid}

    def find(self, host_points):
        """Returns (room_record, 'room'|'soffit') or (None, None)."""
        # 1. inside the real room volume
        for src in self.sources:
            for hp in host_points:
                p = src["inv"].OfPoint(hp)
                for rec in self._cands(src, p):
                    try:
                        if rec["room"].IsPointInRoom(p):
                            return rec, "room"
                    except Exception:
                        pass
        if not self.fallback:
            return None, None
        # 2. plan outline extended from floor to soffit
        best = None
        for src in self.sources:
            for hp in host_points:
                p = src["inv"].OfPoint(hp)
                for rec in self._cands(src, p):
                    if not (rec["base"] - ROOM_FLOOR_TOLERANCE_FT <= p.Z
                            <= rec["soffit"] + 0.01):
                        continue
                    if point_in_loops(p.X, p.Y, rec["loops"]):
                        if best is None or rec["base"] > best["base"]:
                            best = rec
            if best:
                return best, "soffit"
        return None, None

    def _cands(self, src, p):
        key = (int(math.floor(p.X / self.CELL)), int(math.floor(p.Y / self.CELL)))
        for rec in src["grid"].get(key, []):
            b = rec["bb"]
            if b[0] <= p.X <= b[2] and b[1] <= p.Y <= b[3]:
                yield rec


class Runner(object):
    """Runs the selected steps on a document."""

    def __init__(self, doc, data, tokens, steps, room_sources=None,
                 room_fallback=True, move_levels=True, preview=False,
                 log=None, progress=None, is_cancelled=None,
                 create_missing=False):
        self.doc = doc
        self.data = data
        self.tk = tokens
        self.steps = list(steps)
        self.room_sources = room_sources or []
        self.room_fallback = room_fallback
        self.move_levels = move_levels
        self.preview = preview
        self.create_missing = create_missing
        self._log = log or (lambda m, kind="": print(m))
        self._progress = progress or (lambda key, done, total: None)
        self._cancelled = is_cancelled or (lambda: False)

        self.values = 0
        self.unchanged = 0
        self.types_touched = set()
        self.warnings = 0
        self.issues = {}        # (step, kind, param, detail) -> count
        self.step_results = {}  # step -> summary text
        self.cur = ""
        self._level_cache = {}
        self._below_lowest = set()
        self._panel_names = {}
        self._locked = self._no_level = 0
        self.check_elements = []        # rows for "Elements to check"
        self.missing_categories = []    # (category, elements, what to do)

    # ------------------------------------------------------------- logging
    def log(self, msg, kind=""):
        self._log(msg, kind)

    def issue(self, kind, param, detail=""):
        key = (self.cur, kind, param, detail)
        if key not in self.issues:
            self.warnings += 1
        self.issues[key] = self.issues.get(key, 0) + 1

    def check(self, kind, param, el):
        """An issue that also lists the element ID in the report."""
        self.issue(kind, param, self.cat_name(el))
        lvl = self.element_level(el)
        self.check_elements.append([
            self.cur, kind, self.cat_name(el), self.family_name(self.etype(el)),
            eid_int(el.Id), lvl.Name if lvl is not None else ""])

    def tick(self, done, total):
        if done % 25 == 0 or done == total:
            self._progress(self.cur, done, total)
            if self._cancelled():
                raise CancelledError()

    # -------------------------------------------------------- elements
    def collect(self):
        cats = {}
        for c in self.doc.Settings.Categories:
            cats[c.Name.lower()] = c
        self.cat_elems = {}
        for name in self.data.all_category_names():
            c = cats.get(name.lower())
            if c is None:
                self.cat_elems[name] = []
                self.cur = "setup"
                self.issue("category not found in model", name)
                continue
            self.cat_elems[name] = list(
                FilteredElementCollector(self.doc).OfCategoryId(c.Id)
                .WhereElementIsNotElementType().ToElements())
        self.maint, self.nonmaint = [], []
        for c in self.data.categories:
            (self.maint if c["cobie"] else self.nonmaint).extend(
                self.cat_elems.get(c["name"], []))
        self.all = self.maint + self.nonmaint
        levels = [l for l in FilteredElementCollector(self.doc).OfClass(Level)]
        self.levels = sorted(levels, key=lambda l: l.ProjectElevation)
        self.find_missing_categories()

    def find_missing_categories(self):
        """Categories with elements in the model that the CSV files leave out."""
        ignore = set()
        for name in IGNORE_CATEGORIES:
            bic = getattr(BuiltInCategory, name, None)
            if bic is not None:
                ignore.add(eid_int(ElementId(bic)))
        main = set(c["name"].lower() for c in self.data.categories)
        listed = set(n.lower() for n in self.data.all_category_names())
        counts = {}
        for el in FilteredElementCollector(self.doc).WhereElementIsNotElementType():
            try:
                c = el.Category
                if (c is None or c.Parent is not None or el.ViewSpecific
                        or c.CategoryType != CategoryType.Model
                        or not c.AllowsBoundParameters
                        or c.Name.lower() in main or eid_int(c.Id) in ignore):
                    continue
                counts[c.Name] = counts.get(c.Name, 0) + 1
            except Exception:
                continue
        self.missing_categories = []
        for name in sorted(counts):
            if name.lower() in listed:
                note = ("Only in %s: most values are not filled. Add it to %s"
                        % (FILES["cat_params"], FILES["categories"]))
            else:
                note = "Not processed. Add it to %s if needed" % FILES["categories"]
            self.missing_categories.append((name, counts[name], note))
        if self.missing_categories:
            self.warnings += len(self.missing_categories)
            self.log("%d categories have elements but are missing from %s: %s" % (
                len(counts), FILES["categories"],
                ", ".join("%s (%d)" % m[:2] for m in self.missing_categories)), "warn")

    def etype(self, el):
        try:
            tid = el.GetTypeId()
            if tid is None or tid == ElementId.InvalidElementId:
                return None
            return self.doc.GetElement(tid)
        except Exception:
            return None

    def family_name(self, t):
        if t is None:
            return ""
        try:
            if isinstance(t, FamilySymbol):
                return t.FamilyName or t.Family.Name
            return t.FamilyName or ""
        except Exception:
            return ""

    def unique_types(self, elems):
        out, seen = [], set()
        for el in elems:
            t = self.etype(el)
            if t is not None and eid_int(t.Id) not in seen:
                seen.add(eid_int(t.Id))
                out.append(t)
        return out

    def cat_name(self, el):
        try:
            return el.Category.Name
        except Exception:
            return "?"

    # -------------------------------------------------------- parameters
    def get_str(self, el, name):
        p = el.LookupParameter(name)
        if p is None or not p.HasValue:
            return None
        if p.StorageType == StorageType.String:
            return p.AsString()
        return p.AsValueString()

    def set(self, el, name, value):
        if value is None:
            return False
        ps = el.GetParameters(name)
        if ps is None or ps.Count == 0:
            self.issue("parameter missing", name, self.cat_name(el))
            return False
        p = None
        for q in ps:
            if not q.IsReadOnly:
                p = q
                break
        if p is None:
            self.issue("parameter read-only", name, self.cat_name(el))
            return False
        try:
            res = self._write(p, value)
        except Exception as e:
            self.issue("could not write", name, str(e)[:80])
            return False
        if res == "same":
            self.unchanged += 1
            return True
        if res:
            self.values += 1
            return True
        self.issue("value rejected", name, u"%s" % value)
        return False

    def set_type(self, t, name, value):
        ok = self.set(t, name, value)
        if ok:
            self.types_touched.add(eid_int(t.Id))
        return ok

    def _write(self, p, value):
        st = p.StorageType
        if st == StorageType.String:
            v = value if isinstance(value, basestring) else _fmt(value)
            if (p.AsString() or "") == v and p.HasValue:
                return "same"
            return p.Set(v)
        if st == StorageType.Integer:
            if isinstance(value, bool):
                iv = 1 if value else 0
            elif isinstance(value, basestring):
                low = value.strip().lower()
                if low in ("yes", "true", "y"):
                    iv = 1
                elif low in ("no", "false", "n"):
                    iv = 0
                else:
                    iv = int(float(low))
            else:
                iv = int(value)
            if p.HasValue and p.AsInteger() == iv:
                return "same"
            return p.Set(iv)
        if st == StorageType.Double:
            try:
                fv = float(value)
            except (TypeError, ValueError):
                return p.SetValueString(u"%s" % value)
            iv = self.to_internal(p, fv)
            if p.HasValue and abs(p.AsDouble() - iv) < 1e-9:
                return "same"
            return p.Set(iv)
        if st == StorageType.ElementId and isinstance(value, ElementId):
            return p.Set(value)
        return False

    def to_internal(self, p, v):
        """Dynamo passes numbers in project display units; convert like it does."""
        try:
            spec = p.Definition.GetDataType()
            unit = self.doc.GetUnits().GetFormatOptions(spec).GetUnitTypeId()
            return UnitUtils.ConvertToInternalUnits(v, unit)
        except Exception:
            pass
        try:
            return UnitUtils.ConvertToInternalUnits(v, p.DisplayUnitType)
        except Exception:
            return v

    def length_to_display(self, v):
        try:
            from Autodesk.Revit.DB import SpecTypeId
            u = self.doc.GetUnits().GetFormatOptions(SpecTypeId.Length).GetUnitTypeId()
            return UnitUtils.ConvertFromInternalUnits(v, u)
        except Exception:
            pass
        try:
            from Autodesk.Revit.DB import UnitType
            dut = self.doc.GetUnits().GetFormatOptions(UnitType.UT_Length).DisplayUnits
            return UnitUtils.ConvertFromInternalUnits(v, dut)
        except Exception:
            return v * 304.8

    # -------------------------------------------------------- geometry
    def bottom_z(self, el):
        try:
            bb = el.get_BoundingBox(None)
            if bb is None:
                return None
            mn, mx = bb.Min, bb.Max
            tf = bb.Transform
            zs = []
            for x in (mn.X, mx.X):
                for y in (mn.Y, mx.Y):
                    for z in (mn.Z, mx.Z):
                        pt = XYZ(x, y, z)
                        zs.append(tf.OfPoint(pt).Z if tf else z)
            return min(zs)
        except Exception:
            return None

    def nearest_level(self, el):
        key = eid_int(el.Id)
        if key in self._level_cache:
            return self._level_cache[key]
        z = self.bottom_z(el)
        best = None
        if z is not None:
            for l in self.levels:
                if l.ProjectElevation <= z + 1e-6:
                    best = l
                else:
                    break
            if best is None and self.levels:
                best = self.levels[0]           # below the lowest level
                self._below_lowest.add(key)
        else:
            try:                                # no geometry: its own level
                lvl = self.doc.GetElement(el.LevelId)
                best = lvl if isinstance(lvl, Level) else None
            except Exception:
                best = None
        self._level_cache[key] = best
        return best

    def own_level(self, el):
        """The level Revit holds for the element, or None."""
        ids = []
        for bip in (BuiltInParameter.RBS_START_LEVEL_PARAM,
                    BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM,
                    BuiltInParameter.FAMILY_LEVEL_PARAM,
                    BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM):
            q = el.get_Parameter(bip)
            if q is not None and q.StorageType == StorageType.ElementId:
                ids.append(q.AsElementId())
        ids.append(el.LevelId)
        for i in ids:
            lvl = self.doc.GetElement(i)
            if isinstance(lvl, Level):
                return lvl
        return None

    def element_level(self, el):
        """Revit's level when it matches the element's position, otherwise the
        nearest level, so the floor always agrees with the room."""
        return self.nearest_level(el) or self.own_level(el)

    def test_points(self, el):
        pts = []
        loc = el.Location
        try:
            if isinstance(loc, LocationPoint):
                pts.append(loc.Point)
            elif isinstance(loc, LocationCurve):
                pts.append(loc.Curve.Evaluate(0.5, True))
        except Exception:
            pass
        bb = el.get_BoundingBox(None)
        if bb is not None:
            c = (bb.Min + bb.Max) * 0.5
            if bb.Transform:
                c = bb.Transform.OfPoint(c)
            pts.append(c)
        return pts

    # ================================================================ run
    def run(self):
        t0 = time.time()
        self.cur = "setup"
        self.collect()
        self.log("Model: %s  |  tokens: %s" % (self.tk.name, " . ".join(self.tk.parts)))
        self.log("Elements in scope: %d (maintainable %d, non-maintainable %d)"
                 % (len(self.all), len(self.maint), len(self.nonmaint)))
        if not self.tk.valid:
            self.log("File name has fewer than 8 parts - zone, system and "
                     "service values may be blank. Use the name override.", "warn")

        tg = TransactionGroup(self.doc, "SB4 COBie Data Population")
        tg.Start()
        cancelled = False
        try:
            for key, title, _d in STEPS:
                if key not in self.steps:
                    continue
                self.cur = key
                self._progress(key, 0, 1)
                v0, w0 = self.values, self.warnings
                t = Transaction(self.doc, "SB4 %s %s" % (key, title))
                try:
                    fho = t.GetFailureHandlingOptions()
                    fho.SetFailuresPreprocessor(WarningSwallower())
                    t.SetFailureHandlingOptions(fho)
                except Exception:
                    pass
                t.Start()
                try:
                    summary = getattr(self, "step_" + key)()
                    t.Commit()
                    self.step_results[key] = summary or "%d values" % (self.values - v0)
                    self.log("%s  %s - %s" % (key, title, self.step_results[key]),
                             "warn" if self.warnings > w0 else "ok")
                    self._progress(key, 1, 1)
                except CancelledError:
                    t.RollBack()
                    raise
                except Exception as e:
                    t.RollBack()
                    self.step_results[key] = "FAILED: %s" % e
                    self.warnings += 1
                    self.log("%s  %s FAILED (step rolled back): %s" % (key, title, e), "err")
                    self._progress(key, -1, 1)
        except CancelledError:
            cancelled = True
            self.log("Cancelled - nothing was changed.", "err")
        if cancelled:
            tg.RollBack()
        elif self.preview:
            tg.RollBack()
            self.log("Preview only - all changes rolled back.", "warn")
        else:
            tg.Assimilate()
        self.log("Finished in %.1f s: %d values written, %d already correct, %d warnings"
                 % (time.time() - t0, self.values, self.unchanged, self.warnings))
        return not cancelled

    # ================================================================ steps
    # ------------------------------------------------------- P: parameters
    def step_P(self):
        """Bind REQUIRED_PARAMETERS to every category in scope.

        A parameter already in the model keeps its definition (GUID), its
        instance/type setting, its categories and its values; only missing
        categories are added. A parameter that is not in the model is taken
        from, in order: a loaded family, Revit's current shared parameter
        file, any shared parameter .txt in the data folder.
        """
        by_name = dict((c.Name.lower(), c) for c in self.doc.Settings.Categories)
        cats = []
        for name in self.data.all_category_names():
            c = by_name.get(name.lower())
            if c is None:
                continue
            if c.AllowsBoundParameters:
                cats.append(c)
            else:
                self.issue("category can't have project parameters", name)
        if not cats:
            return "skipped - no usable categories"

        bound = self._bound_parameters()
        extended = ok = 0
        missing = []
        n = len(REQUIRED_PARAMETERS)
        for i, name in enumerate(REQUIRED_PARAMETERS):
            self.tick(i + 1, n)
            if name not in bound:
                missing.append(name)
                continue
            res = self._extend_binding(name, bound[name], cats)
            if res == "same":
                ok += 1
            elif res:
                extended += 1
        added = self._add_missing(missing, cats) if missing else []
        self.doc.Regenerate()
        self._allow_vary(added)
        self.values += extended + len(added)
        return ("%d parameters already assigned, %d assigned to more categories, "
                "%d added, %d not added" % (ok, extended, len(added),
                                            n - ok - extended - len(added)))

    def _bound_parameters(self):
        """name -> [(definition, binding)] of all project parameters."""
        out = {}
        it = self.doc.ParameterBindings.ForwardIterator()
        while it.MoveNext():
            out.setdefault(it.Key.Name, []).append((it.Key, it.Current))
        return out

    def _binding(self, cats, is_type):
        create = self.doc.Application.Create
        cs = create.NewCategorySet()
        for c in cats:
            cs.Insert(c)
        return create.NewTypeBinding(cs) if is_type else create.NewInstanceBinding(cs)

    def _extend_binding(self, name, entries, cats):
        want_type = name.startswith(TYPE_PARAMETER_PREFIX)
        if len(entries) > 1:
            self.issue("two parameters with the same name", name,
                       "delete the wrong one in Project Parameters")
        usable = [e for e in entries if isinstance(e[1], TypeBinding) == want_type]
        if not usable:
            # switching instance <-> type would erase the existing values
            self.issue("parameter is %s, should be %s" % (
                ("Instance", "Type") if want_type else ("Type", "Instance")),
                name, "change it in Project Parameters")
            return None
        covered = set(eid_int(c.Id) for _d, b in usable for c in b.Categories)
        add = [c for c in cats if eid_int(c.Id) not in covered]
        if not add:
            return "same"
        definition, binding = max(usable, key=lambda e: e[1].Categories.Size)
        vary = getattr(definition, "VariesAcrossGroups", False)
        new = self._binding(list(binding.Categories) + add, want_type)
        if not self._bind("ReInsert", definition, new, name):
            return None
        if vary and not definition.VariesAcrossGroups:
            try:
                definition.SetAllowVaryBetweenGroups(self.doc, True)
            except Exception as e:
                self.issue("'vary by group instance' was reset", name, str(e)[:80])
        return "added"

    def _bind(self, method, definition, binding, name):
        """Insert / ReInsert; the group argument differs per Revit version."""
        groups = []
        if method == "ReInsert":
            for get in (lambda: definition.GetGroupTypeId(),      # 2024+
                        lambda: definition.ParameterGroup):       # up to 2023
                try:
                    groups.append(get())
                except Exception:
                    pass
        else:
            try:
                from Autodesk.Revit.DB import GroupTypeId
                groups.append(GroupTypeId.IdentityData)
            except Exception:
                pass
            try:
                from Autodesk.Revit.DB import BuiltInParameterGroup
                groups.append(BuiltInParameterGroup.PG_IDENTITY_DATA)
            except Exception:
                pass
        call = getattr(self.doc.ParameterBindings, method)
        error = "refused by Revit"
        for args in [(definition, binding, g) for g in groups] + [(definition, binding)]:
            try:
                if call(*args):
                    return True
            except Exception as e:
                error = str(e)[:80]
        self.issue("could not assign parameter", name, error)
        return False

    def _add_missing(self, names, cats):
        left, added = list(names), []

        def insert(name, definition):
            left.remove(name)
            b = self._binding(cats, name.startswith(TYPE_PARAMETER_PREFIX))
            if self._bind("Insert", definition, b, name):
                added.append(name)

        # 1. already in the model through a loaded family: same GUID
        for sp in FilteredElementCollector(self.doc).OfClass(SharedParameterElement):
            d = sp.GetDefinition()
            if d is not None and d.Name in left:
                insert(d.Name, d)

        # 2. shared parameter files
        app = self.doc.Application
        original = app.SharedParametersFilename
        folder = self.data.folder
        files = [original] if original and os.path.isfile(original) else []
        files += [os.path.join(folder, f) for f in sorted(os.listdir(folder))
                  if f.lower().endswith(".txt")]
        try:
            for path in files:
                if not left:
                    break
                try:
                    app.SharedParametersFilename = path
                    df = app.OpenSharedParameterFile()
                except Exception:
                    df = None               # some other kind of text file
                if df is None:
                    continue
                for g in df.Groups:
                    for d in g.Definitions:
                        if d.Name in left:
                            insert(d.Name, d)
            # 3. new definitions, only when asked for
            if left and self.create_missing:
                path = os.path.join(folder, NEW_SHARED_FILE)
                if not os.path.isfile(path):
                    io.open(path, "w").close()
                app.SharedParametersFilename = path
                df = app.OpenSharedParameterFile()
                group = None
                for g in df.Groups:
                    if g.Name == NEW_SHARED_GROUP:
                        group = g
                if group is None:
                    group = df.Groups.Create(NEW_SHARED_GROUP)
                for name in list(left):
                    opts = ExternalDefinitionCreationOptions(
                        name, self._data_type(name in YES_NO_PARAMETERS))
                    insert(name, group.Definitions.Create(opts))
                self.log("New shared parameters are defined in " + path, "warn")
        finally:
            try:
                app.SharedParametersFilename = original or ""
            except Exception:
                self.issue("could not restore shared parameter file", original or "")
        for name in left:
            self.issue("parameter not in model or shared parameter file", name)
        return added

    def _data_type(self, yes_no):
        try:
            from Autodesk.Revit.DB import SpecTypeId
            return SpecTypeId.Boolean.YesNo if yes_no else SpecTypeId.String.Text
        except Exception:                                         # before 2022
            from Autodesk.Revit.DB import ParameterType
            return ParameterType.YesNo if yes_no else ParameterType.Text

    def _allow_vary(self, names):
        """Copies of a group can sit in different rooms / on different floors."""
        if not names:
            return
        bound = self._bound_parameters()
        for name in names:
            if name.startswith(TYPE_PARAMETER_PREFIX):
                continue
            for d, _b in bound.get(name, []):
                try:
                    d.SetAllowVaryBetweenGroups(self.doc, True)
                except Exception:
                    pass        # not offered for this data type

    def step_00(self):
        pi = self.doc.ProjectInformation
        for name, value in self.data.project_info:
            self.set(pi, name, value)
        if self.tk.project_number:
            self.set(pi, "Project Number", self.tk.project_number)
            self.set(pi, "RUA_Project Code", self.tk.project_code)

    def step_01(self):
        n = len(self.all)
        i = yes = 0
        for el in self.maint:
            fam = self.family_name(self.etype(el))
            flag = not any(x in fam for x in COBIE_EXCLUDE_FAMILY_TEXT)
            yes += 1 if flag else 0
            self.set(el, "COBie", flag)
            i += 1
            self.tick(i, n)
        for el in self.nonmaint:
            self.set(el, "COBie", False)
            i += 1
            self.tick(i, n)
        return "%d Yes, %d No" % (yes, n - yes)

    def step_02(self):
        types = self.unique_types(self.nonmaint)
        n = len(self.all) + len(types)
        i = 0
        for el in self.maint:
            for p in self.data.na_inst_maint:
                self.set(el, p, "N/A")
            i += 1
            self.tick(i, n)
        for el in self.nonmaint:
            for p in self.data.na_inst_nonmaint:
                self.set(el, p, "N/A")
            i += 1
            self.tick(i, n)
        for t in types:
            for p in self.data.na_type_nonmaint:
                self.set_type(t, p, "N/A")
            i += 1
            self.tick(i, n)

    # ------------------------------------------------------- L: levels
    def step_L(self):
        if not self.move_levels:
            return "skipped (option off)"
        doc = self.doc
        lvl_elev = dict((eid_int(l.Id), l.ProjectElevation) for l in self.levels)
        changed, same, skipped = [], 0, 0
        n = len(self.all)
        for i, el in enumerate(self.all):
            self.tick(i + 1, n)
            target = self.nearest_level(el)
            if target is None:
                skipped += 1
                self.check("no geometry and no level", "level", el)
                continue
            try:
                if el.GroupId != ElementId.InvalidElementId:
                    skipped += 1
                    self.issue("in a group - level not changed", "level", self.cat_name(el))
                    continue
            except Exception:
                pass
            rec = self._move_to_level(el, target, lvl_elev)
            if rec == "same":
                same += 1
            elif rec is None:
                skipped += 1
            else:
                changed.append(rec)
        low = sum(1 for el in self.all if eid_int(el.Id) in self._below_lowest)
        low = ", %d below the lowest level" % low if low else ""
        if self._locked:
            low += ", %d locked by Revit on another level (nearest used in values)" % self._locked
        if self._no_level:
            low += ", %d without a Revit level (nearest used)" % self._no_level
        if not changed:
            return "%d already on nearest level, %d skipped%s" % (same, skipped, low)
        doc.Regenerate()
        reverted = []
        for rec in changed:
            z = self.bottom_z(rec["el"])
            if z is None or rec["z"] is None or abs(z - rec["z"]) > MOVE_TOLERANCE_FT:
                reverted.append(rec)
        for rec in reverted:
            self._revert_level(rec)
            self.issue("would move - level kept", "level", self.cat_name(rec["el"]))
        if reverted:
            doc.Regenerate()
        moved = len(changed) - len(reverted)
        self.values += moved
        return ("%d moved to nearest level (height unchanged), %d already OK, "
                "%d kept (would move), %d skipped%s" % (
                    moved, same, len(reverted), skipped, low))

    def _move_to_level(self, el, target, lvl_elev):
        tid = target.Id
        z = self.bottom_z(el)
        # MEP curves (pipes, ducts, conduits, cable trays)
        if isinstance(el, MEPCurve):
            lp = el.get_Parameter(BuiltInParameter.RBS_START_LEVEL_PARAM)
            op = el.get_Parameter(BuiltInParameter.RBS_OFFSET_PARAM)
            if lp is None:
                self.issue("no level parameter", "level", self.cat_name(el))
                return None
            old = lp.AsElementId()
            if old == tid:
                return "same"
            if op is None or op.IsReadOnly or eid_int(old) not in lvl_elev:
                self.issue("offset locked - level not changed", "level", self.cat_name(el))
                return None
            old_off = op.AsDouble()
            new_off = old_off + lvl_elev[eid_int(old)] - target.ProjectElevation
            try:
                if lp.IsReadOnly:
                    el.ReferenceLevel = target
                else:
                    lp.Set(tid)
                op.Set(new_off)
            except Exception:
                self.issue("level change refused", "level", self.cat_name(el))
                return None
            return {"el": el, "z": z, "lp": lp, "op": op, "old": old,
                    "old_off": old_off, "mep": True}

        if not isinstance(el, FamilyInstance):
            return None  # insulation, fabrication etc. follow their host

        # Level-based / work-plane-based family instances
        for bip in (BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM,
                    BuiltInParameter.FAMILY_LEVEL_PARAM,
                    BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM):
            lp = el.get_Parameter(bip)
            if lp is None or lp.IsReadOnly or lp.StorageType != StorageType.ElementId:
                continue
            old = lp.AsElementId()
            if old == tid:
                return "same"
            schedule_only = bip == BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM
            op, old_off = None, None
            if not schedule_only:
                for obip in (BuiltInParameter.INSTANCE_ELEVATION_PARAM,
                             BuiltInParameter.INSTANCE_FREE_HOST_OFFSET_PARAM):
                    q = el.get_Parameter(obip)
                    if q is not None and not q.IsReadOnly:
                        op = q
                        break
                if op is None or eid_int(old) not in lvl_elev:
                    self.issue("offset locked - level not changed", "level",
                               self.cat_name(el))
                    return None
                old_off = op.AsDouble()
            try:
                lp.Set(tid)
                if op is not None:
                    op.Set(old_off + lvl_elev[eid_int(old)] - target.ProjectElevation)
            except Exception:
                self.issue("level change refused", "level", self.cat_name(el))
                return None
            return {"el": el, "z": z, "lp": lp, "op": op, "old": old,
                    "old_off": old_off, "mep": False}
        # Nothing editable (nested, hosted, fitting): Revit keeps its level and
        # step 03 writes the nearest one.
        current = self.own_level(el)
        if current is None:
            self._no_level += 1
            return None
        if current.Id != tid:
            self._locked += 1
            return None
        return "same"

    def _revert_level(self, rec):
        try:
            if rec["lp"].IsReadOnly and rec["mep"]:
                rec["el"].ReferenceLevel = self.doc.GetElement(rec["old"])
            else:
                rec["lp"].Set(rec["old"])
            if rec["op"] is not None and rec["old_off"] is not None:
                rec["op"].Set(rec["old_off"])
        except Exception:
            self.issue("could not undo level change", "level", self.cat_name(rec["el"]))

    # ------------------------------------------------------- 03 level/zones
    def step_03(self):
        zp = self.tk.zone_parameter()
        if zp is None:
            self.issue("discipline not in zone CSV", "zone", self.tk.discipline)
        fallback = by_nearest = differs = 0
        n = len(self.all)
        for i, el in enumerate(self.all):
            self.tick(i + 1, n)
            own, lvl = self.own_level(el), self.element_level(el)
            if own is None:
                by_nearest += 1
            elif own.Id != lvl.Id:
                differs += 1
            name = format_level_name(lvl.Name if lvl is not None else None)
            if lvl is None or name != lvl.Name.strip():
                fallback += 1
            self.set(el, "RUA_Level", name)
            desc = floor_description(name)
            if desc is None:
                self.issue("no description for level code - code used",
                           COBIE_FLOOR_DESC_PARAM, name)
                desc = name
            self.set(el, COBIE_FLOOR_NAME_PARAM, name)
            self.set(el, COBIE_FLOOR_DESC_PARAM, desc)
            for z in ZONE_PARAMETERS:
                if z == zp:
                    self.set(el, z, self.tk.zone_value(name))
                else:
                    self.set(el, z, "N/A")
        return ("%d elements, %s = %s  (%s fallback: %d, nearest level used "
                "for %d without a Revit level and %d on a different Revit level)" % (
            n, zp or "no zone", self.tk.zone_value("<Level>"),
            DEFAULT_LEVEL_NAME, fallback, by_nearest, differs))

    # ------------------------------------------------------- R: rooms
    def step_R(self):
        if not self.room_sources:
            self.issue("no room source selected", "rooms")
            return "skipped - no architecture model with rooms selected"
        idx = RoomIndex(self.room_sources, self.room_fallback)
        self.log("Rooms indexed: %d" % idx.count)
        inside = soffit = none = 0
        n = len(self.all)
        for i, el in enumerate(self.all):
            self.tick(i + 1, n)
            rec, how = idx.find(self.test_points(el))
            if rec is None:
                none += 1
                self.set(el, "RUA_Room Name", "N/A")
                self.set(el, COBIE_SPACE_PARAM, "N/A")
                self.set(el, "RUA_Room Number", "N/A")
                if FILL_ROOM_DEPARTMENT:
                    self.set(el, "RUA_Room Department", "N/A")
                continue
            if how == "room":
                inside += 1
            else:
                soffit += 1
            self.set(el, "RUA_Room Name", rec["name"] or "N/A")
            self.set(el, COBIE_SPACE_PARAM, rec["name"] or "N/A")
            self.set(el, "RUA_Room Number", rec["number"] or "N/A")
            if FILL_ROOM_DEPARTMENT:
                self.set(el, "RUA_Room Department", rec["dept"] or "N/A")
        return "%d inside a room, %d by floor-to-soffit, %d outside (N/A)" % (
            inside, soffit, none)

    # ------------------------------------------------------- 04
    def step_04(self):
        n = sum(len(self.cat_elems.get(c["name"], [])) for c in self.data.categories)
        i = 0
        for c in self.data.categories:
            for el in self.cat_elems.get(c["name"], []):
                self.set(el, self.data.class_code_param, c["code"])
                self.set(el, self.data.class_desc_param, c["desc"])
                i += 1
                self.tick(i, n)

    # ------------------------------------------------------- 05
    def step_05(self):
        sy, sub = self.tk.system(), self.tk.subsystem()
        if sy is None or sub is None:
            self.issue("discipline not in system dictionaries", "system", self.tk.discipline)
            return "skipped - '%s' not in system dictionaries" % self.tk.discipline
        n = len(self.all)
        for i, el in enumerate(self.all):
            self.set(el, "RUA_System", sy)
            self.set(el, "RUA_Sub System", sub)
            self.tick(i + 1, n)
        return "RUA_System = %s, RUA_Sub System = %s" % (sy, sub)

    # ------------------------------------------------------- 06
    def step_06(self):
        use_csv_function = self.tk.service in ("EL", "FR")
        n = sum(len(self.cat_elems.get(c["name"], [])) for c in self.data.cat_params)
        i = 0
        # RUA_Parent follows the CSV "parent" column:
        #   blank -> left as it is, "N/A"/"NA" -> "N/A",
        #   anything else -> name of the element parameter to copy (e.g. "Panel Name")
        for c in self.data.cat_params:
            parent = c["parent"].strip()
            parent_na = parent.upper() in ("N/A", "NA")
            if not parent:
                self.issue("RUA_Parent blank in CSV - not written", "RUA_Parent", c["name"])
            for el in self.cat_elems.get(c["name"], []):
                i += 1
                self.tick(i, n)
                if c["voltage"]:
                    self.set(el, self.data.voltage_param, c["voltage"])
                if parent_na:
                    self.set(el, "RUA_Parent", "N/A")
                elif parent:
                    v = self.get_str(el, parent)
                    if v:
                        self.set(el, "RUA_Parent", v)
                    elif parent.lower() in PANEL_NAME_FIELDS:
                        self._placeholder_parent(el, parent, c["name"])
                    else:
                        self.issue("%s empty" % parent, "RUA_Parent", c["name"])
                if use_csv_function:
                    if c["function"]:
                        self.set(el, "RUA_Function", c["function"])
                    else:
                        self.issue("RUA_Function blank in CSV", "RUA_Function", c["name"])
                else:
                    sc = self.get_str(el, "System Classification")
                    if sc:
                        self.set(el, "RUA_Function", sc)
                    else:
                        self.issue("no System Classification", "RUA_Function", c["name"])

    def _placeholder_parent(self, el, field, category):
        now = (self.get_str(el, "RUA_Parent") or "").strip()
        if now and now.upper() not in ("N/A", "NA") \
                and not now.endswith(PANEL_PLACEHOLDER):
            return                              # keep a parent typed by hand
        key = (field, category)
        if key not in self._panel_names:
            found = self._panel_names[key] = {None: []}     # None = whole model
            for other in self.cat_elems.get(category, []):
                v = (self.get_str(other, field) or "").strip()
                if v:
                    lvl = self.element_level(other)
                    found[None].append(v)
                    if lvl is not None:
                        found.setdefault(eid_int(lvl.Id), []).append(v)
        names = self._panel_names[key]
        lvl = self.element_level(el)
        value = panel_placeholder(
            names.get(eid_int(lvl.Id) if lvl is not None else None) or names[None])
        if value is None:
            self.check("%s empty, no other panel name to follow" % field, "RUA_Parent", el)
            return
        self.set(el, "RUA_Parent", value)
        self.check("%s empty - placeholder %s used" % (field, value), "RUA_Parent", el)

    # ------------------------------------------------------- 07
    def step_07(self):
        dims = {}
        n = len(self.maint)
        for i, el in enumerate(self.maint):
            self.tick(i + 1, n)
            t = self.etype(el)
            bb = el.get_BoundingBox(None)
            if t is None or bb is None:
                continue
            d = [int(math.floor(self.length_to_display(v) + 1e-6)) for v in
                 (bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y, bb.Max.Z - bb.Min.Z)]
            dims[eid_int(t.Id)] = (t, d)          # last instance wins, as in Dynamo
        for t, (l, w, h) in dims.values():
            self.set_type(t, "COBie.Type.NominalLength", l)
            self.set_type(t, "COBie.Type.NominalWidth", w)
            self.set_type(t, "COBie.Type.NominalHeight", h)
            self.set_type(t, "COBie.Type.Size", "%dLx%dWx%dH" % (l, w, h))
        return "%d types sized" % len(dims)

    # ------------------------------------------------------- 08
    def step_08(self):
        n = len(self.maint)
        done_types = set()
        for i, el in enumerate(self.maint):
            self.tick(i + 1, n)
            t = self.etype(el)
            fam = self.family_name(t)
            if not fam:
                continue
            if eid_int(t.Id) not in done_types:
                done_types.add(eid_int(t.Id))
                self.set_type(t, "COBie.Type.Description", fam)
            self.set(el, "COBie.Component.Description", fam)

    # ------------------------------------------------------- 09
    def step_09(self):
        is_el = self.tk.service == "EL"
        n = len(self.all)
        for i, el in enumerate(self.all):
            self.tick(i + 1, n)
            if is_el:
                cn = self.get_str(el, "Circuit Number")
                if cn:
                    self.set(el, "RUA_Circuit Number", cn)
                else:
                    self.set(el, "RUA_Circuit Number", "N/A")
            else:
                self.set(el, "RUA_Circuit Number", "N/A")
            self.set(el, "RUA_Frequency", "60Hz" if is_el else "N/A")
            if EFFICIENCY_PARAM:
                self.set(el, EFFICIENCY_PARAM, EFFICIENCY_VALUE)

    # ------------------------------------------------------- 10
    def step_10(self):
        groups, order, unmatched = {}, [], set()
        for t in self.unique_types(self.maint):
            fam = self.family_name(t)
            ref = self.data.eq_ref(fam)
            if not ref:
                unmatched.add(fam or "(no family)")
                continue
            if ref not in groups:
                groups[ref] = []
                order.append(ref)
            groups[ref].append(t)
        for fam in sorted(unmatched):
            self.issue("family not in EQ tag list", "COBie.Type.Name", fam)
        count = 0
        for ref in order:
            for k, t in enumerate(groups[ref]):
                self.set_type(t, "COBie.Type.Name", ref + "-" + letters(k + 1))
                count += 1
        return "%d types named, %d families not in EQ tag list" % (count, len(unmatched))

    # ------------------------------------------------------- 11
    def step_11(self):
        groups, order = {}, []
        for el in self.maint:
            t = self.etype(el)
            tn = self.get_str(t, "COBie.Type.Name") if t is not None else None
            if not tn or tn == "N/A":
                self.issue("type has no COBie.Type.Name", "COBie.Component.Name",
                           self.family_name(t))
                continue
            if tn not in groups:
                groups[tn] = []
                order.append(tn)
            groups[tn].append(el)
        n = sum(len(v) for v in groups.values())
        i = 0
        for tn in order:
            for k, el in enumerate(groups[tn]):
                i += 1
                self.tick(i, n)
                lvl = self.get_str(el, "RUA_Level") or format_level_name(None)
                self.set(el, "COBie.Component.Name",
                         component_name(tn, self.tk.t(0), self.tk.t(3), lvl, k + 1))
        return "%d components named" % n

    # ------------------------------------------------------- S: schedule
    def step_S(self):
        """Create the schedule, or add missing columns to the existing one."""
        view = None
        for v in FilteredElementCollector(self.doc).OfClass(ViewSchedule):
            if not v.IsTemplate and v.Name == SCHEDULE_NAME:
                view = v
                break
        is_new = view is None
        if is_new:
            view = ViewSchedule.CreateSchedule(self.doc, ElementId.InvalidElementId)
            view.Name = SCHEDULE_NAME
        sd = view.Definition
        fields = {}                             # parameter id -> field
        for i in range(sd.GetFieldCount()):
            f = sd.GetField(i)
            fields[eid_int(f.ParameterId)] = f
        available = {}
        for sf in sd.GetSchedulableFields():
            available.setdefault(sf.GetName(self.doc), []).append(sf)
        # of two parameters with one name, take the project parameter
        bound = set()
        for entries in self._bound_parameters().values():
            for d, _b in entries:
                bound.add(eid_int(d.Id))
        added = present = 0
        by_name = {}
        for name in SCHEDULE_FIELDS:
            options = sorted(available.get(name, []),
                             key=lambda o: eid_int(o.ParameterId) not in bound)
            if not options:
                self.issue("not available in schedule (must be a shared parameter)", name)
                continue
            have = [o for o in options if eid_int(o.ParameterId) in fields]
            if have:
                by_name[name] = fields[eid_int(have[0].ParameterId)]
                present += 1
                continue
            by_name[name] = sd.AddField(options[0])
            added += 1
        if is_new:
            for name in SCHEDULE_SORT:
                if name in by_name:
                    sd.AddSortGroupField(ScheduleSortGroupField(by_name[name].FieldId))
        return "'%s' %s: %d columns added, %d already there, %d not available" % (
            SCHEDULE_NAME, "created" if is_new else "updated", added, present,
            len(SCHEDULE_FIELDS) - added - present)

    # ================================================================ report
    def write_report(self, folder=None):
        if folder is None:
            folder = ""
            if self.doc.PathName and os.path.isdir(os.path.dirname(self.doc.PathName)):
                folder = os.path.dirname(self.doc.PathName)
            if not folder:
                folder = os.path.join(os.path.expanduser("~"), "Documents")
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M")
        safe = "".join(ch for ch in self.tk.name if ch.isalnum() or ch in "-_ ")
        path = os.path.join(folder, "SB4 COBie Report %s %s.csv" % (safe, stamp))
        rows = [["SB4 COBie Data Population report"],
                ["Model", self.tk.name],
                ["Run", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")],
                ["Mode", "Preview (rolled back)" if self.preview else "Applied"],
                ["Values written", self.values],
                ["Values already correct", self.unchanged],
                ["Warnings", self.warnings], [],
                ["Step", "Title", "Result"]]
        for key, title, _d in STEPS:
            if key in self.step_results:
                rows.append([key, title, self.step_results[key]])
        rows += [[], ["Categories missing from " + FILES["categories"],
                      "Elements in model", "Note"]]
        rows += [list(m) for m in self.missing_categories] or [["None"]]
        rows += [[], ["Step", "Issue", "Parameter / item", "Category / detail", "Count"]]
        for (step, kind, param, detail), cnt in sorted(self.issues.items()):
            rows.append([step, kind, param, detail, cnt])
        if self.check_elements:
            rows += [[], ["Elements to check (Manage > Select by ID)"],
                     ["Step", "Issue", "Category", "Family", "Element ID", "Level"]]
            rows += self.check_elements
        if not os.path.isdir(folder):
            os.makedirs(folder)
        with io.open(path, "w", encoding="utf-8-sig", newline="") as f:
            for r in rows:
                f.write(u",".join(_csv_cell(c) for c in r) + u"\r\n")
        return path


def _fmt(v):
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return u"%s" % v


def _csv_cell(v):
    s = u"%s" % v
    if any(ch in s for ch in ',"\n'):
        s = u'"' + s.replace(u'"', u'""') + u'"'
    return s


_ENGINE_NAMES = dict((k, v) for k, v in globals().items() if not k.startswith("__"))

# =============================================================================
# WINDOW LAYOUT (WPF)
# =============================================================================
UI_XAML = u'''<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="SB4 · COBie Data Population" Width="1180" Height="900"
        MinWidth="980" MinHeight="700"
        WindowStartupLocation="CenterScreen" Background="#F6F7F9"
        FontFamily="Segoe UI" FontSize="13" Foreground="#1D2430">
  <Window.Resources>
    <SolidColorBrush x:Key="Accent" Color="#17607F"/>
    <SolidColorBrush x:Key="Muted" Color="#6B7484"/>
    <SolidColorBrush x:Key="Line" Color="#E0E4EA"/>

    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="{StaticResource Line}"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="9"/>
      <Setter Property="Padding" Value="14"/>
      <Setter Property="Margin" Value="0,0,0,14"/>
    </Style>
    <Style x:Key="CardTitle" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="{StaticResource Muted}"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Foreground" Value="#8A93A3"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>

    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#C9D0D9"/>
      <Setter Property="Foreground" Value="#1D2430"/>
      <Setter Property="Padding" Value="14,8"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="b" Background="{TemplateBinding Background}" BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="1" CornerRadius="6" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="b" Property="Opacity" Value="0.85"/></Trigger>
              <Trigger Property="IsEnabled" Value="False"><Setter TargetName="b" Property="Opacity" Value="0.45"/></Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Primary" TargetType="Button" BasedOn="{StaticResource Btn}">
      <Setter Property="Background" Value="#17607F"/>
      <Setter Property="BorderBrush" Value="#17607F"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Padding" Value="22,10"/>
    </Style>
    <Style x:Key="Link" TargetType="Button">
      <Setter Property="Foreground" Value="#17607F"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <ContentPresenter TextElement.Foreground="{TemplateBinding Foreground}" TextElement.FontSize="12"/>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <!-- toggle switch -->
    <Style x:Key="Toggle" TargetType="CheckBox">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Margin" Value="0,5"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="CheckBox">
            <StackPanel Orientation="Horizontal" Background="Transparent">
              <Grid Width="32" Height="18" VerticalAlignment="Center">
                <Border x:Name="track" CornerRadius="9" Background="#C9D0D9"/>
                <Ellipse x:Name="thumb" Width="14" Height="14" Fill="White" HorizontalAlignment="Left" Margin="2,0"/>
              </Grid>
              <ContentPresenter Margin="10,0,0,0" VerticalAlignment="Center"/>
            </StackPanel>
            <ControlTemplate.Triggers>
              <Trigger Property="IsChecked" Value="True">
                <Setter TargetName="track" Property="Background" Value="#17607F"/>
                <Setter TargetName="thumb" Property="HorizontalAlignment" Value="Right"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False"><Setter Property="Opacity" Value="0.5"/></Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style TargetType="ProgressBar">
      <Setter Property="Height" Value="5"/>
      <Setter Property="Foreground" Value="#2FA565"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ProgressBar">
            <Grid>
              <Border x:Name="PART_Track" CornerRadius="3" Background="#EDF0F4"/>
              <Border x:Name="PART_Indicator" CornerRadius="3" Background="{TemplateBinding Foreground}" HorizontalAlignment="Left"/>
            </Grid>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>

    <Style x:Key="Field" TargetType="TextBox">
      <Setter Property="BorderBrush" Value="#D3D8DF"/>
      <Setter Property="Background" Value="#FAFBFC"/>
      <Setter Property="Padding" Value="7,6"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
  </Window.Resources>

  <DockPanel>
    <!-- header -->
    <Border DockPanel.Dock="Top" Padding="22,16">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,1">
          <GradientStop Color="#0F3D5E" Offset="0"/>
          <GradientStop Color="#17607F" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <DockPanel>
        <Border Width="44" Height="44" CornerRadius="9" Background="#24FFFFFF" Margin="0,0,16,0">
          <TextBlock Text="SB4" Foreground="White" FontWeight="Bold" FontSize="15"
                     HorizontalAlignment="Center" VerticalAlignment="Center"/>
        </Border>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal" VerticalAlignment="Center">
          <Border Background="#22FFFFFF" BorderBrush="#38FFFFFF" BorderThickness="1" CornerRadius="7" Padding="11,6" Margin="0,0,8,0">
            <StackPanel Orientation="Horizontal"><TextBlock Text="Model  " Foreground="#BFD3E0" FontSize="12"/><TextBlock x:Name="modelChip" Text="-" Foreground="White" FontSize="12"/></StackPanel>
          </Border>
          <Border Background="#22FFFFFF" BorderBrush="#38FFFFFF" BorderThickness="1" CornerRadius="7" Padding="11,6">
            <StackPanel Orientation="Horizontal"><TextBlock Text="Service  " Foreground="#BFD3E0" FontSize="12"/><TextBlock x:Name="serviceChip" Text="-" Foreground="White" FontSize="12"/></StackPanel>
          </Border>
        </StackPanel>
        <StackPanel VerticalAlignment="Center">
          <TextBlock Text="COBie &amp; RUA Data Population" Foreground="White" FontSize="20" FontWeight="SemiBold"/>
          <TextBlock Text="All 12 Dynamo steps + level &amp; room picking in one pass · one undo in Revit"
                     Foreground="#CFE0EA" FontSize="12" Margin="0,3,0,0"/>
        </StackPanel>
      </DockPanel>
    </Border>

    <!-- footer -->
    <Border DockPanel.Dock="Bottom" Background="White" BorderBrush="{StaticResource Line}" BorderThickness="0,1,0,0" Padding="16,12">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button x:Name="reportBtn" Content="Open report" Style="{StaticResource Btn}" Margin="12,0,0,0" IsEnabled="False" Click="open_report"/>
          <Button x:Name="closeBtn" Content="Close" Style="{StaticResource Btn}" Margin="8,0,0,0" Click="close_or_cancel"/>
          <Button x:Name="runBtn" Content="▶  Run selected steps" Style="{StaticResource Primary}" Margin="8,0,0,0" Click="run_clicked"/>
        </StackPanel>
        <StackPanel VerticalAlignment="Center">
          <TextBlock x:Name="progressTxt" Text="Ready" Foreground="{StaticResource Muted}" FontSize="12" Margin="0,0,0,6"/>
          <ProgressBar x:Name="overallBar" Height="8" Maximum="1" Value="0" Foreground="#E39A1C"/>
        </StackPanel>
      </DockPanel>
    </Border>

    <Grid Margin="16,16,16,2">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="380"/>
        <ColumnDefinition Width="16"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <!-- left column -->
      <ScrollViewer VerticalScrollBarVisibility="Auto">
        <StackPanel>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="DATA FOLDER" Style="{StaticResource CardTitle}"/>
              <DockPanel>
                <Button DockPanel.Dock="Right" Content="Browse…" Style="{StaticResource Btn}" Margin="6,0,0,0" Click="browse_folder"/>
                <TextBox x:Name="folderBox" Style="{StaticResource Field}" IsReadOnly="True"/>
              </DockPanel>
              <StackPanel Orientation="Horizontal" Margin="0,9,0,0">
                <Ellipse x:Name="folderDot" Width="7" Height="7" Fill="#2FA565" Margin="0,0,7,0" VerticalAlignment="Center"/>
                <TextBlock x:Name="folderStatus" Text="" FontSize="12" Foreground="#2A7D4F" TextWrapping="Wrap" MaxWidth="320"/>
              </StackPanel>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel>
                <Button DockPanel.Dock="Right" x:Name="resetNameBtn" Content="Reset" Style="{StaticResource Link}" Click="reset_name"/>
                <TextBlock Text="FILE NAME TOKENS" Style="{StaticResource CardTitle}"/>
              </DockPanel>
              <TextBox x:Name="nameBox" Style="{StaticResource Field}" FontFamily="Consolas" FontSize="12" TextChanged="name_changed"
                       ToolTip="Taken from the model file name. Edit it here if the name doesn't follow the convention."/>
              <WrapPanel x:Name="tokenPanel" Margin="0,8,0,0"/>
              <Grid Margin="0,8,0,0">
                <Grid.ColumnDefinitions><ColumnDefinition Width="Auto"/><ColumnDefinition Width="*"/></Grid.ColumnDefinitions>
                <Grid.RowDefinitions><RowDefinition/><RowDefinition/><RowDefinition/></Grid.RowDefinitions>
                <TextBlock Text="Zone parameter" Foreground="{StaticResource Muted}" Margin="0,2,12,2" FontSize="12"/>
                <TextBlock x:Name="zoneParamTxt" Grid.Column="1" FontWeight="SemiBold" FontSize="12" Margin="0,2" TextWrapping="Wrap"/>
                <TextBlock Grid.Row="1" Text="Zone value" Foreground="{StaticResource Muted}" Margin="0,2,12,2" FontSize="12"/>
                <TextBlock x:Name="zoneValueTxt" Grid.Row="1" Grid.Column="1" FontWeight="SemiBold" FontSize="12" Margin="0,2" TextWrapping="Wrap"/>
                <TextBlock Grid.Row="2" Text="System / Sub" Foreground="{StaticResource Muted}" Margin="0,2,12,2" FontSize="12"/>
                <TextBlock x:Name="systemTxt" Grid.Row="2" Grid.Column="1" FontWeight="SemiBold" FontSize="12" Margin="0,2" TextWrapping="Wrap"/>
              </Grid>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel>
                <Button DockPanel.Dock="Right" Content="Refresh" Style="{StaticResource Link}" Click="refresh_rooms"/>
                <TextBlock Text="ROOMS FROM ARCHITECTURE" Style="{StaticResource CardTitle}"/>
              </DockPanel>
              <StackPanel x:Name="roomPanel"/>
              <DockPanel Margin="0,6,0,0">
                <TextBlock DockPanel.Dock="Right" Text="above ceilings / unbounded" Style="{StaticResource Hint}"/>
                <CheckBox x:Name="fallbackChk" Content="Floor-to-soffit fallback" Style="{StaticResource Toggle}" IsChecked="True"/>
              </DockPanel>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="OPTIONS" Style="{StaticResource CardTitle}"/>
              <DockPanel>
                <TextBlock DockPanel.Dock="Right" Text="elevation kept" Style="{StaticResource Hint}"/>
                <CheckBox x:Name="moveChk" Content="Move to nearest level" Style="{StaticResource Toggle}" IsChecked="True"/>
              </DockPanel>
              <DockPanel>
                <TextBlock DockPanel.Dock="Right" Text="only if in no shared file" Style="{StaticResource Hint}"/>
                <CheckBox x:Name="createChk" Content="Create new parameters" Style="{StaticResource Toggle}"
                          ToolTip="Step P: parameters found neither in the model nor in a shared parameter file are created with new GUIDs in 'SB4 Shared Parameters.txt' in the data folder. Leave off if the project has an official shared parameter file."/>
              </DockPanel>
              <DockPanel>
                <TextBlock DockPanel.Dock="Right" Text="see results, keep nothing" Style="{StaticResource Hint}"/>
                <CheckBox x:Name="previewChk" Content="Preview only (roll back)" Style="{StaticResource Toggle}"/>
              </DockPanel>
              <DockPanel>
                <TextBlock DockPanel.Dock="Right" Text="opens in Excel" Style="{StaticResource Hint}"/>
                <CheckBox x:Name="reportChk" Content="Save report after run" Style="{StaticResource Toggle}" IsChecked="True"/>
              </DockPanel>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>

      <!-- right column -->
      <Grid Grid.Column="2">
        <Grid.RowDefinitions>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="*"/>
          <RowDefinition Height="170"/>
        </Grid.RowDefinitions>
        <UniformGrid Columns="4" Margin="-5,0,-5,14">
          <Border Style="{StaticResource Card}" Margin="5,0"><StackPanel>
            <TextBlock x:Name="statElems" Text="–" FontSize="22" FontWeight="SemiBold"/>
            <TextBlock Text="Elements in scope" FontSize="11" Foreground="{StaticResource Muted}"/></StackPanel></Border>
          <Border Style="{StaticResource Card}" Margin="5,0"><StackPanel>
            <TextBlock x:Name="statTypes" Text="–" FontSize="22" FontWeight="SemiBold"/>
            <TextBlock Text="Types updated" FontSize="11" Foreground="{StaticResource Muted}"/></StackPanel></Border>
          <Border Style="{StaticResource Card}" Margin="5,0"><StackPanel>
            <TextBlock x:Name="statValues" Text="–" FontSize="22" FontWeight="SemiBold" Foreground="#2A7D4F"/>
            <TextBlock Text="Values written" FontSize="11" Foreground="{StaticResource Muted}"/></StackPanel></Border>
          <Border Style="{StaticResource Card}" Margin="5,0"><StackPanel>
            <TextBlock x:Name="statWarn" Text="–" FontSize="22" FontWeight="SemiBold" Foreground="#C47F0A"/>
            <TextBlock Text="Warnings" FontSize="11" Foreground="{StaticResource Muted}"/></StackPanel></Border>
        </UniformGrid>

        <Border Grid.Row="1" Style="{StaticResource Card}" Padding="10,8">
          <DockPanel>
            <DockPanel DockPanel.Dock="Top" Margin="6,4,6,6">
              <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
                <Button Content="Select all" Style="{StaticResource Link}" Click="select_all"/>
                <TextBlock Text="  ·  " Foreground="#C9D0D9"/>
                <Button Content="None" Style="{StaticResource Link}" Click="select_none"/>
              </StackPanel>
              <TextBlock Text="STEPS" Style="{StaticResource CardTitle}" Margin="0"/>
            </DockPanel>
            <ScrollViewer VerticalScrollBarVisibility="Auto">
              <StackPanel x:Name="stepsPanel"/>
            </ScrollViewer>
          </DockPanel>
        </Border>

        <Border Grid.Row="2" Background="#0F1720" CornerRadius="9" Margin="0,0,0,14">
          <TextBox x:Name="logBox" Background="Transparent" BorderThickness="0" Foreground="#B8C3D1"
                   FontFamily="Consolas" FontSize="11.5" Padding="12,10" IsReadOnly="True"
                   TextWrapping="Wrap" VerticalScrollBarVisibility="Auto"/>
        </Border>
      </Grid>
    </Grid>
  </DockPanel>
</Window>
'''

# =============================================================================
# BUTTON / WINDOW
# =============================================================================

import os
import time

from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System import Action
from System.Windows import Thickness, GridLength, GridUnitType, FontWeights, \
    VerticalAlignment, HorizontalAlignment, CornerRadius, TextTrimming
from System.Windows.Controls import Grid, ColumnDefinition, CheckBox, \
    TextBlock, ProgressBar, StackPanel, Border, DockPanel, Dock
from System.Windows.Media import BrushConverter, FontFamily
from System.Windows.Threading import Dispatcher, DispatcherPriority

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_DIR = os.path.normpath(os.path.join(HERE, "..", "..", ".."))

# the engine above, exposed as "eng" for the window code
import types as _types
eng = _types.ModuleType("sb4_engine")
for _k, _v in list(_ENGINE_NAMES.items()):
    setattr(eng, _k, _v)

doc = revit.doc
cfg = script.get_config()
DEFAULT_DATA = next((d for d in (os.path.join(HERE, "data"), os.path.join(EXT_DIR, "data"))
                     if os.path.isdir(d)), os.path.join(EXT_DIR, "data"))

_bc = BrushConverter()


def brush(hex_):
    return _bc.ConvertFromString(hex_)


GREEN, AMBER, RED, GREY, MUTED = "#2A7D4F", "#C47F0A", "#B3261E", "#9AA3B0", "#8A93A3"


def pump():
    """Let the window repaint and react to Cancel while Revit works."""
    Dispatcher.CurrentDispatcher.Invoke(DispatcherPriority.Background, Action(lambda: None))


class StepRow(object):
    def __init__(self, key, title, desc):
        self.key = key
        g = Grid()
        g.Margin = Thickness(4, 0, 4, 0)
        for w in (28, 44, 0, 180, 82):
            cd = ColumnDefinition()
            cd.Width = GridLength(1, GridUnitType.Star) if w == 0 else GridLength(w)
            g.ColumnDefinitions.Add(cd)
        self.chk = CheckBox()
        self.chk.IsChecked = True
        self.chk.VerticalAlignment = VerticalAlignment.Center
        num = TextBlock()
        num.Text = key
        num.FontFamily = FontFamily("Consolas")
        num.Foreground = brush(MUTED)
        num.VerticalAlignment = VerticalAlignment.Center
        sp = StackPanel()
        sp.VerticalAlignment = VerticalAlignment.Center
        t1 = TextBlock()
        t1.Text = title
        t2 = TextBlock()
        t2.Text = desc
        t2.FontSize = 11
        t2.Foreground = brush(MUTED)
        sp.Children.Add(t1)
        sp.Children.Add(t2)
        bp = StackPanel()
        bp.VerticalAlignment = VerticalAlignment.Center
        self.bar = ProgressBar()
        self.bar.Maximum = 1
        self.cnt = TextBlock()
        self.cnt.FontSize = 10.5
        self.cnt.Foreground = brush(MUTED)
        self.cnt.Margin = Thickness(0, 3, 0, 0)
        self.cnt.TextTrimming = TextTrimming.CharacterEllipsis
        bp.Children.Add(self.bar)
        bp.Children.Add(self.cnt)
        self.status = TextBlock()
        self.status.FontSize = 11
        self.status.FontWeight = FontWeights.SemiBold
        self.status.HorizontalAlignment = HorizontalAlignment.Right
        self.status.VerticalAlignment = VerticalAlignment.Center
        for i, c in enumerate((self.chk, num, sp, bp, self.status)):
            Grid.SetColumn(c, i)
            g.Children.Add(c)
        self.root = Border()
        self.root.BorderBrush = brush("#F0F2F5")
        self.root.BorderThickness = Thickness(0, 0, 0, 1)
        self.root.Padding = Thickness(2, 7, 2, 7)
        self.root.Child = g

    @property
    def selected(self):
        return bool(self.chk.IsChecked)

    def reset(self):
        self.bar.Value = 0
        self.bar.Foreground = brush("#2FA565")
        self.cnt.Text = ""
        self.cnt.ToolTip = None
        self.status.Text = "Queued" if self.selected else ""
        self.status.Foreground = brush(GREY)

    def update(self, done, total):
        if done < 0:
            self.bar.Value = 1
            self.bar.Foreground = brush("#D9534F")
            self.status.Text, self.status.Foreground = "Failed", brush(RED)
            return
        frac = float(done) / total if total else 1.0
        self.bar.Value = frac
        if done >= total and total == 1:
            self.status.Text, self.status.Foreground = "Done", brush(GREEN)
            self.bar.Foreground = brush("#2FA565")
        else:
            self.bar.Foreground = brush("#E39A1C")
            self.status.Text, self.status.Foreground = "Running", brush(AMBER)
            if total > 1:
                self.cnt.Text = "{:,} / {:,}".format(done, total)


class SB4Window(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, UI_XAML, literal_string=True)
        self.running = False
        self.cancel = False
        self.report_path = None
        self.data = None
        self.default_name = eng.model_name_from_path(doc.PathName, doc.Title)

        self.rows = []
        for key, title, desc in eng.STEPS:
            r = StepRow(key, title, desc)
            self.rows.append(r)
            self.stepsPanel.Children.Add(r.root)
        saved = cfg.get_option("steps", None)
        if saved:
            # steps added since the choice was saved start ticked
            known = cfg.get_option(
                "known_steps", "00,01,02,L,03,R,04,05,06,07,08,09,10,11").split(",")
            for r in self.rows:
                r.chk.IsChecked = r.key in saved.split(",") or r.key not in known
        for r in self.rows:
            r.reset()

        self.moveChk.IsChecked = cfg.get_option("move_levels", True)
        self.fallbackChk.IsChecked = cfg.get_option("room_fallback", True)
        self.reportChk.IsChecked = cfg.get_option("report", True)
        self.createChk.IsChecked = cfg.get_option("create_missing", False)

        self.load_data(cfg.get_option("data_folder", DEFAULT_DATA))
        self.nameBox.Text = self.default_name
        self.modelChip.Text = self.default_name or "(unsaved model)"
        self.refresh_rooms(None, None)

    # ---------------------------------------------------------------- data
    def load_data(self, folder):
        if not folder or not os.path.isdir(folder):
            folder = DEFAULT_DATA
        self.folderBox.Text = folder
        self.data = eng.Data(folder)
        if self.data.ok:
            msg = "All {} CSV files found and valid".format(self.data.files_found)
            if self.data.notes:
                msg += "  ·  {} note(s) in log".format(len(self.data.notes))
            self.folderStatus.Text = msg
            self.folderStatus.Foreground = brush(GREEN)
            self.folderDot.Fill = brush("#2FA565")
        else:
            self.folderStatus.Text = "; ".join(self.data.problems)
            self.folderStatus.Foreground = brush(RED)
            self.folderDot.Fill = brush("#D9534F")
        for n in self.data.notes:
            self.log("Data note: " + n, "warn")
        self.name_changed(None, None)

    def browse_folder(self, sender, args):
        f = forms.pick_folder(title="Folder with the SB4 CSV files")
        if f:
            self.load_data(f)
            cfg.data_folder = f
            script.save_config()

    # ---------------------------------------------------------------- tokens
    def tokens(self):
        return eng.Tokens(self.nameBox.Text.strip(), self.data)

    def name_changed(self, sender, args):
        if getattr(self, "data", None) is None or not hasattr(self, "tokenPanel"):
            return
        tk = self.tokens()
        self.tokenPanel.Children.Clear()
        for i, p in enumerate(tk.parts):
            b = Border()
            b.CornerRadius = CornerRadius(5)
            b.Padding = Thickness(6, 3, 6, 3)
            b.Margin = Thickness(0, 0, 5, 5)
            key = i in (0, 3, 6, 7)
            b.Background = brush("#DCECF5" if key else "#EEF2F6")
            t = TextBlock()
            t.FontFamily = FontFamily("Consolas")
            t.FontSize = 11
            t.Text = u"{} {}".format(i, p)
            t.Foreground = brush("#0F3D5E" if key else "#3B4455")
            if key:
                t.FontWeight = FontWeights.SemiBold
            b.Child = t
            self.tokenPanel.Children.Add(b)
        zp = tk.zone_parameter()
        self.zoneParamTxt.Text = zp or u"– ({} not in zone CSV)".format(tk.discipline)
        self.zoneValueTxt.Text = tk.zone_value("<Level>") if zp and zp != "N/A" else "N/A (all zones)"
        sy, sub = tk.system(), tk.subsystem()
        self.systemTxt.Text = u"{} / {}".format(sy or "–", sub or "–")
        self.serviceChip.Text = u"{} · {}".format(tk.discipline, sy or "?")
        if not tk.valid:
            self.zoneParamTxt.Text = "File name needs 8+ parts separated by '-'"
            self.zoneParamTxt.Foreground = brush(RED)
        else:
            self.zoneParamTxt.Foreground = brush("#1D2430")

    def reset_name(self, sender, args):
        self.nameBox.Text = self.default_name

    # ---------------------------------------------------------------- rooms
    def refresh_rooms(self, sender, args):
        self.roomPanel.Children.Clear()
        self.room_rows = []
        try:
            sources = eng.find_room_sources(doc)
        except Exception as e:
            sources = []
            self.log("Could not read links: {}".format(e), "err")
        if not sources:
            t = TextBlock()
            t.Text = "No rooms in this model or its loaded links"
            t.Foreground = brush(RED)
            t.FontSize = 12
            self.roomPanel.Children.Add(t)
        for src in sources:
            label, ldoc, tf, n, default = src
            dp = DockPanel()
            dp.Margin = Thickness(0, 3, 0, 3)
            hint = TextBlock()
            hint.Text = "{:,} rooms".format(n) if ldoc is not None else "not loaded"
            hint.FontSize = 11
            hint.Foreground = brush(MUTED)
            DockPanel.SetDock(hint, Dock.Right)
            cb = CheckBox()
            cb.Content = label
            cb.IsChecked = default
            cb.IsEnabled = ldoc is not None and n > 0
            cb.VerticalAlignment = VerticalAlignment.Center
            dp.Children.Add(hint)
            dp.Children.Add(cb)
            self.roomPanel.Children.Add(dp)
            self.room_rows.append((cb, src))

    # ---------------------------------------------------------------- steps
    def select_all(self, sender, args):
        for r in self.rows:
            r.chk.IsChecked = True
            r.reset()

    def select_none(self, sender, args):
        for r in self.rows:
            r.chk.IsChecked = False
            r.reset()

    # ---------------------------------------------------------------- log
    def log(self, msg, kind=""):
        mark = {"ok": u"✓ ", "warn": u"! ", "err": u"✗ "}.get(kind, u"  ")
        self.logBox.AppendText(u"[{}] {}{}\n".format(time.strftime("%H:%M:%S"), mark, msg))
        self.logBox.ScrollToEnd()
        pump()

    # ---------------------------------------------------------------- run
    def close_or_cancel(self, sender, args):
        if self.running:
            self.cancel = True
            self.progressTxt.Text = "Cancelling…"
        else:
            self.Close()

    def open_report(self, sender, args):
        if self.report_path and os.path.isfile(self.report_path):
            os.startfile(self.report_path)

    def run_clicked(self, sender, args):
        if self.running:
            return
        if doc.IsFamilyDocument:
            forms.alert("Open a project model, not a family.")
            return
        if not self.data.ok:
            forms.alert("Fix the data folder first:\n\n" + "\n".join(self.data.problems))
            return
        steps = [r.key for r in self.rows if r.selected]
        if not steps:
            forms.alert("Select at least one step.")
            return
        tk = self.tokens()
        if not tk.valid and not forms.alert(
                "The file name '{}' has fewer than 8 parts, so zone, system and "
                "service values can't be worked out.\n\nRun anyway?".format(tk.name),
                yes=True, no=True):
            return

        preview = bool(self.previewChk.IsChecked)
        sources = [src for cb, src in self.room_rows if cb.IsChecked]
        cfg.steps = ",".join(steps)
        cfg.known_steps = ",".join(r.key for r in self.rows)
        cfg.create_missing = bool(self.createChk.IsChecked)
        cfg.move_levels = bool(self.moveChk.IsChecked)
        cfg.room_fallback = bool(self.fallbackChk.IsChecked)
        cfg.report = bool(self.reportChk.IsChecked)
        script.save_config()

        self.running, self.cancel = True, False
        self.runBtn.IsEnabled = False
        self.closeBtn.Content = "Cancel"
        for r in self.rows:
            r.reset()
        by_key = dict((r.key, r) for r in self.rows)
        order = [k for k, _t, _d in eng.STEPS if k in steps]
        state = {"last": 0.0}

        runner = eng.Runner(
            doc, self.data, tk, steps, room_sources=sources,
            room_fallback=bool(self.fallbackChk.IsChecked),
            move_levels=bool(self.moveChk.IsChecked), preview=preview,
            create_missing=bool(self.createChk.IsChecked),
            log=self.log, is_cancelled=lambda: self.cancel)

        def progress(key, done, total):
            row = by_key.get(key)
            if row is None:
                return
            row.update(done, total)
            if done == 1 and total == 1 and key in runner.step_results:
                row.cnt.Text = runner.step_results[key]
                row.cnt.ToolTip = runner.step_results[key]
            i = order.index(key)
            frac = (float(max(done, 0)) / total) if total else 1.0
            self.overallBar.Value = (i + frac) / len(order)
            self.progressTxt.Text = u"Step {} of {} · {}".format(
                i + 1, len(order), dict((k, t) for k, t, _d in eng.STEPS)[key])
            if hasattr(runner, "all"):
                self.statElems.Text = "{:,}".format(len(runner.all))
            self.statValues.Text = "{:,}".format(runner.values)
            self.statWarn.Text = "{:,}".format(runner.warnings)
            self.statTypes.Text = "{:,}".format(len(runner.types_touched))
            now = time.time()
            if now - state["last"] > 0.12 or done == total:
                state["last"] = now
                pump()

        runner._progress = progress
        self.log(u"Starting {} step(s){}".format(len(order), " (preview)" if preview else ""))
        try:
            finished = runner.run()
        except Exception as e:
            finished = False
            self.log(u"Run stopped: {}".format(e), "err")
        self.overallBar.Value = 1 if finished else self.overallBar.Value
        self.progressTxt.Text = ("Preview finished - nothing kept" if preview else
                                 "Finished - one undo (Ctrl+Z) reverses everything") \
            if finished else "Stopped"
        if self.reportChk.IsChecked and finished:
            try:
                self.report_path = runner.write_report()
                self.reportBtn.IsEnabled = True
                self.log(u"Report saved: " + self.report_path, "ok")
            except Exception as e:
                self.log(u"Could not save report: {}".format(e), "err")
        self.running = False
        self.runBtn.IsEnabled = True
        self.closeBtn.Content = "Close"


SB4Window().show_dialog()
