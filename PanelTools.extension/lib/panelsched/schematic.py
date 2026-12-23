# -*- coding: utf-8 -*-
"""Schematics - Revit boards -> summary sheet (Excel) + single-line
schematic (DXF for AutoCAD).

Select the boards in Revit (panels in a view, panel schedules in the
Project Browser, or an open panel schedule) and run - or 'Draw from my
Excel': the boards and their ways straight from your Excel (the summary
sheet layout below: a board row with its ways under it; or one table per
board with BOARD NAME / FED FROM / INCOMER above it - see 'Your Excel ->
boards'), no panel schedule needed. For every board:

* rows in summary-schematics-<date>.xlsx - all boards on one sheet
  (Sheet1), columns
  Equipment/ Feeder Reference | Pole | A | Cable Size | ECC SIZE | TCL | MDL |
  Fed from/ Type of Outgoing | Location | Fault Duty | SPD Type |
  Busbar Detail | Breaker type | MFM | Starter | ELS
  - per board first the board itself (incomer, totals, fed from, busbar;
  bold, shaded), then one row per way in schedule order (spares and spaces
  too), then the next board;
* <board> - schematic.dxf (and schematics-<date>.dxf with all boards
  stacked): busbar with one outgoing per way - MCCB with rating / poles
  (in the middle between the busbar and the dashed outline),
  above it the MFM, the starter box (VFD / DOL / STAR-DELTA / SOFT
  STARTER) and the ELS box (ELS1 / ELS2 / ELS3 / ELS) as the outgoing
  criteria give them (way_criteria), cable (left) and ECC (right) text along
  the line (centred between the dashed outline and the load symbol), isolator or DB symbol, load name and TCL at the top (the
  schedule's name column = the circuit's Load Name - never the circuit
  number column), spares
  and spaces with an arrow; below the middle of the busbar the incomer
  (MFM, MCCB
  rating / poles / kA, R Y B lamps - or your incomer group block -, FED
  FROM ...), the SPD (Type 2), busbar text, board box (TCL / MDL / FOS /
  LOC), earth bar and the dashed board outline (with your blocks: the
  outline as far across your incomer group and the earth bar on its
  corner as in your drawing; texts your SPD block writes itself are not
  written again).

Symbols: built-in blocks (BLOCKS below), or YOUR blocks - 'Choose my CAD
blocks file (DXF)': your schematic / blocks drawing saved as DXF (AutoCAD:
SAVEAS -> AutoCAD 2018 DXF; Revit can not read a DWG). Its blocks are matched
to the symbols by name (MCCB, ISOLATOR, DB, MFM, SPD, LAMP, EARTH ...) and
by how your drawing uses them (TCL above the load symbol, MCCB next to the
breakers, FED FROM under the incomer); a block holding several symbols
(MFM + MCCB + lamps) is only used as the incomer group. Any match can be
changed, and the DXF is then a copy of your file with the schematic below
your drawing: your blocks (their attributes filled where the tag fits:
RATING, POLES, TYPE, KA, NAME, TCL, CABLE, ECC, SPD ...), and drawn like
your drawing: its busbar (line, polyline with its width, outlined or
filled bar - or the 'Busbar width' you set), feeder lines, board outline
and texts on the same layers with the same colour / linetype / lineweight,
its font,
text heights and cable / ECC wording ('1 x 4C x 25 SQ.MM CU/XLPE ...', fire
rated wording on emergency boards only), its SPD MCB and earth bar labels.
The scale comes from its text height / block sizes. Your file is not
changed.

Values are read from what the panel schedule shows (columns found by their
headings: BREAKER RATING, SP/TP, NO OF RUNS / NO. CABLES, CORES, SIZE,
ECC SIZE, FAULT DUTY, TCL (KW), TCL (KVA) ...; labels BUSBAR RATING,
FAULT RATING, SPD TYPE, TOTAL CONNECTED LOAD, DEMAND FACTOR, MAXIMUM DEMAND
LOAD), with the circuit / panel data as fallback: a cable size, runs,
cores or ECC size the schedule does not show (empty cell, or the template
has no such column) is read from the circuit's own parameter
(JAC_EL_LS_PhaseCableSize, _NoOfRuns, _NoOfCores, _ECCCableSize - what
Cable Data fills); a breaker rating shown below 2 A (e.g. 1) or not shown
from JAC_EL_LS_BreakerRating, else the circuit's Rating ('1 x 40A' reads
40). The output window says per board which ways still have no cable /
ECC size and why. Nothing in the model is changed.

MDL = TCL x demand factor, for the board and for every way. The demand
factor: the 'Demand factor' setting when it is set (one number for all
boards, or by the start of the board name: SMDB=0.6; DB=0.8), else what the
schedule shows next to DEMAND FACTOR / DF (past ':' or unit cells; 0.8 or
80 %), else MDL / TCL as the schedule shows them (MAXIMUM DEMAND LOAD, MDL,
Total Est. Demand / TOTAL CONNECTED LOAD, TCL, Total Conn. Load - VA / W
converted), else a demand factor or MDL parameter of the board (e.g.
JAC_EL_DemandFactor, JAC_EL_MDL_kVA), else Revit's own Total Demand Factor /
Total Estimated Demand. When none gives one, MDL = TCL and the output
window says so. The output window shows for each board where it came
from.
"""
import io
import math
import os
import re
import traceback
import zipfile

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import PanelScheduleView
from pyrevit import forms, revit, script

from panelsched.jrform import JRForm      # JR Tools window (stand-alone: inlined)

VERSION = u"2026-12-23 v40 (more than one Excel at a time; USMDB feeders to one UPS box; tick boards by type)"
TITLE = u"Schematics"

doc = revit.doc
output = script.get_output()

# ---- settings (text conventions of the summary sheet / schematic) -----------
FREQUENCY = u"60Hz"
FAULT_TIME = u"For 1 Sec"
PHASE_CABLE = u"Cu/XLPE/LSZH"          # 1 x 4c,25 mm2 Cu/XLPE/LSZH
ECC_CABLE = u"Cu/LSZH, ECC"            # 1c,25 mm2 Cu/LSZH, ECC
BREAKER_TYPE = u"MCCB"
BUSBAR_MATERIAL = u"CU BUSBAR"
# ---- outgoing criteria: MFM / Starter / ELS ---------------------------------
# A load's tags are the letter groups of its name (FAHU-01 -> FAHU,
# SEF-B1-02 -> SEF, B); a tag must match exactly (CSEF is not SEF).
MIN_RATING = 2.0                       # a breaker rating below (e.g. 1 A)
                                       # is not believed: the circuit's
MFM_ABOVE_KW = 10.0                    # MFM = YES when TCL > 10 kW
DOL_UP_TO_KW = 3.7                     # motors up to 3.7 kW DOL, above STAR-DELTA
VFD_TAGS = (u"FAHU", u"AHU", u"MAHU", u"CHWP", u"KEU", u"SPF", u"HWP")
FAN_TAGS = (u"SEF", u"SMF", u"CSEF", u"LWPF", u"GEAF", u"BEAF", u"DPEF",
            u"FPEF", u"CMAF", u"GMAF", u"EF", u"TEF", u"KEF", u"FAF")
MOTOR_WORDS = (u"FAN", u"FANS", u"PUMP", u"PUMPS", u"MOTOR", u"BLOWER")
ELS1_TAGS = (u"FAHU", u"AHU", u"MAHU", u"KEU", u"CRAC", u"ACCU", u"SMF",
             u"CMAF", u"GMAF")         # HVAC
ELS3_TAGS = (u"CHWP",)
FIRE_FAN_TAGS = (u"LWPF", u"SPF", u"CSEF", u"GEAF", u"BEAF", u"SEF", u"DPEF",
                 u"FPEF")              # ELS
LIFT_WORDS = (u"LIFT", u"LIFTS", u"ELEVATOR", u"ELEVATORS", u"ELEV")  # ELS2
# HVAC / MECH loads: no MFM on the way (one MFM at the MCC panel incomer)
MECH_WORDS = (u"HVAC", u"MECH", u"FCU", u"VRF", u"VRV", u"CHILLER", u"CRAC",
              u"ACCU", u"COMPRESSOR")
# boards whose ways get no MFM - one MFM at the incomer: MCC panels (MCC in
# the name) and kitchen SMDBs (KITCHEN in the name or location, an SMDB
# named ...-K2, or most of its loads kitchen equipment)
KITCHEN_WORDS = (u"KITCHEN", u"OVEN", u"STEAMER", u"FRYER", u"GRIDDLE",
                 u"MIXER", u"WASHER", u"COFFEE", u"KETTLE", u"BRATT",
                 u"SALAMANDER", u"TOASTER", u"WARMER", u"PROOFER", u"DOUGH",
                 u"INDUCTION", u"COOKER", u"HOB", u"REFRIGERAT", u"FREEZER",
                 u"SLICER", u"CUTTER", u"BAIN", u"ICE", u"HOOD", u"BLENDER",
                 u"DISHWASH", u"RANGE", u"GRILL", u"BOILING", u"PASTA")
DRAWING_LOAD_UNIT = u"kVA"             # TCL / MDL on the schematic: kVA or kW
                                       # (the dialog switch sets it)
SPD_DEFAULT = u"Type 2"                # when the schedule says e.g. REFER TO SLD
# block names in the DXF - give them the names of your own CAD blocks and a
# paste / insert into your drawing uses your blocks (same insertion points)
BLOCKS = {u"breaker": u"JR_SCH_MCCB",       # MCCB on the busbar, upwards
          u"isolator": u"JR_SCH_ISOLATOR",  # load end: isolator
          u"db": u"JR_SCH_DB",              # load end: distribution board
          u"mfm": u"JR_SCH_MFM",            # CT on the line + meter box
          u"spd": u"JR_SCH_SPD",            # surge protection + earth
          u"lamps": u"JR_SCH_LAMPS",        # R / Y / B indicator lamps
          u"earth": u"JR_SCH_EARTH"}        # earth bar
SQ = u"mm\u00b2"

HEADINGS = [u"Equipment/ Feeder Reference", u"Pole", u"A", u"Cable Size",
            u"ECC SIZE", u"TCL", u"MDL", u"Fed from/ Type of Outgoing",
            u"Location", u"Fault Duty", u"SPD Type", u"Busbar Detail",
            u"Breaker type", u"MFM", u"Starter", u"ELS"]
WIDTHS = [32, 7, 7, 30, 25, 9, 9, 24, 14, 9, 10, 38, 12, 7, 8, 6]
NUMBER_COLUMNS = (2, 5, 6, 9)          # A, TCL, MDL, Fault Duty (0-based)

try:
    basestring_types = (basestring,)       # IronPython 2.7
except NameError:
    basestring_types = (str,)


def bind():
    global doc, output
    doc = revit.doc
    output = script.get_output()


# =============================================================================
# Small helpers
# =============================================================================
def norm(text):
    return re.sub(r"[^a-z0-9]", u"", (text or u"").lower())


def id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def num(text):
    """First number in a text: '100 A' -> 100.0, '25.00 mm' -> 25.0,
    '0,50' -> 0.5, '-' / '' -> None."""
    found = re.search(r"-?[0-9]+(?:[.,][0-9]+)?", u"{}".format(text or u""))
    if not found:
        return None
    try:
        return float(found.group(0).replace(u",", u"."))
    except ValueError:
        return None


def fmt(value, decimals=2):
    """25.0 -> '25', 2.5 -> '2.5', 46.8266 -> '46.83', None -> ''"""
    if value is None:
        return u""
    text = (u"%." + u"%d" % decimals + u"f") % round(value, decimals)
    if u"." in text:
        text = text.rstrip(u"0").rstrip(u".")
    return u"0" if text in (u"-0", u"") else text


def fixed(value, decimals=2):
    """46.8 -> '46.80' (the schematic shows two decimals)"""
    if value is None:
        return u""
    return (u"%." + u"%d" % decimals + u"f") % round(value, decimals)


def element_name(element):
    if element is None:
        return u""
    try:
        name = element.Name
        if isinstance(name, basestring_types):
            return name
    except Exception:
        pass
    try:
        name = DB.Element.Name.GetValue(element)
        if isinstance(name, basestring_types):
            return name
    except Exception:
        pass
    return u""


def panel_name(panel):
    try:
        param = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
        if param is not None and param.AsString():
            return param.AsString()
    except Exception:
        pass
    return element_name(panel)


def param_text(param):
    if param is None or not param.HasValue:
        return u""
    try:
        if param.StorageType == DB.StorageType.String:
            return (param.AsString() or u"").strip()
        text = param.AsValueString()
        if text is not None:
            return text.strip()
        if param.StorageType == DB.StorageType.Integer:
            return u"{}".format(param.AsInteger())
        if param.StorageType == DB.StorageType.Double:
            return fmt(param.AsDouble())
    except Exception:
        pass
    return u""


def find_param(element, words, avoid=()):
    """Text of the first parameter whose name has every word (letters /
    digits only, any case) and none of avoid, with a value."""
    if element is None:
        return u""
    keys = [norm(w) for w in words]
    bad = [norm(w) for w in avoid]
    try:
        params = list(element.Parameters)
    except Exception:
        return u""
    params.sort(key=lambda p: len(p.Definition.Name or u""))
    for param in params:
        try:
            name = norm(param.Definition.Name)
        except Exception:
            continue
        if all(k in name for k in keys) and not any(b in name for b in bad):
            text = param_text(param)
            if text:
                return text
    return u""


def to_unit(value, unit_name):
    """Revit internal value -> unit (UnitTypeId name, e.g. KilovoltAmperes)"""
    if value is None:
        return None
    try:
        return DB.UnitUtils.ConvertFromInternalUnits(
            value, getattr(DB.UnitTypeId, unit_name))
    except Exception:
        return None


# =============================================================================
# Reading the panel schedule as shown
# =============================================================================
SECTION_NAMES = (u"Header", u"Body", u"Summary", u"Footer")


def section_type(name):
    return getattr(DB.SectionType, name)


def rows(section):
    return range(section.FirstRowNumber, section.LastRowNumber + 1)


def cols(section):
    return range(section.FirstColumnNumber, section.LastColumnNumber + 1)


def merged_area(section, r, c):
    try:
        m = section.GetMergedCell(r, c)
        return m.Top, m.Left, m.Bottom, m.Right
    except Exception:
        return r, c, r, c


def is_child(section, r, c):
    top, left, _, _ = merged_area(section, r, c)
    return top != r or left != c


def cell_type(section, r, c):
    try:
        return u"{}".format(section.GetCellType(r, c))
    except Exception:
        return u""


def template_text(section, r, c):
    if cell_type(section, r, c) == u"Text":
        try:
            return section.GetCellText(r, c) or u""
        except Exception:
            pass
    return u""


def shown(view, name, r, c):
    """What the schedule shows in a cell (parameter values too)."""
    try:
        return (view.GetCellText(section_type(name), r, c) or u"").strip()
    except Exception:
        return u""


def row_kind(section, r):
    """'heading' (text only), 'value' (has parameter cells) or 'empty'"""
    has_text = has_param = False
    for c in cols(section):
        if is_child(section, r, c):
            continue
        kind = cell_type(section, r, c)
        if kind == u"Text":
            has_text = has_text or bool(template_text(section, r, c).strip())
        elif kind and kind not in (u"Empty", u"Invalid"):
            has_param = True
    return u"value" if has_param else (u"heading" if has_text else u"empty")


def title_like(section, r):
    """A row with one wide text (OUTGOING, a title)."""
    width = section.LastColumnNumber - section.FirstColumnNumber + 1
    filled = widest = 0
    for c in cols(section):
        if is_child(section, r, c) or not template_text(section, r, c):
            continue
        _, left, _, right = merged_area(section, r, c)
        filled += 1
        widest = max(widest, right - left + 1)
    return 0 < filled <= 2 and widest * 3 >= width and width >= 3


def x_ranges(section):
    edges, x = {}, 0.0
    for c in cols(section):
        width = section.GetColumnWidth(c)
        edges[c] = (x, x + width)
        x += width
    return edges


def column_keys(data):
    """body column -> joined heading key (group heading + sub heading),
    from the Header rows right above the circuit rows (up to OUTGOING or
    the INCOMING values) and text-only Body rows."""
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return {}
    found = []
    header = data.GetSectionData(DB.SectionType.Header)
    if header is not None and header.NumberOfRows:
        for r in reversed(list(rows(header))):
            kind = row_kind(header, r)
            if kind == u"empty":
                continue
            if kind != u"heading" or title_like(header, r):
                break
            found.insert(0, (u"Header", header, r))
    for r in rows(body):
        kind = row_kind(body, r)
        if kind == u"value":                     # the circuits start: rows
            break                                # below are totals / notes
        if kind == u"heading" and not title_like(body, r):
            found.append((u"Body", body, r))
    body_x = x_ranges(body)
    out = {}
    for name, section, r in found:
        ranges = x_ranges(section)
        for c in cols(section):
            if is_child(section, r, c):
                continue
            key = norm(template_text(section, r, c))
            if not key:
                continue
            _, left, _, right = merged_area(section, r, c)
            if name == u"Body":
                targets = range(left, right + 1)
            else:
                x0, x1 = ranges[left][0], ranges[right][1]
                targets = [bc for bc, (b0, b1) in body_x.items()
                           if x0 < (b0 + b1) / 2.0 < x1]
            for bc in targets:
                parts = out.setdefault(bc, [])
                if key not in parts:
                    parts.append(key)
    return dict((c, u"|".join(parts)) for c, parts in out.items())


# role -> test(last, joined): last = the column's own (lowest) heading key,
# joined = all its headings (group heading + sub heading, e.g. ecc|sizemm2).
# Checked in this order for every column; the first column of a role wins.
ROLES = [
    (u"ecc", lambda last, joined: u"ecc" in joined),
    (u"runs", lambda last, joined: u"runs" in joined or
     u"nocable" in joined or u"noofcable" in joined),
    # '2/3/4 Core (mm2)' / '2/4 1C (mm2)' under CABLE SIZE: sizes, not the
    # number of cores
    (u"size", lambda last, joined: u"core" in last and u"mm" in last),
    (u"size1c", lambda last, joined: re.search(r"(^|\d)[1i]?c(mm|$)", last)
     is not None and u"mm" in last),
    (u"cores", lambda last, joined: u"core" in joined),
    (u"cabletype", lambda last, joined: u"cabletype" in joined or
     u"type" in last and u"cable" in joined),
    (u"fault", lambda last, joined: u"fault" in joined),
    (u"elcb", lambda last, joined: u"elcb" in joined or u"rcd" in joined),
    (u"els", lambda last, joined: last.startswith(u"els")),
    (u"remarks", lambda last, joined: u"remark" in last or
     u"comment" in last),
    (u"poles", lambda last, joined: u"sptp" in last or u"pole" in last or
     last in (u"sp", u"tp", u"spdptp", u"phase", u"phases")),
    (u"rating", lambda last, joined: u"rating" in last or u"trip" in last or
     last.startswith(u"breaker") and u"type" not in last),
    (u"kva", lambda last, joined: u"kva" in last),
    (u"kw", lambda last, joined: u"kw" in last and (
        u"tcl" in last or u"total" in last or u"load" in last or
        last == u"kw")),
    (u"number", lambda last, joined: re.match(
        r"^(circuit|ckt|cct|way)(no|nos|number|num)?$|^(sno|slno|no)$",
        last) is not None),
    (u"load", lambda last, joined: u"circuit" in joined or
     u"feeder" in joined or u"loadname" in joined or
     u"description" in joined or u"equipment" in joined),
    (u"size", lambda last, joined: u"size" in joined or u"wire" in joined),
]


# the parameter a body column shows -> its role (wins over the heading)
PARAM_ROLES = [(u"ecc", (u"ecc",)),
               (u"runs", (u"noofruns", u"numberofruns", u"runs", u"noofsets")),
               (u"cores", (u"noofcores", u"numberofcores")),
               (u"size", (u"phasecablesize", u"phasesize", u"cablesize")),
               (u"cabletype", (u"cabletype",)),
               (u"rating", (u"breakerrating",))]


def column_params(data):
    """body column -> role, by the parameter its circuit cells show
    (JAC_EL_LS_PhaseCableSize ...)"""
    out = {}
    try:
        body = data.GetSectionData(DB.SectionType.Body)
    except Exception:
        return out
    if body is None or body.NumberOfRows == 0:
        return out
    for c in cols(body):
        for r in list(rows(body))[:60]:
            try:
                pid = body.GetCellParamId(r, c)
            except Exception:
                break
            if pid is None or pid == DB.ElementId.InvalidElementId or \
                    id_value(pid) <= 0:
                continue
            try:
                name = norm(doc.GetElement(pid).Name)
            except Exception:
                name = u""
            for role, words in PARAM_ROLES:
                if any(w in name for w in words) and (
                        role == u"ecc" or u"ecc" not in name):
                    out[c] = role
                    break
            break
    return out


def column_roles(data):
    """[{role: body column}] - one dict per side (two when the schedule has
    the circuits in two columns: odd left, even right, same headings).
    A column showing a cable parameter (JAC_EL_LS_...) gets that role
    whatever its heading says."""
    sides, keys = _heading_roles(data)
    by_param = column_params(data)
    if by_param:
        split = None
        if len(sides) == 2:
            split = (min(keys) + max(keys) + 1) / 2.0 if keys else None
        for c, role in sorted(by_param.items()):
            side = sides[1] if split is not None and c >= split else sides[0]
            for other in [k for k, v in side.items() if v == c]:
                del side[other]                  # heading guess was wrong
            if role not in side or side[role] not in by_param:
                side[role] = c
    for side in sides:                           # single-core size column
        if u"size1c" in side:
            if u"size" not in side:
                side[u"size"] = side[u"size1c"]
            del side[u"size1c"]
    return sides, keys


def _heading_roles(data):
    """column_roles by the headings only"""
    keys = column_keys(data)
    by_role = {}
    for c in sorted(keys):
        joined = keys[c]
        last = joined.split(u"|")[-1]
        for role, test in ROLES:
            if test(last, joined):
                by_role.setdefault(role, []).append(c)
                break
    loads = by_role.get(u"load", [])
    twin = [c for c in loads[1:] if keys[c] == keys[loads[0]]]
    if twin:
        split = (min(keys) + max(keys) + 1) / 2.0    # left half | right half
        sides = [{}, {}]
        for role, columns in by_role.items():
            for c in columns:
                sides[1 if c >= split else 0].setdefault(role, c)
        return sides, keys
    return [dict((role, columns[0]) for role, columns in by_role.items())], keys


def label_value(view, data, words, names=(u"Header", u"Summary", u"Footer"),
                avoid=()):
    """Text shown right of a label cell (BUSBAR RATING -> '400 A')."""
    keys = [norm(w) for w in words]
    bad = [norm(w) for w in avoid]
    for name in names:
        section = data.GetSectionData(section_type(name))
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                key = norm(shown(view, name, r, c))
                if not key or not all(k in key for k in keys) or \
                        any(b in key for b in bad):
                    continue
                right = merged_area(section, r, c)[3]
                for cc in range(right + 1, section.LastColumnNumber + 1):
                    if is_child(section, r, cc):
                        continue
                    text = shown(view, name, r, cc)
                    if text:
                        return text
    return u""


def header_texts(view, data):
    section = data.GetSectionData(DB.SectionType.Header)
    out = []
    if section is None or section.NumberOfRows == 0:
        return out
    for r in rows(section):
        for c in cols(section):
            if not is_child(section, r, c):
                text = shown(view, u"Header", r, c)
                if text:
                    out.append(text)
    return out


# ---- board totals: TCL / demand factor / MDL ---------------------------------
# A label cell (letters / digits only, lower case) means the key when it has
# every word of a pattern and none of its avoid words; first pattern wins.
TOTAL_LABELS = (
    (u"df", (u"demandfactor",), (u"overall", u"diversity")),
    (u"df", (u"df",), ()),
    (u"mdl", (u"maximumdemand",), (u"current", u"diversi")),
    (u"mdl", (u"maxdemand",), (u"current", u"diversi")),
    (u"mdl", (u"totalestdemand",), (u"current",)),      # Revit's wording
    (u"mdl", (u"totalestimateddemand",), (u"current",)),
    (u"mdl", (u"mdl",), (u"current", u"shallinclude")),
    (u"tcl", (u"totalconn",), (u"current",)),           # Total Conn. Load
    (u"tcl", (u"tcl",), (u"current", u"shallinclude")),
    # 'TOTAL (kVA)' / 'TOTAL (kW)' headings with the value below them -
    # TCL, or MDL when the group heading above says DEMAND / MDL
    (u"tcl", (u"totalkva",), (u"current", u"phase", u"ph")),
    (u"tcl", (u"totalkw",), (u"current", u"phase", u"ph")))
UNIT_WORDS = (u"kva", u"kw", u"va", u"w", u"a", u"kvar", u"pf")
VALUE_RX = re.compile(r"^\s*-?[0-9]+(?:[.,][0-9]+)*\s*(?:%|k?va|k?w|kvar|a|"
                      r"amps?|watts?)?\s*$", re.I)


def total_key(text):
    key = norm(text)
    if not key:
        return None, 0
    for rank, (name, words, avoid) in enumerate(TOTAL_LABELS):
        if words == (u"df",):
            if key == u"df":
                return name, rank
            continue
        if all(w in key for w in words) and not any(a in key for a in avoid):
            return name, rank
    return None, 0


def value_right(view, name, section, r, c, row=None):
    """number shown right of a label cell, past ':' / unit cells; None when
    the next thing on the row is another text (a heading row).
    row: look in that row instead (right of the label's columns) - for
    schedules whose values sit a row below / above their labels."""
    if row is None:
        label = shown(view, name, r, c)
        inside = re.search(r"[:=]\s*(-?[0-9]+(?:[.,][0-9]+)?\s*%?)\s*"
                           r"[a-zA-Z]*\s*$", label)
        if inside:
            return label[inside.start(1):]
    right = merged_area(section, r, c)[3]
    if row is not None:
        if row < section.FirstRowNumber or row > section.LastRowNumber:
            return None
        r = row
    for cc in range(right + 1, section.LastColumnNumber + 1):
        if is_child(section, r, cc):
            continue
        text = shown(view, name, r, cc)
        if not text or re.match(r"^[\s:=.\-\u2013]*$", text):
            continue
        if VALUE_RX.match(text):
            if re.search(r"[a-zA-Z%]", text):
                return text
            # the unit in its own cell further right ('90.70 | kW')
            for cu in range(cc + 1, section.LastColumnNumber + 1):
                if is_child(section, r, cu):
                    continue
                unit = shown(view, name, r, cu)
                if not unit or re.match(r"^[\s:=.\-\u2013]*$", unit):
                    continue
                if norm(unit) in UNIT_WORDS:
                    return u"{} {}".format(text.strip(), unit.strip())
                break
            return text
        if norm(text) in UNIT_WORDS or text.strip() == u"%":
            continue
        return None
    return None


def value_below(view, name, section, r, c):
    """number shown under a heading cell ('TOTAL (kVA)' over '36.60');
    None when the next thing below is another text"""
    top, left, bottom, right = merged_area(section, r, c)
    for rr in range(bottom + 1, min(bottom + 4, section.LastRowNumber + 1)):
        for cc in range(left, right + 1):
            if is_child(section, rr, cc):
                continue
            text = shown(view, name, rr, cc)
            if not text or re.match(r"^[\s:=.\-\u2013]*$", text):
                continue
            return text if VALUE_RX.match(text) else None
    return None


def group_heading(view, name, section, r, c):
    """the headings above a cell (a group heading like CONNECTED LOAD /
    MAXIMUM DEMAND LOAD over 'TOTAL (kVA)'), normalised"""
    out = []
    for rr in range(r - 1, max(-1, r - 4, section.FirstRowNumber - 1), -1):
        top, left, _, _ = merged_area(section, rr, c)
        out.append(norm(shown(view, name, top, left)))
    return u"|".join(out)


def load_num(text):
    """num() for loads: '395,060 VA' -> 395060 (thousands commas)"""
    text = u"{}".format(text or u"")
    if re.search(r"[0-9],[0-9]{3}(?![0-9])", text) and not re.search(
            r"[0-9],(?:[0-9]{1,2}|[0-9]{4,})(?![0-9])", text):
        text = text.replace(u",", u"")
    return num(text)


def kilo(value, text, label):
    """a load as the schedule shows it -> kVA / kW ('12340 VA' -> 12.34)"""
    for t in (text, label):
        low = (t or u"").lower()
        if re.search(r"\bk(va|w)\b", low):
            return value
        if re.search(r"\b(va|w|watts?)\b", low) or u"(w)" in low:
            return value / 1000.0
    return value


def load_unit(text, label):
    """'kw' / 'kva' as the schedule says it ('90.7 kW', 'TCL (KW)',
    '12340 VA'); None when it says neither"""
    for t in (text, label):
        low = (t or u"").lower()
        if re.search(r"(\b|[0-9])k?va\b", low):
            return u"kva"
        if re.search(r"(\b|[0-9])k?w\b|\bwatts?\b", low):
            return u"kw"
    return None


def factor(value, text=u""):
    """0.8 / 80 / '80 %' -> 0.8; None when not a usable demand factor"""
    if value is None:
        return None
    if u"%" in (text or u"") or 1.5 < value <= 100:
        value = value / 100.0
    return value if 0 < value <= 1.0001 else None


def schedule_totals(view, data):
    """{'tcl' / 'mdl': (kilo value, label, 'kw' / 'kva' / None),
    'df': (factor, label, None)} as the schedule shows them (Header,
    Summary, Footer). The unit is what the label / value / unit cell says -
    a total in kW is NOT a kVA (board_loads turns it into one)."""
    found, dump = {}, []
    if data is None:
        return {}
    for name in (u"Header", u"Body", u"Summary", u"Footer"):
        try:
            section = data.GetSectionData(section_type(name))
        except Exception:
            section = None
        if section is None or section.NumberOfRows == 0:
            continue
        labels = []                              # (r, c, key, rank, label)
        for r in body_total_rows(section) if name == u"Body" \
                else rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                label = shown(view, name, r, c)
                key, rank = total_key(label)
                if key is None:
                    continue
                if norm(label).startswith(u"total") and key == u"tcl":
                    above = group_heading(view, name, section, r, c)
                    if u"demand" in above or u"mdl" in above:
                        key = u"mdl"
                    elif u"diversi" in above:
                        continue
                labels.append((r, c, key, rank, label))
        if not labels:
            continue
        # the values can sit a row below (or above) their labels: the
        # offset where the numbers fit together (DF 0 - 1, MDL = TCL x DF)
        # each column of labels on its own (a footer can have the TCL /
        # DF / MDL rows and a phase table with TOTAL (kVA) elsewhere)
        groups = {}
        for item in labels:
            groups.setdefault(item[1], []).append(item)
        for c in sorted(groups):
            group = groups[c]
            best = None
            for offset in (0, 1, -1, u"span", u"order"):
                picked = totals_at(view, name, section, group, offset)
                score = totals_score(picked)
                if best is None or score > best[0]:
                    best = (score, offset, picked)
            for key, item in picked_values(best[2]):
                found.setdefault(key, []).append(item)
            if any(k in (u"df", u"mdl") for _, _, k, _, _ in group):
                dump.append(totals_dump(view, name, section, group, best))
    out = {}
    for key, items in found.items():
        items.sort(key=lambda item: item[0])
        out[key] = items[0][1:]
        if key in (u"tcl", u"mdl"):
            kw = [i for i in items if i[3] == u"kw"]
            if kw and items[0][3] == u"kva":
                out[key + u"_kw"] = kw[0][1:]  # the same total in kW
    if dump:
        out[u"_dump"] = dump
    return out


def body_total_rows(section):
    """Body rows that can hold TCL / DF / MDL labels: below the circuits'
    heading rows, and not a circuit row itself (a text label in the first
    columns with no circuit in it)"""
    out, started = [], False
    for r in rows(section):
        kind = row_kind(section, r)
        if kind == u"value":
            started = True
        if started:
            out.append(r)
    return out


def totals_at(view, name, section, labels, offset):
    """[(key, (order, value, label, unit))] with each label's value taken
    `offset` rows below it (0: its own row, else the cell under it);
    a label whose value is unusable gives (key, None)"""
    out = []
    texts = None
    if offset in (u"span", u"order"):
        texts = totals_texts(view, name, section, labels, offset)
        if texts is None:
            return out
    for index, (r, c, key, rank, label) in enumerate(labels):
        if texts is not None:
            text = texts[index]
        elif offset:
            text = value_right(view, name, section, r, c, row=r + offset)
        else:
            text = value_right(view, name, section, r, c)
            if text is None and name != u"Body":
                text = value_below(view, name, section, r, c)
        if text is None:
            continue
        value = load_num(text)
        unit = None
        if key == u"df":
            value = factor(value, text)
        elif value is not None:
            unit = load_unit(text, label)
            value = kilo(value, text, label) if value > 0 else None
        if value is None:
            out.append((key, None))              # a number that does not fit
            continue
        # kVA first (as the schedule shows it), then no unit, then kW;
        # among those the better label
        order = ({u"kva": 0, None: 1, u"kw": 2}[unit], rank)
        out.append((key, (order, value, label.rstrip(u" :=").strip(), unit)))
    return out


def number_cells(view, name, section, first, last, right):
    """[(row, column, text)] numbers shown right of column `right` in rows
    first - last (cells where they start)"""
    out = []
    for rr in range(max(first, section.FirstRowNumber),
                    min(last, section.LastRowNumber) + 1):
        for cc in range(right + 1, section.LastColumnNumber + 1):
            if is_child(section, rr, cc):
                continue
            text = shown(view, name, rr, cc)
            if text and VALUE_RX.match(text) and re.search(r"[0-9]", text):
                out.append((rr, cc, text))
    return out


def totals_texts(view, name, section, labels, how):
    """the value text of each label when the value cells are merged / laid
    out apart from the label rows:
    'span'  - the first number that starts between the label's first row
              and the next label's (any text in the label column);
    'order' - the labels top to bottom with the numbers top to bottom.
    None when the labels are not one column of rows."""
    columns = set(c for _, c, _, _, _ in labels)
    tops = [r for r, _, _, _, _ in labels]
    if len(columns) != 1 or len(set(tops)) != len(tops):
        return None
    c = columns.pop()
    right = max(merged_area(section, r, c)[3] for r in tops)
    last = section.LastRowNumber
    if how == u"order":
        values = number_cells(view, name, section, min(tops), max(tops) + 3,
                              right)
        values.sort()
        order = sorted(range(len(labels)), key=lambda i: tops[i])
        out = [None] * len(labels)
        for k, i in enumerate(order):
            if k < len(values):
                out[i] = values[k][2]
        return out
    out = []
    for r in tops:
        bottom = merged_area(section, r, c)[2]
        nxt = last + 1
        for rr in range(bottom + 1, last + 1):
            if not is_child(section, rr, c) and shown(view, name, rr, c):
                nxt = rr
                break
        values = number_cells(view, name, section, r, nxt - 1, right)
        out.append(values[0][2] if values else None)
    return out


def totals_dump(view, name, section, labels, best):
    """the label rows as the schedule shows them - for the output window
    when DF / MDL are not found"""
    first = min(r for r, _, _, _, _ in labels)
    last = min(max(r for r, _, _, _, _ in labels) + 3,
               section.LastRowNumber)
    lines = [u"{} (values matched: {})".format(name, best[1])]
    for rr in range(first, last + 1):
        cells = []
        for cc in cols(section):
            if is_child(section, rr, cc):
                continue
            text = shown(view, name, rr, cc)
            if text:
                bottom = merged_area(section, rr, cc)[2]
                cells.append(u"C{}{} '{}'".format(
                    cc, u" (rows {}-{})".format(rr, bottom) if bottom > rr
                    else u"", text))
        lines.append(u"row {}: {}".format(rr, u" | ".join(cells) or u"-"))
    return u"\n".join(lines)


def totals_score(picked):
    """how well the values fit their labels: found ones count, a number
    that can not be its label's (DF 164.73) counts against, MDL = TCL x DF
    counts most"""
    score, best = 0.0, {}
    for key, item in picked:
        if item is None:
            score -= 1.5
            continue
        score += 2.0
        if key not in best or item[0] < best[key][0]:
            best[key] = item
    tcl = best.get(u"tcl", (None, None))[1]
    mdl = best.get(u"mdl", (None, None))[1]
    df = best.get(u"df", (None, None))[1]
    if tcl and mdl:
        score += 1.0 if mdl <= tcl * 1.001 else -2.0
        if df and abs(tcl * df - mdl) <= 0.03 * max(mdl, 1e-9):
            score += 3.0
    return score


def picked_values(picked):
    return [(key, item) for key, item in picked if item is not None]


def totals_in_kva(totals, sum_kva, sum_kw, notes):
    """the schedule's TCL / MDL in kVA. A total in kW (the label, the value
    or its unit cell says kW - or, with no unit, it is the sum of the ways'
    kW and not their kVA) is turned into kVA with the board's own power
    factor (its ways' kW / kVA from Revit). -> (totals, TCL in kW or None)"""
    pf = sum_kw / sum_kva if sum_kva > 0 and 0 < sum_kw <= sum_kva * 1.0001 \
        else None
    out = dict(totals)
    tcl_kw = totals[u"tcl_kw"][0] if u"tcl_kw" in totals else None
    for key in (u"tcl", u"mdl"):
        if key not in totals:
            continue
        value, label, unit = totals[key]
        if unit is None and key == u"tcl" and sum_kw > 0 and \
                abs(value - sum_kw) <= 0.01 * sum_kw and \
                abs(value - sum_kva) > 0.01 * max(sum_kva, 1e-9):
            unit = u"kw"                    # it is the ways' kW
        if unit != u"kw":
            continue
        if key == u"tcl":
            tcl_kw = value
        if pf:
            out[key] = (value / pf, label, u"kva")
            notes.append(u"{} in the schedule is {} kW - shown as {} kVA "
                         u"(power factor {} from the ways' kW / kVA)".format(
                             label, fmt(value), fmt(value / pf), fmt(pf, 3)))
        elif key == u"tcl" and sum_kva > 0:
            out[key] = (sum_kva, label, u"kva")
            notes.append(u"{} in the schedule is in kW - TCL taken as the "
                         u"ways' kVA ({} kVA)".format(label, fmt(sum_kva)))
        else:
            del out[key]                    # a kW can not stand for a kVA
            notes.append(u"{} in the schedule is in kW and the ways have no "
                         u"kVA - not used for the kVA total".format(label))
    return out, tcl_kw


def panel_number(panel, ends, avoid=(), numeric=True):
    """(number, text, name) of a parameter of a panel / circuit whose name
    (letters / digits) is or ends with one of ends - e.g.
    JAC_EL_DemandFactor, JAC_EL_LS_PhaseCableSize. ends are tried in
    order. numeric=False: any text."""
    if panel is None:
        return None
    try:
        params = list(panel.Parameters)
    except Exception:
        return None
    for end in ends:
        found = _param_ending(params, end, avoid, numeric)
        if found is not None:
            return found
    return None


def _param_ending(params, end, avoid, numeric):
    ends = (end,)
    for param in params:
        try:
            name = param.Definition.Name or u""
        except Exception:
            continue
        key = norm(name)
        if not key or any(a in key for a in avoid) or \
                not any(key == e or key.endswith(e) for e in ends):
            continue
        text = param_text(param)
        value = load_num(text)
        if value is not None or (not numeric and text):
            return value, text, name
    return None


def param_number(element, ends, avoid=()):
    found = panel_number(element, ends, avoid)
    return found[0] if found else None


def amps_in(text):
    """breaker rating in a cell: '40 A' / '1 x 40A' -> 40, '40' -> 40"""
    text = u"{}".format(text or u"")
    found = re.findall(r"([0-9]+(?:[.,][0-9]+)?)\s*A(?![A-Za-z])", text)
    if found:
        return num(found[-1])
    return num(text)


def builtin_double(panel, name):
    bip = getattr(DB.BuiltInParameter, name, None)
    if bip is None:
        return None
    try:
        param = panel.get_Parameter(bip)
        if param is not None and param.HasValue:
            return param.AsDouble()
    except Exception:
        pass
    return None


def factor_setting(text, board_name=u""):
    """the 'Demand factor' setting for one board: '0.8' (all boards) or
    'SMDB=0.6; DB=0.8' (by the start of the board name, longest first)"""
    found = None
    upper = (board_name or u"").upper()
    for start, value in re.findall(
            r"(?:([A-Za-z][A-Za-z0-9_\-]*)\s*[=:]\s*)?"
            r"([0-9]+(?:[.,][0-9]+)?\s*%?)", text or u""):
        if start and not upper.startswith(start.upper()):
            continue
        size = len(start)
        if found is None or size > found[0]:
            found = (size, factor(num(value), value))
    return found[1] if found else None


def demand_factor(totals, panel, tcl_kva, setting=None, board_name=u""):
    """-> (factor, where it came from); (1.0, None) when nothing says.
    The panel schedule comes first (its DEMAND FACTOR, else MDL / TCL);
    your Demand factor setting only for a board whose schedule shows
    neither."""
    if u"df" in totals:
        return totals[u"df"][0], u"the schedule ({})".format(totals[u"df"][1])
    if u"mdl" in totals and tcl_kva:
        ratio = factor(totals[u"mdl"][0] / tcl_kva)
        if ratio is not None:
            return ratio, u"the schedule ({} / TCL)".format(
                totals[u"mdl"][1])
    typed = factor_setting(setting, board_name)
    if typed is not None:
        return typed, u"your Demand factor setting"
    own = panel_number(panel, (u"demandfactor", u"df"),
                       avoid=(u"overall", u"diversity", u"totaldemand",
                              u"odf"))
    if own is not None and factor(own[0], own[1]) is not None:
        return factor(own[0], own[1]), u"parameter " + own[2]
    own = panel_number(panel, (u"mdl", u"mdlkva", u"maximumdemandload",
                               u"maxdemandload", u"maximumdemand"))
    if own is not None and tcl_kva:
        ratio = factor(kilo(own[0], own[1], own[2]) / tcl_kva)
        if ratio is not None:
            return ratio, u"parameter {} / TCL".format(own[2])
    revit = builtin_double(panel, u"RBS_ELEC_PANEL_TOTAL_DEMAND_FACTOR_PARAM")
    if factor(revit) is not None and factor(revit) < 0.9999:
        return factor(revit), u"Revit's Total Demand Factor"
    est = builtin_double(panel, u"RBS_ELEC_PANEL_TOTALESTLOAD_PARAM")
    conn = builtin_double(panel, u"RBS_ELEC_PANEL_TOTALLOAD_PARAM")
    if est and conn:
        ratio = factor(est / conn)
        if ratio is not None and ratio < 0.9999:
            return ratio, u"Revit's Total Estimated Demand / Total Connected"
    return 1.0, None


# =============================================================================
# One board
# =============================================================================
POLE_NAMES = {1: u"SP", 2: u"DP", 3: u"TP"}
BOARD_POLES = {u"TPN": u"4P", u"TP+N": u"4P", u"3PN": u"4P", u"4P": u"4P",
               u"TP": u"3P", u"3P": u"3P", u"SPN": u"2P", u"SP+N": u"2P",
               u"DP": u"2P", u"2P": u"2P", u"SP": u"1P", u"1P": u"1P"}


def circuit_values(circuit):
    """API values of a circuit: name, poles, rating, kVA, kW, feeds a board"""
    out = {u"name": u"", u"pole": u"", u"rating": None, u"kva": None,
           u"kw": None, u"db": False}
    if circuit is None:
        return out
    try:
        out[u"name"] = circuit.LoadName or u""
    except Exception:
        pass
    try:
        out[u"number"] = circuit.CircuitNumber or u""
    except Exception:
        out[u"number"] = u""
    try:
        out[u"pole"] = POLE_NAMES.get(circuit.PolesNumber, u"")
    except Exception:
        pass
    try:
        out[u"rating"] = to_unit(circuit.Rating, u"Amperes")
    except Exception:
        pass
    try:
        out[u"kva"] = to_unit(circuit.ApparentLoad, u"KilovoltAmperes")
    except Exception:
        pass
    try:
        out[u"kw"] = to_unit(circuit.TrueLoad, u"Kilowatts")
    except Exception:
        pass
    try:
        equipment = int(DB.BuiltInCategory.OST_ElectricalEquipment)
        for element in circuit.Elements:
            if element.Category is not None and \
                    id_value(element.Category.Id) == equipment:
                out[u"db"] = True
    except Exception:
        pass
    return out


# a circuit number shown in the name column: RYB1, R1, L1-3, 1,3,5
CIRCUIT_NO_RX = re.compile(
    r"^(?:[RYB]{1,3}|L[123]?-?|P)?\s*\d+"
    r"(?:\s*[-,/]\s*(?:[RYB]{1,3}|L[123]?-?)?\d+)*$", re.I)


def way_name(shown, api):
    """the schedule's name cell, unless it shows the circuit number -
    then the circuit's Load Name"""
    shown = (shown or u"").strip()
    number = (api.get(u"number") or u"").strip()
    if not shown or CIRCUIT_NO_RX.match(shown) or \
            (number and norm(shown) == norm(number)):
        return (api.get(u"name") or u"").strip() or shown
    return shown


MARK_WORDS = (u"ISOLAT", u"DISCONNECT", u"DOL", u"STARTER", u"VFD",
              u"SWITCH")


def fed_name(circuit):
    """only when a circuit has no Load Name: the name of the panel or
    isolator it feeds - its Panel Name, else an isolator / equipment name or
    tag parameter, else (equipment and isolators only) its Mark. '' when
    the circuit feeds several things with different names or none is set."""
    if circuit is None:
        return u""
    try:
        elements = list(circuit.Elements)
    except Exception:
        return u""
    names = set()
    for element in elements:
        name = u""
        try:
            param = element.get_Parameter(
                DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
            name = (param.AsString() or u"").strip() if param else u""
        except Exception:
            name = u""
        for words in ([u"isolator", u"name"], [u"isolator", u"tag"],
                      [u"equipment", u"name"], [u"equipment", u"tag"]):
            if name:
                break
            name = (find_param(element, words, avoid=(
                u"visib", u"show", u"type", u"rating", u"size", u"count",
                u"offset", u"height")) or u"").strip()
            if norm(name) in (u"yes", u"no", u"true", u"false") or \
                    num(name) is not None and re.match(r"^[\d.\s]+$", name):
                name = u""
        if not name:
            kinds = u""
            try:
                kinds = u" ".join([element_name(element.Symbol.Family),
                                   element_name(element.Symbol)]).upper()
            except Exception:
                pass
            equipment = False
            try:
                category = id_value(element.Category.Id)
                equipment = category in [
                    int(getattr(DB.BuiltInCategory, n)) for n in
                    (u"OST_ElectricalEquipment", u"OST_MechanicalEquipment")
                    if hasattr(DB.BuiltInCategory, n)]
            except Exception:
                pass
            if equipment or any(w in kinds for w in MARK_WORDS):
                try:
                    param = element.get_Parameter(
                        DB.BuiltInParameter.ALL_MODEL_MARK)
                    name = (param.AsString() or u"").strip() if param else \
                        u""
                except Exception:
                    name = u""
        if not name:
            return u""
        names.add(name)
    return names.pop() if len(names) == 1 else u""


def cable_text(runs, cores, size):
    """'1 x 4c,25 mm2 Cu/XLPE/LSZH' ('' without a size)"""
    if size is None:
        return u""
    runs_text = fmt(runs) if runs else u"1"
    cores_text = u""
    if cores:
        digits = num(cores)
        cores_text = (fmt(digits) + u"c") if digits else cores.lower()
    middle = (cores_text + u",") if cores_text else u""
    return u"{} x {}{} {} {}".format(runs_text, middle, fmt(size), SQ,
                                     PHASE_CABLE)


def ecc_text(size):
    if size is None:
        return u""
    return u"1c,{} {} {}".format(fmt(size), SQ, ECC_CABLE)


def schedule_rows(view):
    """[(circuit or None, kind, {role: shown text})] in way order.
    kind: 'load', 'spare', 'space'."""
    data = view.GetTableData()
    body = data.GetSectionData(DB.SectionType.Body)
    sides, keys = column_roles(data)
    found, seen = [], set()
    if body is None or body.NumberOfRows == 0:
        return found, sides, keys
    for r in rows(body):
        if row_kind(body, r) == u"heading":
            continue
        for side_index, roles in enumerate(sides):
            load_col = roles.get(u"load", min(roles.values())
                                 if roles else body.FirstColumnNumber)
            if is_child(body, r, load_col):
                continue
            circuit = None
            try:
                circuit = view.GetCircuitByCell(r, load_col)
            except Exception:
                pass
            texts = dict((role, shown(view, u"Body", r, c))
                         for role, c in roles.items())
            load_text = texts.get(u"load", u"").upper()
            kind = u"load"
            try:
                if view.IsSpace(r, load_col):
                    kind = u"space"
                elif view.IsSpare(r, load_col):
                    kind = u"spare"
            except Exception:
                pass
            if kind == u"load" and load_text in (u"SPARE", u"SPACE"):
                kind = load_text.lower()
            if circuit is None and kind == u"load":
                continue                           # empty way
            if circuit is not None:
                key = id_value(circuit.Id)
                if key in seen:
                    continue                       # 3-pole over 3 rows
                seen.add(key)
            found.append((r, side_index, circuit, kind, texts))
    found.sort(key=lambda item: (item[0], item[1]))
    return [(circuit, kind, texts) for _, _, circuit, kind, texts in found], \
        sides, keys


def supply_circuit(panel):
    try:
        mep = panel.MEPModel
    except Exception:
        return None
    try:
        assigned = set(id_value(s.Id)
                       for s in (mep.GetAssignedElectricalSystems() or []))
        systems = list(mep.GetElectricalSystems() or [])
    except Exception:
        try:
            assigned = set(id_value(s.Id)
                           for s in (mep.AssignedElectricalSystems or []))
            systems = list(mep.ElectricalSystems or [])
        except Exception:
            return None
    for system in systems:
        if id_value(system.Id) not in assigned:
            return system
    return None


def api_rows(panel):
    """Circuits of a board without a schedule, by start slot."""
    try:
        systems = list(panel.MEPModel.GetAssignedElectricalSystems() or [])
    except Exception:
        return []
    def slot(system):
        try:
            return system.StartSlot
        except Exception:
            return 0
    return [(s, u"load", {}) for s in sorted(systems, key=slot)]


def volts_in(text):
    """400 from '400/230V', '400/230 V', '400V 3PH' ... else None"""
    text = text or u""
    found = re.match(r"^\s*(\d{2,4})\s*/\s*(\d{2,4})\s*V?\s*$", text,
                     re.I) or re.search(r"(\d{3})\s*/\s*(\d{3})\s*V", text,
                                        re.I)
    if found:
        return max(float(found.group(1)), float(found.group(2)))
    found = re.search(r"\b(\d{3})\s*V\b", text, re.I)
    return float(found.group(1)) if found else None


def plausible_volts(raw):
    """a Revit voltage as volts: converted from internal units, or - when
    the API gave volts already (converting again gives 400 -> 37.16) - as
    it is; None when neither looks like a supply voltage"""
    try:
        raw = float(raw)
    except Exception:
        return None
    for value in (to_unit(raw, u"Volts"), raw):
        if value is not None and 90.0 <= value <= 36000.0:
            return round(value, 1)
    return None


def panel_voltage(panel, texts, supply=None):
    """line-to-line volts: schedule header, the board's distribution
    system (its voltage, else its name), else the feeding circuit"""
    for text in texts:
        found = re.match(r"^\s*(\d{2,4})\s*/\s*(\d{2,4})\s*V?\s*$", text,
                         re.I) or re.search(r"(\d{3})\s*/\s*(\d{3})\s*V",
                                            text, re.I)
        if found:
            return max(float(found.group(1)), float(found.group(2)))
    system = None
    try:
        system = doc.GetElement(panel.get_Parameter(
            DB.BuiltInParameter.RBS_FAMILY_CONTENT_DISTRIBUTION_SYSTEM)
            .AsElementId())
    except Exception:
        system = None
    if system is not None:
        try:
            voltage = system.VoltageLineToLine   # a VoltageType (2024)
            if isinstance(voltage, DB.ElementId):
                voltage = doc.GetElement(voltage)
            value = plausible_volts(voltage.ActualValue)
            if value:
                return value
        except Exception:
            pass
        value = volts_in(element_name(system))
        if value:
            return value
    if supply is not None:
        try:
            value = plausible_volts(supply.Voltage)
            if value:
                return value
        except Exception:
            pass
    return None


def panel_location(panel):
    text = find_param(panel, [u"location"])
    if text:
        return text
    try:
        room = panel.Room
        if room is not None:
            name = room.get_Parameter(DB.BuiltInParameter.ROOM_NAME)
            return (name.AsString() or u"").strip() if name else u""
    except Exception:
        pass
    return u""


# circuit parameters read when the schedule shows no value (name ends with)
CABLE_PARAMS = {
    u"size": (u"phasecablesize", u"phasesize", u"cablesize"),
    u"runs": (u"noofruns", u"numberofruns", u"noofsets", u"runs"),
    u"cores": (u"noofcores", u"numberofcores", u"cores"),
    u"ecc": (u"ecccablesize", u"eccsize", u"ecc")}


# cores of the cable when the schedule / circuit gives none: by the poles
POLE_CORES = {u"TP": u"4", u"TPN": u"4", u"3P": u"4", u"4P": u"4",
              u"3PN": u"4", u"SP": u"2", u"SPN": u"2", u"1P": u"2",
              u"DP": u"2", u"2P": u"2"}


# AWG / kcmil -> the metric size used for it (the next standard mm2 size,
# 2 % tolerance): #8 (8.37 mm2) -> 10, #10 -> 6, 1/0 -> 70, 250 kcmil -> 150
METRIC_SIZES = (1.5, 2.5, 4, 6, 10, 16, 25, 35, 50, 70, 95, 120, 150, 185,
                240, 300, 400, 500, 630)
AWG_MM2 = {u"14": 2.08, u"12": 3.31, u"10": 5.26, u"8": 8.37, u"6": 13.3,
           u"4": 21.2, u"3": 26.7, u"2": 33.6, u"1": 42.4, u"1/0": 53.5,
           u"2/0": 67.4, u"3/0": 85.0, u"4/0": 107.2}


def metric_size(mm2):
    for size in METRIC_SIZES:
        if size >= mm2 * 0.98:
            return float(size)
    return float(METRIC_SIZES[-1])


def awg_size(token):
    """'#8' / '8' / '1/0' / '250 kcmil' / '250 MCM' -> mm2 (metric) or None"""
    token = (token or u"").strip().lower().replace(u"#", u"").strip()
    kcmil = re.match(r"^(\d+(?:\.\d+)?)\s*(kcmil|mcm)$", token)
    if kcmil:
        return metric_size(float(kcmil.group(1)) * 0.5067)
    token = re.sub(r"\s*awg$", u"", token)
    return metric_size(AWG_MM2[token]) if token in AWG_MM2 else None


def parse_wire_size(text):
    """Revit's Wire Size of a circuit -> (phase size, cores, ECC size,
    from AWG) or None: '3-10 mm2, 1-10 mm2, 1-10 mm2' (phases, neutral,
    ground) -> (10, 4, 10, False); '2-4mm2, 1-4mm2' -> (4, 2, 4, False).
    AWG / kcmil sizes are changed to the metric size used for them:
    '3-#8, 1-#8, 1-#10' -> (10, 4, 6, True)."""
    text = u"{}".format(text or u"")
    if not text.strip():
        return None
    awg = u"#" in text or re.search(r"awg|kcmil|mcm", text, re.I)
    if awg:
        groups = []
        for part in re.split(r"[,;+]", text):
            found = re.match(
                r"^\s*(\d+)\s*[-x\u00d7]\s*(#?\s*\d+/0|#?\s*\d+(?:\.\d+)?"
                r"(?:\s*(?:kcmil|mcm))?)", part, re.I)
            if found:
                size = awg_size(found.group(2))
                if size is None:
                    return None
                groups.append((int(found.group(1)), size))
    else:
        groups = re.findall(r"(\d+)\s*[-x\u00d7]\s*(\d+(?:[.,]\d+)?)", text)
        groups = [(int(n), float(sz.replace(u",", u"."))) for n, sz in groups]
    if not groups:
        return None
    phases, size = groups[0]
    if len(groups) >= 3:                     # phases, neutral, ground
        cores = phases + groups[1][0]
        ecc = groups[-1][1]
    elif len(groups) == 2:                   # phases (+ neutral), ground
        cores = phases
        ecc = groups[-1][1]
    else:
        cores, ecc = phases, None
    return size, cores, ecc, bool(awg)


def revit_wire_size(circuit):
    """(phase size, cores, ECC size, runs) from Revit's own Wire Size /
    number of sets of the circuit, or None"""
    if circuit is None:
        return None
    text = u""
    try:
        text = circuit.WireSizeString or u""
    except Exception:
        pass
    if not text:
        for name in (u"RBS_ELEC_CIRCUIT_WIRE_SIZE_PARAM",):
            bip = getattr(DB.BuiltInParameter, name, None)
            try:
                param = circuit.get_Parameter(bip) if bip else None
                text = (param.AsString() or u"") if param else u""
            except Exception:
                text = u""
            if text:
                break
    found = parse_wire_size(text)
    if found is None:
        return None
    runs = None
    for name in (u"RBS_ELEC_CIRCUIT_NUMBER_OF_SETS_PARAM",
                 u"RBS_ELEC_CIRCUIT_NUMBER_OF_SETS",
                 u"RBS_ELEC_NUMBER_OF_SETS"):
        bip = getattr(DB.BuiltInParameter, name, None)
        if bip is None:
            continue
        try:
            param = circuit.get_Parameter(bip)
            if param is not None and param.HasValue:
                runs = param.AsInteger() or None
                break
        except Exception:
            pass
    return found[0], found[1], found[2], runs, found[3]


def short_list(names, size=8):
    names = list(names)
    return u", ".join(names[:size]) + (u" and {} more".format(
        len(names) - size) if len(names) > size else u"")


def cable_notes(notes, roles, keys, no_cable, no_ecc, odd_rating,
                kept_rating, from_params, from_revit=()):
    """why ways have no cable / ECC text or another rating - for the output
    window"""
    def column(role):
        c = roles.get(role) if roles else None
        if c is None:
            return u"the schedule has no {} column".format(
                {u"size": u"PHASE CABLE SIZE", u"ecc": u"ECC CABLE SIZE",
                 u"rating": u"BREAKER RATING"}.get(role, role))
        return u"its column C{} ({}) is empty there".format(
            c, keys.get(c, u"?"))
    if from_params:
        notes.append(u"cable size from the circuit parameters (the "
                     u"schedule shows none) for: " + short_list(from_params))
    if from_revit:
        notes.append(u"cable / ECC size from Revit's Wire Size of the "
                     u"circuit (no schedule value, no JAC_EL_LS_ parameter) "
                     u"for: " + short_list(from_revit))
    if no_cable:
        notes.append(u"no cable size for {} way(s): {} - {}, the circuits "
                     u"have no JAC_EL_LS_PhaseCableSize value and no "
                     u"Revit Wire Size: fill it with Cable Data (feeder "
                     u"names as the Load Names)"
                     .format(len(no_cable), short_list(no_cable),
                             column(u"size")))
    if no_ecc and set(no_ecc) != set(no_cable):
        notes.append(u"no ECC size for: {} - {}".format(
            short_list(no_ecc), column(u"ecc")))
    if odd_rating:
        notes.append(u"breaker rating as the schedule shows it is below "
                     u"{} A ({}) - the circuit's rating used: {}".format(
                         fmt(MIN_RATING), column(u"rating").replace(
                             u" is empty there", u""), short_list(odd_rating)))
    if kept_rating:
        notes.append(u"breaker rating looks wrong (below {} A) and the "
                     u"circuit has no other: {}".format(
                         fmt(MIN_RATING), short_list(kept_rating)))


def read_board(panel, view, df_setting=None):
    """-> board dict (see module doc) with 'rows' and 'notes'; df_setting:
    the 'Demand factor' setting (empty = as the schedule / Revit says)"""
    notes = []
    name = panel_name(panel)
    board = {u"name": name, u"notes": notes, u"rows": []}
    data = None
    texts = []
    if view is not None:
        try:
            data = view.GetTableData()
            texts = header_texts(view, data)
        except Exception as error:
            notes.append(u"schedule not readable ({}) - circuit data used"
                         .format(error))
            data = None
    if data is not None:
        lines, sides, keys = schedule_rows(view)
        roles = sides[0] if sides else {}
        missing = [r for r in (u"load", u"rating", u"poles", u"size", u"ecc")
                   if r not in roles]
        if missing:
            notes.append(u"columns not found: {} (headings: {})".format(
                u", ".join(missing), u"; ".join(
                    u"C{} {}".format(c, k) for c, k in sorted(keys.items()))))
    else:
        lines = api_rows(panel)
        notes.append(u"no panel schedule - circuit data only (no spares, "
                     u"cable sizes from the schedule columns missing)")

    def label(*words, **kw):
        if data is None:
            return u""
        return label_value(view, data, words, avoid=kw.get(u"avoid", ()))

    # ---- outgoing ways --------------------------------------------------
    sum_kva = sum_kw = 0.0
    out_rows = []
    no_cable, no_ecc, odd_rating, kept_rating, from_params = \
        [], [], [], [], []
    from_revit = []
    for circuit, kind, cells in lines:
        api = circuit_values(circuit)
        row = {u"kind": kind}
        row[u"name"] = way_name(cells.get(u"load"), api) or (
            fed_name(circuit) if kind == u"load" else u"") or kind.upper()
        if kind in (u"spare", u"space") and \
                norm(row[u"name"]) not in (u"spare", u"space"):
            row[u"name"] = kind.upper()
        pole_text = cells.get(u"poles", u"").upper().strip()
        row[u"pole"] = pole_text if pole_text not in (u"", u"-") else \
            api[u"pole"]
        rating = amps_in(cells.get(u"rating"))
        if kind != u"space" and (rating is None or rating < MIN_RATING):
            better = param_number(circuit, (u"breakerrating",))
            if better is None or better < MIN_RATING:
                better = api[u"rating"]
            if better is not None and better >= MIN_RATING:
                if rating is not None:
                    odd_rating.append(u"{} ({} -> {})".format(
                        row[u"name"], fmt(rating), fmt(better)))
                rating = better
            elif rating is not None and kind == u"load":
                kept_rating.append(u"{} ({})".format(row[u"name"],
                                                     fmt(rating)))
        row[u"rating"] = None if kind == u"space" else rating
        kva = num(cells.get(u"kva"))
        kw = num(cells.get(u"kw"))
        if api[u"kva"] is not None and (kva is None or kind != u"load"):
            kva = api[u"kva"]
        if api[u"kw"] is not None and kw is None:
            kw = api[u"kw"]
        if kind != u"load":
            kva = kw = 0.0
        row[u"kva"] = kva or 0.0
        row[u"kw"] = kw or 0.0
        sum_kva += row[u"kva"]
        sum_kw += row[u"kw"]
        if kind == u"load":
            # what the schedule shows; an empty cell (or no such column):
            # the circuit's own parameter (JAC_EL_LS_... from Cable Data)
            runs = num(cells.get(u"runs"))
            cores = (cells.get(u"cores") or u"").strip()
            size = num(cells.get(u"size"))
            ecc = num(cells.get(u"ecc"))
            if size is None:
                size = param_number(circuit, CABLE_PARAMS[u"size"],
                                    avoid=(u"ecc", u"earth", u"wire"))
                if size is not None:
                    from_params.append(row[u"name"])
            if runs is None:
                runs = param_number(circuit, CABLE_PARAMS[u"runs"])
            if not cores or cores in (u"-", u"--"):
                found = panel_number(circuit, CABLE_PARAMS[u"cores"],
                                     numeric=False)
                cores = found[1] if found else u""
            if ecc is None:
                ecc = param_number(circuit, CABLE_PARAMS[u"ecc"])
            if size is None or ecc is None:      # Revit's own Wire Size
                wire = revit_wire_size(circuit)
                if wire is not None:
                    if size is None:
                        size = wire[0]
                        if not cores or cores in (u"-", u"--"):
                            cores = u"{}".format(wire[1])
                        if runs is None:
                            runs = wire[3]
                    if ecc is None:
                        ecc = wire[2]
                    from_revit.append(row[u"name"] + (
                        u" (AWG -> mm\u00b2)" if wire[4] else u""))
            if size is not None and (not cores or cores in (u"-", u"--")):
                cores = POLE_CORES.get(norm(row[u"pole"]).upper(), u"")
            row[u"cable_parts"] = (runs, cores, size)
            row[u"cable"] = cable_text(*row[u"cable_parts"])
            row[u"ecc_size"] = ecc
            row[u"ecc"] = ecc_text(row[u"ecc_size"])
            if size is None:
                no_cable.append(row[u"name"])
            if ecc is None:
                no_ecc.append(row[u"name"])
            fault = num(cells.get(u"fault"))
            if fault is None:
                fault = num(find_param(circuit, [u"fault"]))
            row[u"fault"] = fault
        else:
            row[u"cable"] = row[u"ecc"] = u""
            row[u"fault"] = None
        row[u"db"] = kind == u"load" and api[u"db"]
        row[u"fed"] = u"DB" if row[u"db"] else (
            kind.upper() if kind != u"load" else u"")
        row[u"breaker"] = BREAKER_TYPE
        # the isolator at the load: its own rating (a circuit parameter
        # like Isolator Rating), else the way's breaker rating
        row[u"isolator"] = amps_in(find_param(
            circuit, [u"isolator", u"rating"])) if kind == u"load" else None
        row[u"remarks"] = (cells.get(u"remarks") or u"").strip() or \
            find_param(circuit, [u"remark"])
        out_rows.append(row)
    board[u"rows"] = out_rows
    cable_notes(notes, data is not None and lines and roles or {}, keys
                if data is not None else {}, no_cable, no_ecc, odd_rating,
                kept_rating, from_params, from_revit)
    board[u"kind"] = board_kind(name, panel_location(panel), out_rows)
    for row in out_rows:
        row[u"mfm"], row[u"starter"], row[u"els"] = way_criteria(
            row, board[u"kind"])
    board[u"criteria"] = criteria_text(board)

    # ---- the board itself ----------------------------------------------
    raw_totals = schedule_totals(view, data)
    dump = raw_totals.pop(u"_dump", None)
    if dump and not (u"df" in raw_totals and u"mdl" in raw_totals):
        notes.append(u"TCL / DEMAND FACTOR / MDL rows of the schedule as "
                     u"read (send this if a value is missing):\n```\n" +
                     u"\n".join(dump) + u"\n```")
    totals, tcl_kw = totals_in_kva(raw_totals, sum_kva,
                                   sum_kw, notes)
    if sum_kva > 0 and abs(sum_kva - sum_kw) <= 0.001 * sum_kva:
        notes.append(u"Revit gives the same kVA as kW for this board's "
                     u"loads (power factor 1 on them) - set the loads' "
                     u"power factor in Revit for kVA that differs from kW")
    tcl_kva = totals[u"tcl"][0] if u"tcl" in totals else sum_kva
    df, where = demand_factor(totals, panel, tcl_kva, df_setting, name)
    mdl_kva = tcl_kva * df
    if u"mdl" in totals:                     # the schedule's MDL as shown
        mdl_kva = totals[u"mdl"][0]
        if tcl_kva and abs(mdl_kva - tcl_kva * df) > 0.01 * max(mdl_kva, 1):
            notes.append(u"MDL {} kVA as the schedule shows it ({}); TCL x "
                         u"demand factor would give {} kVA".format(
                             fmt(mdl_kva), totals[u"mdl"][1],
                             fmt(tcl_kva * df)))
    if where:
        board[u"demand"] = u"TCL {} kVA, MDL {} kVA (demand factor {} " \
            u"from {})".format(fmt(tcl_kva), fmt(mdl_kva), fmt(df, 3), where)
    else:
        board[u"demand"] = u"MDL = TCL x 1 (no demand factor found)"
        notes.append(u"no demand factor found (no DEMAND FACTOR / MDL in the "
                     u"schedule, no demand factor parameter, Revit's demand "
                     u"factor is 1) - MDL = TCL. Set one with the '{}' button"
                     u".".format(DEMAND_FACTOR))
    board[u"df"] = df
    board[u"kva"] = tcl_kva
    board[u"mdl_kva"] = mdl_kva
    board[u"kw"] = tcl_kw if tcl_kw else sum_kw
    board[u"mdl_kw"] = totals[u"mdl_kw"][0] if u"mdl_kw" in totals \
        else board[u"kw"] * df
    for row in out_rows:
        row[u"mdl_kva"] = row[u"kva"] * df

    supply = supply_circuit(panel)
    upper = [t.upper().replace(u" ", u"") for t in texts]
    system = next((t for t in upper if t in BOARD_POLES), u"")
    board[u"pole"] = BOARD_POLES.get(system, u"")
    if not board[u"pole"] and supply is not None:
        try:
            board[u"pole"] = {3: u"4P", 2: u"3P", 1: u"2P"}.get(
                supply.PolesNumber, u"")
        except Exception:
            pass
    rating = None
    if supply is not None:
        rating = to_unit(supply.Rating, u"Amperes")
    bus = num(label(u"busbar"))
    if bus is None:
        try:
            bus = to_unit(panel.get_Parameter(
                DB.BuiltInParameter.RBS_ELEC_MAINS).AsDouble(), u"Amperes")
        except Exception:
            bus = None
    board[u"rating"] = rating if rating is not None else bus
    fed = u""
    try:
        fed = panel.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_PANEL_SUPPLY_FROM_PARAM).AsString()
    except Exception:
        pass
    if not fed and supply is not None:
        try:
            fed = panel_name(supply.BaseEquipment)
        except Exception:
            pass
    board[u"fed"] = fed or u""
    board[u"location"] = panel_location(panel)
    fault = num(label(u"fault", u"rating")) or num(label(u"fault"))
    if fault is None:
        fault = num(find_param(panel, [u"fault"]))
    board[u"fault"] = fault
    spd = label(u"spd") or find_param(panel, [u"spd"])
    board[u"spd"] = spd if re.search(r"type|[0-9]", spd or u"", re.I) \
        else SPD_DEFAULT
    board[u"fos"] = (find_param(panel, [u"form", u"separation"]) or
                     find_param(panel, [u"fos"]))
    voltage = panel_voltage(panel, texts, supply)
    phase_system = u"TPN" if board[u"pole"] in (u"4P", u"") else (
        u"TP" if board[u"pole"] == u"3P" else u"SPN")
    board[u"busbar"] = u"{}A, {}V, {} {}kA {}".format(
        fmt(bus) if bus is not None else u"?",
        fmt(voltage) if voltage else u"?", phase_system,
        fmt(fault) if fault is not None else u"?", FAULT_TIME)
    if bus is None or not voltage or fault is None:
        notes.append(u"busbar detail incomplete (busbar rating / voltage / "
                     u"fault rating not found)")
    board[u"breaker"] = BREAKER_TYPE
    return board


def tags_of(text):
    """letter groups of a name: 'FAHU-01' -> {'FAHU'}"""
    return set(re.findall(r"[A-Z]+", (text or u"").upper()))


def has_word(tags, words):
    return any(t.startswith(w) or w in t for t in tags for w in words
               if len(w) > 3) or bool(tags & set(words))


def board_kind(name, location, rows):
    """'mcc', 'kitchen' (SMDB) or '' - boards with one MFM at the incomer
    and none on the ways"""
    tags = tags_of(name)
    if any(u"MCC" in t for t in tags):
        return u"mcc"
    if not any(u"SMDB" in t for t in tags):
        return u""
    if u"KITCHEN" in (name or u"").upper() or \
            u"KITCHEN" in (location or u"").upper() or \
            any(re.match(r"^K[0-9]+[A-Z]?$", part) for part in
                re.split(r"[^A-Z0-9]+", (name or u"").upper())):
        return u"kitchen"
    loads = [r for r in rows if r[u"kind"] == u"load" and not r.get(u"db")]
    kitchen = [r for r in loads
               if has_word(tags_of(r[u"name"]), KITCHEN_WORDS)]
    if loads and len(kitchen) * 2 >= len(loads):
        return u"kitchen"
    return u""


def starter_in(text):
    """starter type the remarks mention, else ''"""
    t = (text or u"").upper()
    if re.search(r"\bVFD\b|\bVSD\b|VARIABLE\s+(FREQUENCY|SPEED)", t):
        return u"VFD"
    if re.search(r"SOFT\s*-?\s*START", t):
        return u"SOFT STARTER"
    if re.search(r"STAR\s*[-/ ]?\s*DELTA|\bS\s*/\s*D\b|\bY\s*[-/]\s*D\b",
                 t):
        return u"STAR-DELTA"
    if re.search(r"\bDOL\b|DIRECT\s+ON\s*-?\s*LINE", t):
        return u"DOL"
    return u""


def way_criteria(row, kind):
    """(MFM, Starter, ELS) of an outgoing way by the criteria:
    MFM   YES when TCL > 10 kW; NO on HVAC / MECH loads and on every way of
          an MCC panel or kitchen SMDB (one MFM at their incomer); NO on
          spares / spaces
    Starter  as the remarks say (DOL, STAR DELTA, SOFT STARTER, VFD), else
          VFD for FAHU, AHU, MAHU, CHWP, KEU, SPF, HWP; fans (SEF, SMF,
          CSEF, LWPF ...), pumps, motors: DOL up to 3.7 kW, above
          STAR-DELTA; NO for loads without a motor
    ELS   ELS1 HVAC (FAHU, AHU, MAHU, KEU, CRAC, ACCU, SMF, CMAF, GMAF),
          ELS2 lifts / elevators, ELS3 CHWP, ELS fire fans (LWPF, SPF,
          CSEF, GEAF, BEAF, SEF, DPEF, FPEF), NO all others"""
    if row[u"kind"] != u"load":
        return u"NO", u"NO", u"NO"
    tags = tags_of(row[u"name"])
    remarks = row.get(u"remarks") or u""
    if not tags & set(VFD_TAGS + FAN_TAGS + ELS1_TAGS + ELS3_TAGS +
                      FIRE_FAN_TAGS):
        tags = tags | tags_of(remarks)
    kw = row.get(u"kw") or row.get(u"kva") or 0.0
    fan = bool(tags & set(FAN_TAGS))
    motor = fan or bool(tags & set(MOTOR_WORDS))
    vfd = bool(tags & set(VFD_TAGS))
    lift = bool(tags & set(LIFT_WORDS))
    mech = vfd or motor or bool(tags & set(ELS1_TAGS + ELS3_TAGS +
                                           FIRE_FAN_TAGS + MECH_WORDS))
    starter = starter_in(remarks)
    if not starter:
        if vfd:
            starter = u"VFD"
        elif motor and not lift:
            starter = u"DOL" if kw <= DOL_UP_TO_KW else u"STAR-DELTA"
        else:
            starter = u"NO"
    if kind in (u"mcc", u"kitchen") or mech:
        mfm = u"NO"
    else:
        mfm = u"YES" if kw > MFM_ABOVE_KW else u"NO"
    if tags & set(ELS3_TAGS):
        els = u"ELS3"
    elif lift:
        els = u"ELS2"
    elif tags & set(FIRE_FAN_TAGS):
        els = u"ELS"
    elif tags & set(ELS1_TAGS):
        els = u"ELS1"
    else:
        els = u"NO"
    return mfm, starter, els


def criteria_text(board):
    """one line for the output window: what the criteria gave"""
    rows = [r for r in board[u"rows"] if r[u"kind"] == u"load"]

    def counted(key):
        counts = {}
        for r in rows:
            if r[key] not in (u"NO", u""):
                counts[r[key]] = counts.get(r[key], 0) + 1
        return u", ".join(u"{} {}".format(k, n) for k, n in
                          sorted(counts.items())) or u"none"
    kind = board.get(u"kind")
    mfm = sum(1 for r in rows if r[u"mfm"] == u"YES")
    where = {u"mcc": u"MCC panel - one MFM at the incomer, none on the ways",
             u"kitchen": u"kitchen SMDB - one MFM at the incomer, none on "
                         u"the ways"}.get(kind, u"{} way(s) over {} kW"
                                          .format(mfm, fmt(MFM_ABOVE_KW)))
    return u"MFM: {}; starters: {}; ELS: {}".format(
        where, counted(u"starter"), counted(u"els"))


def sheet_rows(board):
    """The summary sheet rows of a board (first row = the board)."""
    out = [[board[u"name"], board[u"pole"], board[u"rating"], u"", u"",
            round(board[u"kva"], 2), round(board[u"mdl_kva"], 2),
            board[u"fed"], board[u"location"], board[u"fault"],
            board[u"spd"], board[u"busbar"], board[u"breaker"], u"YES",
            u"", u""]]
    for row in board[u"rows"]:
        out.append([row[u"name"], row[u"pole"], row[u"rating"],
                    row[u"cable"], row[u"ecc"], round(row[u"kva"], 2),
                    round(row[u"mdl_kva"], 2), row[u"fed"], u"",
                    row[u"fault"], u"", u"", row[u"breaker"], row[u"mfm"],
                    row[u"starter"], row[u"els"]])
    return out


# =============================================================================
# Excel (.xlsx written directly - Excel need not be installed)
# =============================================================================
def xml_escape(text):
    return (u"{}".format(text).replace(u"&", u"&amp;").replace(u"<", u"&lt;")
            .replace(u">", u"&gt;").replace(u'"', u"&quot;"))


def col_letters(index):
    """0 -> A, 25 -> Z, 26 -> AA"""
    letters = u""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = u"ABCDEFGHIJKLMNOPQRSTUVWXYZ"[rest] + letters
    return letters


def sheet_name(name, used):
    clean = re.sub(r"[\[\]:*?/\\]", u"-", name or u"Board").strip(u"'")[:31]
    clean = clean or u"Board"
    base, n = clean, 2
    while clean.lower() in used:
        suffix = u" ({})".format(n)
        clean = base[:31 - len(suffix)] + suffix
        n += 1
    used.add(clean.lower())
    return clean


SUMMARY_SHEET = u"Sheet1"


def summary_table(boards):
    """all boards on one sheet: header, then per board its row and its
    ways. -> (table, row numbers of the board rows)"""
    table, strong = [HEADINGS], set()
    for board in boards:
        rows_of_board = sheet_rows(board)
        strong.add(len(table) + 1)
        table += rows_of_board
    return table, strong


def sheet_xml(table, strong=()):
    """strong: row numbers (1 = header) shown bold and shaded"""
    out = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           u'<worksheet xmlns="http://schemas.openxmlformats.org/'
           u'spreadsheetml/2006/main"><sheetViews><sheetView workbookViewId='
           u'"0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
           u'state="frozen"/></sheetView></sheetViews><cols>']
    for i, width in enumerate(WIDTHS):
        out.append(u'<col min="{0}" max="{0}" width="{1}" customWidth="1"/>'
                   .format(i + 1, width))
    out.append(u'</cols><sheetData>')
    for r, values in enumerate(table, 1):
        out.append(u'<row r="{}">'.format(r))
        for c, value in enumerate(values):
            ref = u"{}{}".format(col_letters(c), r)
            style = 1 if r == 1 else 3 if r in strong else 2
            if value is None or value == u"":
                out.append(u'<c r="{}" s="{}"/>'.format(ref, style))
            elif isinstance(value, (int, float)) and \
                    not isinstance(value, bool):
                out.append(u'<c r="{}" s="{}"><v>{}</v></c>'.format(
                    ref, style, fmt(value)))
            else:
                out.append(u'<c r="{}" s="{}" t="inlineStr"><is><t xml:space='
                           u'"preserve">{}</t></is></c>'.format(
                               ref, style, xml_escape(value)))
        out.append(u'</row>')
    out.append(u'</sheetData><pageMargins left="0.7" right="0.7" top="0.75" '
               u'bottom="0.75" header="0.3" footer="0.3"/></worksheet>')
    return u"".join(out)


STYLES_XML = (
    u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    u'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
    u'2006/main"><fonts count="2"><font><sz val="11"/><name val="Calibri"/>'
    u'</font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    u'<fills count="4"><fill><patternFill patternType="none"/></fill><fill>'
    u'<patternFill patternType="gray125"/></fill><fill><patternFill '
    u'patternType="solid"><fgColor rgb="FFDDEBF7"/><bgColor indexed="64"/>'
    u'</patternFill></fill><fill><patternFill patternType="solid"><fgColor '
    u'rgb="FFF2F2F2"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="2"><border><left/><right/>'
    u'<top/><bottom/><diagonal/></border><border><left style="thin"><color '
    u'rgb="FFBFBFBF"/></left><right style="thin"><color rgb="FFBFBFBF"/>'
    u'</right><top style="thin"><color rgb="FFBFBFBF"/></top><bottom '
    u'style="thin"><color rgb="FFBFBFBF"/></bottom><diagonal/></border>'
    u'</borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" '
    u'fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="4"><xf '
    u'numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf '
    u'numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" '
    u'applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
    u'<alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    u'<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" '
    u'applyBorder="1"/><xf numFmtId="0" fontId="1" fillId="3" '
    u'borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>'
    u'</cellXfs><cellStyles count="1"><cellStyle '
    u'name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def write_xlsx(path, sheets):
    """sheets: [(name, [[value]])] or [(name, [[value]], bold rows)] -
    header row first"""
    used = set()
    names = [sheet_name(sheet[0], used) for sheet in sheets]
    overrides = u"".join(
        u'<Override PartName="/xl/worksheets/sheet{}.xml" ContentType="'
        u'application/vnd.openxmlformats-officedocument.spreadsheetml.'
        u'worksheet+xml"/>'.format(i + 1) for i in range(len(sheets)))
    files = {
        "[Content_Types].xml":
            u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            u'<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
            u'content-types"><Default Extension="rels" ContentType="'
            u'application/vnd.openxmlformats-package.relationships+xml"/>'
            u'<Default Extension="xml" ContentType="application/xml"/>'
            u'<Override PartName="/xl/workbook.xml" ContentType="application/'
            u'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"'
            u'/>' + overrides + u'<Override PartName="/xl/styles.xml" '
            u'ContentType="application/vnd.openxmlformats-officedocument.'
            u'spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels":
            u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            u'<Relationships xmlns="http://schemas.openxmlformats.org/'
            u'package/2006/relationships"><Relationship Id="rId1" Type="'
            u'http://schemas.openxmlformats.org/officeDocument/2006/'
            u'relationships/officeDocument" Target="xl/workbook.xml"/>'
            u'</Relationships>',
        "xl/workbook.xml":
            u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            u'<workbook xmlns="http://schemas.openxmlformats.org/'
            u'spreadsheetml/2006/main" xmlns:r="http://schemas.'
            u'openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + u"".join(u'<sheet name="{}" sheetId="{}" r:id="rId{}"/>'.format(
                xml_escape(n), i + 1, i + 1) for i, n in enumerate(names)) +
            u'</sheets></workbook>',
        "xl/_rels/workbook.xml.rels":
            u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            u'<Relationships xmlns="http://schemas.openxmlformats.org/'
            u'package/2006/relationships">' + u"".join(
                u'<Relationship Id="rId{0}" Type="http://schemas.'
                u'openxmlformats.org/officeDocument/2006/relationships/'
                u'worksheet" Target="worksheets/sheet{0}.xml"/>'.format(i + 1)
                for i in range(len(sheets))) +
            u'<Relationship Id="rId{}" Type="http://schemas.openxmlformats.'
            u'org/officeDocument/2006/relationships/styles" Target="'
            u'styles.xml"/></Relationships>'.format(len(sheets) + 1),
        "xl/styles.xml": STYLES_XML,
    }
    for i, sheet in enumerate(sheets):
        files["xl/worksheets/sheet{}.xml".format(i + 1)] = sheet_xml(
            sheet[1], sheet[2] if len(sheet) > 2 else ())
    archive = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
    try:
        for name in sorted(files):
            archive.writestr(name, files[name].encode("utf-8"))
    finally:
        archive.close()


# =============================================================================
# Your Excel -> boards (Schematics straight from an Excel, no panel schedule)
# =============================================================================
# The Excel is read as it is (.xlsx / .xlsm / .csv - Excel need not be
# installed). Two layouts are understood, on any sheet, columns found by
# their headings:
#  * the summary sheet layout (what this button writes): a heading row
#    Equipment/ Feeder Reference | Pole | A | Cable Size | ECC SIZE | TCL |
#    MDL | Fed from/ Type of Outgoing | Location | Fault Duty | SPD Type |
#    Busbar Detail | Breaker type | MFM | Starter | ELS, then per board its
#    own row (the row with a Busbar Detail / SPD Type) and its ways under it;
#  * one table per board: labels above it (BOARD NAME, FED FROM, LOCATION,
#    INCOMER, BUSBAR RATING, VOLTAGE, FAULT RATING, SPD TYPE - the value
#    after ':' or in the next cell), the ways under a heading row, TOTAL
#    CONNECTED LOAD / DEMAND FACTOR / MAXIMUM DEMAND LOAD rows under them.
#    A PANEL / BOARD column (one row per load, all boards in one table)
#    works too.
_XR_CELL = re.compile(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', re.S)
_XR_ATTR = re.compile(r'([\w:]+)="([^"]*)"')
_XR_TEXT = re.compile(r'<t\b[^>]*>(.*?)</t>', re.S)


def _xr_chr(code):
    try:
        return unichr(code)          # IronPython 2.7
    except NameError:
        return chr(code)


def _xr_unescape(text):
    text = re.sub(u"&#x([0-9a-fA-F]+);",
                  lambda m: _xr_chr(int(m.group(1), 16)), text)
    text = re.sub(u"&#([0-9]+);", lambda m: _xr_chr(int(m.group(1))), text)
    return (text.replace(u"&lt;", u"<").replace(u"&gt;", u">")
            .replace(u"&quot;", u'"').replace(u"&apos;", u"'")
            .replace(u"&amp;", u"&"))


def _xr_col(letters):
    index = 0
    for ch in letters.upper():
        index = index * 26 + (ord(ch) - 64)
    return index


def _xr_ref(ref):
    letters = re.match(r"[A-Z]+", ref).group(0)
    return int(ref[len(letters):]), _xr_col(letters)


def _xr_text(archive, name):
    data = archive.read(name)
    try:
        return data.decode("utf-8")
    except (UnicodeError, AttributeError):
        return data


def _xr_cells(xml, shared):
    """{(row, col): text} of one worksheet (1-based)"""
    cells = {}
    for match in _XR_CELL.finditer(xml):
        attrs = dict(_XR_ATTR.findall(match.group(1)))
        ref = attrs.get("r")
        if not ref:
            continue
        r, c = _xr_ref(ref)
        body = match.group(2) or u""
        kind = attrs.get("t", "n")
        if kind == "inlineStr":
            value = u"".join(_xr_unescape(t) for t in _XR_TEXT.findall(body))
        else:
            v = re.search(r"<v>(.*?)</v>", body, re.S)
            value = _xr_unescape(v.group(1)) if v else u""
            if kind == "s" and value:
                value = shared[int(value)]
            elif kind in ("n", "") and value:
                try:
                    number = float(value)
                    value = (u"{}".format(int(number))
                             if number == int(number)
                             else u"{}".format(round(number, 6)))
                except ValueError:
                    pass
            elif kind == "b":
                value = u"TRUE" if value == u"1" else u"FALSE"
        cells[(r, c)] = value
    for ref in re.findall(r'<mergeCell\b[^>]*\bref="([A-Z]+[0-9]+):'
                          r'([A-Z]+[0-9]+)"', xml):
        (r0, c0), (r1, c1) = [_xr_ref(x) for x in ref]
        value = cells.get((r0, c0), u"")
        if not (value or u"").strip():
            continue
        for rr in range(r0, r1 + 1):
            for cc in range(c0, c1 + 1):
                if not (cells.get((rr, cc)) or u"").strip():
                    cells[(rr, cc)] = value
    return cells


def read_workbook(path):
    """[(sheet name, {(row, col): text})] in the workbook's order -
    .xlsx / .xlsm (zip + XML) or .csv (one sheet)"""
    if path.lower().endswith(u".csv"):
        import csv
        with io.open(path, "r", encoding="utf-8-sig") as f:
            text = f.read()
        dialect = csv.excel
        if text.count(u";") > text.count(u","):
            class _Semi(csv.excel):
                delimiter = ";"
            dialect = _Semi
        cells = {}
        for r, line in enumerate(csv.reader(text.splitlines(), dialect), 1):
            for c, value in enumerate(line, 1):
                cells[(r, c)] = value
        return [(os.path.splitext(os.path.basename(path))[0], cells)]
    archive = zipfile.ZipFile(path, "r")
    try:
        names = archive.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in re.findall(r"<si>(.*?)</si>",
                                 _xr_text(archive, "xl/sharedStrings.xml"),
                                 re.S):
                shared.append(u"".join(_xr_unescape(t)
                                       for t in _XR_TEXT.findall(si)))
        workbook = _xr_text(archive, "xl/workbook.xml")
        rels = _xr_text(archive, "xl/_rels/workbook.xml.rels")
        targets = {}
        for m in re.finditer(r"<Relationship\b([^>]*)/?>", rels):
            attrs = dict(_XR_ATTR.findall(m.group(1)))
            if "Id" in attrs and "Target" in attrs:
                targets[attrs["Id"]] = attrs["Target"]
        sheets = []
        for m in re.finditer(r"<sheet\b([^>]*)/>", workbook):
            attrs = dict(_XR_ATTR.findall(m.group(1)))
            rid = attrs.get("r:id") or next(
                (v for k, v in attrs.items() if k.endswith("id") and
                 v.startswith("rId")), None)
            if rid not in targets:
                continue
            target = targets[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            if target not in names:
                continue
            sheets.append((_xr_unescape(attrs.get("name", target)),
                           _xr_cells(_xr_text(archive, target), shared)))
    finally:
        archive.close()
    return sheets


BOARD_HEADS = (u"board", u"panel", u"boardname", u"panelname", u"dbname",
               u"db", u"boardref", u"panelref", u"dbref", u"boardno",
               u"panelno", u"dbno", u"distributionboard", u"panelboard",
               u"boardreference", u"panelreference", u"dbreference")


def xl_role(key):
    """role of an Excel column heading (normalised text) or None"""
    k = key or u""
    if not k:
        return None
    tests = (
        (u"isolator", u"isolator" in k),
        (u"mfm", k.startswith(u"mfm") or u"energymeter" in k),
        (u"starter", u"starter" in k),
        (u"els", k.startswith(u"els")),
        (u"busbar", u"busbar" in k),
        (u"spd", k.startswith(u"spd") or u"surge" in k),
        (u"location", u"location" in k),
        (u"fed", u"fedfrom" in k or u"typeofoutgoing" in k or
         u"feedfrom" in k or u"supplyfrom" in k),
        (u"board", k in BOARD_HEADS),
        (u"breaker", u"breakertype" in k or k in (u"type", u"devicetype",
                                                 u"protection")),
        (u"ecc", u"ecc" in k or u"earth" in k),
        (u"runs", u"runs" in k or u"nocable" in k or u"noofcable" in k or
         u"noofsets" in k),
        (u"cores", u"core" in k and u"mm" not in k and u"size" not in k),
        (u"fault", u"fault" in k or u"breakingcapacity" in k),
        (u"remarks", u"remark" in k or u"comment" in k),
        (u"df", u"demandfactor" in k or k == u"df"),
        (u"mdl", k.startswith(u"mdl") or u"maximumdemand" in k or
         u"demandload" in k),
        (u"cable", u"cable" in k or u"wiresize" in k or u"size" in k),
        (u"poles", u"sptp" in k or u"pole" in k or
         k in (u"sp", u"tp", u"spdptp", u"phase", u"phases", u"p")),
        (u"rating", u"rating" in k or u"trip" in k or k.startswith(
            u"breaker") or k in (u"a", u"amps", u"amp", u"ampere", u"in",
                                 u"ina", u"mccb", u"mcb")),
        (u"pf", u"powerfactor" in k or k == u"pf"),
        (u"number", re.match(r"^(circuit|ckt|cct|way)(no|nos|number|num)?$|"
                             r"^(sno|slno|srno|no|wayno)$", k) is not None),
        (u"load", u"name" in k or u"description" in k or u"equipment" in k or
         u"feeder" in k or u"reference" in k or
         k in (u"load", u"circuit", u"outgoing", u"loads")),
        (u"tcl", u"tcl" in k or u"kva" in k or u"kw" in k or
         u"connectedload" in k or u"load" in k or
         k in (u"va", u"w", u"watts", u"power")),
    )
    for role, ok in tests:
        if ok:
            return role
    return None


def xl_unit(heading):
    """kva / kw / va / w of a load column heading (TCL alone: kVA)"""
    low = (heading or u"").lower()
    if u"kva" in low:
        return u"kva"
    if re.search(r"kw", low):
        return u"kw"
    if re.search(r"(^|[^a-z])va([^a-z]|$)", low):
        return u"va"
    if re.search(r"(^|[^a-z])(w|watts?)([^a-z]|$)", low):
        return u"w"
    return u"kva"


def xl_heading(cells, r, max_col):
    """{role: col}, {col: heading} of row r when it is a heading row (a
    name column and two more known headings, no numbers), else None"""
    roles, texts = {}, {}
    numbers = 0
    for c in range(1, max_col + 1):
        text = (cells.get((r, c)) or u"").strip()
        if not text:
            continue
        if re.match(r"^-?[0-9]+(?:[.,][0-9]+)?$", text):
            numbers += 1
            continue
        role = xl_role(norm(text))
        if role is None:
            continue
        if role == u"tcl":                  # TCL (kVA) and TCL (kW)
            unit = xl_unit(text)
            role = u"tcl_" + unit
        if role not in roles:
            roles[role] = c
            texts[c] = text
    if u"load" not in roles or numbers > 1 or len(roles) < 3:
        return None
    return roles, texts


LABEL_TESTS = (
    (u"tcl", lambda k: k.startswith(u"totalconnectedload") or k in (
        u"tcl", u"tclkva", u"tclkw", u"connectedload", u"totalload",
        u"totalkva", u"totalkw", u"total", u"totaltcl")),
    (u"df", lambda k: k.startswith(u"demandfactor") or k == u"df"),
    (u"mdl", lambda k: k.startswith(u"maximumdemand") or k.startswith(
        u"totaldemand") or k in (u"mdl", u"mdlkva", u"mdlkw", u"md")),
    (u"name", lambda k: k in BOARD_HEADS or k in (
        u"name", u"equipmentname", u"boardtag", u"paneltag")),
    (u"fed", lambda k: k.startswith(u"fedfrom") or k.startswith(
        u"supplyfrom") or k.startswith(u"feedfrom") or k == u"source"),
    (u"location", lambda k: k.startswith(u"location") or k == u"room"),
    (u"incomer", lambda k: k.startswith(u"incom") or k.startswith(
        u"mainbreaker") or k.startswith(u"mainswitch") or k == u"main"),
    (u"busbar", lambda k: k.startswith(u"busbar")),
    (u"fault", lambda k: k.startswith(u"fault") or k.startswith(
        u"shortcircuit") or k.startswith(u"breakingcapacity")),
    (u"voltage", lambda k: k.startswith(u"voltage") or k.startswith(
        u"supplyvoltage") or k == u"volts"),
    (u"system", lambda k: k.startswith(u"system") or k.startswith(
        u"phase")),
    (u"spd", lambda k: k.startswith(u"spd") or k.startswith(u"surge")),
    (u"fos", lambda k: k.startswith(u"formof") or k == u"fos" or
     k.startswith(u"formseparation")),
)
UNIT_CELLS = (u"", u"kva", u"kw", u"a", u"amps", u"v", u"ka", u"va", u"w",
              u"hz")


def label_kind(text):
    """(kind, value in the same cell) of a label cell, else (None, '')"""
    text = (text or u"").strip()
    if not text or len(text) > 60:
        return None, u""
    label, value = text, u""
    if u":" in text:
        label, value = text.split(u":", 1)
    key = norm(re.sub(r"\(.*?\)", u"", label))
    for kind, test in LABEL_TESTS:
        if test(key):
            unit = re.search(r"\((.*?)\)", label)
            return kind, value.strip() + (
                u" " + unit.group(1) if unit and value.strip() else u"")
    return None, u""


def xl_label_value(cells, r, c, max_col, inline):
    """the value of a label at (r, c): after ':' in the cell, else the next
    cell to the right that is not a unit or ':' (its unit kept)"""
    if inline:
        return inline
    for cc in range(c + 1, min(max_col, c + 6) + 1):
        text = (cells.get((r, cc)) or u"").strip()
        if norm(text) in UNIT_CELLS:
            continue
        unit = (cells.get((r, cc + 1)) or u"").strip()
        label = (cells.get((r, c)) or u"")
        if norm(unit) in UNIT_CELLS[1:]:
            return text + u" " + unit
        found = re.search(r"\((k?va|k?w|a|ka|v)\)", label, re.I)
        return text + (u" " + found.group(1) if found else u"")
    return u""


def row_labels(cells, r, max_col, kinds=None, cols=None):
    """{kind: value} of the labels in row r"""
    out = {}
    for c in (cols or range(1, max_col + 1)):
        kind, inline = label_kind(cells.get((r, c)))
        if kind is None or (kinds and kind not in kinds) or kind in out:
            continue
        value = xl_label_value(cells, r, c, max_col, inline)
        if value:
            out[kind] = value
    return out


def is_board_name(text):
    return board_type(text) != u"Other" or bool(re.search(
        r"\b(MCC|PANEL|MSB|SMDB|MDB)\b", (text or u"").upper()))


def summary_head():
    """(roles, texts) of the summary sheet layout (HEADINGS in A..P)"""
    roles, texts = {}, {}
    for c, text in enumerate(HEADINGS, 1):
        role = xl_role(norm(text))
        if role == u"tcl":
            role = u"tcl_kva"
        if role and role not in roles:
            roles[role] = c
            texts[c] = text
    return roles, texts


def summary_like(cells, max_row):
    """the summary layout without its heading row: busbar details
    ('300A, 400V ...') in column L next to an SPD type in column K"""
    hits = 0
    for r in range(1, max_row + 1):
        if re.search(r"\d\s*A\s*,\s*\d+\s*V", cells.get((r, 12)) or u"") \
                and (cells.get((r, 11)) or u"").strip():
            hits += 1
    return hits >= 1


def xl_tables(sheet, cells):
    """the boards of one sheet -> [info dict] with 'ways' (raw rows)"""
    if not cells:
        return []
    max_row = max(r for r, _ in cells)
    max_col = max(c for _, c in cells)
    boards = []
    head = None                          # (roles, texts) of the table
    if not any(xl_heading(cells, r, max_col) for r in range(1, max_row + 1)) \
            and summary_like(cells, max_row):
        head = summary_head()            # summary layout, heading row gone
    pending = {}                         # labels for the next table
    pending_title = []
    board = None
    ways_seen = False
    for r in range(1, max_row + 1):
        texts = [(c, (cells.get((r, c)) or u"").strip())
                 for c in range(1, max_col + 1)]
        texts = [(c, t) for c, t in texts if t]
        if not texts:
            continue
        found = xl_heading(cells, r, max_col)
        if found is not None:
            head = found
            board = None
            ways_seen = False
            if pending or pending_title:
                board = {u"labels": dict(pending), u"ways": [],
                         u"sheet": sheet, u"title": list(pending_title)}
                boards.append(board)
            pending, pending_title = {}, []
            continue
        if head is None:                 # above the first table: labels
            pending.update(dict((k, v) for k, v in row_labels(
                cells, r, max_col).items() if k not in pending))
            if len(texts) == 1 and is_board_name(texts[0][1]):
                pending_title.append(texts[0][1])
            continue
        roles, _ = head
        name_col = roles[u"load"]
        name = (cells.get((r, name_col)) or u"").strip()
        totals = row_labels(cells, r, max_col, (u"tcl", u"df", u"mdl"))
        first = texts[0][1]
        if totals and label_kind(first)[0] in (u"tcl", u"df", u"mdl"):
            if board is not None:
                for k, v in totals.items():
                    board[u"labels"].setdefault(k, v)
            continue
        labels = row_labels(cells, r, max_col)
        if labels and label_kind(first)[0] is not None and \
                not totals:              # labels of the next board
            if ways_seen:
                pending.update(dict((k, v) for k, v in labels.items()
                                    if k not in pending))
            elif board is not None:
                for k, v in labels.items():
                    board[u"labels"].setdefault(k, v)
            else:
                pending.update(labels)
            continue
        values = dict((role, (cells.get((r, c)) or u"").strip())
                      for role, c in roles.items())
        values[u"_row"] = r
        board_row = bool(values.get(u"busbar") or values.get(u"spd"))
        if board_row and name:           # summary layout: the board row
            board = {u"labels": dict(pending), u"ways": [], u"sheet": sheet,
                     u"own": values, u"title": [name]}
            pending = {}
            boards.append(board)
            ways_seen = False
            continue
        if u"board" in roles and values.get(u"board"):
            key = values[u"board"]
            if board is None or board[u"title"] != [key]:
                board = next((b for b in boards if b[u"title"] == [key] and
                              b[u"sheet"] == sheet), None)
                if board is None:
                    board = {u"labels": {}, u"ways": [], u"sheet": sheet,
                             u"title": [key]}
                    boards.append(board)
        if not name and not any(values.get(k) for k in (
                u"rating", u"tcl_kva", u"tcl_kw", u"cable")):
            continue
        if pending and ways_seen and board is not None and \
                u"board" not in roles:   # a new table without headings
            board = None
        if board is None:
            board = {u"labels": dict(pending), u"ways": [], u"sheet": sheet,
                     u"title": list(pending_title)}
            pending, pending_title = {}, []
            boards.append(board)
        board[u"ways"].append(values)
        board[u"head"] = head
        ways_seen = True
    return [b for b in boards if b[u"ways"] or b.get(u"own")]


def parse_cable(text):
    """'1 x 4c,25 mm2 Cu/XLPE/LSZH' / '1x4Cx25mm2' / '2 x 4C x 240 SQ.MM' /
    '4x25+1x16' / '25' -> (runs, cores, size, ecc) - None where not said"""
    t = (text or u"").strip()
    if not t:
        return None, u"", None, None
    x = u"[xX\u00d7*]"
    m = re.search(r"(?:(\d+)\s*" + x + r"\s*)?(\d+)\s*[cC](?:ores?)?\s*[,"
                  r"xX\u00d7*]?\s*(\d+(?:[.,]\d+)?)", t)
    ecc = None
    plus = re.search(r"\+\s*(?:\d+\s*" + x + r"\s*)?(\d+(?:[.,]\d+)?)", t)
    if plus:
        ecc = num(plus.group(1))
    if m:
        return (num(m.group(1)) if m.group(1) else 1.0, m.group(2),
                num(m.group(3)), ecc)
    m = re.search(r"(\d+)\s*" + x + r"\s*(\d+(?:[.,]\d+)?)", t)
    if m:
        return 1.0, m.group(1), num(m.group(2)), ecc
    return None, u"", num(t), ecc


def parse_ecc(text):
    """'1c,16 mm2 Cu/LSZH, ECC' / '1x16mm2' / '16' -> 16"""
    t = (text or u"").strip()
    if not t:
        return None
    m = re.search(r"\d+\s*[cC]?\s*[,xX\u00d7*]\s*(\d+(?:[.,]\d+)?)", t)
    if m:
        return num(m.group(1))
    return num(t)


def xl_load(values, head_texts, roles):
    """(kVA, kW) of a way from its load columns"""
    found = {}
    for unit in (u"kva", u"kw", u"va", u"w"):
        value = load_num(values.get(u"tcl_" + unit))
        if value is not None:
            found[unit] = value
    kva = found.get(u"kva")
    if kva is None and u"va" in found:
        kva = found[u"va"] / 1000.0
    kw = found.get(u"kw")
    if kw is None and u"w" in found:
        kw = found[u"w"] / 1000.0
    pf = num(values.get(u"pf"))
    if pf is not None and not 0 < pf <= 1:
        pf = None
    if kva is None and kw is not None:
        kva = kw / pf if pf else kw
    if kw is None and kva is not None:
        kw = kva * pf if pf else kva
    return kva, kw


def given(text):
    """an MFM / Starter / ELS cell -> its value ('' when empty)"""
    t = (text or u"").strip().upper()
    if t in (u"", u"-", u"--"):
        return u""
    return u"NO" if t in (u"N", u"NIL", u"NONE", u"NA", u"N/A") else t


def xl_way(values, notes):
    """a way row of the Excel -> row dict as read_board makes them"""
    name = values.get(u"load") or u""
    fed = values.get(u"fed") or u""
    up = u" ".join((name, fed)).upper()
    kind = u"load"
    if norm(name) in (u"", u"spare") and (u"SPARE" in up or not name) or \
            norm(fed) == u"spare":
        kind = u"spare"
    if norm(name) == u"space" or norm(fed) == u"space":
        kind = u"space"
    row = {u"kind": kind, u"name": name or kind.upper()}
    row[u"pole"] = (values.get(u"poles") or u"").upper().strip()
    rating = amps_in(values.get(u"rating"))
    row[u"rating"] = None if kind == u"space" else rating
    kva, kw = xl_load(values, None, None)
    if kind != u"load":
        kva = kw = 0.0
    row[u"kva"], row[u"kw"] = kva or 0.0, kw or 0.0
    mdl = load_num(values.get(u"mdl"))
    row[u"_mdl"] = mdl if kind == u"load" else 0.0
    if kind == u"load":
        runs, cores, size, plus_ecc = parse_cable(values.get(u"cable"))
        if (size is not None or runs) and not cores:
            cores = POLE_CORES.get(row[u"pole"], u"")
        if runs is None and values.get(u"runs"):
            runs = num(values.get(u"runs"))
        if values.get(u"cores"):
            cores = u"{}".format(fmt(num(values[u"cores"])) or
                                 values[u"cores"])
        if size is not None and not cores:
            cores = POLE_CORES.get(row[u"pole"], u"")
        ecc = parse_ecc(values.get(u"ecc"))
        if ecc is None:
            ecc = plus_ecc
        row[u"cable_parts"] = (runs, cores, size)
        row[u"cable"] = cable_text(runs, cores, size) if size is not None \
            else (values.get(u"cable") or u"")
        row[u"ecc_size"] = ecc
        row[u"ecc"] = ecc_text(ecc) if ecc is not None else (
            values.get(u"ecc") or u"")
        row[u"fault"] = num(values.get(u"fault"))
    else:
        row[u"cable"] = row[u"ecc"] = u""
        row[u"cable_parts"] = (None, u"", None)
        row[u"ecc_size"] = None
        row[u"fault"] = None
    nfed = norm(fed)
    if kind == u"load":
        row[u"db"] = nfed in (u"db", u"panel", u"board") or bool(
            re.search(r"\bDB\b|\bSMDB\b|\bMDB\b|\bPANEL\b", fed.upper())) or \
            (not fed and board_type(name) != u"Other")
    else:
        row[u"db"] = False
    row[u"fed"] = fed or (u"DB" if row[u"db"] else (
        kind.upper() if kind != u"load" else u""))
    row[u"breaker"] = values.get(u"breaker") or BREAKER_TYPE
    row[u"isolator"] = amps_in(values.get(u"isolator")) \
        if kind == u"load" and values.get(u"isolator") else None
    if row[u"isolator"] is None and kind == u"load":
        row[u"isolator"] = amps_in(re.sub(r"\b[1-4]\s*P\b", u"", fed)) \
            if re.search(r"[0-9]+\s*A\b", fed, re.I) else None
    row[u"remarks"] = values.get(u"remarks") or u""
    row[u"_given"] = (given(values.get(u"mfm")), given(values.get(
        u"starter")), given(values.get(u"els")))
    return row


def busbar_parts(text):
    """'300A, 400V, 60Hz, TPN 35kA For 1 Sec' -> (300, 400, 'TPN', 35)"""
    t = text or u""
    amps_ = re.search(r"(\d+(?:\.\d+)?)\s*A\b", t)
    volts = re.search(r"(\d+(?:\.\d+)?)(?:\s*/\s*\d+)?\s*V\b", t)
    system = re.search(r"\b(TPN|TP\+N|SPN|SP\+N|TP|SP|3PH\+N|3PN)\b",
                       t.upper())
    ka = re.search(r"(\d+(?:\.\d+)?)\s*kA\b", t, re.I)
    return (num(amps_.group(1)) if amps_ else None,
            num(volts.group(1)) if volts else None,
            system.group(1) if system else u"",
            num(ka.group(1)) if ka else None)


def xl_board(info, df_setting=None):
    """an info dict of xl_tables -> board dict as read_board makes them"""
    notes = []
    labels = info[u"labels"]
    own = info.get(u"own") or {}
    name = (own.get(u"load") or labels.get(u"name") or
            u" ".join(info.get(u"title") or []) or info[u"sheet"]).strip()
    board = {u"name": name, u"notes": notes, u"source": u"Excel"}
    rows = [xl_way(w, notes) for w in info[u"ways"]]
    board[u"rows"] = rows
    sum_kva = sum(r[u"kva"] for r in rows)
    sum_kw = sum(r[u"kw"] for r in rows)
    # totals: the board's own row (summary layout) or the total labels
    own_kva, own_kw = xl_load(own, None, None) if own else (None, None)
    tcl = own_kva
    if tcl is None and labels.get(u"tcl"):
        value = load_num(labels[u"tcl"])
        if value is not None:
            tcl = kilo(value, labels[u"tcl"], u"")
            if load_unit(labels[u"tcl"], u"") == u"kw":
                own_kw, tcl = tcl, None
    df = factor(num(labels.get(u"df")), labels.get(u"df")) \
        if labels.get(u"df") else None
    mdl = load_num(own.get(u"mdl")) if own else None
    if mdl is None and labels.get(u"mdl"):
        value = load_num(labels[u"mdl"])
        if value is not None:
            mdl = kilo(value, labels[u"mdl"], u"")
    where = u""
    if tcl is None:
        tcl = sum_kva if sum_kva else (own_kw or 0.0)
        where_tcl = u"sum of the ways"
    else:
        where_tcl = u"the Excel"
    if df is None and mdl is not None and tcl:
        df = mdl / tcl
        where = u"the Excel (MDL / TCL)"
    elif df is not None:
        where = u"the Excel (DEMAND FACTOR)"
    if df is None:
        df = factor_setting(df_setting, name)
        if df is not None:
            where = u"the Demand factor setting"
    if df is None:
        df = 1.0
        notes.append(u"no MDL / demand factor in the Excel for this board - "
                     u"MDL = TCL (set a demand factor: the '{}' box in Revit, "
                     u"DEMAND in schematics_settings.txt from Excel)".format(
                         DEMAND_FACTOR))
    if mdl is None:
        mdl = tcl * df
    board[u"df"] = df
    board[u"kva"] = tcl
    board[u"mdl_kva"] = mdl
    board[u"kw"] = own_kw if own_kw else (sum_kw or tcl)
    board[u"mdl_kw"] = board[u"kw"] * df
    board[u"demand"] = u"TCL {} kVA ({}), MDL {} kVA{}".format(
        fmt(tcl), where_tcl, fmt(mdl), u" (demand factor {} from {})".format(
            fmt(df, 3), where) if where else u"")
    if own and sum_kva and abs(sum_kva - tcl) > 0.02 * max(tcl, 1):
        notes.append(u"the ways add up to {} kVA, the board row says {} kVA "
                     u"(the board row is used)".format(fmt(sum_kva),
                                                       fmt(tcl)))
    for row in rows:
        given_mdl = row.pop(u"_mdl", None)
        row[u"mdl_kva"] = given_mdl if given_mdl is not None else \
            row[u"kva"] * df
    # the board itself
    pole_text = (own.get(u"poles") or u"").upper().replace(u" ", u"")
    bus_text = own.get(u"busbar") or labels.get(u"busbar") or u""
    bus, volts, system, bus_ka = busbar_parts(bus_text)
    incomer = labels.get(u"incomer") or u""
    if not pole_text:
        found = re.search(r"\b([1-4]P|TPN|TP|SPN|SP|DP)\b",
                          (incomer + u" " + (labels.get(u"system") or u"") +
                           u" " + system).upper())
        pole_text = found.group(1) if found else u""
    board[u"pole"] = BOARD_POLES.get(pole_text, pole_text)
    rating = amps_in(own.get(u"rating")) if own.get(u"rating") else None
    if rating is None and incomer:
        rating = amps_in(incomer)
    if bus is None and not re.search(r"[A-Za-z]{3}", bus_text):
        bus = num(bus_text)
    board[u"rating"] = rating if rating is not None else bus
    if bus is None:
        bus = board[u"rating"]
    board[u"fed"] = own.get(u"fed") or labels.get(u"fed") or u""
    board[u"location"] = own.get(u"location") or labels.get(u"location") \
        or u""
    fault = num(own.get(u"fault")) if own.get(u"fault") else None
    if fault is None and labels.get(u"fault"):
        fault = num(labels[u"fault"])
    if fault is None:
        fault = bus_ka
    if fault is None:
        fault = next((r[u"fault"] for r in rows if r.get(u"fault")), None)
    board[u"fault"] = fault
    spd = own.get(u"spd") or labels.get(u"spd") or u""
    board[u"spd"] = spd if re.search(r"type|[0-9]", spd, re.I) \
        else SPD_DEFAULT
    board[u"fos"] = labels.get(u"fos") or u""
    breaker = re.search(r"\b(ACB|MCCB|MCB|RCBO|ELCB|SFU|ISOLATOR)\b",
                        incomer.upper())
    board[u"breaker"] = own.get(u"breaker") or (
        breaker.group(1) if breaker else BREAKER_TYPE)
    if volts is None and labels.get(u"voltage"):
        volts = num(labels[u"voltage"])
    if re.search(r"\d\s*A\b", bus_text) and re.search(r"\d\s*V\b", bus_text):
        # your own busbar text, without the frequency
        board[u"busbar"] = re.sub(r"\s*\b\d+\s*Hz\b\s*,?", u"",
                                  bus_text).strip().strip(u",").strip()
    else:
        phase_system = system or (u"TPN" if board[u"pole"] in (u"4P", u"")
                                  else u"TP" if board[u"pole"] == u"3P"
                                  else u"SPN")
        board[u"busbar"] = u"{}A, {}V, {} {}kA {}".format(
            fmt(bus) if bus is not None else u"?",
            fmt(volts) if volts else u"?", phase_system,
            fmt(fault) if fault is not None else u"?", FAULT_TIME)
        if bus is None or not volts or fault is None:
            notes.append(u"busbar detail incomplete in the Excel (busbar "
                         u"rating / voltage / fault rating)")
    board[u"kind"] = board_kind(name, board[u"location"], rows)
    for row in rows:
        mfm, starter, els = way_criteria(row, board[u"kind"])
        g = row.pop(u"_given", (u"", u"", u""))
        row[u"mfm"] = g[0] or mfm
        row[u"starter"] = g[1] or starter
        row[u"els"] = g[2] or els
    board[u"criteria"] = criteria_text(board) + (
        u" (MFM / Starter / ELS columns of the Excel win)")
    no_cable = [r[u"name"] for r in rows if r[u"kind"] == u"load" and
                not r[u"cable"]]
    if no_cable:
        notes.append(u"no cable size in the Excel: " + short_list(no_cable))
    if board[u"rating"] is None:
        notes.append(u"no incomer rating in the Excel (board row 'A' / "
                     u"INCOMER)")
    return board


def excel_boards(path, df_setting=None):
    """-> ([board dict], [problem text]) of your Excel"""
    problems = []
    if path.lower().endswith(u".xls"):
        return [], [u"Old .xls file - open it in Excel and save it as "
                    u".xlsx first."]
    sheets = read_workbook(path)
    # log sheets (e.g. 'Cable update log') only when nothing else has boards
    logs = [x for x in sheets if re.search(r"\blog\b", x[0], re.I)]
    sheets = [x for x in sheets if x not in logs] + logs
    boards, seen = [], {}
    for sheet, cells in sheets:
        if boards and (sheet, cells) in logs:
            break
        for info in xl_tables(sheet, cells):
            try:
                board = xl_board(info, df_setting)
            except Exception as error:
                problems.append(u"sheet '{}': {}".format(sheet, error))
                continue
            key = board[u"name"].upper()
            if key in seen:              # the same board on two sheets
                seen[key] += 1
                board[u"name"] = u"{} ({})".format(board[u"name"],
                                                   seen[key])
            else:
                seen[key] = 1
            board[u"sheet"] = sheet
            boards.append(board)
    if not boards:
        problems.append(u"No board found: the sheet needs a heading row "
                        u"with a name column (Equipment/ Feeder Reference, "
                        u"LOAD NAME, DESCRIPTION) and columns like A / "
                        u"BREAKER RATING, POLE, TCL, CABLE SIZE, ECC SIZE.")
    return boards, problems


def template_rows():
    """a sample Excel (summary sheet layout) for 'Excel template'"""
    table = [HEADINGS]
    table.append([u"DB-A1-L01-01", u"4P", 125, u"", u"", 45.5, 36.4,
                  u"SMDB-A1-B02-01", u"L01 ELECTRICAL ROOM", 36, u"Type 2",
                  u"125A, 400V, TPN 36kA For 1 Sec", u"MCCB", u"YES", u"",
                  u""])
    for name, pole, amps_, cable, ecc, tcl, fed, mfm, starter, els in (
            (u"AHU-A1-L01-01", u"TP", 40, u"1 x 4c,10 mm\u00b2 Cu/XLPE/LSZH",
             u"1c,10 mm\u00b2 Cu/LSZH, ECC", 16.11, u"3P ISO", u"NO", u"VFD",
             u"ELS1"),
            (u"LIFT-A1-01", u"TP", 63, u"1 x 4c,16 mm\u00b2 Cu/XLPE/LSZH",
             u"1c,16 mm\u00b2 Cu/LSZH, ECC", 23.33, u"ISOLATOR", u"YES",
             u"NO", u"ELS2"),
            (u"LDB-A1-L01-01", u"TP", 32, u"1 x 4c,6 mm\u00b2 Cu/XLPE/LSZH",
             u"1c,6 mm\u00b2 Cu/LSZH, ECC", 6.06, u"DB", u"NO", u"NO", u"NO"),
            (u"SPARE", u"TP", 40, u"", u"", 0, u"SPARE", u"NO", u"NO",
             u"NO")):
        table.append([name, pole, amps_, cable, ecc, tcl, round(tcl * 0.8, 2),
                      fed, u"", 35 if tcl else u"", u"", u"", u"MCCB", mfm,
                      starter, els])
    return table


def write_template(folder):
    path = free_path(os.path.join(folder, u"schematics-excel-template.xlsx"))
    write_xlsx(path, [(SUMMARY_SHEET, template_rows(), set([2]))])
    return path


# =============================================================================
# DXF (AutoCAD R12 text format - opens in any AutoCAD / BricsCAD / viewer)
# =============================================================================
class Dxf(object):
    LAYERS = [(u"JR-SCH-BUSBAR", 7, u"CONTINUOUS"),
              (u"JR-SCH-CIRCUIT", 7, u"CONTINUOUS"),
              (u"JR-SCH-SYMBOL", 7, u"CONTINUOUS"),
              (u"JR-SCH-TEXT", 7, u"CONTINUOUS"),
              (u"JR-SCH-BOUNDARY", 7, u"DASHED"),
              (u"JR-SCH-FRAME", 7, u"CONTINUOUS")]
    STYLE = u"JR_SCH"

    def __init__(self):
        self.entities = []
        self.blocks = []
        self.box = [None, None, None, None]
        self.symbols = Symbols()

    @staticmethod
    def _pair(out, code, value):
        if isinstance(value, float):
            value = u"%.4f" % value
        out.append(u"{:>3}\n{}\n".format(code, value))

    def _grow(self, x, y):
        b = self.box
        b[0] = x if b[0] is None else min(b[0], x)
        b[1] = y if b[1] is None else min(b[1], y)
        b[2] = x if b[2] is None else max(b[2], x)
        b[3] = y if b[3] is None else max(b[3], y)

    def _entity(self, kind, layer, pairs, target=None):
        out = self.entities if target is None else target
        self._pair(out, 0, kind)
        self._pair(out, 8, layer)
        for code, value in pairs:
            self._pair(out, code, value)

    def line(self, x1, y1, x2, y2, layer, ltype=None, target=None):
        pairs = [(10, float(x1)), (20, float(y1)), (30, 0.0),
                 (11, float(x2)), (21, float(y2)), (31, 0.0)]
        if ltype:
            pairs.insert(0, (6, ltype))
        self._entity(u"LINE", layer, pairs, target)
        if target is None:
            self._grow(x1, y1)
            self._grow(x2, y2)

    def circle(self, x, y, r, layer, target=None):
        self._entity(u"CIRCLE", layer, [(10, float(x)), (20, float(y)),
                                        (30, 0.0), (40, float(r))], target)

    def arc(self, x, y, r, start, end, layer, target=None):
        self._entity(u"ARC", layer, [(10, float(x)), (20, float(y)),
                                     (30, 0.0), (40, float(r)),
                                     (50, float(start)), (51, float(end))],
                     target)

    def solid(self, points, layer, target=None):
        p = list(points) + [points[-1]] * (4 - len(points))
        pairs = []
        for i, (x, y) in enumerate(p):
            pairs += [(10 + i, float(x)), (20 + i, float(y)), (30 + i, 0.0)]
        self._entity(u"SOLID", layer, pairs, target)

    def pline(self, points, width, layer, closed=False, ltype=None):
        pairs = [(66, 1), (10, 0.0), (20, 0.0), (30, 0.0),
                 (70, 1 if closed else 0), (40, float(width)),
                 (41, float(width))]
        if ltype:
            pairs.insert(0, (6, ltype))
        self._entity(u"POLYLINE", layer, pairs)
        for x, y in points:
            self._entity(u"VERTEX", layer, [(10, float(x)), (20, float(y)),
                                            (30, 0.0)])
            self._grow(x, y)
        self._entity(u"SEQEND", layer, [])

    def text(self, x, y, height, value, layer, align=u"left", rotation=0.0,
             target=None):
        value = re.sub(r"[\r\n]+", u" ", u"{}".format(value)).strip()
        if not value:
            return
        h = {u"left": 0, u"center": 1, u"right": 2}[align]
        pairs = [(10, float(x)), (20, float(y)), (30, 0.0),
                 (40, float(height)), (1, value), (50, float(rotation)),
                 (7, self.STYLE)]
        if h:
            pairs += [(72, h), (11, float(x)), (21, float(y)), (31, 0.0)]
        self._entity(u"TEXT", layer, pairs, target)
        if target is None:
            width = len(value) * height * 0.62
            if rotation:
                self._grow(x - height, y + width)
            else:
                self._grow(x - (width / 2.0 if h == 1 else
                                width if h == 2 else 0), y + height)
                self._grow(x + (width / 2.0 if h == 1 else
                                0 if h == 2 else width), y)

    def insert(self, role, x, y, layer, values=None):
        self._entity(u"INSERT", layer, [(2, BLOCKS[role]), (10, float(x)),
                                        (20, float(y)), (30, 0.0)])
        self._grow(x, y)
        return set()

    def define_block(self, role, draw):
        name = BLOCKS[role]
        body = []
        draw(self, body)
        head = []
        self._pair(head, 0, u"BLOCK")
        self._pair(head, 8, u"0")
        self._pair(head, 2, name)
        self._pair(head, 70, 0)
        for code in (10, 20, 30):
            self._pair(head, code, 0.0)
        self._pair(head, 3, name)
        self._pair(head, 1, u"")
        tail = []
        self._pair(tail, 0, u"ENDBLK")
        self._pair(tail, 8, u"0")
        self.blocks.append(u"".join(head + body + tail))

    def save(self, path):
        x0, y0, x1, y1 = [v or 0.0 for v in self.box]
        out = []
        p = lambda code, value: self._pair(out, code, value)
        p(0, u"SECTION"); p(2, u"HEADER")
        p(9, u"$ACADVER"); p(1, u"AC1009")
        p(9, u"$DWGCODEPAGE"); p(3, u"ANSI_1252")
        p(9, u"$INSBASE"); p(10, 0.0); p(20, 0.0); p(30, 0.0)
        p(9, u"$EXTMIN"); p(10, float(x0)); p(20, float(y0)); p(30, 0.0)
        p(9, u"$EXTMAX"); p(10, float(x1)); p(20, float(y1)); p(30, 0.0)
        p(9, u"$LIMMIN"); p(10, float(x0)); p(20, float(y0))
        p(9, u"$LIMMAX"); p(10, float(x1)); p(20, float(y1))
        p(9, u"$LTSCALE"); p(40, 1.0)
        p(9, u"$TEXTSTYLE"); p(7, self.STYLE)
        p(0, u"ENDSEC")
        p(0, u"SECTION"); p(2, u"TABLES")
        p(0, u"TABLE"); p(2, u"LTYPE"); p(70, 2)
        p(0, u"LTYPE"); p(2, u"CONTINUOUS"); p(70, 0); p(3, u"Solid line")
        p(72, 65); p(73, 0); p(40, 0.0)
        p(0, u"LTYPE"); p(2, u"DASHED"); p(70, 0)
        p(3, u"Dashed __ __ __"); p(72, 65); p(73, 2); p(40, 9.0)
        p(49, 6.0); p(49, -3.0)
        p(0, u"ENDTAB")
        p(0, u"TABLE"); p(2, u"LAYER"); p(70, len(self.LAYERS) + 1)
        for name, color, ltype in [(u"0", 7, u"CONTINUOUS")] + self.LAYERS:
            p(0, u"LAYER"); p(2, name); p(70, 0); p(62, color); p(6, ltype)
        p(0, u"ENDTAB")
        p(0, u"TABLE"); p(2, u"STYLE"); p(70, 1)
        p(0, u"STYLE"); p(2, self.STYLE); p(70, 0); p(40, 0.0); p(41, 1.0)
        p(50, 0.0); p(71, 0); p(42, 2.5); p(3, u"arial.ttf"); p(4, u"")
        p(0, u"ENDTAB")
        p(0, u"ENDSEC")
        p(0, u"SECTION"); p(2, u"BLOCKS")
        text = u"".join(out) + u"".join(self.blocks)
        out = []
        p(0, u"ENDSEC")
        p(0, u"SECTION"); p(2, u"ENTITIES")
        text += u"".join(out) + u"".join(self.entities)
        out = []
        p(0, u"ENDSEC"); p(0, u"EOF")
        text += u"".join(out)
        with io.open(path, "w", encoding="cp1252", errors="replace",
                     newline=u"\r\n") as f:
            f.write(text)


# ---- symbols (block definitions, drawn on layer 0) --------------------------
def draw_breaker(dxf, out):
    dxf.line(0, 0, 0, 3.6, u"0", target=out)
    dxf.circle(0, 4.4, 0.8, u"0", target=out)
    dxf.arc(0, 7.4, 3.0, 270.0, 90.0, u"0", target=out)


def draw_isolator(dxf, out):
    for x1, y1, x2, y2 in ((-3, 0, 3, 0), (3, 0, 3, 6), (3, 6, -3, 6),
                           (-3, 6, -3, 0), (-3, 0, 3, 6), (-3, 6, 3, 0),
                           (3, 4.6, 4.6, 4.6), (4.6, 4.6, 4.6, 2.8)):
        dxf.line(x1, y1, x2, y2, u"0", target=out)


def draw_db(dxf, out):
    for x1, y1, x2, y2 in ((-4.5, 0, 4.5, 0), (4.5, 0, 4.5, 4.5),
                           (4.5, 4.5, -4.5, 4.5), (-4.5, 4.5, -4.5, 0),
                           (-4.5, 0, 4.5, 4.5)):
        dxf.line(x1, y1, x2, y2, u"0", target=out)
    dxf.solid([(-4.5, 0), (4.5, 0), (4.5, 4.5)], u"0", target=out)


def draw_mfm(dxf, out):
    """insertion point on the feeder line: CT ring + meter box right"""
    dxf.circle(0, 0, 1.5, u"0", target=out)
    dxf.line(1.5, 0, 4.0, 0, u"0", target=out)
    for x1, y1, x2, y2 in ((4, -2.4, 11.5, -2.4), (11.5, -2.4, 11.5, 2.4),
                           (11.5, 2.4, 4, 2.4), (4, 2.4, 4, -2.4)):
        dxf.line(x1, y1, x2, y2, u"0", target=out)
    dxf.text(7.75, -0.8, 1.6, u"MFM", u"0", align=u"center", target=out)


def draw_spd(dxf, out):
    """insertion point on the busbar, drawn downwards: SPD, fuse, earth"""
    for x1, y1, x2, y2 in (
            (0, 0, 0, -3), (-2.5, -3, 2.5, -3), (2.5, -3, 2.5, -9),
            (2.5, -9, -2.5, -9), (-2.5, -9, -2.5, -3), (-1.6, -8, 1.4, -4.2),
            (0, -9, 0, -10.5), (-1.3, -10.5, 1.3, -10.5),
            (1.3, -10.5, 1.3, -14), (1.3, -14, -1.3, -14),
            (-1.3, -14, -1.3, -10.5), (0, -14, 0, -16),
            (-2.4, -16, 2.4, -16), (-1.5, -16.9, 1.5, -16.9),
            (-0.6, -17.8, 0.6, -17.8)):
        dxf.line(x1, y1, x2, y2, u"0", target=out)
    dxf.solid([(1.4, -4.2), (0.2, -4.6), (1.0, -5.5)], u"0", target=out)


def draw_lamps(dxf, out):
    """insertion point on the incomer line: R / Y / B lamps to the right"""
    dxf.line(0, 0, 2.6, 0, u"0", target=out)
    for k, label in enumerate((u"R", u"Y", u"B")):
        cx = 4.0 + k * 3.0
        dxf.circle(cx, 0, 1.4, u"0", target=out)
        dxf.text(cx, -0.55, 1.1, label, u"0", align=u"center", target=out)


def draw_earth(dxf, out):
    """earth bar: bar, then the earth symbol below the insertion point"""
    dxf.line(-6, 0, 6, 0, u"0", target=out)
    dxf.line(-6, 1.2, 6, 1.2, u"0", target=out)
    dxf.line(-6, 0, -6, 1.2, u"0", target=out)
    dxf.line(6, 0, 6, 1.2, u"0", target=out)
    dxf.line(0, 0, 0, -3, u"0", target=out)
    dxf.line(-3, -3, 3, -3, u"0", target=out)
    dxf.line(-2, -4, 2, -4, u"0", target=out)
    dxf.line(-1, -5, 1, -5, u"0", target=out)


SYMBOLS = ((u"breaker", draw_breaker), (u"isolator", draw_isolator),
           (u"db", draw_db), (u"mfm", draw_mfm), (u"spd", draw_spd),
           (u"lamps", draw_lamps), (u"earth", draw_earth))

# ---- layout (drawing units = mm, schematic at 1:1) --------------------------
WAY = 36.0                 # distance between outgoing ways (at least)
SYMBOL_Y = 86.0            # load symbol base above the busbar (at least)
DASH_Y = 34.0              # dashed board outline crossing the feeders
MFM_Y = 22.0               # MFM on an outgoing way
TOP_SPACE = 115.0          # room above the busbar (labels)
BOARD_GAP = 30.0           # between boards stacked in one drawing
H_NAME, H_LOAD, H_BRK, H_CABLE, H_BUS, H_BOX = 2.5, 2.3, 2.3, 2.1, 2.4, 2.2
TEXT_H = {u"name": H_NAME, u"load": H_LOAD, u"brk": H_BRK, u"cable": H_CABLE,
          u"bus": H_BUS, u"box": H_BOX, u"fed": H_BRK}


def wrap(text, width=14):
    words, lines = (text or u"").split(), [u""]
    for word in words:
        if lines[-1] and len(lines[-1]) + 1 + len(word) > width:
            lines.append(word)
        else:
            lines[-1] = (lines[-1] + u" " + word).strip()
    return [line for line in lines if line]


def load_text(kw, kva):
    """'9.30 kVA' (or kW, as DRAWING_LOAD_UNIT; the other one when the
    load has no value in that unit)"""
    if DRAWING_LOAD_UNIT.lower() == u"kva" and (kva or not kw):
        return u"{} kVA".format(fixed(kva or 0.0))
    if kw or not kva:
        return u"{} kW".format(fixed(kw or 0.0))
    return u"{} kVA".format(fixed(kva))


def incomer_poles(board):
    return {u"4P": u"TP", u"3P": u"TP", u"2P": u"SP", u"1P": u"SP"}.get(
        board[u"pole"], board[u"pole"] or u"TP")


def layout(drawing, board=None):
    """distances that depend on the symbol sizes (built-in: the constants)
    and on what the board's ways have (MFM, starter and ELS boxes)"""
    sym = drawing.symbols
    brk, iso, dbb, mfm = [sym.box(r) for r in (u"breaker", u"isolator",
                                               u"db", u"mfm")]
    out = {u"brk": brk}
    out[u"way"] = max(WAY, brk[2] - brk[0] + 26.0, iso[2] - iso[0] + 12.0,
                      dbb[2] - dbb[0] + 12.0)
    out[u"mfm_y"] = max(MFM_Y, brk[3] - mfm[1] + 2.0)
    out[u"dash_y"] = max(DASH_Y, out[u"mfm_y"] + mfm[3] + 4.0)
    # above the breaker: MFM, starter box (VFD / DOL ...), ELS box - each
    # at one height for the whole board, only when a way has one
    ways = [r for r in (board or {}).get(u"rows", ())
            if r[u"kind"] == u"load"]
    heights = dict(TEXT_H)
    heights.update(getattr(sym, u"heights", None) or {})
    hb = heights[u"brk"]
    out[u"box_h"] = box_h = hb * 2.2
    top = brk[3]
    if any(r.get(u"mfm") == u"YES" for r in ways):
        top = out[u"mfm_y"] + mfm[3]
    floor = max(top, brk[3] + 0.6 + hb + box_h * 0.25)  # above MCCB text
    for key in (u"starter", u"els"):
        if any(r.get(key) not in (None, u"", u"NO") for r in ways):
            out[key + u"_y"] = floor + max(2.5, box_h * 0.75) + box_h / 2.0
            floor = top = out[key + u"_y"] + box_h / 2.0
    out[u"stack_top"] = top
    if top > brk[3] and top + 14.0 > out[u"dash_y"]:
        out[u"dash_y"] = top + 14.0
    # the riser between the dashed outline and the load symbols: long
    # enough for the longest cable / ECC text of the board (fire rated
    # wording is long) so it never runs into the isolator / DB symbol
    longest = 0.0
    for r in ways:
        for kind in (u"cable", u"ecc"):
            try:
                value = drawing_cable(sym, board, r, kind)
            except Exception:
                value = r.get(kind) or u""
            longest = max(longest, len(value or u"") * heights[u"cable"] *
                          0.72)
    below = -min(0.0, sym.box(u"isolator")[1], sym.box(u"db")[1])
    out[u"ups_text"] = hu = hb * 1.15
    out[u"ups_h"] = hu + max(3.4, hu * 1.47) + 2 * max(1.6, hu * 0.7)
    ups = out[u"ups_h"] + UPS_GAP if any(is_ups_row(r) for r in ways) \
        else 0.0
    out[u"symbol_y"] = max(SYMBOL_Y, out[u"dash_y"] + 52.0,
                           out[u"dash_y"] + longest + 16.0 + below) + ups
    out[u"sym_top"] = max(sym.top(u"isolator"), sym.top(u"db"))
    out[u"top_space"] = TOP_SPACE + (out[u"symbol_y"] - SYMBOL_Y) + \
        (out[u"sym_top"] - 6.0)
    return out


def free_text_y(sym, role, y, start, used):
    """first free text line next to a block: below its attribute texts
    when some values went into them"""
    span = sym.attr_span(role) if used else None
    return min(start, y + span[0] - 3.4) if span else start


def fits(text, width, height=H_NAME):
    return len(text or u"") * height * 0.62 <= width


def amps(value):
    return (fmt(value) + u"A") if value is not None else u""


def kilo_amps(value):
    return (fmt(value) + u"kA") if value is not None else u""


# ---- UPS fed boards (USMDB ...): two MCCB + MFM feeders -> UPS -> board ----
UPS_SIZES = (1, 2, 3, 5, 10, 15, 20, 30, 40, 50, 60, 80, 100, 120, 160, 200,
             250, 300, 400, 500, 600, 800)               # kVA
UPS_MARGIN = 1.25          # UPS size: the next size >= TCL x 1.25
#                            (14 -> 20, 33.56 -> 50, 44.44 -> 60 kVA)
UPS_FEEDERS = 2            # feeders to a UPS fed board: 2, or 1 (one MCCB)
UPS_GAP = 9.0              # dashed outline -> bottom of the UPS box


def is_ups_row(row):
    """a load fed through a UPS: USMDB / UDB / UPSDB ... in its name, or
    UPS in the name / type of outgoing / remarks"""
    if row.get(u"kind") != u"load":
        return False
    tokens = [t for t in re.split(r"[^A-Z0-9]+",
                                  (row.get(u"name") or u"").upper()) if t]
    if u"UPS" in tokens or any(
            re.match(r"^U(SMDB|SDB|MDB|DB|PSDB|PDB|LDB)\d*$", t)
            for t in tokens):
        return True
    other = u" ".join((row.get(u"fed") or u"", row.get(u"remarks") or u""))
    return bool(re.search(r"\bUPS\b", other.upper()))


def ups_kva(rows):
    """the UPS size: 'UPS 50kVA' in the remarks, else the next size at or
    above TCL x UPS_MARGIN"""
    for r in rows:
        remarks = (r.get(u"remarks") or u"").upper()
        found = re.search(r"(\d+(?:\.\d+)?)\s*KVA", remarks)
        if found and u"UPS" in remarks:
            return float(found.group(1))
    need = max([r.get(u"kva") or 0.0 for r in rows] + [0.0]) * UPS_MARGIN
    for size in UPS_SIZES:
        if size >= need - 1e-6:
            return float(size)
    return float(math.ceil(need / 100.0) * 100)


def ups_name(rows):
    """the UPS's own name: UPS-B3-B02-01 in the remarks / type of outgoing,
    else from the board name (USMDB-B3-B01-01 -> UPS-B3-B01-01)"""
    for r in rows:
        for field in (u"remarks", u"fed"):
            found = re.search(r"\bUPS[-_][A-Z0-9][A-Z0-9_-]*",
                              (r.get(field) or u"").upper())
            if found:
                return found.group(0)
    name = (rows[0].get(u"name") or u"").strip()
    parts = re.split(r"([^A-Za-z0-9]+)", name)
    for k, part in enumerate(parts):
        if re.match(r"^U(SMDB|SDB|MDB|DB|PSDB|PDB|LDB)\d*$", part.upper()):
            parts[k] = u"UPS"
            return u"".join(parts).upper()
    return u""


def ups_items(rows):
    """[(row, partner)]: partner None for an ordinary way; a UPS load gets
    two feeders (two rows of the same name one after the other: UPS input
    + bypass; one row: both feeders get its MCCB)"""
    out, i = [], 0
    while i < len(rows):
        row = rows[i]
        partner = None
        if is_ups_row(row):
            partner = row
            if i + 1 < len(rows) and is_ups_row(rows[i + 1]) and \
                    norm(rows[i + 1][u"name"]) == norm(row[u"name"]):
                partner = rows[i + 1]
                i += 1
        out.append((row, partner))
        i += 1
    return out


def ups_feeders(partner):
    """how many way places an item takes: 2 for a UPS load (unless one
    feeder only is ticked), else 1"""
    return 2 if partner is not None and UPS_FEEDERS != 1 else 1


def draw_ups_way(dxf, board, row, partner, x0, oy, by, lift, lay, H,
                 layers):
    """a UPS fed load (USMDB): its feeders - each in its own way place, MCCB
    and MFM as any way - up to one UPS box above the dashed outline (UPS
    50kVA / UPS-B3-B02-01), then one line up to the board symbol with the
    cable (left) and ECC (right); name, TCL and MDL on top"""
    text, circuit, symbol = layers
    sym = dxf.symbols
    brk, way = lay[u"brk"], lay[u"way"]

    def step(height):
        return max(3.4, height * 1.47)
    feeders = [(row, x0)] if ups_feeders(partner) == 1 else \
        [(row, x0), (partner, x0 + way)]
    cx = (feeders[0][1] + feeders[-1][1]) / 2.0
    ups_bottom = oy + lay[u"dash_y"] + UPS_GAP
    ups_top = ups_bottom + lay[u"ups_h"]
    sy = oy + lay[u"symbol_y"]
    for r, x in feeders:
        if lift > 0 and by + brk[1] > oy:
            dxf.line(x, oy, x, by + brk[1], circuit)
        used = dxf.insert(u"breaker", x, by, symbol, {
            u"type": r[u"breaker"], u"rating": None, u"poles": r[u"pole"],
            u"ka": kilo_amps(r.get(u"fault"))})
        texts = [v for f, v in ((u"type", r[u"breaker"]),
                                (u"rating", amps(r[u"rating"])),
                                (u"poles", r[u"pole"]))
                 if f not in used and v]
        y = free_text_y(sym, u"breaker", by, by + brk[3] + 0.6, used)
        for k, value in enumerate(texts):
            dxf.text(x + brk[2] + 0.8, y - k * step(H[u"brk"]), H[u"brk"],
                     value, text)
        dxf.line(x, by + brk[3], x, ups_bottom, circuit)
        if r[u"mfm"] == u"YES":
            dxf.insert(u"mfm", x, by + lay[u"mfm_y"], symbol, {})
    # the UPS box: its size and its name inside
    hu = lay[u"ups_text"]
    lines = [u"UPS {}kVA".format(fmt(ups_kva([row, partner])))]
    name = ups_name([row, partner])
    if name:
        lines.append(name)
    need = max(len(t) for t in lines) * hu * 0.72 + hu * 2.0
    half = max(need / 2.0, (feeders[-1][1] - feeders[0][1]) / 2.0 +
               way * 0.3, way * 0.38)
    for x1, y1, x2, y2 in ((cx - half, ups_bottom, cx + half, ups_bottom),
                           (cx + half, ups_bottom, cx + half, ups_top),
                           (cx + half, ups_top, cx - half, ups_top),
                           (cx - half, ups_top, cx - half, ups_bottom)):
        dxf.line(x1, y1, x2, y2, symbol)
    total = hu + (len(lines) - 1) * step(hu)
    first = (ups_bottom + ups_top) / 2.0 + total / 2.0 - hu
    for k, value in enumerate(lines):
        dxf.text(cx, first - k * step(hu), hu, value, text, align=u"center")
    # one line up to the board symbol (your USMDB block, else a box with a
    # bow tie)
    dxf.line(cx, ups_top, cx, sy, circuit)
    kva = row[u"kva"] or partner[u"kva"]
    kw = row[u"kw"] or partner[u"kw"]
    tcl = load_text(kw, kva)
    mdl_kva = row.get(u"mdl_kva") or partner.get(u"mdl_kva")
    mdl = load_text(None if mdl_kva is None or not kva else
                    (kw or 0.0) * mdl_kva / kva, mdl_kva) \
        if mdl_kva else u""
    used = set()
    if sym.mapped(u"usmdb"):
        b = sym.box(u"usmdb")
        used = dxf.insert(u"usmdb", cx - (b[0] + b[2]) / 2.0, sy - b[1],
                          symbol, {u"name": None, u"tcl": tcl}) or set()
        sym_h = b[3] - b[1]
    else:
        w, sym_h = 4.6, 3.6
        l, rgt, t = cx - w, cx + w, sy + sym_h
        for x1, y1, x2, y2 in ((l, sy, rgt, sy), (rgt, sy, rgt, t),
                               (rgt, t, l, t), (l, t, l, sy)):
            dxf.line(x1, y1, x2, y2, symbol)
        mid = sy + sym_h / 2.0
        dxf.solid([(l, t), (rgt, t), (cx, mid)], symbol)
        dxf.solid([(l, sy), (rgt, sy), (cx, mid)], symbol)
    # cable (left of the line) and ECC (right): middle of the line between
    # the UPS box and the board symbol
    cable = drawing_cable(sym, board, row, u"cable")
    ecc = drawing_cable(sym, board, row, u"ecc")
    for value, tx in ((cable, cx - 0.9), (ecc, cx + 0.9 + H[u"cable"])):
        if not value:
            continue
        length = len(value) * H[u"cable"] * 0.72
        if length + 8.0 <= sy - ups_top:
            dxf.text(tx, (ups_top + sy) / 2.0, H[u"cable"], value, text,
                     align=u"center", rotation=90.0)
        else:
            dxf.text(tx, ups_top + 3.0, H[u"cable"], value, text,
                     rotation=90.0)
    # name, TCL and MDL above the symbol
    label_y = sy + max(sym_h, lay[u"sym_top"]) + 3.5
    pitch = H[u"load"] * 3.9 / 2.3
    if mdl:
        dxf.text(cx, label_y, H[u"load"], u"MDL : " + mdl, text,
                 align=u"center")
        label_y += pitch
    if u"tcl" not in used:
        dxf.text(cx, label_y, H[u"load"], u"TCL : " + tcl, text,
                 align=u"center")
        label_y += pitch
    for line_text in reversed(wrap(row[u"name"].upper())):
        dxf.text(cx, label_y, H[u"name"], line_text, text, align=u"center")
        label_y += H[u"name"] * 1.48


def draw_board(dxf, board, oy=0.0):
    """One board with its busbar at y = oy. -> lowest y used."""
    text, circuit, symbol = u"JR-SCH-TEXT", u"JR-SCH-CIRCUIT", \
        u"JR-SCH-SYMBOL"
    sym = dxf.symbols
    lay = layout(dxf, board)
    H = dict(TEXT_H)                             # text heights: yours / ours
    H.update(getattr(sym, u"heights", None) or {})
    labels = getattr(sym, u"labels", None) or {}

    def step(height):                            # line to line
        return max(3.4, height * 1.47)
    way, brk = lay[u"way"], lay[u"brk"]
    items = ups_items(board[u"rows"])
    starts, places = [], 0                       # a UPS load: 2 way places
    for row, partner in items:
        starts.append(places * way)
        places += ups_feeders(partner)
    count = max(1, places)
    last_x = (count - 1) * way
    # the breakers (with the MFM, starter and ELS boxes above them, when
    # the board has any) in the middle between the busbar and the dashed
    # outline - all at one height
    stack_top = lay[u"stack_top"]
    lift = max(0.0, (lay[u"dash_y"] - brk[1] - stack_top) / 2.0)
    by = oy + lift                               # breaker insertion point
    for i, (row, partner) in enumerate(items):
        x = starts[i]
        if partner is not None:
            draw_ups_way(dxf, board, row, partner, x, oy, by, lift, lay, H,
                         (text, circuit, symbol))
            continue
        kind = row[u"kind"]
        rating = amps(row[u"rating"])
        if lift > 0 and by + brk[1] > oy:        # busbar up to the breaker
            dxf.line(x, oy, x, by + brk[1], circuit)
        # the rating is always written as text next to the MCCB (a RATING
        # attribute of your block is left empty - it did not always show)
        used = dxf.insert(u"breaker", x, by, symbol, {
            u"type": row[u"breaker"], u"rating": None,
            u"poles": row[u"pole"], u"ka": kilo_amps(row.get(u"fault"))})
        texts = [v for f, v in ((u"type", row[u"breaker"]),
                                (u"rating", rating),
                                (u"poles", row[u"pole"]))
                 if f not in used and v]
        y = free_text_y(sym, u"breaker", by, by + brk[3] + 0.6, used)
        for k, value in enumerate(texts):
            dxf.text(x + brk[2] + 0.8, y - k * step(H[u"brk"]), H[u"brk"],
                     value, text)
        show_name = True
        if kind == u"load":
            # the line stops at the starter / ELS boxes (VFD, ELS1 ...) and
            # goes on above them - never through the box and its text
            gaps = []
            for key in (u"starter", u"els"):
                if row.get(key) not in (None, u"", u"NO") and \
                        lay.get(key + u"_y") is not None:
                    yc = by + lay[key + u"_y"]
                    tag_box(dxf, x, yc, row[key], H[u"brk"], lay[u"box_h"],
                            symbol)
                    gaps.append((yc - lay[u"box_h"] / 2.0,
                                 yc + lay[u"box_h"] / 2.0))
            y_from = by + brk[3]
            for g_low, g_high in sorted(gaps):
                if g_low > y_from:
                    dxf.line(x, y_from, x, g_low, circuit)
                y_from = max(y_from, g_high)
            if oy + lay[u"symbol_y"] > y_from:
                dxf.line(x, y_from, x, oy + lay[u"symbol_y"], circuit)
            if row[u"mfm"] == u"YES":
                dxf.insert(u"mfm", x, by + lay[u"mfm_y"], symbol, {})
            tcl = load_text(row[u"kw"], row[u"kva"])
            cable = drawing_cable(sym, board, row, u"cable")
            ecc = drawing_cable(sym, board, row, u"ecc")
            used = dxf.insert(u"db" if row[u"db"] else u"isolator", x,
                              oy + lay[u"symbol_y"], symbol, {
                                  u"name": row[u"name"] if fits(
                                      row[u"name"], way - 6.0, H[u"name"])
                                  else None,
                                  u"tcl": tcl, u"cable": cable, u"ecc": ecc,
                                  u"rating": None, u"poles": row[u"pole"]})
            # isolator rating right of the isolator (40A) - always as text
            # (a RATING attribute of your isolator block is left empty)
            if not row[u"db"] and u"rating" not in used:
                iso_amps = amps(row.get(u"isolator") or row[u"rating"])
                if iso_amps:
                    box = sym.box(u"isolator")
                    dxf.text(x + box[2] + 1.0, oy + lay[u"symbol_y"] +
                             (box[1] + box[3]) / 2.0 - H[u"brk"] / 2.0,
                             H[u"brk"], iso_amps, text)
            # cable (left of the line) and ECC (right): in the middle of the
            # line between the dashed outline and the load symbol
            low = oy + lay[u"dash_y"]
            high = oy + lay[u"symbol_y"] + min(0.0, sym.box(
                u"db" if row[u"db"] else u"isolator")[1])
            for key, value, tx in (
                    (u"cable", cable, x - 0.9),
                    (u"ecc", ecc, x + 0.9 + H[u"cable"])):
                if key in used or not value:
                    continue
                length = len(value) * H[u"cable"] * 0.72
                if length + 8.0 <= high - low:
                    dxf.text(tx, (low + high) / 2.0, H[u"cable"], value,
                             text, align=u"center", rotation=90.0)
                else:                            # too long: from the bottom
                    dxf.text(tx, low + 4.0, H[u"cable"], value, text,
                             rotation=90.0)
            label_y = oy + lay[u"symbol_y"] + lay[u"sym_top"] + 3.5
            if u"tcl" not in used:
                dxf.text(x, label_y, H[u"load"], u"TCL : " + tcl, text,
                         align=u"center")
                label_y += H[u"load"] * 3.9 / 2.3
            show_name = u"name" not in used
        elif kind in (u"spare", u"space"):         # line with an arrow
            top = oy + lay[u"symbol_y"]
            dxf.line(x, by + brk[3], x, top + 2.0, circuit)
            dxf.solid([(x - 1.3, top + 2.0), (x + 1.3, top + 2.0),
                       (x, top + 6.0)], circuit)
            label_y = top + 8.5
        else:
            label_y = by + brk[3] + 3.6
        if show_name:
            for line_text in reversed(wrap(row[u"name"].upper())):
                dxf.text(x, label_y, H[u"name"], line_text, text,
                         align=u"center")
                label_y += H[u"name"] * 1.48
    # busbar text (the busbar itself below, once the SPD place is known)
    dxf.text(-12.0, oy - 2.2 - H[u"bus"], H[u"bus"], board[u"busbar"], text)
    bus_y = oy - 2.2 - H[u"bus"] * 2.5            # 2nd line: oy - 8.2
    dxf.text(-12.0, bus_y, H[u"bus"], BUSBAR_MATERIAL, text)
    # board box
    box_lines = [board[u"name"],
                 u"TCL = " + load_text(board[u"kw"], board[u"kva"]).replace(
                     u" ", u""),
                 u"MDL = " + load_text(board[u"mdl_kw"],
                                       board[u"mdl_kva"]).replace(u" ", u"")]
    if board.get(u"fos"):
        box_lines.append(u"FOS= " + board[u"fos"])
    if board.get(u"location"):
        box_lines.append(u"LOC : " + board[u"location"])
    # the box grows with the text height (yours can be bigger than ours):
    # room left / right, above the first and below the last line
    # (fonts like Arial stand higher than the text height and the first
    # line must stay clear of the top line / the left edge)
    hb = H[u"box"]
    wide = max(1.0, (getattr(sym, u"look", None) or {}).get(u"width") or 1.0)
    pad_x, pad_y, pitch = max(2.0, hb * 1.2), max(2.2, hb * 1.15), \
        max(hb + 1.6, hb * 1.75)
    box_w = max(46.0, max(len(t) for t in box_lines) * hb * 0.8 * wide +
                2 * pad_x)
    # drawn at the bottom of the dashed outline (below), once its height is
    # known; it must stay below the busbar text
    box_h = 2 * pad_y + hb + (len(box_lines) - 1) * pitch
    box_room = bus_y - max(5.8, hb * 2.0) - box_h  # lowest top -> bottom
    # incomer below the busbar: MFM, MCCB (rating / poles / kA), lamps, feed
    mfm, lamps = sym.box(u"mfm"), sym.box(u"lamps")
    spd, earth = sym.box(u"spd"), sym.box(u"earth")
    # in the middle of the busbar, between the two middle ways; right of
    # the board box and the busbar text
    bus_text = max(len(board[u"busbar"] or u""), len(BUSBAR_MATERIAL)) * \
        H[u"bus"] * 0.68
    middle = last_x / 2.0 + (way / 2.0 if count % 2 else 0.0)
    xi = max(-17.0 + box_w + 14.0, -12.0 + bus_text + 6.0, middle)
    values = ((u"type", board[u"breaker"]), (u"rating", amps(board[u"rating"])),
              (u"poles", incomer_poles(board)))   # no kA at the incomer
    if sym.mapped(u"incomer"):                   # one block: MFM+MCCB+lamps
        group = sym.box(u"incomer")
        top_y = oy - 3.0
        dxf.line(xi, oy, xi, top_y, circuit)
        used = dxf.insert(u"incomer", xi, top_y, symbol, dict(values, ka=u""))
        texts = [v for f, v in values if f not in used and v]
        y = top_y + (group[1] + group[3]) / 2.0 + 1.7 * len(texts) - 2.4
        for k, value in enumerate(texts):
            dxf.text(xi + brk[2] + 0.8, y - k * step(H[u"brk"]), H[u"brk"],
                     value, text)
        brk_y = top_y + group[1]                 # the feed goes on from here
        lamps_low = brk_y
        right = group[2]
    else:
        mfm_y = oy - max(8.0, mfm[3] + 1.5)
        brk_y = min(oy - 26.4, mfm_y + mfm[1] - 2.0 - brk[3])
        dxf.line(xi, oy, xi, brk_y + brk[3], circuit)
        dxf.insert(u"mfm", xi, mfm_y, symbol, {})
        used = dxf.insert(u"breaker", xi, brk_y, symbol, dict(values, ka=u""))
        texts = [v for f, v in values if f not in used and v]
        y = free_text_y(sym, u"breaker", brk_y, brk_y + brk[3] - 2.4, used)
        for k, value in enumerate(texts):
            dxf.text(xi + brk[2] + 0.8, y - k * step(H[u"brk"]), H[u"brk"],
                     value, text)
        lamps_y = brk_y - max(6.0, lamps[3] + 2.0)
        dxf.insert(u"lamps", xi, lamps_y, symbol, {})
        lamps_low = lamps_y + lamps[1]
        right = mfm[2]
    # SPD next to the incomer
    xs = xi + max(way * 0.75, right + 6.0 - spd[0], brk[2] + 14.0 - spd[0])
    # busbar (the setting, else as wide as yours, else 0.8) - long enough
    # for the SPD
    bus_w = sym.busbar_width() if hasattr(sym, u"busbar_width") else 0.8
    shape = sym.busbar_shape() if hasattr(sym, u"busbar_shape") else u"line"
    bx0, bx1, by0, by1 = -13.0, max(last_x + 13.0, xs + spd[2] + 6.0), \
        oy - bus_w / 2.0, oy + bus_w / 2.0
    if shape == u"rect" and bus_w > 0:
        dxf.pline([(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)], 0.0,
                  u"JR-SCH-BUSBAR", closed=True)
    elif shape == u"solid" and bus_w > 0:            # DXF corner order
        dxf.solid([(bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1)],
                  u"JR-SCH-BUSBAR")
    else:
        dxf.pline([(bx0, oy), (bx1, oy)], bus_w, u"JR-SCH-BUSBAR")
    used = dxf.insert(u"spd", xs, oy, symbol, {u"spd": board[u"spd"],
                                               u"type": board[u"spd"]})
    spd_low = oy + spd[1]
    if not used:
        lines = [board[u"spd"]] if u"SPD" in (board[u"spd"] or u"").upper() \
            else [u"SPD", board[u"spd"]]
        mcb = labels[u"spd_mcb"][0] if u"spd_mcb" in labels else None
        own = own_texts(sym, u"spd")
        if own:                  # your SPD block writes texts itself: only
            rest = [v for v in ([mcb] if mcb else []) + lines   # the rest,
                    if v and not said(own, v)]                  # under them
            beside = [t[0] for t in own if t[0] >= spd[2] - t[2] * 0.5]
            tx = xs + (min(beside) if beside else spd[2] + 1.1)
            ty = oy + min(t[1] for t in own) - step(H[u"brk"])
            for k, value in enumerate(rest):
                dxf.text(tx, ty - k * step(H[u"brk"]), H[u"brk"], value,
                         text)
                spd_low = min(spd_low, ty - k * step(H[u"brk"]))
        else:
            for k, value in enumerate(lines):
                dxf.text(xs + spd[2] + 1.1, oy + spd[1] * 0.6 - k * step(
                    H[u"brk"]), H[u"brk"], value, text)
            if mcb:                              # e.g. 63A, 3P MCB
                dxf.text(xs + spd[2] + 1.1, oy + spd[1] * 0.25, H[u"brk"],
                         mcb, text)
    # dashed board outline: as far under your incomer group as in your
    # drawing, else below everything
    box_gap = max(3.0, hb * 1.5)                 # box to the outline bottom
    fit_left = box_room - box_gap      # lowest outline with the box at left
    box_x = -17.0
    low = min(fit_left, lamps_low - 6.6, spd_low - 8.2)
    # your incomer group: the outline crosses it just above its end (the
    # cable break ~), else where it does in your drawing
    cut = None
    if sym.mapped(u"incomer"):
        cut = sym.end_cut(u"incomer") if hasattr(sym, u"end_cut") else None
        if cut is None:
            cut = learned_offset(sym, u"incomer_low")
    group_cut = cut is not None
    if group_cut:
        low = min(lamps_low + cut, spd_low - 3.0)
        if low > fit_left:
            # no room for the board box under the busbar text: right of
            # the SPD, else the outline goes lower
            spd_w = max(len(board[u"spd"] or u""), 12) * H[u"brk"] * 0.72
            box_x = xs + spd[2] + 1.1 + spd_w + 8.0
            if low + box_gap + box_h > oy - max(3.0, hb * 1.5):
                low, box_x = fit_left, -17.0
    # board box (name, TCL, MDL ...) at the bottom of the outline
    bottom = low + box_gap
    top = bottom + box_h
    dxf.pline([(box_x, top), (box_x + box_w, top), (box_x + box_w, bottom),
               (box_x, bottom)], 0.0, text, closed=True)
    for k, value in enumerate(box_lines):
        dxf.text(box_x + pad_x, top - pad_y - hb - k * pitch, hb, value,
                 text)
    left, right = -22.0, max(last_x + 18.0, bx1 + 5.0, xs + spd[2] + 17.5)
    if box_x > -17.0:                            # box right: earth bar after
        right = max(right, box_x + box_w + (earth[2] - earth[0]) + 16.0)
    dxf.pline([(left, oy + lay[u"dash_y"]), (right, oy + lay[u"dash_y"]),
               (right, low), (left, low)], 0.0, u"JR-SCH-BOUNDARY",
              closed=True, ltype=u"DASHED")
    # earth bar: on the outline's corner as in your drawing, else inside it
    at = learned_offset(sym, u"earth_at") if sym.mapped(u"earth") else None
    if at:
        xe = right - at[0] - earth[2]
        ye = low + at[1] - earth[1]
    else:
        earth_top = low + max(10.2, earth[3] - earth[1] + 1.0)
        xe = right - max(12.0, earth[2] + 4.0)
        ye = earth_top - earth[3]
    earth_label, below = labels.get(u"earth") or (u"EARTH BAR", False)
    used = dxf.insert(u"earth", xe, ye, symbol, {u"name": earth_label})
    lowest = min(low, ye + earth[1])
    if not used and not said(own_texts(sym, u"earth"), earth_label):
        cx = xe + (earth[0] + earth[2]) / 2.0
        if below:                                # as in your drawing
            lowest -= 2.0 + H[u"brk"]
            dxf.text(cx, lowest, H[u"brk"], earth_label, text,
                     align=u"center")
        else:
            dxf.text(cx, ye + earth[3] + 1.4, H[u"brk"], earth_label, text,
                     align=u"center")
    # incoming feed: your group's own end when it crosses the outline,
    # else a line through the outline with a tick
    if group_cut and lamps_low < low - 0.5:
        feed_y = lamps_low                       # your group's end, clear
    else:                                        # of the outline
        start = lamps_low if group_cut else brk_y
        feed_y = low - max(5.0, H[u"fed"] * 2.0)
        dxf.line(xi, start, xi, feed_y, circuit)
        dxf.line(xi - 1.5, feed_y, xi + 1.5, feed_y, circuit)
    # FED FROM: below the feed's end, well clear of the dashed outline
    fed_y = min(feed_y, low - 4.0) - max(2.5, H[u"fed"] * 1.3) - H[u"fed"]
    if board.get(u"fed"):
        dxf.text(xi, fed_y, H[u"fed"], u"FED FROM " + board[u"fed"], text,
                 align=u"center")
    return min(fed_y - 6.0, lowest - 4.0)


def tag_box(dxf, x, y, value, height, box_h, layer):
    """a box with its text (VFD, DOL, ELS1 ...) centred on the line at x"""
    half = (len(value) * height * 0.72 + height * 1.4) / 2.0
    top, bottom = y + box_h / 2.0, y - box_h / 2.0
    for x1, y1, x2, y2 in ((x - half, bottom, x + half, bottom),
                           (x + half, bottom, x + half, top),
                           (x + half, top, x - half, top),
                           (x - half, top, x - half, bottom)):
        dxf.line(x1, y1, x2, y2, layer)
    dxf.text(x, y - height / 2.0, height, value, layer, align=u"center")


def own_texts(sym, role):
    return sym.own_texts(role) if hasattr(sym, u"own_texts") else []


def learned_offset(sym, name):
    return sym.offset(name) if hasattr(sym, u"offset") else None


def said(own, value):
    """every word of value is already in the block's own texts"""
    have = set(w for t in own for w in re.findall(r"[A-Z0-9]+",
                                                    t[3].upper()))
    words = re.findall(r"[A-Z0-9]+", (value or u"").upper())
    return bool(words) and all(w in have for w in words)


def make_drawing(boards, drawing):
    """Draw the boards (stacked top to bottom) on a Dxf, LibraryDxf or Svg."""
    for key, draw in SYMBOLS:
        drawing.define_block(key, draw)
    oy, low = 0.0, None
    for board in boards:
        if low is not None:
            oy = low - BOARD_GAP - layout(drawing, board)[u"top_space"]
        low = draw_board(drawing, board, oy)
    return drawing


# ---- the all-boards file as sheets: boards in rows inside a frame -----------
SHEET_SIZE = (841.0, 594.0)    # drawn frame (A1) when you have no frame block
SHEET_GAP_X = 12.0             # between boards in a row
SHEET_GAP_Y = 16.0             # between rows
SHEET_SPACE = 60.0             # between frames (side by side)


class Measure(object):
    """takes the drawing calls of draw_board and keeps only the extents"""

    def __init__(self, symbols):
        self.symbols = symbols
        self.box = [None, None, None, None]

    def _grow(self, x, y):
        b = self.box
        b[0] = x if b[0] is None else min(b[0], x)
        b[1] = y if b[1] is None else min(b[1], y)
        b[2] = x if b[2] is None else max(b[2], x)
        b[3] = y if b[3] is None else max(b[3], y)

    def line(self, x1, y1, x2, y2, layer, ltype=None, target=None):
        self._grow(x1, y1)
        self._grow(x2, y2)

    def circle(self, x, y, r, layer, target=None):
        self._grow(x - r, y - r)
        self._grow(x + r, y + r)

    def arc(self, x, y, r, start, end, layer, target=None):
        self.circle(x, y, r, layer)

    def solid(self, points, layer, target=None):
        for x, y in points:
            self._grow(x, y)

    def pline(self, points, width, layer, closed=False, ltype=None):
        for x, y in points:
            self._grow(x, y)

    def text(self, x, y, height, value, layer, align=u"left", rotation=0.0,
             target=None):
        value = re.sub(r"[\r\n]+", u" ", u"{}".format(value)).strip()
        if not value:
            return
        width = len(value) * height * 0.62
        if rotation:
            self._grow(x - height, y)
            self._grow(x, y + width)
            return
        left = x - (width if align == u"right" else width / 2.0
                    if align == u"center" else 0.0)
        self._grow(left, y)
        self._grow(left + width, y + height)

    def define_block(self, role, draw):
        pass

    def insert(self, role, x, y, layer, values=None):
        x0, y0, x1, y1 = self.symbols.box(role)
        self._grow(x + x0, y + y0)
        self._grow(x + x1, y + y1)
        if not self.symbols.mapped(role):
            return set()
        return attribute_values(self.symbols.parts[role][1],
                                values or {})[1]


class Shifted(object):
    """passes the drawing calls on, moved dx to the right"""

    def __init__(self, drawing, dx):
        self._drawing = drawing
        self._dx = dx
        self.symbols = drawing.symbols

    def __getattr__(self, name):
        return getattr(self._drawing, name)

    def line(self, x1, y1, x2, y2, layer, ltype=None, target=None):
        return self._drawing.line(x1 + self._dx, y1, x2 + self._dx, y2,
                                  layer, ltype=ltype, target=target)

    def solid(self, points, layer, target=None):
        return self._drawing.solid([(x + self._dx, y) for x, y in points],
                                   layer, target=target)

    def circle(self, x, y, r, layer, target=None):
        return self._drawing.circle(x + self._dx, y, r, layer, target=target)

    def arc(self, x, y, r, start, end, layer, target=None):
        return self._drawing.arc(x + self._dx, y, r, start, end, layer,
                                 target=target)

    def pline(self, points, width, layer, closed=False, ltype=None):
        return self._drawing.pline([(x + self._dx, y) for x, y in points],
                                   width, layer, closed=closed, ltype=ltype)

    def text(self, x, y, height, value, layer, align=u"left", rotation=0.0,
             target=None):
        return self._drawing.text(x + self._dx, y, height, value, layer,
                                  align=align, rotation=rotation,
                                  target=target)

    def insert(self, role, x, y, layer, values=None):
        return self._drawing.insert(role, x + self._dx, y, layer, values)


def board_extent(board, symbols):
    """(x0, y0, x1, y1) of a board drawn at (0, 0)"""
    measure = Measure(symbols)
    low = draw_board(measure, board, 0.0)
    x0, y0, x1, y1 = [v or 0.0 for v in measure.box]
    return x0, min(y0, low), x1, y1


def sheet_layout(extents, frame, table, margin):
    """[(frame number, x, y)] - where each board's (0, 0) goes: in rows
    left to right inside the frame (frame = (width, height), its top left
    corner at (frame number * (width + space), 0)), a new row when the row
    is full, a new frame when the frame is full; the table (width, height)
    keeps the top right corner free. -> (places, frames used)"""
    fw, fh = frame
    tw, th = table or (0.0, 0.0)
    places = []
    k, cx, ry, row_h = 0, None, None, 0.0

    def start(k):
        left = k * (fw + SHEET_SPACE) + margin
        return left, -margin
    left, top = start(k)
    cx, ry = left, top
    for x0, y0, x1, y1 in extents:
        w, h = x1 - x0, y1 - y0

        def limit(ry, h):
            right = k * (fw + SHEET_SPACE) + fw - margin
            if tw and ry - h < top and ry > top - th - SHEET_GAP_Y:
                return right - tw - SHEET_GAP_X
            return right
        if cx > left and cx + w > limit(ry, h):          # row full
            ry -= row_h + SHEET_GAP_Y
            cx, row_h = left, 0.0
        if ry - h < -fh + margin and not (cx == left and ry == top):
            k += 1                                        # frame full
            left, top = start(k)
            cx, ry, row_h = left, top, 0.0
        if cx == left and tw and cx + w > limit(ry, h) and ry == top:
            # too wide next to the table: below it
            ry = top - th - SHEET_GAP_Y
        places.append((k, cx - x0, ry - y1))
        cx += w + SHEET_GAP_X
        row_h = max(row_h, h)
    return places, k + 1


def make_sheets(boards, drawing):
    """all boards in frames (your frame block, else an A1 frame), each
    frame with your table block in its top right corner"""
    for key, draw in SYMBOLS:
        drawing.define_block(key, draw)
    sym = drawing.symbols
    extents = [board_extent(b, sym) for b in boards]
    frame_box = sym.box(u"frame") if sym.mapped(u"frame") else None
    table_box = sym.box(u"table") if sym.mapped(u"table") else None
    if frame_box is not None:
        fw, fh = frame_box[2] - frame_box[0], frame_box[3] - frame_box[1]
        margin = max(6.0, 0.025 * min(fw, fh))
    else:
        fw, fh = SHEET_SIZE
        margin = 12.0
        widest = max([e[2] - e[0] for e in extents] + [0.0]) + 2 * margin
        tallest = max([e[3] - e[1] for e in extents] + [0.0]) + 2 * margin
        fw, fh = max(fw, widest), max(fh, tallest)
    table = None
    if table_box is not None:
        table = (table_box[2] - table_box[0], table_box[3] - table_box[1])
    places, frames = sheet_layout(extents, (fw, fh), table, margin)
    for board, (k, ox, oy) in zip(boards, places):
        draw_board(Shifted(drawing, ox), board, oy)
    for k in range(frames):
        fx = k * (fw + SHEET_SPACE)
        if frame_box is not None:
            drawing.insert(u"frame", fx - frame_box[0], -frame_box[3],
                           u"JR-SCH-FRAME", {})
        else:
            drawing.pline([(fx, 0.0), (fx + fw, 0.0), (fx + fw, -fh),
                           (fx, -fh)], 0.0, u"JR-SCH-FRAME", closed=True)
        if table_box is not None:
            drawing.insert(u"table", fx + fw - margin - table_box[2],
                           -margin - table_box[3], u"JR-SCH-FRAME", {})
    return drawing


def write_dxf(boards, path, symbols=None, sheets=False):
    """built-in symbols: a new R12 DXF; your blocks: a copy of your DXF.
    sheets: the boards in rows inside frames (make_sheets)"""
    make = make_sheets if sheets else make_drawing
    if symbols is not None and symbols.library is not None:
        make(boards, LibraryDxf(symbols)).save(path)
    else:
        drawing = Dxf()
        if symbols is not None:
            drawing.symbols = symbols
        make(boards, drawing).save(path)


# ---- preview: the same drawing as SVG (output window / any browser) ----------
class Svg(object):
    """Takes the same calls as Dxf and gives an SVG picture of the drawing:
    dark background, white lines - as on the AutoCAD screen."""
    SCALE = 2.6                    # px per mm
    MARGIN = 14.0                  # px
    BACK, INK = u"#2b303b", u"#eef1f6"

    def __init__(self, symbols=None):
        self.symbols = symbols or Symbols()
        self.items = []
        self.blocks = {}
        self.origin = None
        self.box = [None, None, None, None]

    def _at(self, x, y, target):
        if target is not None and self.origin is not None:
            x, y = x + self.origin[0], y + self.origin[1]
        b = self.box
        b[0] = x if b[0] is None else min(b[0], x)
        b[1] = y if b[1] is None else min(b[1], y)
        b[2] = x if b[2] is None else max(b[2], x)
        b[3] = y if b[3] is None else max(b[3], y)
        return float(x), float(y)

    def define_block(self, role, draw):
        self.blocks[role] = draw

    def insert(self, role, x, y, layer, values=None):
        if self.symbols.mapped(role):
            return self._block(role, x, y, layer, values or {})
        self.origin = (x, y)
        try:
            self.blocks[role](self, self.items)
        finally:
            self.origin = None
        return set()

    def _block(self, role, x, y, layer, values):
        """a block of your file: its lines and texts, attributes filled"""
        sym = self.symbols
        prims, attdefs, _ = sym.parts[role]
        ax, ay = sym.anchor[role]
        f = sym.k[role] / sym.scale

        def at(px, py):
            return x + (px - ax) * f, y + (py - ay) * f
        for p in prims:
            if p[0] == u"p":
                pts = [self._at(tx, ty, None)
                       for tx, ty in (at(px, py) for px, py in p[1])]
                self.items.append((u"poly", pts, p[2], p[4] * f, False,
                                   p[3]))
            else:
                tx, ty = at(p[1], p[2])
                self.text(tx, ty, p[3] * f, p[4], layer, align=p[5],
                          rotation=p[6])
        texts, used = attribute_values(attdefs, values)
        for a, value in zip(attdefs, texts):
            if a.invisible or not value:
                continue
            tx, ty = at(a.x, a.y)
            self.text(tx, ty, a.h * f, value, layer, align=a.align,
                      rotation=a.rot)
        return used

    def line(self, x1, y1, x2, y2, layer, ltype=None, target=None):
        a, b = self._at(x1, y1, target), self._at(x2, y2, target)
        self.items.append((u"poly", [a, b], False, 0.0,
                           bool(ltype or u"BOUNDARY" in layer), False))

    def circle(self, x, y, r, layer, target=None):
        self.items.append((u"circle", self._at(x, y, target), r))

    def arc(self, x, y, r, start, end, layer, target=None):
        self.items.append((u"arc", self._at(x, y, target), r, start, end))

    def solid(self, points, layer, target=None):
        points = list(points)
        if len(points) == 4:                     # DXF corner order
            points = [points[0], points[1], points[3], points[2]]
        self.items.append((u"poly", [self._at(x, y, target)
                                     for x, y in points], True, 0.0, False,
                           True))

    def pline(self, points, width, layer, closed=False, ltype=None):
        self.items.append((u"poly", [self._at(x, y, None) for x, y in points],
                           closed, width, bool(ltype), False))

    def text(self, x, y, height, value, layer, align=u"left", rotation=0.0,
             target=None):
        value = re.sub(r"[\r\n]+", u" ", u"{}".format(value)).strip()
        if not value:
            return
        x, y = self._at(x, y, target)
        width = len(value) * height * 0.62
        if rotation:
            self._at(x - height, y + width, None)
        else:
            self._at(x + (width if align == u"left" else width / 2.0), y +
                     height, None)
            self._at(x - (width if align == u"right" else width / 2.0
                          if align == u"center" else 0.0), y, None)
        self.items.append((u"text", (x, y), height, value, align, rotation))

    def markup(self):
        x0, y0, x1, y1 = [v or 0.0 for v in self.box]
        s, m = self.SCALE, self.MARGIN
        w, h = (x1 - x0) * s + 2 * m, (y1 - y0) * s + 2 * m
        px = lambda x: (x - x0) * s + m
        py = lambda y: (y1 - y) * s + m
        out = [u'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %.0f '
               u'%.0f" width="100%%" style="max-width:%.0fpx;background:%s">'
               % (w, h, w, self.BACK),
               u'<rect x="0" y="0" width="%.0f" height="%.0f" fill="%s"/>'
               % (w, h, self.BACK)]
        ink = self.INK
        for item in self.items:
            kind = item[0]
            if kind == u"poly":
                _, pts, closed, width, dashed, filled = item
                points = u" ".join(u"%.1f,%.1f" % (px(x), py(y))
                                   for x, y in pts)
                tag = u"polygon" if closed else u"polyline"
                out.append(u'<%s points="%s" fill="%s" stroke="%s" '
                           u'stroke-width="%.2f"%s/>' % (
                               tag, points, ink if filled else u"none", ink,
                               max(1.0, width * s),
                               u' stroke-dasharray="14,7"' if dashed
                               else u""))
            elif kind == u"circle":
                (x, y), r = item[1], item[2]
                out.append(u'<circle cx="%.1f" cy="%.1f" r="%.1f" fill="none" '
                           u'stroke="%s" stroke-width="1"/>' % (
                               px(x), py(y), r * s, ink))
            elif kind == u"arc":
                (x, y), r, a0, a1 = item[1], item[2], item[3], item[4]
                span = (a1 - a0) % 360.0
                p0 = (x + r * math.cos(math.radians(a0)),
                      y + r * math.sin(math.radians(a0)))
                p1 = (x + r * math.cos(math.radians(a1)),
                      y + r * math.sin(math.radians(a1)))
                out.append(u'<path d="M %.1f %.1f A %.1f %.1f 0 %d 0 %.1f '
                           u'%.1f" fill="none" stroke="%s" stroke-width="1"/>'
                           % (px(p0[0]), py(p0[1]), r * s, r * s,
                              1 if span > 180 else 0, px(p1[0]), py(p1[1]),
                              ink))
            elif kind == u"text":
                (x, y), height, value, align, rotation = item[1:]
                anchor = {u"left": u"start", u"center": u"middle",
                          u"right": u"end"}[align]
                turn = (u' transform="rotate(%.0f %.1f %.1f)"' % (
                    -rotation, px(x), py(y))) if rotation else u""
                out.append(u'<text x="%.1f" y="%.1f" font-family="Arial" '
                           u'font-size="%.1f" fill="%s" text-anchor="%s"%s>'
                           u'%s</text>' % (px(x), py(y), height * s / 0.72,
                                           ink, anchor, turn,
                                           xml_escape(value)))
        out.append(u'</svg>')
        return u"".join(out)


def preview_svg(boards, symbols=None):
    return make_drawing(boards, Svg(symbols)).markup()


# =============================================================================
# Your own CAD blocks: a DXF of your schematic / blocks drawing
# (AutoCAD: SAVEAS -> AutoCAD 2018 DXF - Revit can not read a DWG).
# The schematic is written into a copy of that file and uses its blocks.
# =============================================================================
ROLE_ORDER = [u"breaker", u"isolator", u"db", u"mfm", u"spd", u"lamps",
              u"earth", u"incomer"]
ROLE_LABELS = {u"breaker": u"MCCB / breaker",
               u"isolator": u"Isolator (load end)",
               u"db": u"DB (load end)",
               u"mfm": u"MFM meter",
               u"spd": u"SPD",
               u"lamps": u"Indicator lamps R Y B",
               u"earth": u"Earth bar",
               u"incomer": u"Incomer group (MFM + MCCB + lamps)",
               u"frame": u"Sheet frame (all boards file)",
               u"table": u"Table in each frame (top right)",
               u"usmdb": u"UPS fed board (USMDB, load end)"}
# the all-boards DXF: boards in rows inside your frame, a new frame when one
# is full, your table in the top right corner of every frame
SHEET_ROLES = [u"frame", u"table", u"usmdb"]
SHEET_EMPTY = {u"frame": u"(drawn frame - A1 size)",
               u"table": u"(no table)",
               u"usmdb": u"(built-in symbol - box with a bow tie)"}
BUILTIN = u"(built-in symbol)"
NO_GROUP = u"(none - MFM, MCCB, lamps drawn one by one)"
ARROW_BLOCKS = set(u"_" + n.upper() for n in (
    u"ClosedBlank", u"Closed", u"Dot", u"ArchTick", u"Oblique", u"Open",
    u"Origin", u"Origin2", u"Open90", u"Open30", u"DotSmall", u"DotBlank",
    u"Small", u"BoxBlank", u"BoxFilled", u"DatumBlank", u"DatumFilled",
    u"Integral", u"None", u"ClosedFilled"))
TEXT_HEIGHT = 2.3          # our usual text height - your drawing's sets scale
# role -> (whole words in the block name, text anywhere in the name)
ROLE_WORDS = [
    (u"spd", (u"SPD", u"TVSS"), (u"SURGE", u"ARREST")),
    (u"mfm", (u"MFM", u"KWH", u"CT", u"EM", u"METER"), (u"METER", u"MFM")),
    (u"lamps", (u"RYB", u"LAMP", u"LAMPS", u"IND", u"LED"),
     (u"LAMP", u"INDICAT", u"PILOT")),
    (u"earth", (u"EB", u"ETH", u"GND", u"PE", u"EARTH"),
     (u"EARTH", u"GROUND")),
    (u"breaker", (u"MCCB", u"MCB", u"ACB", u"RCBO", u"CB", u"BRK", u"CBR"),
     (u"BREAKER", u"MCCB")),
    (u"isolator", (u"ISO", u"ISOL", u"DS", u"SW", u"ISOLATOR"),
     (u"ISOLAT", u"DISCONNECT", u"SWITCH")),
    (u"db", (u"PANEL", u"BOARD"), (u"PANEL", u"BOARD", u"DISTRIBUTION")),
    (u"incomer", (u"INCOMER", u"INCOMING", u"INCOMMER", u"INC", u"MAIN"),
     (u"INCOM",)),
    (u"frame", (u"FRAME", u"BORDER", u"SHEET", u"TITLE", u"TB", u"A0", u"A1",
                u"A2", u"A3"), (u"FRAME", u"BORDER", u"TITLE")),
    (u"table", (u"TABLE", u"TBL", u"LEGEND", u"NOTES", u"NOTE", u"KEY",
                u"ABBREVIATIONS"), (u"TABLE", u"LEGEND", u"NOTE", u"ABBREV",
                                    u"SCHEDULE")),
    (u"usmdb", (u"USMDB", u"UDB", u"UPSDB", u"USDB", u"UPS"), (u"USMDB",
                                                             u"UPSDB")),
]
# texts next to a block in your drawing -> what the block is
USAGE_TESTS = [
    (u"breaker", re.compile(r"\b(MCCB|MCB|ACB|RCBO|RCCB|ELCB)S?\b")),
    (u"load", re.compile(r"\bTCL\b")),
    (u"spd", re.compile(r"\bSPD\b|SURGE")),
    (u"earth", re.compile(r"EARTH")),
    (u"mfm", re.compile(r"\b(MFM|PMD|KWH|METER)\b")),
    (u"lamps", re.compile(r"\b(LAMPS?|RYB)\b|INDICATION")),
    (u"incomer", re.compile(r"FED\s*FROM|INCOM")),
]
USAGE_OF_ROLE = {u"breaker": u"breaker", u"isolator": u"load", u"db": u"load",
                 u"mfm": u"mfm", u"spd": u"spd", u"lamps": u"lamps",
                 u"earth": u"earth", u"incomer": u"incomer",
                 u"frame": u"frame", u"table": u"table",
                 u"usmdb": u"load"}
# attribute tag (letters / digits, lower case) -> the value we put in it
FIELD_TESTS = [
    (u"ecc", lambda t: u"ecc" in t),
    (u"cable", lambda t: u"cable" in t or u"wire" in t),
    (u"tcl", lambda t: u"tcl" in t or u"kw" in t or u"kva" in t or
     u"connected" in t or u"demand" in t or u"total" in t),
    (u"ka", lambda t: t.endswith(u"ka") or u"fault" in t or
     u"breaking" in t or u"icu" in t or u"ics" in t),
    (u"poles", lambda t: u"pole" in t or t in (u"p", u"ph", u"phase",
                                              u"phases", u"sptp", u"nop")),
    (u"spd", lambda t: u"spd" in t or u"class" in t),
    (u"rating", lambda t: u"rat" in t or u"amp" in t or u"trip" in t or
     u"current" in t or u"size" in t or t in (u"a", u"in", u"at", u"af",
                                               u"ir")),
    (u"type", lambda t: u"type" in t or t in (u"cb", u"device", u"brk",
                                              u"breaker", u"mccb", u"mcb")),
    (u"name", lambda t: u"name" in t or u"desc" in t or u"equip" in t or
     u"feeder" in t or u"load" in t or u"title" in t or u"ref" in t or
     u"label" in t or t in (u"id", u"tag")),
]


def fl(value, default=0.0):
    """float or default (IronPython: float(None) is a .NET error, not a
    TypeError - so None is checked first and every error caught)"""
    if value is None:
        return default
    try:
        return float(value)
    except Exception:
        return default


class Raw(object):
    """A value already in the file's own encoding (written as it is)."""
    __slots__ = ("text",)

    def __init__(self, text):
        self.text = text


def read_latin1(path):
    """The file as text, one character per byte. Opened with sharing, so a
    file that AutoCAD (or anything else) has open can still be read."""
    try:
        import System
    except ImportError:
        System = None
    if System is not None:
        try:
            stream = System.IO.FileStream(
                path, System.IO.FileMode.Open, System.IO.FileAccess.Read,
                System.IO.FileShare.ReadWrite | System.IO.FileShare.Delete)
            try:
                memory = System.IO.MemoryStream()
                stream.CopyTo(memory)
                return System.Text.Encoding.GetEncoding(28591).GetString(
                    memory.ToArray())
            finally:
                stream.Dispose()
        except Exception as error:
            try:
                with io.open(path, "rb") as f:
                    return f.read().decode("latin-1")
            except Exception:
                raise error
    with io.open(path, "rb") as f:
        return f.read().decode("latin-1")


class DxfFile(object):
    """An ASCII DXF as code / value lines. The bytes are kept as they are
    (one character per byte): only what is read is decoded, only what is
    added is encoded - the rest of the file is written back unchanged."""

    def __init__(self, path):
        text = read_latin1(path)
        if text.startswith(u"AutoCAD Binary DXF"):
            raise ValueError(u"this is a binary DXF - save it again as a "
                             u"normal (ASCII) DXF")
        if text.startswith(u"\xef\xbb\xbf"):
            text = text[3:]
        lines = text.split(u"\n")
        lines = [l[:-1] if l.endswith(u"\r") else l for l in lines]
        codes = []
        for k in range(len(lines) // 2):
            try:
                code = int(lines[2 * k])
            except Exception:
                raise ValueError(u"not a DXF text file (line {}: {!r})"
                                 .format(2 * k + 1, lines[2 * k][:40]))
            codes.append(code)
            if code == 0 and lines[2 * k + 1].strip() == u"EOF":
                break
        if not codes:
            raise ValueError(u"empty file")
        self.lines = lines[:2 * len(codes)]
        self.codes = codes
        self.sections = {}
        k, n = 0, len(codes)
        while k < n - 1:
            if codes[k] == 0 and self.v(k).strip() == u"SECTION" and \
                    codes[k + 1] == 2:
                name = self.v(k + 1).strip().upper()
                end = k + 2
                while end < n and not (codes[end] == 0 and
                                       self.v(end).strip() == u"ENDSEC"):
                    end += 1
                self.sections[name] = (k + 2, end)
                k = end + 1
            else:
                k += 1
        self.header = {}
        start, end = self.sections.get(u"HEADER", (0, 0))
        name = None
        for k in range(start, end):
            if codes[k] == 9:
                name = self.v(k).strip().upper()
                self.header[name] = []
            elif name:
                self.header[name].append(k)
        self.version = (self.header_value(u"$ACADVER") or u"AC1009").upper()
        self.encoding = "utf-8"
        if self.version < u"AC1021":
            found = re.match(r"ANSI_(\d+)$", (self.header_value(
                u"$DWGCODEPAGE") or u"").strip().upper())
            self.encoding = "cp" + found.group(1) if found else "cp1252"
            try:
                u"a".encode(self.encoding)
            except Exception:
                self.encoding = "cp1252"

    def v(self, k):
        return self.lines[2 * k + 1]

    def header_value(self, name, code=None):
        for k in self.header.get(name, []):
            if code is None or self.codes[k] == code:
                return self.v(k).strip()
        return None

    def decode(self, raw):
        try:
            return (raw or u"").encode("latin-1").decode(self.encoding,
                                                         "replace")
        except Exception:
            return raw or u""

    def encode(self, text):
        text = u"{}".format(text)
        try:
            return text.encode(self.encoding).decode("latin-1")
        except Exception:
            out = []
            for ch in text:
                try:
                    out.append(ch.encode(self.encoding).decode("latin-1"))
                except Exception:
                    out.append(u"\\U+%04X" % ord(ch))
            return u"".join(out)

    def records(self, start, end):
        """(type, first pair, end pair) for each 0 group in start..end"""
        codes = self.codes
        k = start
        while k < end:
            if codes[k] != 0:
                k += 1
                continue
            j = k + 1
            while j < end and codes[j] != 0:
                j += 1
            yield self.v(k).strip().upper(), k, j
            k = j

    def pairs(self, start, end):
        return [(self.codes[k], self.lines[2 * k + 1])
                for k in range(start, end)]


def first_values(pairs):
    out = {}
    for code, value in pairs:
        if code not in out:
            out[code] = value
    return out


# ---- geometry of a block, flattened (for sizes, anchors and the preview) ----
# ("p", points, closed, filled, width, circle or None)
# ("t", x, y, height, text, align, rotation)   baseline anchor
def arc_points(cx, cy, r, a0, a1):
    sweep = (a1 - a0) % 360.0
    if sweep <= 1e-9:
        sweep = 360.0
    n = max(4, int(sweep / 10.0) + 1)
    return [(cx + r * math.cos(math.radians(a0 + sweep * i / n)),
             cy + r * math.sin(math.radians(a0 + sweep * i / n)))
            for i in range(n + 1)]


def bulge_points(verts, closed):
    """[(x, y, bulge)] -> points with the arcs"""
    out = []
    count = len(verts)
    for i in range(count):
        x1, y1, bulge = verts[i]
        out.append((x1, y1))
        if i == count - 1 and not closed:
            break
        x2, y2 = verts[(i + 1) % count][:2]
        chord = math.hypot(x2 - x1, y2 - y1)
        if abs(bulge) < 1e-9 or chord < 1e-12:
            continue
        theta = 4.0 * math.atan(bulge)
        h = (chord / 2.0) / math.tan(theta / 2.0)
        nx, ny = -(y2 - y1) / chord, (x2 - x1) / chord
        cx, cy = (x1 + x2) / 2.0 + nx * h, (y1 + y2) / 2.0 + ny * h
        r = math.hypot(x1 - cx, y1 - cy)
        a = math.atan2(y1 - cy, x1 - cx)
        n = max(2, int(abs(theta) / (math.pi / 18.0)) + 1)
        for j in range(1, n):
            t = a + theta * j / n
            out.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return out


def plain_text(text):
    """%%c / %%d / %%p codes of a TEXT"""
    text = re.sub(u"%%[uUoOkK]", u"", text or u"")
    for code, ch in ((u"%%c", u"\u00d8"), (u"%%C", u"\u00d8"),
                     (u"%%d", u"\u00b0"), (u"%%D", u"\u00b0"),
                     (u"%%p", u"\u00b1"), (u"%%P", u"\u00b1"),
                     (u"%%%", u"%")):
        text = text.replace(code, ch)
    return text


def mtext_plain(text):
    """MTEXT without its format codes; lines split at \\P"""
    text = (text or u"").replace(u"\\\\", u"\x00").replace(
        u"\\{", u"\x01").replace(u"\\}", u"\x02")
    text = re.sub(r"\\S([^;]*);", lambda m: m.group(1).replace(
        u"^", u"/").replace(u"#", u"/"), text)
    text = re.sub(r"\\[ACcFfHhQqTtWwp][^;]*;", u"", text)
    text = text.replace(u"\\P", u"\n").replace(u"\\~", u" ")
    text = re.sub(r"\\[LlOoKkNnX]", u"", text)
    text = text.replace(u"{", u"").replace(u"}", u"")
    text = text.replace(u"\x00", u"\\").replace(u"\x01", u"{").replace(
        u"\x02", u"}")
    return plain_text(text)


def text_anchor(d, kind, mirror):
    """(x, y, height, align, rotation): baseline anchor of a TEXT / ATTRIB /
    ATTDEF (d = first values)"""
    h = fl(d.get(40), 1.0)
    rot = fl(d.get(50))
    ha = int(fl(d.get(72)))
    va = int(fl(d.get(74 if kind in (u"ATTRIB", u"ATTDEF") else 73)))
    x, y = fl(d.get(10)), fl(d.get(20))
    if (ha or va) and 11 in d:
        x2, y2 = fl(d.get(11)), fl(d.get(21))
        if ha in (3, 5):
            x, y = (x + x2) / 2.0, (y + y2) / 2.0
        else:
            x, y = x2, y2
    if mirror:
        x, rot = -x, 180.0 - rot
    align = {1: u"center", 2: u"right", 3: u"center", 4: u"center",
             5: u"center"}.get(ha, u"left")
    down = {1: -0.2 * h, 2: h / 2.0, 3: h}.get(va, 0.0)
    if ha == 4:
        down = h / 2.0
    r = math.radians(rot)
    return (x + math.sin(r) * down, y - math.cos(r) * down, h, align, rot)


def matrix_apply(m, x, y):
    return (m[0] * x + m[1] * y + m[4], m[2] * x + m[3] * y + m[5])


def insert_matrix(d, base):
    """block coordinates -> parent coordinates of an INSERT"""
    ix, iy = fl(d.get(10)), fl(d.get(20))
    sx, sy = fl(d.get(41), 1.0), fl(d.get(42), 1.0)
    r = math.radians(fl(d.get(50)))
    c, s = math.cos(r), math.sin(r)
    a, b, cc, dd = c * sx, -s * sy, s * sx, c * sy
    m = [a, b, cc, dd, ix - (a * base[0] + b * base[1]),
         iy - (cc * base[0] + dd * base[1])]
    if fl(d.get(230), 1.0) < 0:                  # mirrored (OCS -Z)
        m[0], m[1], m[4] = -m[0], -m[1], -m[4]
    return m


def transform_prims(prims, m, out):
    det = abs(m[0] * m[3] - m[1] * m[2])
    k = math.sqrt(det) if det > 0 else 1.0
    for p in prims:
        if p[0] == u"p":
            circle = p[5]
            if circle is not None:
                cx, cy = matrix_apply(m, circle[0], circle[1])
                circle = (cx, cy, circle[2] * k)
            out.append((u"p", [matrix_apply(m, x, y) for x, y in p[1]],
                        p[2], p[3], p[4] * k, circle))
        else:
            x, y = matrix_apply(m, p[1], p[2])
            r = math.radians(p[6])
            dx = m[0] * math.cos(r) + m[1] * math.sin(r)
            dy = m[2] * math.cos(r) + m[3] * math.sin(r)
            out.append((u"t", x, y, p[3] * k, p[4], p[5],
                        math.degrees(math.atan2(dy, dx))))


class _Cursor(object):
    def __init__(self, pairs, i):
        self.p, self.i = pairs, i

    def peek(self):
        return self.p[self.i][0] if self.i < len(self.p) else None

    def num(self, code):
        if self.peek() != code:
            raise ValueError(u"hatch: {} expected".format(code))
        self.i += 1
        return fl(self.p[self.i - 1][1])


def hatch_prims(pairs, mirror, out):
    """solid filled hatch -> filled outlines"""
    d = first_values(pairs)
    if int(fl(d.get(70))) != 1:
        return                                   # patterns: not drawn
    i = 0
    while i < len(pairs) and pairs[i][0] != 91:
        i += 1
    cur = _Cursor(pairs, i)
    for _ in range(int(cur.num(91))):
        flags = int(cur.num(92))
        pts = []
        if flags & 2:                            # polyline path
            has_bulge = int(cur.num(72))
            cur.num(73)
            verts = []
            for _ in range(int(cur.num(93))):
                x, y = cur.num(10), cur.num(20)
                b = cur.num(42) if has_bulge and cur.peek() == 42 else 0.0
                verts.append((x, y, b))
            pts = bulge_points(verts, True)
        else:
            for _ in range(int(cur.num(93))):
                kind = int(cur.num(72))
                seg = []
                if kind == 1:
                    seg = [(cur.num(10), cur.num(20)),
                           (cur.num(11), cur.num(21))]
                elif kind == 2:
                    cx, cy, r = cur.num(10), cur.num(20), cur.num(40)
                    a0, a1, ccw = cur.num(50), cur.num(51), cur.num(73)
                    if ccw:
                        seg = arc_points(cx, cy, r, a0, a1)
                    else:
                        seg = list(reversed(arc_points(cx, cy, r, -a1, -a0)))
                elif kind == 3:
                    cx, cy = cur.num(10), cur.num(20)
                    mx, my = cur.num(11), cur.num(21)
                    ratio = cur.num(40)
                    a0, a1, ccw = cur.num(50), cur.num(51), cur.num(73)
                    if not ccw:
                        a0, a1 = -a1, -a0
                    sweep = (a1 - a0) % 360.0 or 360.0
                    for j in range(25):
                        t = math.radians(a0 + sweep * j / 24.0)
                        seg.append((cx + mx * math.cos(t) - my * ratio *
                                    math.sin(t), cy + my * math.cos(t) +
                                    mx * ratio * math.sin(t)))
                    if not ccw:
                        seg.reverse()
                elif kind == 4:
                    cur.num(94)
                    rational = cur.num(73)
                    cur.num(74)
                    knots, ctrl = int(cur.num(95)), int(cur.num(96))
                    for _ in range(knots):
                        cur.num(40)
                    for _ in range(ctrl):
                        seg.append((cur.num(10), cur.num(20)))
                        while cur.peek() == 42:
                            cur.num(42)
                    if rational:
                        while cur.peek() == 42:
                            cur.num(42)
                    if cur.peek() == 97:
                        fit = [(cur.num(11), cur.num(21))
                               for _ in range(int(cur.num(97)))]
                        if fit:
                            seg = fit
                        for code in (12, 22, 13, 23):
                            if cur.peek() == code:
                                cur.num(code)
                else:
                    raise ValueError(u"hatch edge {}".format(kind))
                for point in seg:
                    if not pts or abs(pts[-1][0] - point[0]) + \
                            abs(pts[-1][1] - point[1]) > 1e-9:
                        pts.append(point)
        if cur.peek() == 97:
            for _ in range(int(cur.num(97))):
                if cur.peek() == 330:
                    cur.i += 1
        if len(pts) > 2:
            if mirror:
                pts = [(-x, y) for x, y in pts]
            out.append((u"p", pts, True, True, 0.0, None))


class Attdef(object):
    """An attribute definition of a block."""

    def __init__(self, dxf, kind, k0, k1):
        pairs = dxf.pairs(k0, k1)
        d = first_values(pairs)
        self.k0, self.k1 = k0, k1
        self.tag = dxf.decode(d.get(2, u"")).strip()
        self.default = plain_text(dxf.decode(d.get(1, u"")))
        flags = int(fl(d.get(70)))
        self.invisible = bool(flags & 1)
        self.constant = bool(flags & 2)
        self.x, self.y, self.h, self.align, self.rot = text_anchor(
            d, kind, fl(d.get(230), 1.0) < 0)


class LibBlock(object):
    def __init__(self, key, raw, name, base, flags):
        self.key, self.raw, self.name = key, raw, name
        self.base, self.flags = base, flags
        self.entities = []


class BlockLibrary(object):
    """The blocks of your DXF: names, geometry, attributes; your drawing's
    extent, text height and block scales."""

    def __init__(self, path):
        self.path = path
        self.dxf = dxf = DxfFile(path)
        self.modern = dxf.version >= u"AC1012"
        self.blocks = {}
        self._geo = {}
        start, end = dxf.sections.get(u"BLOCKS", (0, 0))
        block = None
        for kind, k0, k1 in dxf.records(start, end):
            if kind == u"BLOCK":
                d = first_values(dxf.pairs(k0, k1))
                raw = (d.get(2) or d.get(3) or u"").strip()
                try:
                    shown = dxf.decode(raw)
                except Exception:
                    shown = raw
                block = LibBlock(raw.upper(), raw, shown,
                                 (fl(d.get(10)), fl(d.get(20))),
                                 int(fl(d.get(70))))
            elif kind == u"ENDBLK":
                if block is not None and block.key:
                    self.blocks[block.key] = block
                block = None
            elif block is not None:
                block.entities.append((kind, k0, k1))
        self.tables = {}
        start, end = dxf.sections.get(u"TABLES", (0, 0))
        table = None
        for kind, k0, k1 in dxf.records(start, end):
            if kind == u"TABLE":
                d = first_values(dxf.pairs(k0, k1))
                table = {u"name": (d.get(2) or u"").strip().upper(),
                         u"head": (k0, k1), u"records": [], u"end": None}
            elif kind == u"ENDTAB":
                if table is not None:
                    table[u"end"] = k0
                    self.tables[table[u"name"]] = table
                table = None
            elif table is not None:
                table[u"records"].append((kind, k0, k1))
        self.model_owner = None
        self.rep_of = {}             # *U copy of a dynamic block -> its name
        by_handle, copies = {}, []
        for kind, k0, k1 in self.table_records(u"BLOCK_RECORD"):
            pairs = dxf.pairs(k0, k1)
            d = first_values(pairs)
            name = (d.get(2) or u"").strip().upper()
            handle = (d.get(5) or u"").strip().upper()
            if name == u"*MODEL_SPACE":
                self.model_owner = (d.get(5) or u"").strip() or None
            if handle:
                by_handle[handle] = name
            if name.startswith(u"*"):
                tag = False
                for code, value in pairs:
                    if code == 1001:
                        tag = value.strip() == u"AcDbBlockRepBTag"
                    elif code == 1005 and tag:
                        copies.append((name, value.strip().upper()))
                        break
        for name, handle in copies:
            if by_handle.get(handle):
                self.rep_of[name] = by_handle[handle]
        self._box = {}
        self.handles = u"$HANDSEED" in dxf.header
        top = 0
        if self.handles:
            for k, code in enumerate(dxf.codes):
                if code == 5 or code == 105:
                    try:
                        top = max(top, int(dxf.v(k).strip(), 16))
                    except Exception:
                        pass
            try:
                top = max(top, int(dxf.header_value(u"$HANDSEED") or u"0",
                                   16) - 1)
            except Exception:
                pass
        self.next_handle = top + 1
        self._scan_model()

    # ---- tables ------------------------------------------------------
    def table_records(self, name):
        table = self.tables.get(name)
        return table[u"records"] if table else []

    def record_names(self, name):
        """table record name (upper) -> (raw name, k0, k1)"""
        out = {}
        for kind, k0, k1 in self.table_records(name):
            d = first_values(self.dxf.pairs(k0, k1))
            raw = (d.get(2) or u"").strip()
            if raw:
                out.setdefault(raw.upper(), (raw, k0, k1))
        return out

    def new_handle(self):
        handle = u"%X" % self.next_handle
        self.next_handle += 1
        return handle

    # ---- blocks ------------------------------------------------------
    def listable(self, block):
        return not block.raw.startswith(u"*") and u"|" not in block.raw and \
            not block.flags & (4 | 16 | 32) and \
            block.name.upper() not in ARROW_BLOCKS

    def block_names(self):
        names = [b.name for b in self.blocks.values()
                 if self.listable(b) and self.box(b.key) is not None]
        return sorted(names, key=lambda n: n.lower())

    def find(self, name):
        if not name:
            return None
        wanted = name.strip().lower()
        for block in self.blocks.values():
            if block.name.strip().lower() == wanted:
                return block
        return None

    def geometry(self, key, depth=0):
        """(prims, attdefs) of a block in its own coordinates"""
        if key in self._geo:
            return self._geo[key]
        block = self.blocks.get(key)
        if block is None or depth > 10:
            return [], []
        self._geo[key] = ([], [])                # guard: self reference
        self._geo[key] = self._flatten(block.entities, depth)
        return self._geo[key]

    def box(self, key):
        if key not in self._box:
            self._box[key] = prims_box(self.geometry(key)[0])
        return self._box[key]

    def nested(self, key):
        """(name, scale) of the blocks inside a block"""
        block = self.blocks.get(key)
        out = []
        for kind, k0, k1 in (block.entities if block else []):
            if kind == u"INSERT":
                d = first_values(self.dxf.pairs(k0, k1))
                name = (d.get(2) or u"").strip().upper()
                out.append((self.rep_of.get(name, name),
                            abs(fl(d.get(41), 1.0))))
        return out

    def _flatten(self, entities, depth):
        dxf = self.dxf
        prims, attdefs = [], []
        i, count = 0, len(entities)
        while i < count:
            kind, k0, k1 = entities[i]
            i += 1
            if kind in (u"POLYLINE", u"INSERT"):
                follow = []
                while i < count and entities[i][0] in (u"VERTEX",
                                                       u"ATTRIB"):
                    follow.append(entities[i])
                    i += 1
                if i < count and entities[i][0] == u"SEQEND":
                    i += 1
            if kind == u"ATTDEF":
                try:
                    attdefs.append(Attdef(dxf, kind, k0, k1))
                except Exception:
                    pass                         # one odd attribute: skipped
                continue
            try:
                pairs = dxf.pairs(k0, k1)
                d = first_values(pairs)
                if (d.get(60) or u"0").strip() == u"1":
                    continue                     # invisible
                if kind == u"INSERT":
                    self._insert(d, follow, prims, depth)
                elif kind == u"POLYLINE":
                    polyline_prims(dxf, d, follow, prims)
                elif kind == u"DIMENSION":
                    sub = self.geometry((d.get(2) or u"").strip().upper(),
                                        depth + 1)[0]
                    transform_prims(sub, [1, 0, 0, 1, 0, 0], prims)
                else:
                    entity_prims(dxf, kind, pairs, d, prims)
            except Exception:
                pass                             # one odd entity: skipped
        return prims, attdefs

    def _insert(self, d, attribs, prims, depth):
        key = (d.get(2) or u"").strip().upper()
        block = self.blocks.get(key)
        if block is None:
            return
        sub = self.geometry(key, depth + 1)[0]
        transform_prims(sub, insert_matrix(d, block.base), prims)
        for kind, k0, k1 in attribs:
            try:
                a = first_values(self.dxf.pairs(k0, k1))
                if int(fl(a.get(70))) & 1 or kind != u"ATTRIB":
                    continue
                x, y, h, align, rot = text_anchor(a, u"ATTRIB",
                                                  fl(a.get(230), 1.0) < 0)
                prims.append((u"t", x, y, h, plain_text(self.dxf.decode(
                    a.get(1, u""))), align, rot))
            except Exception:
                pass

    # ---- your drawing (model space) -------------------------------------
    def _scan_model(self):
        dxf = self.dxf
        box = [None, None, None, None]
        heights, scales, refs = [], {}, {}

        def grow(x, y):
            box[0] = x if box[0] is None else min(box[0], x)
            box[1] = y if box[1] is None else min(box[1], y)
            box[2] = x if box[2] is None else max(box[2], x)
            box[3] = y if box[3] is None else max(box[3], y)
        start, end = dxf.sections.get(u"ENTITIES", (0, 0))
        self.entities_end = end if u"ENTITIES" in dxf.sections else None
        self.ref_boxes = {}          # block -> where it is in your drawing
        self.ref_layers = {}         # block -> {layer: count}
        self.model_texts = []        # (x, y, TEXT ...) of your drawing
        self.style_use, self.ltype_use = {}, {}
        self.segments = []           # straight lines: ("h"|"v", at, a0, a1, look)
        self.closed = []             # closed polylines: (box, look)
        self.solids = []             # SOLIDs: (box, look)
        heavy = None
        for kind, k0, k1 in dxf.records(start, end):
            if heavy is not None:
                if kind == u"VERTEX":
                    heavy[1].append((k0, k1))
                else:
                    try:
                        self._scan_heavy(heavy[0], heavy[1])
                    except Exception:
                        pass
                    heavy = None
            if kind == u"POLYLINE":
                heavy = ((k0, k1), [])
            try:
                self._scan_one(kind, k0, k1, grow, heights, scales, refs)
            except Exception:
                pass                             # one odd entity: skipped
        self.model_box = box if box[0] is not None else None
        self.model_heights = heights
        self.ref_count = refs
        self.ref_scales = scales
        self._usage = None

    def _scan_one(self, kind, k0, k1, grow, heights, scales, refs):
        dxf = self.dxf
        pairs = dxf.pairs(k0, k1)
        d = first_values(pairs)
        if (d.get(67) or u"0").strip() == u"1":
            return                               # paper space
        ltype = (d.get(6) or u"").strip().upper()
        if ltype:
            self.ltype_use[ltype] = self.ltype_use.get(ltype, 0) + 1
        if kind in (u"TEXT", u"MTEXT", u"ATTRIB"):
            if fl(d.get(40)) > 0:
                heights.append(fl(d.get(40)))
            if kind != u"ATTRIB":
                style = (d.get(7) or u"STANDARD").strip().upper()
                self.style_use[style] = self.style_use.get(style, 0) + 1
            value = u"".join(v for c, v in pairs if c == 3) + \
                (d.get(1) or u"")
            if value.strip():
                self.model_texts.append((
                    fl(d.get(10)), fl(d.get(20)), value.upper(), value, kind,
                    fl(d.get(40)), (d.get(7) or u"STANDARD").strip().upper(),
                    fl(d.get(41), 1.0) if kind == u"TEXT" else 1.0,
                    (d.get(8) or u"0").strip(), (d.get(62) or u"").strip()))
        if kind in (u"LINE", u"LWPOLYLINE"):
            if kind == u"LINE":
                look = entity_look(d)
                points = [(fl(d.get(10)), fl(d.get(20))),
                          (fl(d.get(11)), fl(d.get(21)))]
                closed = False
            else:
                look = entity_look(d, poly_width(pairs, d))
                xs = [fl(v) for c, v in pairs if c == 10]
                ys = [fl(v) for c, v in pairs if c == 20]
                points = list(zip(xs, ys))
                closed = bool(int(fl(d.get(70))) & 1)
            self._add_path(points, closed, look)
        if kind == u"SOLID":
            xs = [fl(d.get(c)) for c in (10, 11, 12, 13) if d.get(c)]
            ys = [fl(d.get(c)) for c in (20, 21, 22, 23) if d.get(c)]
            if xs and ys:
                self.solids.append(((min(xs), min(ys), max(xs), max(ys)),
                                    entity_look(d, 0.0)))
        if kind == u"INSERT":
            key = (d.get(2) or u"").strip().upper()
            usage = self.rep_of.get(key, key)
            refs[usage] = refs.get(usage, 0) + 1
            layer = (d.get(8) or u"0").strip()
            found = self.ref_layers.setdefault(usage, {})
            found[layer] = found.get(layer, 0) + 1
            scales.setdefault(usage, []).append(abs(fl(d.get(41), 1.0)))
            block = self.blocks.get(key)
            inner = self.box(key) if block is not None else None
            if inner is not None:
                m = insert_matrix(d, block.base)
                corners = [matrix_apply(m, x, y) for x, y in (
                    (inner[0], inner[1]), (inner[2], inner[1]),
                    (inner[2], inner[3]), (inner[0], inner[3]))]
                for x, y in corners:
                    grow(x, y)
                found = self.ref_boxes.setdefault(usage, [])
                if len(found) < 60:
                    xs = [c[0] for c in corners]
                    ys = [c[1] for c in corners]
                    found.append((min(xs), min(ys), max(xs), max(ys)))
                return
        mirror = fl(d.get(230), 1.0) < 0 and kind not in (
            u"LINE", u"ELLIPSE", u"SPLINE", u"MTEXT", u"3DFACE",
            u"LEADER", u"DIMENSION")
        xs = [fl(v) for c, v in pairs if 10 <= c <= 18 and not (
            c == 11 and kind in (u"ELLIPSE", u"MTEXT"))]
        ys = [fl(v) for c, v in pairs if 20 <= c <= 28 and not (
            c == 21 and kind in (u"ELLIPSE", u"MTEXT"))]
        r = fl(d.get(40)) if kind in (u"CIRCLE", u"ARC") else 0.0
        for x, y in zip(xs, ys):
            x = -x if mirror else x
            grow(x - r, y - r)
            grow(x + r, y + r)

    def _add_path(self, points, closed, look):
        """straight horizontal / vertical pieces and closed outlines of a
        line or polyline of your drawing"""
        ends = points + ([points[0]] if closed and points else [])
        for (x1, y1), (x2, y2) in zip(ends, ends[1:]):
            if abs(y1 - y2) <= 1e-6 * max(1.0, abs(x2 - x1)) and x1 != x2:
                self.segments.append((u"h", y1, min(x1, x2), max(x1, x2),
                                      look))
            elif abs(x1 - x2) <= 1e-6 * max(1.0, abs(y2 - y1)) and \
                    y1 != y2:
                self.segments.append((u"v", x1, min(y1, y2), max(y1, y2),
                                      look))
        if closed and len(points) >= 4:
            xs = [pt[0] for pt in points]
            ys = [pt[1] for pt in points]
            self.closed.append(((min(xs), min(ys), max(xs), max(ys)), look))

    def _scan_heavy(self, head, vertices):
        """an old-style POLYLINE (POLYLINE + VERTEX ... SEQEND)"""
        dxf = self.dxf
        pairs = dxf.pairs(head[0], head[1])
        d = first_values(pairs)
        flags = int(fl(d.get(70)))
        if (d.get(67) or u"0").strip() == u"1" or flags & (16 | 64):
            return                               # paper space / mesh
        points, widths = [], [fl(d.get(40)), fl(d.get(41))]
        for k0, k1 in vertices:
            v = first_values(dxf.pairs(k0, k1))
            if int(fl(v.get(70))) & 16:
                continue                         # spline frame point
            points.append((fl(v.get(10)), fl(v.get(20))))
            widths += [fl(v.get(40)), fl(v.get(41))]
        self._add_path(points, bool(flags & 1),
                       entity_look(d, max(widths) if widths else 0.0))

    def insert_scale(self, key, depth=0):
        """the scale your drawing inserts this block at (most used); for a
        block only used inside another block: that one's scale; else 1"""
        found = sorted(s for s in self.ref_scales.get(key, []) if s > 0)
        if found:
            return found[len(found) // 2]
        if depth < 4:
            for parent in sorted(self.ref_scales):
                for name, scale in self.nested(parent):
                    if name == key and scale > 0:
                        return scale * self.insert_scale(parent, depth + 1)
        return 1.0


def polyline_prims(dxf, d, vertices, out):
    flags = int(fl(d.get(70)))
    if flags & (16 | 64):
        return                                   # mesh / polyface
    verts = []
    for kind, k0, k1 in vertices:
        v = first_values(dxf.pairs(k0, k1))
        if int(fl(v.get(70))) & 16:
            continue                             # spline frame point
        verts.append((fl(v.get(10)), fl(v.get(20)), fl(v.get(42))))
    pts = bulge_points(verts, bool(flags & 1))
    if not flags & 8 and fl(d.get(230), 1.0) < 0:
        pts = [(-x, y) for x, y in pts]
    if len(pts) > 1:
        out.append((u"p", pts, bool(flags & 1), False,
                    fl(d.get(40)), None))


def entity_prims(dxf, kind, pairs, d, out):
    mirror = fl(d.get(230), 1.0) < 0
    sign = -1.0 if mirror else 1.0
    if kind == u"LINE":
        out.append((u"p", [(fl(d.get(10)), fl(d.get(20))),
                           (fl(d.get(11)), fl(d.get(21)))], False, False,
                    0.0, None))
    elif kind in (u"CIRCLE", u"ARC"):
        cx, cy, r = fl(d.get(10)), fl(d.get(20)), fl(d.get(40))
        if kind == u"CIRCLE":
            pts = arc_points(cx, cy, r, 0.0, 360.0)
        else:
            pts = arc_points(cx, cy, r, fl(d.get(50)), fl(d.get(51)))
        pts = [(sign * x, y) for x, y in pts]
        out.append((u"p", pts, kind == u"CIRCLE", False, 0.0,
                    (sign * cx, cy, r) if kind == u"CIRCLE" else None))
    elif kind == u"LWPOLYLINE":
        verts = []
        for code, value in pairs:
            if code == 10:
                verts.append([fl(value), 0.0, 0.0])
            elif code == 20 and verts:
                verts[-1][1] = fl(value)
            elif code == 42 and verts:
                verts[-1][2] = fl(value)
        closed = bool(int(fl(d.get(70))) & 1)
        pts = [(sign * x, y) for x, y in bulge_points(verts, closed)]
        if len(pts) > 1:
            out.append((u"p", pts, closed, False, fl(d.get(43)), None))
    elif kind in (u"SOLID", u"TRACE", u"3DFACE"):
        corners = []
        for i in range(4):
            if 10 + i in d:
                corners.append((fl(d.get(10 + i)), fl(d.get(20 + i))))
        if len(corners) < 3:
            return
        if kind == u"3DFACE":
            out.append((u"p", corners, True, False, 0.0, None))
            return
        if len(corners) == 4:
            corners = [corners[0], corners[1], corners[3], corners[2]]
        out.append((u"p", [(sign * x, y) for x, y in corners], True, True,
                    0.0, None))
    elif kind == u"ELLIPSE":
        cx, cy = fl(d.get(10)), fl(d.get(20))
        mx, my = fl(d.get(11)), fl(d.get(21))
        ratio = fl(d.get(40), 1.0)
        nx, ny = (my * ratio, -mx * ratio) if mirror else \
            (-my * ratio, mx * ratio)
        t0, t1 = fl(d.get(41)), fl(d.get(42), 2 * math.pi)
        if t1 <= t0:
            t1 += 2 * math.pi
        n = max(8, int((t1 - t0) / (math.pi / 24.0)))
        pts = [(cx + math.cos(t) * mx + math.sin(t) * nx,
                cy + math.cos(t) * my + math.sin(t) * ny)
               for t in (t0 + (t1 - t0) * i / n for i in range(n + 1))]
        out.append((u"p", pts, abs(t1 - t0 - 2 * math.pi) < 1e-6, False,
                    0.0, None))
    elif kind in (u"SPLINE", u"LEADER"):
        fit = [(fl(v), 0.0) for c, v in pairs if c == 11]
        fit_y = [fl(v) for c, v in pairs if c == 21]
        ctrl = [(fl(v), 0.0) for c, v in pairs if c == 10]
        ctrl_y = [fl(v) for c, v in pairs if c == 20]
        if len(fit) > 1 and len(fit) == len(fit_y):
            pts = [(x, y) for (x, _), y in zip(fit, fit_y)]
        else:
            pts = [(x, y) for (x, _), y in zip(ctrl, ctrl_y)]
        if len(pts) > 1:
            out.append((u"p", pts, kind == u"SPLINE" and
                        bool(int(fl(d.get(70))) & 1), False, 0.0, None))
    elif kind in (u"TEXT", u"ATTRIB"):
        if kind == u"ATTRIB" and int(fl(d.get(70))) & 1:
            return
        x, y, h, align, rot = text_anchor(d, kind, mirror)
        out.append((u"t", x, y, h, plain_text(dxf.decode(d.get(1, u""))),
                    align, rot))
    elif kind == u"MTEXT":
        text = u"".join(dxf.decode(v) for c, v in pairs if c == 3) + \
            dxf.decode(d.get(1, u""))
        lines = mtext_plain(text).split(u"\n")
        h = fl(d.get(40), 1.0)
        attach = int(fl(d.get(71), 1.0))
        if 11 in d:
            rot = math.degrees(math.atan2(fl(d.get(21)), fl(d.get(11))))
        else:
            rot = fl(d.get(50))
        step = h * 1.667
        total = h + (len(lines) - 1) * step
        top = {1: 0.0, 2: 0.0, 3: 0.0, 4: total / 2.0, 5: total / 2.0,
               6: total / 2.0}.get(attach, total)
        align = (u"left", u"center", u"right")[(attach - 1) % 3]
        r = math.radians(rot)
        x0, y0 = fl(d.get(10)), fl(d.get(20))
        for i, line in enumerate(lines):
            down = h + i * step - top
            out.append((u"t", x0 + math.sin(r) * down,
                        y0 - math.cos(r) * down, h, line, align, rot))
    elif kind == u"HATCH":
        hatch_prims(pairs, mirror, out)


def prims_box(prims):
    """extents of the lines (texts only when there is nothing else)"""
    box = [None, None, None, None]
    for p in prims:
        if p[0] == u"p":
            for x, y in p[1]:
                box[0] = x if box[0] is None else min(box[0], x)
                box[1] = y if box[1] is None else min(box[1], y)
                box[2] = x if box[2] is None else max(box[2], x)
                box[3] = y if box[3] is None else max(box[3], y)
    if box[0] is None:
        for p in prims:
            if p[0] == u"t" and p[4].strip():
                w = len(p[4]) * p[3] * 0.62
                for x, y in ((p[1] - w, p[2]), (p[1] + w, p[2] + p[3])):
                    box[0] = x if box[0] is None else min(box[0], x)
                    box[1] = y if box[1] is None else min(box[1], y)
                    box[2] = x if box[2] is None else max(box[2], x)
                    box[3] = y if box[3] is None else max(box[3], y)
    if box[0] is None or (box[2] - box[0] <= 0 and box[3] - box[1] <= 0):
        return None
    return tuple(box)


# ---- which block is which symbol ---------------------------------------------
def role_score(role, name):
    upper = (name or u"").upper()
    tokens = re.findall(r"[A-Z]+|[0-9]+", upper)
    score = 0
    for key, words, inside in ROLE_WORDS:
        if key != role:
            continue
        if any(t in words for t in tokens):
            score += 3
        if any(w in upper for w in inside):
            score += 2
    if role == u"db" and any(re.match(r"^[A-Z]{0,3}DB$", t) for t in tokens):
        score += 3
    return score


def usage_scores(library):
    """block key -> {test: share of its places in your drawing with such a
    text next to it} - e.g. 'TCL' above the load end symbol, 'MCCB' next to
    the breakers, 'FED FROM' under the incomer"""
    if getattr(library, u"_usage", None) is not None:
        return library._usage
    out = {}
    library._usage = out
    texts = getattr(library, u"model_texts", None) or []
    heights = sorted(h for h in library.model_heights if h > 0)
    if not texts or not heights:
        return out
    th = heights[len(heights) // 2]
    cell = th * 8.0
    grid = {}
    for i, item in enumerate(texts):
        x, y = item[0], item[1]
        grid.setdefault((int(math.floor(x / cell)),
                         int(math.floor(y / cell))), []).append(i)
    for key, boxes in library.ref_boxes.items():
        counts = {}
        for x0, y0, x1, y1 in boxes:
            m = max(x1 - x0, y1 - y0, th)
            side = min(0.75 * m, 6.0 * th)
            rx0, rx1 = x0 - side, x1 + side
            ry0, ry1 = y0 - side, y1 + min(2.0 * m, 10.0 * th)
            c0, c1 = int(math.floor(rx0 / cell)), int(math.floor(rx1 / cell))
            r0, r1 = int(math.floor(ry0 / cell)), int(math.floor(ry1 / cell))
            if (c1 - c0 + 1) * (r1 - r0 + 1) > 400:
                break                            # a frame or a whole sheet
            found = set()
            for cx in range(c0, c1 + 1):
                for cy in range(r0, r1 + 1):
                    for i in grid.get((cx, cy), ()):
                        x, y, value = texts[i][:3]
                        if not (rx0 <= x <= rx1 and ry0 <= y <= ry1):
                            continue
                        for test, pattern in USAGE_TESTS:
                            if test not in found and pattern.search(value):
                                found.add(test)
            for test in found:
                counts[test] = counts.get(test, 0) + 1
        else:
            out[key] = dict((t, c / float(len(boxes)))
                            for t, c in counts.items())
    return out


def block_score(library, role, name):
    """how well a block fits a role: its name, and the texts next to it
    where your drawing uses it"""
    score = float(role_score(role, name))
    share = usage_scores(library).get(name.upper(), {}).get(
        USAGE_OF_ROLE[role], 0.0)
    if share >= 0.3:
        score += round(6.0 * share, 1) + (0.5 if role == u"isolator"
                                           else 0.0)
    return score


def drawn_size(library, name):
    """largest side of a block as your drawing shows it"""
    box = library.box(name.upper())
    if box is None:
        return 0.0
    return max(box[2] - box[0], box[3] - box[1]) * \
        library.insert_scale(name.upper())


def auto_map(library):
    """role -> block name, from the block names and from how your drawing
    uses the blocks. A group of symbols in one block (e.g. MFM + MCCB +
    lamps) is only used as the incomer group, never as one symbol."""
    names = library.block_names()
    sizes = dict((n, drawn_size(library, n)) for n in names)
    nested = dict((n, len(library.nested(n.upper()))) for n in names)
    known = sorted(v for v in sizes.values() if v > 0)
    median = known[len(known) // 2] if known else 0.0
    found = []
    for name in names:
        for role in ROLE_ORDER:
            score = block_score(library, role, name)
            if score > 0:
                found.append((-score, -library.ref_count.get(name.upper(), 0),
                              len(name), name.lower(), role, name))
    found.sort()
    mapping, used = {}, set()
    for item in found:                           # the breaker first
        name = item[5]
        if item[4] == u"breaker" and nested[name] < 3 and \
                not (median and sizes[name] > 6.0 * median):
            mapping[u"breaker"] = name
            used.add(name)
            break
    ref = sizes.get(mapping.get(u"breaker"), 0.0) or median

    def group(name):
        return nested[name] >= 3 or bool(ref and sizes[name] > 3.5 * ref)
    for item in found:
        role, name = item[4], item[5]
        if role in mapping or name in used:
            continue
        if role == u"incomer":
            if not (nested[name] >= 2 or (ref and sizes[name] > 2.0 * ref)):
                continue
        elif group(name):
            continue
        mapping[role] = name
        used.add(name)
    for role in SHEET_ROLES:
        best = sorted((-role_score(role, n), -sizes.get(n, 0.0), n.lower(), n)
                      for n in names if n not in used and
                      role_score(role, n) > 0)
        if best:
            mapping[role] = best[0][3]
            used.add(best[0][3])
    return mapping


# ---- the texts of your drawing: font, sizes, cable wording, labels --------
TEXT_ROLES = [
    (u"load", re.compile(r"^TCL\s*:")),
    (u"brk", re.compile(r"^(MCCB|MCB|ACB|RCBO)S?$")),
    (u"cable", re.compile(r"\d\s*(MM|SQ).*(CABLE|ECC|XLPE|LSZH|CU/|PVC)")),
    (u"bus", re.compile(r"BUSBAR|^\d+\s*A\s*,\s*\d+(/\d+)?\s*V\b")),
    (u"box", re.compile(r"^(TCL|MDL)\s*=")),
    (u"fed", re.compile(r"^FED\s+FROM")),
]
UNIT_RX = u"(mm\u00b2|mm2|mm\\^2|sq\\.?\\s*mm|mm)"
SEP_RX = u"(\\s*[/,\\-xX\u00d7]\\s*|\\s+)"
# 1 x 4C/25 mm2 ...: runs, ' x ', cores, 'C', '/', size, unit (with the
# space before it), rest
CABLE_RX = re.compile(u"^\\s*(\\d+)(\\s*[xX\u00d7]\\s*)(\\d+)\\s*([cC])" +
                      SEP_RX + u"(\\d+(?:\\.\\d+)?)(\\s*" + UNIT_RX +
                      u")\\s*(.*?)\\s*$", re.I)
# 1C/16 mm2 ... ECC: 'C', '/', size, unit, rest
ECC_RX = re.compile(u"^\\s*1\\s*([cC])" + SEP_RX + u"(\\d+(?:\\.\\d+)?)(\\s*" +
                    UNIT_RX + u")\\s*(.*?)\\s*$", re.I)


def font_key(name):
    name = (name or u"").strip().lower().replace(u"\\", u"/").split(u"/")[-1]
    name = re.sub(r"\.(ttf|ttc|otf|shx)$", u"", name)
    return name.replace(u" ", u"")


def style_fonts(library):
    """style (upper) -> (font key, font name, TrueType?, width, height)"""
    out = {}
    for upper, (raw, k0, k1) in library.record_names(u"STYLE").items():
        pairs = library.dxf.pairs(k0, k1)
        d = first_values(pairs)
        if int(fl(d.get(70))) & 1:
            continue                             # shape file
        family, acad = None, False
        for code, value in pairs:
            if code == 1001:
                acad = value.strip().upper() == u"ACAD"
            elif code == 1000 and acad and value.strip():
                family = value.strip()
                break
        file_name = (d.get(3) or u"").strip()
        shown = family or file_name or u"txt"
        ttf = bool(family) or bool(re.search(r"\.(ttf|ttc|otf)$",
                                             file_name, re.I))
        out[upper] = (font_key(shown), shown, ttf, fl(d.get(41), 1.0) or 1.0,
                      fl(d.get(40)))
    return out


def rough_plain(upper):
    return re.sub(r"\\[A-Z][^;\\]*;|[{}]", u"", upper).replace(
        u"\\P", u" ").strip()


def item_plain(library, item):
    """a model text (as kept by the scan) as plain text, decoded"""
    try:
        value = library.dxf.decode(item[3])
    except Exception:
        value = item[3]
    if item[4] == u"MTEXT":
        return mtext_plain(value).replace(u"\n", u" ").strip()
    return plain_text(value).strip()


def most(counts):
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] \
        if counts else None


def learn_text(library):
    """how your drawing writes its texts: font (style, or the font set inside
    MTEXT), width factor, height of each kind of text (TCL, MCCB, cable,
    busbar, board box, FED FROM) and the cable / ECC wording"""
    if getattr(library, u"_look", None) is not None:
        return library._look
    look = {u"heights": {}, u"style": None, u"font": None, u"width": 1.0,
            u"cable": None, u"ecc": None}
    library._look = look
    fonts = style_fonts(library)
    counts, shown, widths = {}, {}, {}
    samples = dict((role, []) for role, _ in TEXT_ROLES)
    forms = {u"cable": {}, u"ecc": {}}
    suffixes = {u"cable": {}, u"ecc": {}}
    for item in getattr(library, u"model_texts", None) or []:
        upper, raw, kind, height, style, width = item[2:8]
        if kind != u"ATTRIB":
            found = re.search(r"\\([fF])([^|;\\]+)", raw) \
                if kind == u"MTEXT" else None
            if found:
                ttf = found.group(1) == u"f"
                key = font_key(found.group(2))
                shown.setdefault(key, (found.group(2).strip(), ttf))
            elif style in fonts:
                key = fonts[style][0]
                shown.setdefault(key, (fonts[style][1], fonts[style][2]))
            else:
                key = None
            if key:
                counts[key] = counts.get(key, 0) + 1
                if kind == u"TEXT":
                    widths.setdefault(key, []).append(width)
        plain = rough_plain(upper)
        for role, pattern in TEXT_ROLES:
            if height > 0 and pattern.search(plain):
                samples[role].append(height)
        if u"MM" in plain and (u"X" in plain or u"ECC" in plain):
            text = item_plain(library, item)
            m = CABLE_RX.match(text)
            if m:
                form = (m.group(2), m.group(4), m.group(5), m.group(7))
                forms[u"cable"][form] = forms[u"cable"].get(form, 0) + 1
                suffixes[u"cable"][m.group(9)] = \
                    suffixes[u"cable"].get(m.group(9), 0) + 1
                continue
            m = ECC_RX.match(text)
            if m and u"ECC" in m.group(6).upper():
                form = (m.group(1), m.group(2), m.group(4))
                forms[u"ecc"][form] = forms[u"ecc"].get(form, 0) + 1
                suffixes[u"ecc"][m.group(6)] = \
                    suffixes[u"ecc"].get(m.group(6), 0) + 1
    for role, found in samples.items():
        if found:
            found.sort()
            look[u"heights"][role] = found[len(found) // 2]
    best = most(counts)
    if best:
        used = getattr(library, u"style_use", {})
        styles = sorted((s for s, f in fonts.items()
                         if f[0] == best and f[4] <= 0),
                        key=lambda s: (-used.get(s, 0), s != u"STANDARD", s))
        if styles:
            look[u"style"] = styles[0]
        else:
            look[u"font"] = shown[best]
        found = sorted(widths.get(best, []))
        if found:
            look[u"width"] = found[len(found) // 2]
        elif styles:
            look[u"width"] = fonts[styles[0]][3]
    for kind in (u"cable", u"ecc"):
        if forms[kind]:
            fire = dict((k, v) for k, v in suffixes[kind].items()
                        if u"FIRE" in k.upper())
            normal = dict((k, v) for k, v in suffixes[kind].items()
                          if u"FIRE" not in k.upper())
            look[kind] = {u"form": most(forms[kind]), u"fire": most(fire),
                          u"normal": most(normal)}
    return look


def entity_look(d, width=None):
    """(layer, linetype, colour, lineweight, linetype scale, width) of an
    entity, as written in the file ('' = not set / by layer)"""
    return ((d.get(8) or u"0").strip(), (d.get(6) or u"").strip(),
            (d.get(62) or u"").strip(), (d.get(370) or u"").strip(),
            (d.get(48) or u"").strip(),
            fl(d.get(43)) if width is None else width)


def poly_width(pairs, d):
    """a polyline's width: its constant width (43), else the widest of its
    start / end widths (40 / 41)"""
    if fl(d.get(43)) > 0:
        return fl(d.get(43))
    widths = [fl(v) for c, v in pairs if c in (40, 41)]
    return max(widths) if widths else 0.0


def learn_drawing(library, breaker_key, keys=None):
    """the look of your busbar (the line your breakers sit on), feeder lines
    (from the breaker tops), board outline (the smallest closed polyline
    around the breakers, dashed preferred), label texts and each block's
    layer - None where your drawing has none"""
    out = {u"busbar": None, u"busbar_shape": None, u"circuit": None,
           u"boundary": None, u"text": None, u"blocks": {}, u"symbol": None}
    every = {}
    for key, layers in getattr(library, u"ref_layers", {}).items():
        out[u"blocks"][key] = most(layers)
        for layer, count in layers.items():
            every[layer] = every.get(layer, 0) + count
    out[u"symbol"] = most(every)           # for the built-in symbols
    texts = {}
    for item in getattr(library, u"model_texts", None) or []:
        if len(item) > 9 and item[4] != u"ATTRIB":
            plain = rough_plain(item[2])
            if any(p.search(plain) for _, p in TEXT_ROLES):
                look = (item[8], item[9])
                texts[look] = texts.get(look, 0) + 1
    out[u"text"] = most(texts)
    boxes = library.ref_boxes.get(breaker_key or u"", [])
    if not boxes:
        return out
    heights = sorted(b[3] - b[1] for b in boxes)
    tol = max(heights[len(heights) // 2] * 0.15, 1e-6)
    near = max(heights[len(heights) // 2] * 0.6, tol)
    width = sorted(b[2] - b[0] for b in boxes)[len(boxes) // 2]
    layer_types = {}
    for upper, (raw, k0, k1) in library.record_names(u"LAYER").items():
        d = first_values(library.dxf.pairs(k0, k1))
        layer_types[upper] = (d.get(6) or u"").strip().upper()

    def dashed(look):
        ltype = look[1].upper()
        if ltype in (u"", u"BYLAYER"):
            ltype = layer_types.get(look[0].upper(), u"")
        return ltype not in (u"", u"BYLAYER", u"BYBLOCK", u"CONTINUOUS")

    def breakers_on(at, a0, a1, reach):
        """breakers whose box is on / just beside the line y = at"""
        hits = 0
        for b in boxes:
            if not a0 - width <= (b[0] + b[2]) / 2.0 <= a1 + width:
                continue
            gap = 0.0 if b[1] <= at <= b[3] else min(abs(at - b[1]),
                                                     abs(at - b[3]))
            if gap <= reach:
                hits += 1
        return hits

    bus, feeders = [], {}
    for kind, at, a0, a1, look in getattr(library, u"segments", []):
        if kind == u"h" and a1 - a0 >= 2.0 * width and not dashed(look):
            hits = breakers_on(at, a0, a1, near + look[5] / 2.0)
            if hits >= 2:
                bus.append((hits, 0, a1 - a0, look, u"line"))
        elif kind == u"v":
            for b in boxes:
                if b[0] <= at <= b[2] and abs(a0 - b[3]) <= tol:
                    feeders[look] = feeders.get(look, 0) + 1
                    break
    # a busbar drawn as a long thin rectangle or a filled bar (SOLID)
    for shape, items in ((u"rect", getattr(library, u"closed", [])),
                         (u"solid", getattr(library, u"solids", []))):
        for (x0, y0, x1, y1), look in items:
            thick = y1 - y0
            if x1 - x0 < 2.0 * width or not 0 < thick <= near or \
                    dashed(look):
                continue
            hits = breakers_on((y0 + y1) / 2.0, x0, x1, near + thick / 2.0)
            if hits >= 2:
                bus.append((hits, 1, x1 - x0, look[:5] + (thick,), shape))
    if bus:
        bus.sort(key=lambda b: (-b[0], -b[1], -b[2]))
        out[u"busbar"], out[u"busbar_shape"] = bus[0][3], bus[0][4]
    out[u"circuit"] = most(feeders)
    centres = [((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0) for b in boxes]
    found = []
    for (x0, y0, x1, y1), look in getattr(library, u"closed", []):
        inside = sum(1 for cx, cy in centres
                     if x0 <= cx <= x1 and y0 <= cy <= y1)
        if inside < 2:
            continue
        if dashed(look):
            found.append(((x1 - x0) * (y1 - y0), look,     # dashed only
                          (x0, y0, x1, y1)))
    if found:
        found.sort(key=lambda f: f[0])
        out[u"boundary"] = found[0][1]
        place_on_outline(library, found[0][2], keys or {}, out)
    return out


def place_on_outline(library, outline, keys, out):
    """where your incomer group and earth bar sit against the board outline
    (drawing units): 'incomer_low' = outline bottom above the bottom of the
    incomer group; 'earth_at' = (gap to the right edge, height above the
    bottom edge) of the earth bar"""
    x0, y0, x1, y1 = outline
    best = None
    for b in library.ref_boxes.get(keys.get(u"incomer") or u"", []):
        if x0 <= (b[0] + b[2]) / 2.0 <= x1 and y0 - (b[3] - b[1]) <= \
                b[3] <= y1:
            gap = abs(b[1] - y0)
            if best is None or gap < best[0]:
                best = (gap, b)
    if best is not None and best[0] <= best[1][3] - best[1][1]:
        out[u"incomer_low"] = y0 - best[1][1]
    best = None
    for b in library.ref_boxes.get(keys.get(u"earth") or u"", []):
        size = max(b[2] - b[0], b[3] - b[1], 1e-9)
        gap = math.hypot(x1 - b[2], y0 - b[1])
        if gap <= 3.0 * size and (best is None or gap < best[0]):
            best = (gap, b)
    if best is not None:
        b = best[1]
        out[u"earth_at"] = (x1 - b[2], b[1] - y0)


def labels_near(library, key, pattern):
    """plain texts next to where your drawing uses a block (most common
    first) with True when the text is below the block"""
    texts = getattr(library, u"model_texts", None) or []
    heights = sorted(h for h in library.model_heights if h > 0)
    if not texts or not heights:
        return []
    th = heights[len(heights) // 2]
    counts = {}
    for x0, y0, x1, y1 in library.ref_boxes.get(key, [])[:20]:
        m = max(x1 - x0, y1 - y0, th)
        side = min(0.75 * m, 6.0 * th)
        for item in texts:
            x, y = item[0], item[1]
            if x0 - side <= x <= x1 + side and \
                    y0 - side <= y <= y1 + side and \
                    pattern.search(rough_plain(item[2])):
                text = item_plain(library, item)
                if text:
                    found = (text, y < y0)
                    counts[found] = counts.get(found, 0) + 1
    return [k for k, _ in sorted(counts.items(),
                                 key=lambda kv: (-kv[1], kv[0]))]


def emergency_board(name):
    """EMCC, EMDB, ESMDB, EDB, ELDB, EPDB ... (fire rated cables)"""
    return bool(re.match(r"^E[A-Z]*(DB|MCC|MSB|PP|LP)",
                         re.sub(r"[^A-Z]", u"", (name or u"").upper())))


def drawing_cable(symbols, board, row, kind):
    """cable / ECC text for the schematic, worded like your drawing (its
    format; fire rated wording only on emergency boards) - else the summary
    sheet's text"""
    look = getattr(symbols, u"look", None) or {}
    learned = look.get(kind)
    default = row.get(kind) or u""
    if not learned or not default:
        return default
    fire = emergency_board(board.get(u"name"))
    suffix = (learned[u"fire"] if fire else None) or learned[u"normal"] or (
        PHASE_CABLE if kind == u"cable" else ECC_CABLE)
    if kind == u"ecc":
        size = row.get(u"ecc_size")
        if size is None:
            return default
        c, sep, unit = learned[u"form"]
        return u"1{}{}{}{} {}".format(c, sep, fmt(size), unit,
                                       suffix).strip()
    parts = row.get(u"cable_parts")
    if not parts or parts[2] is None:
        return default
    runs, cores, size = parts
    digits = num(cores) if cores else None
    if cores and digits is None:
        return default
    x_part, c, sep, unit = learned[u"form"]
    middle = (fmt(digits) + c + sep) if digits else u""
    return u"{}{}{}{}{} {}".format(fmt(runs) if runs else u"1", x_part,
                                   middle, fmt(size), unit, suffix).strip()


def parse_mapping(text):
    out = {}
    for part in (text or u"").split(u"|"):
        if u"=" in part:
            role, name = part.split(u"=", 1)
            if role.strip() in ROLE_LABELS:
                out[role.strip()] = name.strip()
    return out


def mapping_text(mapping):
    return u"|".join(u"{}={}".format(role, mapping.get(role) or u"")
                     for role in ROLE_ORDER + SHEET_ROLES if role in mapping)


def resolve_mapping(library, saved):
    """saved choices (that still exist in the file) over the guesses;
    an empty saved choice = the built-in symbol"""
    mapping = auto_map(library)
    for role, name in saved.items():
        if not name:
            mapping[role] = u""
        else:
            block = library.find(name)
            if block is not None:
                mapping[role] = block.name
    return mapping


def tag_field(tag, values):
    key = norm(tag)
    if not key:
        return None
    for field, test in FIELD_TESTS:
        if field in values and test(key):
            return field
    return None


def attribute_values(attdefs, values):
    """-> ([value per attribute definition], fields shown in a visible
    attribute). A value None leaves its attribute empty (the text is drawn
    as free text instead, e.g. a long name that needs two lines)."""
    out, used = [], set()
    for a in attdefs:
        field = None if a.constant else tag_field(a.tag, values)
        if field is None:
            out.append(a.default)
            continue
        out.append(values[field] or u"")
        if not a.invisible and values[field] is not None:
            used.add(field)
    return out, used


def find_anchor(role, prims, box, base):
    """the point of a block that goes on the line (block coordinates):
    breaker / isolator / DB: bottom of the line through it; SPD / earth:
    top; MFM: centre of its CT ring; lamps: left middle"""
    x0, y0, x1, y1 = box
    tol = max(x1 - x0, y1 - y0) * 0.02 + 1e-9
    bx = base[0]

    def inside(x):
        return x0 + tol < x < x1 - tol

    def axis(y_edge):
        best = None
        for p in prims:
            if p[0] != u"p":
                continue
            for (ax, ay), (cx, cy) in zip(p[1], p[1][1:]):
                if abs(ax - cx) <= tol and abs(ay - cy) > tol and \
                        min(abs(ay - y_edge), abs(cy - y_edge)) <= tol and \
                        inside(ax):
                    x = (ax + cx) / 2.0
                    if best is None or abs(x - bx) < abs(best - bx):
                        best = x
        if best is not None:
            return best
        return bx if inside(bx) else (x0 + x1) / 2.0

    if role in (u"breaker", u"isolator", u"db"):
        return axis(y0), y0
    if role in (u"spd", u"earth", u"incomer"):
        return axis(y1), y1
    if role == u"mfm":
        rings = [p[5] for p in prims if p[0] == u"p" and p[5] is not None]
        if rings:
            ring = min(rings, key=lambda c: math.hypot(c[0] - base[0],
                                                       c[1] - base[1]))
            return ring[0], ring[1]
        return (bx if inside(bx) else x0), (y0 + y1) / 2.0
    return x0, (y0 + y1) / 2.0                   # lamps


# built-in symbols: extents around their insertion point (drawing units)
BUILTIN_BOX = {u"breaker": (-0.8, 0.0, 3.0, 10.4),
               u"isolator": (-3.0, 0.0, 4.6, 6.0),
               u"db": (-4.5, 0.0, 4.5, 4.5),
               u"mfm": (-1.5, -2.4, 11.5, 2.4),
               u"spd": (-2.5, -17.8, 2.5, 0.0),
               u"lamps": (0.0, -1.4, 11.4, 1.4),
               u"earth": (-6.0, -5.0, 6.0, 1.2),
               u"incomer": (-2.0, -30.0, 13.0, 0.0)}   # only for the scale
BUILTIN_HEIGHT = dict((r, b[3] - b[1]) for r, b in BUILTIN_BOX.items())


class Symbols(object):
    """role -> the symbol drawn: a block of your file (with the point that
    goes on the line and its size in schematic units) or the built-in one.
    scale = your drawing units per schematic unit (from your drawing's
    usual text height, else from the breaker size)."""

    def __init__(self, library=None, mapping=None):
        self.library = library
        self.blocks, self.parts, self.anchor, self.k = {}, {}, {}, {}
        self.scale = 1.0
        self.look, self.heights, self.labels = {}, {}, {}
        self.drawing = {}
        if library is None:
            return
        for role in ROLE_ORDER + SHEET_ROLES:
            block = library.find((mapping or {}).get(role))
            if block is None:
                continue
            prims, attdefs = library.geometry(block.key)
            box = prims_box(prims)
            if box is None:
                continue
            self.blocks[role] = block
            self.parts[role] = (prims, attdefs, box)
            self.k[role] = library.insert_scale(block.key)
            self.anchor[role] = find_anchor(role, prims, box, block.base)
        self.scale = self._scale()
        try:
            self._learn_text()
        except Exception:
            self.look, self.heights, self.labels = {}, {}, {}
            self.drawing = {}

    bus_setting = None          # 'Busbar width' (your drawing's units)

    def busbar_width(self):
        """the busbar's width (schematic units): the 'Busbar width' setting,
        else your drawing's busbar (0 = a plain line), else 0.8"""
        scale = self.scale if self.library is not None and \
            self.scale > 0 else 1.0
        if self.bus_setting is not None:
            return self.bus_setting / scale
        bus = (self.drawing or {}).get(u"busbar")
        if bus is None:
            return 0.8
        return bus[5] / scale

    def busbar_shape(self):
        """'line' (a polyline that wide), 'rect' (an outlined bar) or
        'solid' (a filled bar) - as your drawing draws its busbar"""
        if self.bus_setting is not None:
            return u"line"
        return (self.drawing or {}).get(u"busbar_shape") or u"line"

    def _learn_text(self):
        """text sizes / font / wording of your drawing (schematic units)"""
        self.look = learn_text(self.library)
        learned = self.look[u"heights"]
        pairs = ((u"name", u"load"), (u"load", u"load"), (u"brk", u"brk"),
                 (u"cable", u"cable"), (u"bus", u"bus"), (u"box", u"box"),
                 (u"fed", u"fed"))
        for ours, theirs in pairs:
            if theirs in learned and self.scale > 0:
                h = learned[theirs] / self.scale
                if 0.4 * TEXT_H[ours] <= h <= 2.5 * TEXT_H[ours]:
                    self.heights[ours] = h
        if u"fed" not in self.heights and u"brk" in self.heights:
            self.heights[u"fed"] = self.heights[u"brk"]
        breaker = self.blocks.get(u"breaker")
        self.drawing = learn_drawing(
            self.library, breaker.key if breaker else None,
            dict((r, self.blocks[r].key) for r in (u"incomer", u"earth")
                 if r in self.blocks))
        for role, key, pattern in (
                (u"spd", u"spd_mcb", re.compile(       # 63A, 3P MCB
                    r"\d\s*A\b.*\bMCC?B\b|\bMCC?B\b.*\d\s*A\b")),
                (u"earth", u"earth", re.compile(r"EARTH"))):
            if role in self.blocks:
                found = labels_near(self.library, self.blocks[role].key,
                                    pattern)
                if found:
                    self.labels[key] = found[0]

    def _scale(self):
        by_size = None
        for role in ROLE_ORDER:
            if role in self.blocks:
                box = self.parts[role][2]
                height = (box[3] - box[1]) * self.k[role]
                if height > 0 and BUILTIN_HEIGHT.get(role):
                    by_size = height / BUILTIN_HEIGHT[role]
                    break
        heights = sorted(self.library.model_heights)
        if not heights:
            for role in self.blocks:
                prims, attdefs, _ = self.parts[role]
                heights += [p[3] * self.k[role] for p in prims
                            if p[0] == u"t"]
                heights += [a.h * self.k[role] for a in attdefs
                            if not a.invisible]
            heights.sort()
        heights = [h for h in heights if h > 0]
        if heights:
            by_text = heights[len(heights) // 2] / TEXT_HEIGHT
            if by_size is None or 0.25 <= by_size / by_text <= 4.0:
                return by_text
        return by_size or 1.0

    def mapped(self, role):
        return role in self.blocks

    def offset(self, name):
        """a learned distance of your drawing ('incomer_low', 'earth_at')
        in schematic units, None when not learned"""
        value = (self.drawing or {}).get(name)
        if value is None or self.library is None or self.scale <= 0:
            return None
        if isinstance(value, tuple):
            return tuple(v / self.scale for v in value)
        return value / self.scale

    def own_texts(self, role):
        """texts drawn by the block itself (not attributes): [(left x,
        baseline y, height, text)] around the anchor in schematic units"""
        if role not in self.blocks:
            return []
        ax, ay = self.anchor[role]
        f = self.k[role] / self.scale
        out = []
        for p in self.parts[role][0]:
            if p[0] != u"t" or not (p[4] or u"").strip():
                continue
            width = len(p[4]) * p[3] * 0.62
            left = p[1] - {u"center": width / 2.0,
                           u"right": width}.get(p[5], 0.0)
            out.append(((left - ax) * f, (p[2] - ay) * f, p[3] * f, p[4]))
        return out

    def attr_span(self, role):
        """(lowest baseline, highest top) of the block's visible attributes
        around the anchor in schematic units, None without any"""
        if role not in self.blocks:
            return None
        ax, ay = self.anchor[role]
        f = self.k[role] / self.scale
        spans = [((a.y - ay) * f, (a.y + a.h - ay) * f)
                 for a in self.parts[role][1]
                 if not a.invisible and not a.constant]
        if not spans:
            return None
        return min(s[0] for s in spans), max(s[1] for s in spans)

    def top(self, role):
        """top of the symbol with its attributes (schematic units)"""
        span = self.attr_span(role)
        return max(self.box(role)[3], span[1] if span else -1e9)

    def end_cut(self, role):
        """where the board outline crosses your incomer group so that the
        group's end - the cable break ~ under the lamps - is below the
        dashed line: the height above the group's bottom (schematic
        units), or None when the group has no such end piece"""
        if role not in self.blocks:
            return None
        prims, _, box = self.parts[role]
        height = box[3] - box[1]
        if height <= 0:
            return None
        pieces = []                      # boxes of the lines, not the
        for p in prims:                  # straight feeder line itself
            if p[0] != u"p" or not p[1]:
                continue
            xs = [x for x, _ in p[1]]
            ys = [y for _, y in p[1]]
            w = max(xs) - min(xs)
            if w <= height * 0.01:
                continue
            pieces.append((min(xs), min(ys), max(xs), max(ys)))
        if len(pieces) < 2:
            return None
        low_top = min(b[3] for b in pieces)
        end = [b for b in pieces if b[3] <= low_top + height * 0.01]
        top = max(b[3] for b in end)
        bottom = min(b[1] for b in end)
        above = [b[1] for b in pieces if b[1] > top + height * 0.005]
        if not above:
            return None
        gap = min(above) - top
        width = max(b[2] for b in end) - min(b[0] for b in end)
        # a small piece at the very bottom, well apart from the rest
        if bottom - box[1] > height * 0.08 or top - bottom > height * 0.15 \
                or width > height * 0.5 or gap < max(top - bottom, 1e-9):
            return None
        cut = top + max(gap * 0.3, (top - bottom) * 0.6)
        return (cut - box[1]) * self.k[role] / self.scale

    def box(self, role):
        """extents around the anchor, in schematic units"""
        if role not in self.blocks:
            return BUILTIN_BOX[role]
        x0, y0, x1, y1 = self.parts[role][2]
        ax, ay = self.anchor[role]
        f = self.k[role] / self.scale
        return ((x0 - ax) * f, (y0 - ay) * f, (x1 - ax) * f, (y1 - ay) * f)

    def describe_text(self):
        """what was taken over from your drawing's texts"""
        if self.library is None or not self.look:
            return u""
        look, parts = self.look, []
        if look.get(u"style"):
            parts.append(u"text style {}".format(look[u"style"]))
        elif look.get(u"font"):
            parts.append(u"font {} (new text style JR_SCH_TEXT)".format(
                look[u"font"][0]))
        if abs((look.get(u"width") or 1.0) - 1.0) > 0.01:
            parts.append(u"width factor {}".format(fmt(look[u"width"], 2)))
        names = {u"load": u"TCL", u"brk": u"MCCB", u"cable": u"cable",
                 u"bus": u"busbar", u"box": u"board box", u"fed": u"FED FROM"}
        sizes = [u"{} {}".format(names[k], fmt(look[u"heights"][k], 2))
                 for k in (u"load", u"brk", u"cable", u"bus", u"box", u"fed")
                 if k in look[u"heights"]]
        if sizes:
            parts.append(u"text heights " + u", ".join(sizes))
        for kind, sample in ((u"cable", ({u"name": u"EMCC"}, {
                u"cable": u"x", u"cable_parts": (1, u"4", 25.0)})),
                (u"ecc", ({u"name": u"EMCC"}, {u"ecc": u"x",
                                               u"ecc_size": 16.0}))):
            if look.get(kind):
                fire = drawing_cable(self, sample[0], sample[1], kind)
                normal = drawing_cable(self, {u"name": u"SMDB"}, sample[1],
                                       kind)
                parts.append(u"{} text '{}'".format(kind, normal) + (
                    u" (emergency boards: '{}')".format(fire)
                    if fire != normal else u""))
        for key, label in ((u"spd_mcb", u"SPD MCB"), (u"earth", u"earth")):
            if key in self.labels:
                parts.append(u"{} label '{}'".format(label,
                                                     self.labels[key][0]))
        drawing = self.drawing or {}
        if drawing.get(u"incomer_low") is not None:
            parts.append(u"board outline across your incomer group as in "
                         u"your drawing")
        if drawing.get(u"earth_at") is not None:
            parts.append(u"earth bar on the outline corner as in your "
                         u"drawing")
        if self.own_texts(u"spd"):
            parts.append(u"SPD texts of your SPD block kept (only what it "
                         u"does not say is added)")
        if self.bus_setting is not None:
            parts.append(u"busbar width {} (your setting)".format(
                fmt(self.bus_setting, 4)))
        elif not drawing.get(u"busbar"):
            parts.append(u"busbar: NOT found in your drawing - drawn 0.8 "
                         u"wide; set it with 'Busbar width'")
        for key, label in ((u"busbar", u"busbar"), (u"circuit",
                                                     u"feeder lines"),
                           (u"boundary", u"board outline"),
                           (u"text", u"texts")):
            look = drawing.get(key)
            if not look:
                continue
            bits = [u"layer " + look[0]]
            if key == u"text":
                if look[1]:
                    bits.append(u"colour " + look[1])
            elif len(look) > 1 and look[1]:
                bits.append(u"linetype " + look[1])
            if key != u"text" and len(look) > 2 and look[2]:
                bits.append(u"colour " + look[2])
            if key != u"text" and len(look) > 3 and look[3] and \
                    look[3] not in (u"-1", u"-2", u"-3"):
                bits.append(u"lineweight {} mm".format(
                    fmt((num(look[3]) or 0) / 100.0, 2)))
            if key == u"busbar" and len(look) > 5:
                bits.append(u"width {}".format(fmt(look[5] or 0.0, 3)))
                shape = drawing.get(u"busbar_shape")
                if shape in (u"rect", u"solid"):
                    bits.append(u"drawn as " + (u"an outlined bar" if
                                                shape == u"rect" else
                                                u"a filled bar"))
            parts.append(u"{}: {}".format(label, u", ".join(bits)))
        return u"; ".join(parts)

    def describe(self):
        if self.library is None:
            return u"built-in symbols"
        used = [u"{} = {}".format(ROLE_LABELS[r], self.blocks[r].name)
                for r in ROLE_ORDER if r in self.blocks]
        used += [u"{} = {}".format(ROLE_LABELS[r], self.blocks[r].name)
                 for r in SHEET_ROLES if r in self.blocks]
        rest = [ROLE_LABELS[r] for r in ROLE_ORDER
                if r not in self.blocks and r != u"incomer"]
        text = u"your blocks from {}: {}".format(
            os.path.basename(self.library.path), u", ".join(used) or u"none")
        if rest:
            text += u"; built-in: " + u", ".join(rest)
        return text


class LibraryDxf(object):
    """Same calls as Dxf; saves a copy of your DXF with the schematic added
    (below your drawing) using your blocks - their attributes filled where
    the tags fit. Symbols without a block of yours are drawn as lines."""
    LAYERS = Dxf.LAYERS

    def __init__(self, symbols):
        self.symbols = symbols
        self.lib = symbols.library
        self.items = []
        self.builtin = {}
        self.origin = None
        self.explode_layer = u"0"
        self.box = [None, None, None, None]

    def _grow(self, x, y):
        b = self.box
        b[0] = x if b[0] is None else min(b[0], x)
        b[1] = y if b[1] is None else min(b[1], y)
        b[2] = x if b[2] is None else max(b[2], x)
        b[3] = y if b[3] is None else max(b[3], y)

    def _at(self, x, y, target):
        if target is not None and self.origin is not None:
            x, y = x + self.origin[0], y + self.origin[1]
        self._grow(x, y)
        return float(x), float(y)

    def _layer(self, layer, target):
        return self.explode_layer if target is not None else layer

    def line(self, x1, y1, x2, y2, layer, ltype=None, target=None):
        self.items.append((u"line", self._at(x1, y1, target),
                           self._at(x2, y2, target),
                           self._layer(layer, target), ltype))

    def circle(self, x, y, r, layer, target=None):
        c = self._at(x, y, target)
        self._grow(c[0] - r, c[1] - r)
        self._grow(c[0] + r, c[1] + r)
        self.items.append((u"circle", c, r, self._layer(layer, target)))

    def arc(self, x, y, r, start, end, layer, target=None):
        self.items.append((u"arc", self._at(x, y, target), r, start, end,
                           self._layer(layer, target)))

    def solid(self, points, layer, target=None):
        self.items.append((u"solid", [self._at(x, y, target)
                                      for x, y in points],
                           self._layer(layer, target)))

    def pline(self, points, width, layer, closed=False, ltype=None):
        self.items.append((u"pline", [self._at(x, y, None)
                                      for x, y in points], width, layer,
                           closed, ltype))

    def text(self, x, y, height, value, layer, align=u"left", rotation=0.0,
             target=None):
        value = re.sub(r"[\r\n]+", u" ", u"{}".format(value)).strip()
        if not value:
            return
        x, y = self._at(x, y, target)
        width = len(value) * height * 0.62
        if rotation:
            self._grow(x - height, y + width)
        else:
            self._grow(x + (width if align == u"left" else width / 2.0),
                       y + height)
            self._grow(x - (width if align == u"right" else width / 2.0
                            if align == u"center" else 0.0), y)
        self.items.append((u"text", (x, y), height, value,
                           self._layer(layer, target), align, rotation))

    def define_block(self, role, draw):
        self.builtin[role] = draw

    def insert(self, role, x, y, layer, values=None):
        if not self.symbols.mapped(role):
            self.origin, self.explode_layer = (x, y), layer
            try:
                self.builtin[role](self, [])
            finally:
                self.origin, self.explode_layer = None, u"0"
            return set()
        x0, y0, x1, y1 = self.symbols.box(role)
        self._grow(x + x0, y + y0)
        self._grow(x + x1, y + y1)
        attdefs = self.symbols.parts[role][1]
        texts, used = attribute_values(attdefs, values or {})
        self.items.append((u"insert", role, (float(x), float(y)), layer,
                           texts))
        return used

    # ---- writing --------------------------------------------------------
    def save(self, path):
        lib, dxf, sym = self.lib, self.lib.dxf, self.symbols
        s = sym.scale
        x0, y0, x1, y1 = [v or 0.0 for v in self.box]
        mb = lib.model_box
        if mb is not None:                       # below your drawing
            gap = max(40.0 * s, 0.05 * (mb[3] - mb[1]))
            ox, oy = mb[0] - x0 * s, mb[1] - gap - y1 * s
        else:
            ox, oy = 0.0, 0.0

        def world(point):
            return point[0] * s + ox, point[1] * s + oy
        modern = lib.modern
        out = []

        def pair(code, value):
            if isinstance(value, Raw):
                text = value.text
            elif isinstance(value, float):
                text = u"%.6f" % value
            elif isinstance(value, int):
                text = u"%d" % value
            else:
                text = dxf.encode(value)
            out.append(u"%3d" % code)
            out.append(text)

        def head(kind, layer, extra=()):
            pair(0, kind)
            if lib.handles:
                pair(5, Raw(lib.new_handle()))
            if modern:
                if lib.model_owner:
                    pair(330, Raw(lib.model_owner))
                pair(100, Raw(u"AcDbEntity"))
            pair(8, layers.get(layer, layer))
            for code, value in extra:
                pair(code, value)

        def xy(base, point, z=True):
            pair(base, point[0])
            pair(base + 10, point[1])
            if z:
                pair(base + 20, 0.0)

        # ---- tables: our layers, a dashed line type, the text style -----
        table_lines = {}                         # pair index -> new lines
        replace = {}
        ltypes = lib.record_names(u"LTYPE")
        dashed, pattern = pick_dashed(lib, ltypes)
        continuous = ltypes.get(u"CONTINUOUS", (u"CONTINUOUS", None,
                                                None))[0]
        table = lib.tables.get(u"LTYPE")
        if dashed is None and table is not None and \
                u"CONTINUOUS" in ltypes:
            dashed, pattern = u"JR_DASHED", 9.0
            _, k0, k1 = ltypes[u"CONTINUOUS"]
            new = []
            mark = len(out)
            for code, raw in clean_record(dxf.pairs(k0, k1)):
                if code == 73:
                    break
                if code == 5:
                    pair(5, Raw(lib.new_handle()))
                elif code == 2:
                    pair(2, dashed)
                elif code == 3:
                    pair(3, u"Dashed __ __ __")
                else:
                    pair(code, Raw(raw))
            pair(73, 2)
            pair(40, 9.0)
            for length in (6.0, -3.0):
                pair(49, length)
                if modern:
                    pair(74, 0)
            new, out[mark:] = out[mark:], []
            table_lines[table[u"end"]] = new
            count_up(dxf, table, 1, replace)
        layers = {}
        existing = lib.record_names(u"LAYER")
        table = lib.tables.get(u"LAYER")
        source = existing.get(u"0") or (list(existing.values())[0]
                                        if existing else None)
        added = 0
        learned = getattr(sym, u"drawing", None) or {}
        looks = {u"JR-SCH-BUSBAR": learned.get(u"busbar"),
                 u"JR-SCH-BOUNDARY": learned.get(u"boundary"),
                 u"JR-SCH-CIRCUIT": learned.get(u"circuit")}
        text_look = learned.get(u"text")
        theirs = dict((k, v[0]) for k, v in looks.items() if v)
        if text_look:
            theirs[u"JR-SCH-TEXT"] = text_look[0]
        if learned.get(u"symbol"):
            theirs[u"JR-SCH-SYMBOL"] = learned[u"symbol"]
        mark = len(out)
        for name, color, ltype in self.LAYERS:
            if theirs.get(name, u"").upper() in existing:
                layers[name] = Raw(existing[theirs[name].upper()][0])
                continue                         # your drawing's layer
            if name.upper() in existing:
                layers[name] = Raw(existing[name.upper()][0])
                continue
            if table is None or source is None:
                layers[name] = Raw(u"0")
                continue
            layers[name] = name
            line_type = Raw(dashed) if ltype == u"DASHED" and dashed else \
                Raw(continuous)
            seen = set()
            for code, raw in clean_record(dxf.pairs(source[1], source[2])):
                if code in seen and code in (2, 6, 62, 70):
                    continue
                seen.add(code)
                if code == 5:
                    pair(5, Raw(lib.new_handle()))
                elif code == 2:
                    pair(2, name)
                elif code == 70:
                    pair(70, 0)
                elif code == 62:
                    pair(62, color)
                elif code == 6:
                    pair(6, line_type)
                else:
                    pair(code, Raw(raw))
            added += 1
        if added:
            new, out[mark:] = out[mark:], []
            table_lines.setdefault(table[u"end"], [])
            table_lines[table[u"end"]] += new
            count_up(dxf, table, added, replace)
        styles = lib.record_names(u"STYLE")
        style = None
        look = getattr(sym, u"look", None) or {}
        width_factor = look.get(u"width") or 1.0
        if look.get(u"style") in styles:         # your texts' font
            style = Raw(styles[look[u"style"]][0])
        elif look.get(u"font") and styles and u"STYLE" in lib.tables:
            if u"JR_SCH_TEXT" in styles:
                style = Raw(styles[u"JR_SCH_TEXT"][0])
            else:                                # a style with that font
                shown, ttf = look[u"font"]
                src = styles.get(u"STANDARD") or list(styles.values())[0]
                mark = len(out)
                for code, raw in clean_record(dxf.pairs(src[1], src[2])):
                    if code == 5:
                        pair(5, Raw(lib.new_handle()))
                    elif code == 2:
                        pair(2, u"JR_SCH_TEXT")
                    elif code == 70:
                        pair(70, 0)
                    elif code == 40:
                        pair(40, 0.0)
                    elif code == 41:
                        pair(41, float(width_factor))
                    elif code == 3:
                        pair(3, font_file(shown, ttf))
                    elif code == 4:
                        pair(4, u"")
                    else:
                        pair(code, Raw(raw))
                if ttf and modern and u"ACAD" in lib.record_names(u"APPID"):
                    pair(1001, Raw(u"ACAD"))
                    pair(1000, shown)
                    pair(1071, 34)
                new, out[mark:] = out[mark:], []
                table = lib.tables[u"STYLE"]
                table_lines.setdefault(table[u"end"], [])
                table_lines[table[u"end"]] += new
                count_up(dxf, table, 1, replace)
                style = u"JR_SCH_TEXT"
        if style is None:
            for name, _ in sorted(lib.style_use.items(),
                                  key=lambda item: (-item[1], item[0])):
                if name in styles:               # your drawing's usual one
                    style = Raw(styles[name][0])
                    break
        if style is None and u"STANDARD" in styles:
            style = Raw(styles[u"STANDARD"][0])
        elif style is None and styles:
            style = Raw(styles[sorted(styles)[0]][0])
        ltscale = fl(dxf.header_value(u"$LTSCALE", 40), 1.0) or 1.0

        def look_pairs(layer):
            """linetype / colour / lineweight / linetype scale as yours"""
            found = looks.get(layer)
            if layer == u"JR-SCH-TEXT" and text_look and text_look[1]:
                return [(62, Raw(text_look[1]))]
            if not found:
                return []
            extra = []
            if found[1] and found[1].upper() in ltypes:
                extra.append((6, Raw(found[1])))
            if found[2]:
                extra.append((62, Raw(found[2])))
            if modern and found[3]:
                extra.append((370, Raw(found[3])))
            if modern and found[4]:
                extra.append((48, Raw(found[4])))
            return extra

        # ---- the schematic -------------------------------------------------
        for item in self.items:
            kind = item[0]
            if kind == u"line":
                _, p1, p2, layer, ltype = item
                head(u"LINE", layer, look_pairs(layer))
                if modern:
                    pair(100, Raw(u"AcDbLine"))
                xy(10, world(p1))
                xy(11, world(p2))
            elif kind == u"circle":
                _, c, r, layer = item
                head(u"CIRCLE", layer)
                if modern:
                    pair(100, Raw(u"AcDbCircle"))
                xy(10, world(c))
                pair(40, float(r * s))
            elif kind == u"arc":
                _, c, r, a0, a1, layer = item
                head(u"ARC", layer)
                if modern:
                    pair(100, Raw(u"AcDbCircle"))
                xy(10, world(c))
                pair(40, float(r * s))
                if modern:
                    pair(100, Raw(u"AcDbArc"))
                pair(50, float(a0))
                pair(51, float(a1))
            elif kind == u"solid":
                _, pts, layer = item
                pts = list(pts) + [pts[-1]] * (4 - len(pts))
                head(u"SOLID", layer, look_pairs(layer))
                if modern:
                    pair(100, Raw(u"AcDbTrace"))
                for i, point in enumerate(pts):
                    xy(10 + i, world(point))
            elif kind == u"pline":
                _, pts, width, layer, closed, ltype = item
                extra = look_pairs(layer)
                if extra or layer in theirs:
                    pass                         # as your drawing has it
                elif ltype and dashed:
                    extra.append((6, Raw(dashed)))
                    if modern and pattern > 0:
                        extra.append((48, 9.0 * s / (pattern * ltscale)))
                elif ltype:
                    extra.append((6, Raw(continuous)))
                if modern:
                    head(u"LWPOLYLINE", layer, extra)
                    pair(100, Raw(u"AcDbPolyline"))
                    pair(90, len(pts))
                    pair(70, 1 if closed else 0)
                    pair(43, float(width * s))
                    for point in pts:
                        xy(10, world(point), z=False)
                else:
                    head(u"POLYLINE", layer, extra)
                    pair(66, 1)
                    xy(10, (0.0, 0.0))
                    pair(70, 1 if closed else 0)
                    pair(40, float(width * s))
                    pair(41, float(width * s))
                    for point in pts:
                        head(u"VERTEX", layer)
                        xy(10, world(point))
                    head(u"SEQEND", layer)
            elif kind == u"text":
                _, p, height, value, layer, align, rotation = item
                h = {u"left": 0, u"center": 1, u"right": 2}[align]
                head(u"TEXT", layer, look_pairs(layer))
                if modern:
                    pair(100, Raw(u"AcDbText"))
                xy(10, world(p))
                pair(40, float(height * s))
                pair(1, value)
                if rotation:
                    pair(50, float(rotation))
                if abs(width_factor - 1.0) > 0.01:
                    pair(41, float(width_factor))
                if style is not None:
                    pair(7, style)
                if h:
                    pair(72, h)
                    xy(11, world(p))
                if modern:
                    pair(100, Raw(u"AcDbText"))
            elif kind == u"insert":
                _, role, p, layer, texts = item
                block = sym.blocks[role]
                attdefs = sym.parts[role][1]
                ax, ay = sym.anchor[role]
                k = sym.k[role]
                wx, wy = world(p)
                ix = wx - (ax - block.base[0]) * k
                iy = wy - (ay - block.base[1]) * k
                live = [(a, t) for a, t in zip(attdefs, texts)
                        if not a.constant]
                mine = learned.get(u"blocks", {}).get(block.key)
                if mine and mine.upper() in existing:
                    layer = Raw(existing[mine.upper()][0])  # its usual layer
                head(u"INSERT", layer)
                if modern:
                    pair(100, Raw(u"AcDbBlockReference"))
                if live:
                    pair(66, 1)
                pair(2, Raw(block.raw))
                xy(10, (ix, iy))
                if abs(k - 1.0) > 1e-9:
                    for code in (41, 42, 43):
                        pair(code, float(k))
                if live:
                    for a, value in live:
                        attrib_pairs(dxf, a, value, (ix, iy), block.base,
                                     k, layers.get(layer, layer), pair, lib,
                                     modern)
                    head(u"SEQEND", layer)
        # ---- the file: yours, with the additions ------------------------
        nx0, ny0 = world((x0, y0))
        nx1, ny1 = world((x1, y1))
        if lib.handles:
            for k in dxf.header.get(u"$HANDSEED", []):
                replace[k] = u"%X" % lib.next_handle
        for name, pick, ours in ((u"$EXTMIN", min, (nx0, ny0)),
                                 (u"$EXTMAX", max, (nx1, ny1))):
            for k in dxf.header.get(name, []):
                if dxf.codes[k] not in (10, 20):
                    continue
                axis = 0 if dxf.codes[k] == 10 else 1
                value = ours[axis]
                if mb is not None:
                    value = pick(value, mb[axis + (0 if pick is min else 2)])
                old = fl(dxf.v(k), None)
                if old is not None and abs(old) < 1e19:
                    value = pick(old, value)
                replace[k] = u"%.6f" % value
        lines = list(dxf.lines)
        for k, value in replace.items():
            lines[2 * k + 1] = value
        additions = dict(table_lines)
        if lib.entities_end is not None:
            additions.setdefault(lib.entities_end, [])
            additions[lib.entities_end] = additions[lib.entities_end] + out
        else:
            at = dxf.sections.get(u"OBJECTS", (len(dxf.codes) - 1,))[0]
            if u"OBJECTS" in dxf.sections:
                at -= 2                          # before its SECTION pair
            additions[at] = [u"  0", u"SECTION", u"  2", u"ENTITIES"] + \
                out + [u"  0", u"ENDSEC"]
        for k in sorted(additions, reverse=True):
            lines[2 * k:2 * k] = additions[k]
        with io.open(path, "w", encoding="latin-1", newline=u"") as f:
            f.write(u"\r\n".join(lines) + u"\r\n")


def font_file(name, ttf):
    """font file for a style: 'Arial' -> arial.ttf, 'romans' -> romans.shx"""
    name = (name or u"").strip()
    if re.search(r"\.(ttf|ttc|otf|shx)$", name, re.I):
        return name
    if ttf:
        return name.lower().replace(u" ", u"") + u".ttf"
    return name + u".shx"


def pick_dashed(lib, ltypes):
    """(name, pattern length) of a plain dashed line type of your file -
    the one your drawing uses most, else DASHED / HIDDEN - (None, 0) when
    there is none (dash-dot, centre lines etc. are not taken)"""
    found = []
    for upper, (raw, k0, k1) in ltypes.items():
        pairs = lib.dxf.pairs(k0, k1)
        d = first_values(pairs)
        dashes = [fl(v) for c, v in pairs if c == 49]
        shapes = [v for c, v in pairs if c == 74 and fl(v) != 0]
        plain = len(dashes) == 2 and dashes[0] > 0 and dashes[1] < 0 \
            and not shapes
        if not plain:
            continue
        rank = (-lib.ltype_use.get(upper, 0), upper != u"DASHED",
                u"HIDDEN" not in upper, u"DASH" not in upper, len(upper),
                upper)
        found.append((rank, raw, fl(d.get(40)) or sum(abs(v)
                                                     for v in dashes)))
    if not found:
        return None, 0.0
    found.sort()
    return found[0][1], found[0][2]


def clean_record(pairs):
    """pairs of a table record / entity without its reactors, extension
    dictionary, embedded object and extended data"""
    out, skip = [], False
    for code, raw in pairs:
        if code == 102:
            skip = raw.strip().startswith(u"{") and \
                not raw.strip().endswith(u"}")
            continue
        if skip:
            continue
        if code == 101 or code >= 1000:
            break
        out.append((code, raw))
    return out


def count_up(dxf, table, added, replace):
    """the table's record count (70) + added"""
    k0, k1 = table[u"head"]
    for k in range(k0, k1):
        if dxf.codes[k] == 70:
            replace[k] = u"%d" % (int(fl(dxf.v(k))) + added)
            return


def attrib_pairs(dxf, attdef, value, ins, base, k, layer, pair, lib,
                 modern):
    """ATTRIB of an inserted block: its ATTDEF moved / scaled, our value"""
    pairs = clean_record(dxf.pairs(attdef.k0, attdef.k1))
    d = first_values(pairs)
    sign = -1.0 if fl(d.get(230), 1.0) < 0 else 1.0
    has_value = False
    for code, raw in pairs:
        if code == 0:
            pair(0, u"ATTRIB")
        elif code == 5:
            if lib.handles:
                pair(5, Raw(lib.new_handle()))
        elif code == 330:
            if lib.model_owner:
                pair(330, Raw(lib.model_owner))
        elif code == 8:
            pair(8, layer if raw.strip() == u"0" else Raw(raw))
        elif code == 100 and raw.strip() == u"AcDbAttributeDefinition":
            pair(100, Raw(u"AcDbAttribute"))
        elif code == 3:
            continue                             # prompt: definitions only
        elif code == 1:
            pair(1, value)
            has_value = True
        elif code in (10, 11):
            x = sign * (ins[0] + (sign * fl(raw) - base[0]) * k)
            pair(code, x)
        elif code in (20, 21):
            pair(code, ins[1] + (fl(raw) - base[1]) * k)
        elif code == 40:
            pair(40, fl(raw) * k)
        else:
            pair(code, Raw(raw))
        if code == 40 and not has_value and 1 not in d:
            pair(1, value)
            has_value = True


def write_library_dxf(boards, path, symbols):
    make_drawing(boards, LibraryDxf(symbols)).save(path)


def blocks_preview(symbols):
    """the symbols used, side by side with their names (SVG)"""
    svg = Svg(symbols)
    svg.SCALE = 5.0
    for role, draw in SYMBOLS:
        svg.define_block(role, draw)
    roles = [r for r in ROLE_ORDER
             if r != u"incomer" or symbols.mapped(r)]
    boxes = dict((role, symbols.box(role)) for role in roles)
    low = min(b[1] for b in boxes.values()) - 6.0
    x = 0.0
    for role in roles:
        x0, y0, x1, y1 = boxes[role]
        name = symbols.blocks[role].name if symbols.mapped(role) else BUILTIN
        width = max(x1 - x0, len(ROLE_LABELS[role]) * 2.2 * 0.62,
                    len(name) * 2.0 * 0.62)
        cx = x + width / 2.0
        svg.insert(role, cx - (x0 + x1) / 2.0, 0.0, u"JR-SCH-SYMBOL", {})
        svg.text(cx, low, 2.2, ROLE_LABELS[role], u"T", align=u"center")
        svg.text(cx, low - 3.4, 2.0, name, u"T", align=u"center")
        x += width + 10.0
    return svg.markup()


def pick_library(last=u""):
    try:
        path = forms.pick_file(
            files_filter=u"CAD drawing (*.dxf;*.dwg)|*.dxf;*.dwg|DXF (*.dxf)|"
                         u"*.dxf",
            init_dir=os.path.dirname(last) if last else u"",
            title=u"Your CAD file with the blocks (saved as DXF)")
    except Exception:
        path = forms.pick_file(file_ext="dxf")
    if not path:
        return None
    if path.lower().endswith(u".dwg"):
        dxf = os.path.splitext(path)[0] + u".dxf"
        if os.path.isfile(dxf):
            forms.alert(u"Revit can not read a DWG - the DXF with the same "
                        u"name is used:\n{}".format(dxf), title=TITLE)
            return dxf
        forms.alert(u"Revit can not read a DWG file.\n\nOpen it in AutoCAD "
                    u"once and SAVEAS -> 'AutoCAD 2018 DXF' (same folder), "
                    u"then pick the .dxf here.", title=TITLE)
        return None
    return path


_LIBRARIES = {}


def load_library(path):
    """read once per run (again when the file changed)"""
    key = (os.path.normcase(os.path.abspath(path)), os.path.getmtime(path))
    if key not in _LIBRARIES:
        _LIBRARIES.clear()
        _LIBRARIES[key] = BlockLibrary(path)
    return _LIBRARIES[key]


def describe_block(library, name):
    block = library.find(name)
    prims, attdefs = library.geometry(block.key)
    box = prims_box(prims)
    parts = [u"{} x {}".format(fmt(box[2] - box[0], 1),
                               fmt(box[3] - box[1], 1)) if box else u"empty"]
    tags = [a.tag for a in attdefs if not a.constant and a.tag]
    if tags:
        parts.append(u"attributes: " + u", ".join(tags[:6]) +
                     (u" ..." if len(tags) > 6 else u""))
    used = library.ref_count.get(block.key, 0)
    if used:
        parts.append(u"used {}x".format(used))
    return u"{}   [{}]".format(name, u"; ".join(parts))


def choose_blocks(library, mapping, manual=None):
    """click a symbol, pick its block (or the built-in symbol); the roles
    picked by hand go into manual"""
    names = library.block_names()
    mapping = dict(mapping)
    manual = manual if manual is not None else set()
    while True:
        lookup, buttons = {}, []
        for role in ROLE_ORDER + SHEET_ROLES:
            label = u"{}  =  {}".format(
                ROLE_LABELS[role], mapping.get(role) or (
                    NO_GROUP if role == u"incomer" else
                    SHEET_EMPTY.get(role, BUILTIN)))
            lookup[label] = role
            buttons.append(label)
        done = u"Done - use these blocks"
        buttons.append(done)
        picked = forms.CommandSwitchWindow.show(
            buttons, message=u"Blocks file: {} ({} blocks)\nClick a symbol "
            u"to choose its block from your file.".format(
                os.path.basename(library.path), len(names)))
        role = lookup.get(picked)
        if role is None:
            return mapping
        ranked = sorted(names, key=lambda n: (
            -block_score(library, role, n), n.lower()))
        options, labels = [NO_GROUP if role == u"incomer" else
                           SHEET_EMPTY.get(role, BUILTIN)], {}
        for name in ranked:
            label = describe_block(library, name)
            labels[label] = name
            options.append(label)
        chosen = forms.SelectFromList.show(
            options, title=u"Block for: {}".format(ROLE_LABELS[role]),
            button_name=u"Use this block", multiselect=False, width=760,
            height=640)
        if chosen:
            mapping[role] = labels.get(chosen, u"")
            manual.add(role)


def catalogue_svg(library, mapping, limit=120):
    """every block of your file as a small picture with its name, most
    used first, and the symbol it was matched to"""
    roles = dict((v.upper(), ROLE_LABELS[k].split(u" (")[0])
                 for k, v in mapping.items() if v and k in ROLE_LABELS)
    names = sorted(library.block_names(), key=lambda n: (
        -library.ref_count.get(n.upper(), 0), n.lower()))[:limit]
    cols, tw, th, pad, art = 8, 140.0, 124.0, 10.0, 70.0
    rows = max(1, (len(names) + cols - 1) // cols)
    back, ink, hot = Svg.BACK, Svg.INK, u"#7fd3ff"
    out = [u'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %.0f %.0f" '
           u'width="100%%" style="max-width:%.0fpx;background:%s">' % (
               cols * tw, rows * th, cols * tw, back)]
    for i, name in enumerate(names):
        x0, y0 = (i % cols) * tw, (i // cols) * th
        role = roles.get(name.upper())
        out.append(u'<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" '
                   u'fill="none" stroke="%s" stroke-width="%s"/>' % (
                       x0 + 3, y0 + 3, tw - 6, th - 6, hot if role else
                       u"#555c6b", u"2" if role else u"1"))
        prims = library.geometry(name.upper())[0]
        box = library.box(name.upper())
        if box:
            w, h = box[2] - box[0], box[3] - box[1]
            fits_w = (tw - 2 * pad) / w if w > 0 else None
            fits_h = art / h if h > 0 else None
            k = min(v for v in (fits_w, fits_h) if v is not None)
            ox = x0 + pad + ((tw - 2 * pad) - w * k) / 2.0
            oy = y0 + pad + (art - h * k) / 2.0

            def X(x):
                return ox + (x - box[0]) * k

            def Y(y):
                return oy + (box[3] - y) * k
            for p in prims[:600]:
                if p[0] == u"p":
                    points = u" ".join(u"%.1f,%.1f" % (X(px), Y(py))
                                       for px, py in p[1])
                    out.append(u'<%s points="%s" fill="%s" stroke="%s" '
                               u'stroke-width="1"/>' % (
                                   u"polygon" if p[2] else u"polyline",
                                   points, ink if p[3] else u"none", ink))
                elif p[4].strip():
                    turn = (u' transform="rotate(%.0f %.1f %.1f)"' % (
                        -p[6], X(p[1]), Y(p[2]))) if p[6] else u""
                    out.append(u'<text x="%.1f" y="%.1f" font-family="Arial" '
                               u'font-size="%.1f" fill="%s" text-anchor="%s"'
                               u'%s>%s</text>' % (
                                   X(p[1]), Y(p[2]), max(p[3] * k * 1.3, 4.0),
                                   ink, {u"left": u"start",
                                         u"center": u"middle",
                                         u"right": u"end"}[p[5]], turn,
                                   xml_escape(p[4])))
        label = name if len(name) <= 24 else name[:23] + u"\u2026"
        used = library.ref_count.get(name.upper(), 0)
        out.append(u'<text x="%.1f" y="%.1f" font-family="Arial" '
                   u'font-size="11" fill="%s" text-anchor="middle">%s</text>'
                   % (x0 + tw / 2.0, y0 + th - 26, ink, xml_escape(label)))
        out.append(u'<text x="%.1f" y="%.1f" font-family="Arial" '
                   u'font-size="10" fill="%s" text-anchor="middle">%s</text>'
                   % (x0 + tw / 2.0, y0 + th - 12, hot if role else
                      u"#a9b0bd", xml_escape(role or (
                          u"used {}x".format(used) if used else u"not used"))))
    out.append(u'</svg>')
    return u"".join(out)


def show_catalogue(library, mapping):
    names = library.block_names()
    output.print_md(u"### Blocks in {} ({}, most used first)\nBlue = matched "
                    u"to a symbol (from the block names and from the texts "
                    u"next to them in your drawing, e.g. TCL above the load "
                    u"symbol). Change any of them in the next window."
                    .format(os.path.basename(library.path), len(names)))
    try:
        output.print_html(catalogue_svg(library, mapping))
    except Exception:
        output.print_code(traceback.format_exc())


def show_blocks(symbols):
    output.print_md(u"### Symbols: {}".format(symbols.describe()))
    if symbols.library is not None:
        output.print_md(u"Scale: 1 schematic unit = {} of your drawing "
                        u"(from its text height / the block sizes).".format(
                            fmt(symbols.scale, 4)))
        learned = symbols.describe_text()
        if learned:
            output.print_md(u"Taken from your drawing: " + learned)
    try:
        output.print_html(blocks_preview(symbols))
    except Exception:
        output.print_code(traceback.format_exc())


# =============================================================================
# Choosing the boards
# =============================================================================
def schedule_views():
    """panel id -> PanelScheduleView (not templates)"""
    out = {}
    for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
        try:
            if view.IsPanelScheduleTemplate():
                continue
            out.setdefault(id_value(view.GetPanel()), view)
        except Exception:
            pass
    return out


def is_board(element):
    try:
        return id_value(element.Category.Id) == int(
            DB.BuiltInCategory.OST_ElectricalEquipment) and \
            element.MEPModel is not None
    except Exception:
        return False


def selected_boards(views):
    """Boards from the selection, else the open panel schedule."""
    out, seen = [], set()
    try:
        ids = list(revit.uidoc.Selection.GetElementIds())
    except Exception:
        ids = []
    elements = [doc.GetElement(i) for i in ids]
    if not elements and isinstance(doc.ActiveView, PanelScheduleView):
        elements = [doc.ActiveView]
    for element in elements:
        panel = None
        if isinstance(element, PanelScheduleView):
            try:
                panel = doc.GetElement(element.GetPanel())
            except Exception:
                panel = None
        elif is_board(element):
            panel = element
        if panel is not None and id_value(panel.Id) not in seen:
            seen.add(id_value(panel.Id))
            out.append(panel)
    return out




def board_type(name):
    """'SMDB' (SMDB, ESMDB), 'MDB' (MDB, EMDB, MSB), 'DB' (DB, LDB, PDB,
    EDB, ELDB, EPDB ...) or 'Other' - from the board name."""
    tokens = [t for t in re.split(r"[^A-Z0-9]+", (name or u"").upper()) if t]
    for pattern, kind in ((r"^E?SMDB\d*$", u"SMDB"),
                          (r"^E?(MDB|MSB|MSWB|LVSB)\d*$", u"MDB"),
                          (r"^[A-Z]{0,3}DB\d*$", u"DB")):
        for token in tokens:
            if re.match(pattern, token):
                return kind
    return u"Other"


KIND_ORDER = [u"MSB", u"MSWB", u"LVSB", u"MDB", u"EMDB", u"SMDB", u"ESMDB",
              u"USMDB", u"MCC", u"EMCC", u"PCC", u"DB", u"EDB", u"LDB",
              u"ELDB", u"PDB", u"EPDB", u"UDB"]


def name_type(name):
    """the board's own type from its name, for ticking by type: ESMDB,
    SMDB, EMDB, MDB, MCC, EDB, DB ... (letters of the first name part that
    ends in DB / MSB / MCC ...), else 'Other'"""
    tokens = [t for t in re.split(r"[^A-Z0-9]+", (name or u"").upper()) if t]
    for token in tokens:
        found = re.match(r"^([A-Z]*(?:DB|MSB|MSWB|LVSB|MCC|PCC))\d*$", token)
        if found:
            return found.group(1)
    return u"Other"


def name_types(names):
    """the types of these boards, in the order MDB ... SMDB ... DB, Other
    last"""
    kinds = set(name_type(n) for n in names)
    return sorted(kinds, key=lambda k: (
        k == u"Other", KIND_ORDER.index(k) if k in KIND_ORDER else
        len(KIND_ORDER), k))


def pick_boards(views, ticked=()):
    """Tick boards in a list with a drop-down: All boards / SMDB / MDB /
    DB / Other. Ticks are kept when switching the drop-down."""
    panels = []
    for element in DB.FilteredElementCollector(doc).OfCategory(
            DB.BuiltInCategory.OST_ElectricalEquipment)\
            .WhereElementIsNotElementType():
        if id_value(element.Id) in views:
            panels.append(element)
    panels.sort(key=lambda p: panel_name(p).lower())
    ticked_ids = set(id_value(p.Id) for p in ticked)
    entries = []                                   # (item, panel)
    for panel in panels:
        label = panel_name(panel)
        try:
            item = forms.TemplateListItem(
                label, checked=id_value(panel.Id) in ticked_ids)
        except Exception:
            item = label
        entries.append((item, panel))
    if not entries:
        forms.alert(u"No panel in this model has a panel schedule.",
                    title=TITLE)
        return []
    groups, first = {}, None
    all_name = u"All boards ({})".format(len(entries))
    groups[all_name] = [item for item, _ in entries]
    for kind in name_types([panel_name(p) for _, p in entries]):
        members = [item for item, panel in entries
                   if name_type(panel_name(panel)) == kind]
        if members:
            name = u"{} ({})".format(kind, len(members))
            groups[name] = members
            first = first or name
    default = first if first and first.startswith(u"SMDB") else all_name
    chosen = forms.SelectFromList.show(
        groups, multiselect=True, button_name=u"Use ticked boards",
        title=u"Boards for the schematics - board type in the drop-down",
        group_selector_title=u"Board type:", default_group=default,
        width=560, height=640)
    if not chosen:
        return []
    out, seen = [], set()
    for item, panel in entries:                    # ticks of every group
        if getattr(item, "checked", False) and id_value(panel.Id) not in seen:
            seen.add(id_value(panel.Id))
            out.append(panel)
    if out:
        return out
    if not isinstance(chosen, (list, tuple)):      # plain names fallback
        chosen = [chosen]
    names = set(getattr(c, "item", c) for c in chosen)
    return [panel for _, panel in entries if panel_name(panel) in names]


def safe_file_name(text):
    return re.sub(r'[<>:"/\\|?*]+', u"-", text or u"board").strip() or \
        u"board"


def free_path(path):
    """path, or path with (2), (3) ... when the file is open / locked"""
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(path):
        try:
            with open(path, "a"):
                pass
            return path
        except (IOError, OSError):
            path = u"{} ({}){}".format(base, n, ext)
            n += 1
    return path


# =============================================================================
# Button
# =============================================================================
CHOOSE_LIBRARY = u"Choose my CAD blocks file (DXF)"
MATCH_BLOCKS = u"Match my blocks to the symbols"
USE_LIBRARY = u"Use my CAD blocks"
BUS_WIDTH = u"Busbar width"
DEMAND_FACTOR = u"Demand factor"


def bus_setting(config):
    """the 'Busbar width' setting: a number, or None = as your drawing"""
    return num(config.get_option("sch_bus_width", u"") or u"")


def ask_bus_width(config):
    current = config.get_option("sch_bus_width", u"") or u""
    value = forms.ask_for_string(
        default=current, title=TITLE,
        prompt=u"Busbar width, as AutoCAD shows it for your busbar "
               u"(Properties > Global width), in your drawing's units "
               u"(without a blocks file: mm).\n"
               u"Empty = as your drawing (else 0.8). 0 = a plain line.")
    if value is None:
        return
    value = value.strip()
    if value and num(value) is None:
        forms.alert(u"Not a number: " + value, title=TITLE)
        return
    config.sch_bus_width = fmt(num(value), 4) if value else u""
    script.save_config()


def short(text, size=24):
    text = u" ".join((text or u"").split())
    return text if len(text) <= size else text[:size - 3] + u"..."


def demand_setting(config):
    """the 'Demand factor' setting text ('' = as the schedule / Revit)"""
    return (config.get_option("sch_demand", u"") or u"").strip()


def ask_demand(config):
    value = forms.ask_for_string(
        default=demand_setting(config), title=TITLE,
        prompt=u"Demand factor for MDL = TCL x demand factor.\n"
               u"The panel schedule always comes first: a board whose "
               u"schedule shows DEMAND FACTOR / MDL uses those values.\n"
               u"This setting is only for boards whose schedule shows "
               u"neither (empty = a demand factor parameter, else Revit's "
               u"own).\n"
               u"Or one for all boards: 0.8 (or 80%)\n"
               u"Or by the start of the board name: SMDB=0.6; DB=0.8; MDB=0.7")
    if value is None:
        return
    value = value.strip()
    if value and not re.search(r"[0-9]", value):
        forms.alert(u"No number in: " + value, title=TITLE)
        return
    bad = [v for _, v in re.findall(
        r"(?:([A-Za-z][A-Za-z0-9_\-]*)\s*[=:]\s*)?([0-9]+(?:[.,][0-9]+)?\s*%?)",
        value) if factor(num(v), v) is None]
    if bad:
        forms.alert(u"Not a demand factor (0.01 - 1, or 1 - 100 %): " +
                    u", ".join(bad), title=TITLE)
        return
    config.sch_demand = value
    script.save_config()


LOADS_KVA = u"TCL / MDL on the drawing in kVA (off: kW)"


UPS_ONE = u"USMDB / UPS fed boards: one feeder only (one MCCB + MFM to " \
    u"the UPS; off: two)"


def set_load_unit(config):
    global DRAWING_LOAD_UNIT, UPS_FEEDERS
    DRAWING_LOAD_UNIT = u"kVA" if config.get_option("sch_kva", True) \
        else u"kW"
    UPS_FEEDERS = 1 if config.get_option("sch_ups_one", False) else 2


DXF_EACH = u"DXF - one file per board"
DXF_ALL = u"DXF - all boards in one file"
DXF_SHEETS = u"All boards file in frames (rows; a new frame when one is " \
    u"full; my table top right in each)"


def saved_mapping(config):
    """the blocks you picked by hand (older versions saved their guesses
    too - those are not kept, the matching is better now)"""
    if (config.get_option("sch_blocks_v", 0) or 0) < 2:
        return {}
    return parse_mapping(config.get_option("sch_blocks", u"") or u"")


def board_panels(views):
    """every board with a panel schedule, by name"""
    panels = []
    for element in DB.FilteredElementCollector(doc).OfCategory(
            DB.BuiltInCategory.OST_ElectricalEquipment)\
            .WhereElementIsNotElementType():
        if id_value(element.Id) in views:
            panels.append(element)
    panels.sort(key=lambda p: panel_name(p).lower())
    return panels


def match_library(config, path, library_path):
    """read your blocks file and let you match its blocks to the symbols
    -> the path (saved in the settings) or None"""
    try:
        library = load_library(path)
    except Exception as error:
        output.print_md(u"**Could not read the blocks file** "
                        u"`{}`  \nVersion {}".format(path, VERSION))
        output.print_code(traceback.format_exc())
        forms.alert(u"Could not read the blocks file:\n{}\n\n{}\n\n"
                    u"Save it in AutoCAD as an ASCII DXF "
                    u"(SAVEAS > DXF) and choose it again. The "
                    u"details are in the pyRevit output window."
                    .format(path, error), title=TITLE)
        return None
    if not library.block_names():
        forms.alert(u"No blocks found in:\n{}".format(path), title=TITLE)
        return None
    same = os.path.normcase(os.path.abspath(path)) == \
        os.path.normcase(os.path.abspath(library_path or u"."))
    saved = saved_mapping(config) if same else {}
    manual = set(saved)
    show_catalogue(library, resolve_mapping(library, saved))
    mapping = choose_blocks(library, resolve_mapping(library, saved), manual)
    config.sch_library = path
    config.sch_use_library = True
    config.sch_blocks = mapping_text(dict(
        (r, mapping.get(r) or u"") for r in manual))
    config.sch_blocks_v = 2
    script.save_config()
    symbols = Symbols(library, mapping)
    symbols.bus_setting = bus_setting(config)
    show_blocks(symbols)
    return path


def bus_problem(value):
    value = (value or u"").strip()
    if value and num(value) is None:
        return u"Busbar width - not a number: " + value
    return None


def demand_problem(value):
    value = (value or u"").strip()
    if not value:
        return None
    if not re.search(r"[0-9]", value):
        return u"Demand factor - no number in: " + value
    bad = [v for _, v in re.findall(
        r"(?:([A-Za-z][A-Za-z0-9_\-]*)\s*[=:]\s*)?([0-9]+(?:[.,][0-9]+)?\s*%?)",
        value) if factor(num(v), v) is None]
    if bad:
        return u"Not a demand factor (0.01 - 1, or 1 - 100 %): " + \
            u", ".join(bad)
    return None


XL_FROM = u"Draw from my Excel"
XL_REVIT = u"Use the Revit panel schedules"
XL_TEMPLATE = u"Make an Excel template"


XL_SEP = u" | "             # between your Excel files in the path box


def xl_files(text):
    """the Excel files in the path box (one, or several with ' | ')"""
    out = []
    for part in (text or u"").split(u"|"):
        part = part.strip().strip(u'"')
        if part and part not in out:
            out.append(part)
    return out


def xl_exists(text):
    return any(os.path.isfile(p) for p in xl_files(text))


def pick_xl(last=u"", add=False):
    """your Excel files (xlsx / xlsm / csv; several: Ctrl / Shift + click)
    -> 'a.xlsx | b.xlsx' or None. add: added to the ones you have."""
    files = xl_files(last)
    init = os.path.dirname(files[-1]) if files else u""
    title = u"Your Excel(s) with the boards and their ways - Ctrl + click " \
        u"for more than one"
    try:
        picked = forms.pick_file(
            files_filter=u"Excel workbook (*.xlsx;*.xlsm)|*.xlsx;*.xlsm|"
                         u"CSV (*.csv)|*.csv",
            init_dir=init, multi_file=True, title=title)
    except Exception:
        try:
            picked = forms.pick_file(file_ext="xlsx", multi_file=True)
        except Exception:
            picked = forms.pick_file(file_ext="xlsx")
    if not picked:
        return None
    if not isinstance(picked, (list, tuple)):
        picked = [picked]
    picked = [u"{}".format(p) for p in picked]
    if add:
        picked = files + [p for p in picked if p not in files]
    return XL_SEP.join(picked)


def load_xl(path, config):
    """read your Excel file(s) -> {'path', 'boards', 'problems', 'files'};
    the boards of all files in one list (the same board name in two files:
    the second one gets ' (2)')"""
    files = xl_files(path)
    many = len(files) > 1
    boards, problems, names = [], [], set()
    for one in files:
        label = os.path.basename(one)
        if not os.path.isfile(one):
            problems.append(u"Excel not found: " + one)
            continue
        try:
            got, found = excel_boards(one, demand_setting(config))
        except Exception as error:
            got, found = [], [u"Could not read the Excel (close it in "
                              u"Excel and try again): {}".format(error)]
        problems += [(label + u": " + t) if many else t for t in found]
        if not got and not found:
            problems.append(u"{}: no boards found".format(label))
        for board in got:
            name, n = board[u"name"], 2
            while norm(name) in names:
                name = u"{} ({})".format(board[u"name"], n)
                n += 1
            if name != board[u"name"]:
                problems.append(u"{} is in more than one Excel - the one in "
                                u"{} is {}".format(board[u"name"], label,
                                                   name))
                board[u"name"] = name
            names.add(norm(name))
            board[u"xl_file"] = label
            boards.append(board)
    return {u"path": XL_SEP.join(files), u"boards": boards,
            u"problems": problems, u"files": files}


def ask_jr(views, boards, config, folder, library_path, xl=None):
    """the JR Tools window -> (boards, folder, library path, action) with
    action 'go' / 'match' / 'excel' / 'revit' / 'template', or None
    (cancelled). xl: your Excel (load_xl) - its boards are listed instead
    of Revit's panel schedules."""
    if xl is not None:
        panels = xl[u"boards"]
        key_of = lambda b: u"{}".format(panels.index(b))
        name_of = lambda b: b[u"name"]
        last = set(n for n in (config.get_option("sch_xl_boards", u"") or
                               u"").split(u";;") if n)
        # as last time; the first time nothing - tick the boards you want
        ticked = [key_of(b) for b in panels if b[u"name"] in last]
    else:
        panels = board_panels(views)
        if not panels:
            forms.alert(u"No panel in this model has a panel schedule - "
                        u"pick your Excel to draw from it.", title=TITLE)
            return [], folder, library_path, u"need_excel"
        key_of = lambda p: id_value(p.Id)
        name_of = panel_name
        by_id = dict((id_value(p.Id), p) for p in panels)
        ticked = [id_value(p.Id) for p in boards if id_value(p.Id) in by_id]
        if not ticked:                   # nothing selected: as last time
            last = set(n for n in (config.get_option("sch_boards", u"") or
                                   u"").split(u";;") if n)
            ticked = [i for i, p in by_id.items() if panel_name(p) in last]
    form = JRForm(
        u"SCHEMATICS",
        (u"My Excel" if xl is not None else u"Panel schedules") +
        u"  ->  summary sheet (Excel)  |  single-line "
        u"schematic DXF for AutoCAD   -   nothing in the model is changed",
        u"CREATE SCHEMATICS", version=VERSION, tool=TITLE)
    # 0 source
    body = form.card(u"DRAW FROM", u"my Excel" if xl is not None else
                     u"Revit panel schedules")
    xl_path = xl[u"path"] if xl is not None else (
        config.get_option("sch_xl_path", u"") or u"")
    form.path(body, u"xl_path", u"My Excel", xl_path, pick_xl, width=70,
              tip=u"Boards and their ways - the summary sheet layout. More "
                  u"than one Excel: Ctrl + click them, or 'Add another "
                  u"Excel'",
              on_pick=lambda f, new: f.finish(u"excel"))

    def add_xl(f):
        new = pick_xl(f.value(u"xl_path"), add=True)
        if new:
            f.set_value(u"xl_path", new)
            f.finish(u"excel")
    if xl is not None:
        form.buttons(body, [
            (u"Add another Excel", add_xl),
            (u"Read it again", lambda f: f.finish(u"excel")),
            (XL_REVIT, lambda f: f.finish(u"revit")),
            (XL_TEMPLATE, lambda f: f.finish(u"template"))], light=True)
    else:
        form.buttons(body, [
            (XL_FROM, lambda f: f.finish(u"excel")),
            (XL_TEMPLATE, lambda f: f.finish(u"template"))], light=True)
    form.note(body, u"Excel layout as the summary sheet: a board row (A, "
                    u"TCL, MDL, Fed from, SPD Type, Busbar Detail) with its "
                    u"ways under it (Pole, A, Cable Size, ECC SIZE, TCL, "
                    u"MDL, Type of Outgoing 3P ISO / DB / SPARE, MFM, "
                    u"Starter, ELS) - or one table per board with BOARD "
                    u"NAME / FED FROM / INCOMER above it.")
    # 1 boards
    body = form.card(u"BOARDS", key=u"boards_note")
    many_xl = xl is not None and len(xl.get(u"files") or []) > 1
    form.checklist(body, u"boards", [
        (key_of(p), name_of(p) + (u"   - " + p.get(u"xl_file", u"")
                                  if many_xl else u""), key_of(p) in ticked,
         name_type(name_of(p))) for p in panels],
        height=330, groups=name_types([name_of(p) for p in panels]),
        all_label=u"All boards", type_boxes=True)
    if xl is None:
        form.buttons(body, [(u"Selected in Revit", lambda f: f.tick(
            u"boards", [id_value(p.Id) for p in selected_boards(views)]))],
            light=True)
    form.note(body, u"Tick a type (ESMDB, SMDB, EMDB, MDB, MCC, DB ...) "
                    u"for all its boards, or tick single boards in the "
                    u"list - e.g. one SMDB only. The type comes from the "
                    u"board name. Ticks are kept when you switch the "
                    u"drop-down or filter.")
    # 2 output
    body = form.card(u"OUTPUT", column=1)
    form.check(body, u"excel", u"Excel summary sheet "
               u"(summary-schematics-<date>.xlsx)",
               config.get_option("sch_excel", True))
    form.check(body, u"dxf", DXF_EACH, config.get_option("sch_dxf", True))
    form.check(body, u"dxf_all", DXF_ALL,
               config.get_option("sch_dxf_all", True))
    form.check(body, u"sheets", DXF_SHEETS,
               config.get_option("sch_sheets", True), indent=1,
               tip=u"Frame and table: your blocks file - 'Match my blocks' "
                   u"> Sheet frame / Table (else an A1 frame, no table)")
    form.path(body, u"folder", u"Folder", folder,
              lambda current: forms.pick_folder(
                  title=u"Folder for the summary sheet and schematics"),
              width=90)
    form.check(body, u"open", u"Open the folder when done",
               config.get_option("sch_open", True))
    # 3 drawing
    body = form.card(u"DRAWING", column=1)
    form.check(body, u"kva", LOADS_KVA, config.get_option("sch_kva", True))
    form.check(body, u"ups_one", UPS_ONE,
               config.get_option("sch_ups_one", False),
               tip=u"Ways to USMDB / UDB / UPSDB boards: ticked - one MCCB "
                   u"+ MFM line to the UPS; not ticked - two lines (UPS "
                   u"input + bypass)")
    form.text(body, u"demand", DEMAND_FACTOR, demand_setting(config),
              width=110, tip=u"0.8 (or 80%) for all boards, or by the start "
                             u"of the board name: SMDB=0.6; DB=0.8; MDB=0.7")
    form.note(body, u"The panel schedule comes first: boards whose schedule "
                    u"shows DEMAND FACTOR / MDL use those values. This is "
                    u"only for the others (empty = a demand factor "
                    u"parameter, else Revit's own). 0.8 / 80% for all, or "
                    u"SMDB=0.6; DB=0.8; MDB=0.7")
    form.text(body, u"bus", BUS_WIDTH,
              config.get_option("sch_bus_width", u"") or u"", width=110,
              box_width=90, tip=u"AutoCAD Properties > Global width of your "
                                u"busbar, in your drawing's units")
    form.note(body, u"Empty = as your drawing (else 0.8). 0 = a plain line.")
    # 4 your blocks
    body = form.card(u"MY CAD BLOCKS", u"optional", column=1)
    form.path(body, u"library", u"Blocks file", library_path, pick_library,
              width=90, tip=u"Your schematic drawing saved as DXF "
                            u"(SAVEAS > AutoCAD 2018 DXF)")
    form.check(body, u"use_library", USE_LIBRARY,
               config.get_option("sch_use_library", True))
    form.buttons(body, [(MATCH_BLOCKS + u" ...",
                         lambda f: f.finish(u"match"))], light=True)
    form.note(body, u"Revit can not read a DWG: save your drawing once from "
                    u"AutoCAD as DXF. The blocks are matched to the symbols "
                    u"by name and by the texts next to them in your drawing; "
                    u"'Match' shows them and lets you change any.")
    # preview
    form.stat(u"boards", u"boards")
    form.stat(u"files", u"files", highlight=True)
    form.stat(u"symbols", u"symbols")
    form.preview_box(u"names", u"BOARDS")
    form.preview_box(u"files", u"FILES")
    form.preview_box(u"drawing", u"ON THE DRAWING", mono=False)
    form.preview_box(u"warn", warn=True, mono=False)

    def chosen(f):
        ids = set(f.value(u"boards"))
        return [p for p in panels if key_of(p) in ids]

    def library_ok(f):
        path = f.value(u"library")
        return bool(path) and os.path.isfile(path) and \
            f.value(u"use_library")

    def refresh(f):
        picked = chosen(f)
        names = [name_of(p) for p in picked]
        stamp = u"<date>"
        files = []
        if f.value(u"excel") and picked:
            files.append(u"summary-schematics-{}.xlsx".format(stamp))
        if f.value(u"dxf") or (f.value(u"dxf_all") and len(picked) == 1):
            files += [u"{} - schematic.dxf".format(safe_file_name(n))
                      for n in names]
        if f.value(u"dxf_all") and len(picked) > 1:
            files.append(u"schematics-{}.dxf".format(stamp))
        f.set_stat(u"boards", len(picked))
        f.set_stat(u"files", len(files))
        f.set_stat(u"symbols", u"mine" if library_ok(f) else u"built-in")
        f.set_text(u"boards_note", u"{} of {} ticked".format(
            len(picked), len(panels)))
        f.set_text(u"names", u"\n".join(names[:14]) + (
            u"\n... and {} more".format(len(names) - 14)
            if len(names) > 14 else u"") if names else u"(tick boards)")
        f.set_text(u"files", (u"\n".join(files[:12]) + (
            u"\n... and {} more".format(len(files) - 12)
            if len(files) > 12 else u"")) if files else u"(nothing)")
        demand = f.value(u"demand")
        bus = f.value(u"bus")
        f.set_text(u"drawing", u"\n".join([
            u"TCL / MDL in " + (u"kVA" if f.value(u"kva") else u"kW"),
            u"Demand factor: the schedule first" + (
                u", else " + demand if demand else u""),
            u"Busbar width: " + (bus if bus else u"as my drawing"),
            u"Symbols: " + (u"my blocks - " + os.path.basename(
                f.value(u"library")) if library_ok(f) else
                u"built-in JR_SCH_* blocks")]))
        problems = []
        if xl is not None:
            problems += xl[u"problems"]
        if not picked:
            problems.append(u"Tick at least one board.")
        target = f.value(u"folder")
        if not target or not os.path.isdir(target):
            problems.append(u"Choose the folder for the files.")
        if not (f.value(u"excel") or f.value(u"dxf") or
                f.value(u"dxf_all")):
            problems.append(u"Tick the Excel sheet or a DXF output.")
        for problem in (bus_problem(bus), demand_problem(demand)):
            if problem:
                problems.append(problem)
        if f.value(u"use_library") and f.value(u"library") and \
                not os.path.isfile(f.value(u"library")):
            problems.append(u"Blocks file not found - the built-in symbols "
                            u"are used.")
        f.set_text(u"warn", u"\n".join(problems))
        f.status(problems[0] if problems else u"Ready: {} board(s), {} "
                 u"file(s) into {}".format(len(picked), len(files), target))

    def check(f):
        refresh(f)
        problems = [t for t in f.texts[u"warn"].Text.split(u"\n")
                    if t and not t.startswith(u"Blocks file not found") and
                    (xl is None or t not in xl[u"problems"])]
        return problems[0] if problems else None

    form.on_change = refresh
    form.validate = check
    action = form.show()
    if action is None:
        return None
    picked = chosen(form)
    if xl is not None:
        config.sch_xl_boards = u";;".join(name_of(p) for p in picked)
    else:
        config.sch_boards = u";;".join(panel_name(p) for p in picked)
    if form.value(u"xl_path"):
        config.sch_xl_path = form.value(u"xl_path")
    config.sch_excel = form.value(u"excel")
    config.sch_dxf = form.value(u"dxf")
    config.sch_dxf_all = form.value(u"dxf_all")
    config.sch_sheets = form.value(u"sheets")
    config.sch_open = form.value(u"open")
    config.sch_kva = form.value(u"kva")
    config.sch_ups_one = form.value(u"ups_one")
    config.sch_use_library = form.value(u"use_library")
    if not bus_problem(form.value(u"bus")):
        bus = form.value(u"bus")
        config.sch_bus_width = fmt(num(bus), 4) if bus else u""
    if not demand_problem(form.value(u"demand")):
        config.sch_demand = form.value(u"demand")
    folder = form.value(u"folder")
    config.sch_folder = folder
    path = form.value(u"library")
    if path and os.path.isfile(path):
        if path.lower().endswith(u".dwg"):
            path = os.path.splitext(path)[0] + u".dxf"
        if os.path.isfile(path) and action != u"match":
            config.sch_library = path
    script.save_config()
    set_load_unit(config)
    return picked, folder, path or library_path, action


def ask_classic(views, boards, config, folder, library_path, xl=None):
    """the plain pyRevit dialog (when the JR Tools window can not open)
    -> (boards, folder, library path, action) or None"""
    if xl is not None:
        last = set(n for n in (config.get_option("sch_xl_boards", u"") or
                               u"").split(u";;") if n)
        boards = [b for b in xl[u"boards"] if b[u"name"] in last] or \
            list(xl[u"boards"])
    while True:
        has_library = bool(library_path) and os.path.isfile(library_path)
        use_library = has_library and bool(
            config.get_option("sch_use_library", True))
        names = u", ".join(p[u"name"] if xl is not None else panel_name(p)
                           for p in boards[:12]) + (
            u" ..." if len(boards) > 12 else u"")
        message = (u"Boards ({}): {}\nFolder: {}\nSymbols: {}".format(
            len(boards), names or u"none selected", folder or u"(choose)",
            u"my blocks - " + os.path.basename(library_path) if use_library
            else u"built-in"))
        switches = {
            u"Excel summary sheet": bool(config.get_option("sch_excel", True)),
            DXF_EACH: bool(config.get_option("sch_dxf", True)),
            DXF_ALL: bool(config.get_option("sch_dxf_all", True)),
            DXF_SHEETS: bool(config.get_option("sch_sheets", True)),
            LOADS_KVA: bool(config.get_option("sch_kva", True)),
            UPS_ONE: bool(config.get_option("sch_ups_one", False)),
            u"Open the folder when done":
                bool(config.get_option("sch_open", True))}
        if has_library:
            switches[USE_LIBRARY] = use_library
        width = bus_setting(config)
        buttons = [u"Pick boards from a list", u"Choose folder",
                   CHOOSE_LIBRARY,
                   u"{} ({})".format(BUS_WIDTH, u"as my drawing" if width is
                                     None else fmt(width, 4)),
                   u"{} ({})".format(DEMAND_FACTOR, short(
                       demand_setting(config)) or u"as the schedule")]
        if has_library:
            buttons.append(MATCH_BLOCKS)
        buttons += [XL_REVIT if xl is not None else XL_FROM + u" ...",
                    XL_TEMPLATE]
        if xl is not None:
            message = u"From my Excel: {}\n".format(xl[u"path"]) + message
        if boards and folder and os.path.isdir(folder):
            buttons.insert(0, u"Create")
        result = forms.CommandSwitchWindow.show(
            buttons, switches=switches, message=message)
        picked, switches = result if isinstance(result, tuple) else (
            result, switches)
        if not picked:
            return None
        config.sch_excel = bool(switches.get(u"Excel summary sheet"))
        config.sch_dxf = bool(switches.get(DXF_EACH))
        config.sch_dxf_all = bool(switches.get(DXF_ALL))
        config.sch_sheets = bool(switches.get(DXF_SHEETS))
        config.sch_open = bool(switches.get(u"Open the folder when done"))
        config.sch_kva = bool(switches.get(LOADS_KVA))
        config.sch_ups_one = bool(switches.get(UPS_ONE))
        set_load_unit(config)
        if has_library:
            config.sch_use_library = bool(switches.get(USE_LIBRARY))
        script.save_config()
        if picked == XL_REVIT:
            return [], folder, library_path, u"revit"
        if picked.startswith(XL_FROM):
            return [], folder, library_path, u"pick_excel"
        if picked == XL_TEMPLATE:
            return boards, folder, library_path, u"template"
        if picked == u"Pick boards from a list" and xl is not None:
            names = [b[u"name"] for b in xl[u"boards"]]
            chosen = forms.SelectFromList.show(
                names, title=u"Boards of my Excel", multiselect=True,
                button_name=u"Use these boards")
            if chosen:
                boards = [b for b in xl[u"boards"] if b[u"name"] in chosen]
                config.sch_xl_boards = u";;".join(chosen)
                script.save_config()
            continue
        if picked == u"Pick boards from a list":
            boards = pick_boards(views, boards) or boards
            continue
        if picked.startswith(BUS_WIDTH):
            ask_bus_width(config)
            continue
        if picked.startswith(DEMAND_FACTOR):
            ask_demand(config)
            continue
        if picked == u"Choose folder":
            chosen = forms.pick_folder(title=u"Folder for the summary sheet "
                                             u"and schematics")
            if chosen:
                folder = chosen
                config.sch_folder = folder
                script.save_config()
            continue
        if picked in (CHOOSE_LIBRARY, MATCH_BLOCKS):
            path = pick_library(library_path) if picked == CHOOSE_LIBRARY \
                else library_path
            if path:
                library_path = match_library(config, path, library_path) or \
                    library_path
            continue
        break
    return boards, folder, library_path, u"go"


def run():
    import datetime
    bind()
    views = schedule_views()
    boards = selected_boards(views)
    config = script.get_config()
    folder = config.get_option("sch_folder", u"") or u""
    library_path = config.get_option("sch_library", u"") or u""
    classic = False
    xl = None
    xl_path = config.get_option("sch_xl_path", u"") or u""
    if config.get_option("sch_source", u"revit") == u"excel" and xl_path \
            and xl_exists(xl_path):
        xl = load_xl(xl_path, config)
    while True:
        got = None
        if not classic:
            try:
                got = ask_jr(views, boards, config, folder, library_path, xl)
            except Exception:
                classic = True
                output.print_md(u"The JR Tools window could not open - the "
                                u"plain dialog is used. {}".format(VERSION))
                output.print_code(traceback.format_exc())
        if classic:
            got = ask_classic(views, boards, config, folder, library_path,
                              xl)
        if got is None:
            return
        picked_boards, folder, library_path, action = got
        if xl is None and action in (u"go", u"match"):
            boards = picked_boards
        if action in (u"excel", u"pick_excel", u"need_excel"):
            xl_path = config.get_option("sch_xl_path", u"") or u""
            if action != u"excel" or not xl_path or \
                    not xl_exists(xl_path):
                xl_path = pick_xl(xl_path)
            if not xl_path and action == u"need_excel":
                return
            if xl_path:
                xl = load_xl(xl_path, config)
                config.sch_xl_path = xl_path
                config.sch_source = u"excel"
                script.save_config()
            continue
        if action == u"revit":
            xl = None
            config.sch_source = u"revit"
            script.save_config()
            continue
        if action == u"template":
            target = folder if folder and os.path.isdir(folder) else \
                forms.pick_folder(title=u"Folder for the Excel template")
            if target:
                try:
                    path = write_template(target)
                    forms.alert(u"Excel template written:\n{}\n\nFill it "
                                u"in (one board row, its ways under it; "
                                u"add boards the same way), save it and "
                                u"pick it with '{}'.".format(path, XL_FROM),
                                title=TITLE)
                    os.startfile(path)
                except Exception as error:
                    forms.alert(u"Could not write the template:\n{}"
                                .format(error), title=TITLE)
            continue
        if action == u"match":
            path = library_path if library_path and \
                os.path.isfile(library_path) else pick_library(library_path)
            if path:
                library_path = match_library(config, path, library_path) or \
                    library_path
            continue
        break
    dxf_each, dxf_all = config.sch_dxf, config.sch_dxf_all
    if not (config.sch_excel or dxf_each or dxf_all):
        forms.alert(u"Switch on the Excel summary sheet or a DXF "
                    u"schematic.", title=TITLE)
        return
    use_library = bool(library_path) and os.path.isfile(library_path) and \
        bool(config.get_option("sch_use_library", True))
    set_load_unit(config)
    output.print_md(u"## Schematics - {}".format(VERSION))
    read, problems = [], []
    symbols = Symbols()
    if use_library:
        try:
            library = load_library(library_path)
            symbols = Symbols(library, resolve_mapping(
                library, saved_mapping(config)))
        except Exception:
            problems.append((u"CAD blocks file " + library_path,
                             traceback.format_exc()))
    symbols.bus_setting = bus_setting(config)
    output.print_md(u"Symbols: " + symbols.describe())
    if symbols.library is not None and symbols.describe_text():
        output.print_md(u"Taken from your drawing: " +
                        symbols.describe_text())
    if xl is not None:
        # read again (the demand factor setting may have changed)
        output.print_md(u"From my Excel: `{}`".format(xl[u"path"]))
        names = [b[u"name"] for b in picked_boards]
        fresh = load_xl(xl[u"path"], config)
        for text in fresh[u"problems"]:
            output.print_md(u"- " + text)
        read = [b for b in fresh[u"boards"] if b[u"name"] in names]
    for panel in (boards if xl is None else []):
        try:
            read.append(read_board(panel, views.get(id_value(panel.Id)),
                                   demand_setting(config)))
        except Exception:
            problems.append((panel_name(panel), traceback.format_exc()))
    files = []
    stamp = datetime.date.today().strftime("%Y%m%d")
    if config.sch_excel and read:
        path = free_path(os.path.join(
            folder, u"summary-schematics-{}.xlsx".format(stamp)))
        try:
            table, strong = summary_table(read)
            write_xlsx(path, [(SUMMARY_SHEET, table, strong)])
            files.append(path)
        except Exception:
            problems.append((u"Excel", traceback.format_exc()))
    jobs = []
    if dxf_each or (dxf_all and len(read) == 1):
        jobs += [([board], u"{} - schematic.dxf".format(
            safe_file_name(board[u"name"]))) for board in read]
    if dxf_all and len(read) > 1:
        jobs.append((read, u"schematics-{}.dxf".format(stamp)))
    sheets = bool(config.get_option("sch_sheets", True))
    for group, name in jobs:
        path = free_path(os.path.join(folder, name))
        try:
            write_dxf(group, path, symbols, sheets=sheets and
                      name.startswith(u"schematics-"))
            files.append(path)
        except Exception:
            problems.append((name, traceback.format_exc()))
    for board in read:
        output.print_md(u"### {} - {} ways, fed from {}".format(
            board[u"name"], len(board[u"rows"]), board[u"fed"] or u"?"))
        if board.get(u"demand"):
            output.print_md(board[u"demand"])
        if board.get(u"criteria"):
            output.print_md(board[u"criteria"])
        for note in board[u"notes"]:
            output.print_md(u"- " + note)
        try:
            picture = preview_svg([board], symbols)
            if jobs:
                path = free_path(os.path.join(folder, u"{} - preview.svg"
                                              .format(safe_file_name(
                                                  board[u"name"]))))
                with io.open(path, "w", encoding="utf-8") as f:
                    f.write(picture)
                files.append(path)
            output.print_html(picture)
        except Exception:
            problems.append((board[u"name"] + u" preview",
                             traceback.format_exc()))
        output.print_table(
            [[u"" if v is None else fmt(v) if isinstance(v, float) else
              u"{}".format(v) for v in row] for row in sheet_rows(board)],
            columns=HEADINGS)
    for name, error in problems:
        output.print_md(u"### Problem: {}".format(name))
        output.print_code(error)
    if files:
        output.print_md(u"### Files\n" + u"\n".join(
            u"- {}".format(f) for f in files))
        if symbols.library is not None:
            output.print_md(
                u"DXF: a copy of {} with the schematic below your drawing, "
                u"drawn with your blocks (attributes filled where the tag "
                u"fits), your drawing's layers, font, text sizes and cable "
                u"wording (layers JR-SCH-* only where your drawing has "
                u"none). Your own file "
                u"is not changed.".format(
                    os.path.basename(symbols.library.path)))
        else:
            output.print_md(u"DXF: open it in AutoCAD, or Insert / "
                            u"copy-paste it into your schematic drawing - "
                            u"blocks with the same names as {} use your "
                            u"drawing's blocks. For your own blocks: "
                            u"'{}'.".format(u", ".join(sorted(
                                BLOCKS.values())), CHOOSE_LIBRARY))
        if config.sch_open:
            try:
                os.startfile(folder)
            except Exception:
                pass
    forms.alert(u"{} board(s) read, {} file(s) written{}.".format(
        len(read), len(files), u", {} problem(s) - see the output window"
        .format(len(problems)) if problems else u""), title=TITLE)
