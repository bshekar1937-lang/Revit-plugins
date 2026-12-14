# -*- coding: utf-8 -*-
"""Schematics - Revit boards -> summary sheet (Excel) + single-line
schematic (DXF for AutoCAD).

Select the boards in Revit (panels in a view, panel schedules in the
Project Browser, or an open panel schedule) and run. For every board:

* a sheet in summary-schematics-<date>.xlsx with the columns
  Equipment/ Feeder Reference | Pole | A | Cable Size | ECC SIZE | TCL | MDL |
  Fed from/ Type of Outgoing | Location | Fault Duty | SPD Type |
  Busbar Detail | Breaker type | MFM | Starter | ELS
  - first row the board itself (incomer, totals, fed from, busbar), then
  one row per way in schedule order (spares and spaces too);
* <board> - schematic.dxf (and schematics-<date>.dxf with all boards
  stacked): busbar with one outgoing per way - MCCB with rating / poles,
  MFM where the way has MFM = YES, cable and ECC text along the line,
  isolator or DB symbol, load name and TCL at the top, spares with an
  arrow; below the busbar the incomer (MFM, MCCB rating / poles / kA,
  R Y B lamps, FED FROM ...), the SPD (Type 2), busbar text, board box
  (TCL / MDL / FOS / LOC), earth bar and the dashed board outline. Symbols
  are blocks (BLOCKS below): pasted into a drawing that already has blocks
  with those names, AutoCAD keeps that drawing's blocks.

Values are read from what the panel schedule shows (columns found by their
headings: BREAKER RATING, SP/TP, NO OF RUNS / NO. CABLES, CORES, SIZE,
ECC SIZE, FAULT DUTY, TCL (KW), TCL (KVA) ...; labels BUSBAR RATING,
FAULT RATING, SPD TYPE, TOTAL CONNECTED LOAD, DEMAND FACTOR, MAXIMUM DEMAND
LOAD), with the circuit / panel data as fallback. Nothing in the model is
changed.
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

VERSION = u"2026-12-14 v4 (board type drop-down: SMDB / MDB / DB)"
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
YES_NO_DEFAULT = u"NO"                 # MFM / Starter / ELS when not found
DRAWING_LOAD_UNIT = u"kW"              # TCL / MDL on the schematic: kW or kVA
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
SQ = u"mm²"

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


def yes_no(element, word):
    """MFM / Starter / ELS: a parameter that starts with the word -> YES / NO
    (Yes/No parameter, YES / NO text, any other value = YES)."""
    if element is None:
        return YES_NO_DEFAULT
    key = norm(word)
    try:
        params = list(element.Parameters)
    except Exception:
        return YES_NO_DEFAULT
    for param in params:
        try:
            name = norm(param.Definition.Name)
        except Exception:
            continue
        if not name.startswith(key) or not param.HasValue:
            continue
        try:
            if param.StorageType == DB.StorageType.Integer:
                return u"YES" if param.AsInteger() else u"NO"
        except Exception:
            pass
        text = param_text(param).upper()
        if text in (u"YES", u"Y", u"TRUE", u"1"):
            return u"YES"
        if text in (u"NO", u"N", u"FALSE", u"0", u"-", u""):
            return u"NO"
        return u"YES"
    return YES_NO_DEFAULT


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
        if row_kind(body, r) == u"heading":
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
    (u"cores", lambda last, joined: u"core" in joined),
    (u"cabletype", lambda last, joined: u"cabletype" in joined or
     u"type" in last and u"cable" in joined),
    (u"fault", lambda last, joined: u"fault" in joined),
    (u"elcb", lambda last, joined: u"elcb" in joined or u"rcd" in joined),
    (u"els", lambda last, joined: last.startswith(u"els")),
    (u"poles", lambda last, joined: u"sptp" in last or u"pole" in last or
     last in (u"sp", u"tp", u"spdptp", u"phase", u"phases")),
    (u"rating", lambda last, joined: u"rating" in last or u"trip" in last or
     last.startswith(u"breaker") and u"type" not in last),
    (u"kva", lambda last, joined: u"kva" in last),
    (u"kw", lambda last, joined: u"kw" in last and (
        u"tcl" in last or u"total" in last or u"load" in last or
        last == u"kw")),
    (u"load", lambda last, joined: u"circuit" in joined or
     u"feeder" in joined or u"loadname" in joined or
     u"description" in joined or u"equipment" in joined),
    (u"size", lambda last, joined: u"size" in joined or u"wire" in joined),
]


def column_roles(data):
    """[{role: body column}] - one dict per side (two when the schedule has
    the circuits in two columns: odd left, even right, same headings)."""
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


def panel_voltage(panel, texts):
    for text in texts:
        found = re.match(r"^\s*(\d{2,4})\s*/\s*(\d{2,4})\s*V?\s*$", text,
                         re.I)
        if found:
            return max(float(found.group(1)), float(found.group(2)))
    try:
        system = doc.GetElement(panel.get_Parameter(
            DB.BuiltInParameter.RBS_FAMILY_CONTENT_DISTRIBUTION_SYSTEM)
            .AsElementId())
        voltage = doc.GetElement(system.VoltageLineToLine)
        return to_unit(voltage.ActualValue, u"Volts")
    except Exception:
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


def read_board(panel, view):
    """-> board dict (see module doc) with 'rows' and 'notes'"""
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
    for circuit, kind, cells in lines:
        api = circuit_values(circuit)
        row = {u"kind": kind}
        row[u"name"] = (cells.get(u"load") or api[u"name"] or
                        kind.upper()).strip()
        if kind in (u"spare", u"space") and \
                norm(row[u"name"]) not in (u"spare", u"space"):
            row[u"name"] = kind.upper()
        pole_text = cells.get(u"poles", u"").upper().strip()
        row[u"pole"] = pole_text if pole_text not in (u"", u"-") else \
            api[u"pole"]
        rating = num(cells.get(u"rating"))
        if rating is None and kind != u"space":
            rating = api[u"rating"]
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
            row[u"cable"] = cable_text(num(cells.get(u"runs")),
                                       cells.get(u"cores", u""),
                                       num(cells.get(u"size")))
            row[u"ecc"] = ecc_text(num(cells.get(u"ecc")))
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
        row[u"mfm"] = yes_no(circuit, u"MFM")
        row[u"starter"] = yes_no(circuit, u"Starter")
        row[u"els"] = yes_no(circuit, u"ELS")
        out_rows.append(row)
    board[u"rows"] = out_rows

    # ---- the board itself ----------------------------------------------
    df = num(label(u"demand", u"factor"))
    tcl_kva = num(label(u"total", u"connected"))
    mdl_kva = num(label(u"maximum", u"demand"))
    if tcl_kva is None:
        tcl_kva = sum_kva
    if df is None:
        df = (mdl_kva / tcl_kva) if mdl_kva is not None and tcl_kva else 1.0
    if mdl_kva is None:
        mdl_kva = tcl_kva * df
    board[u"df"] = df
    board[u"kva"] = tcl_kva
    board[u"mdl_kva"] = mdl_kva
    board[u"kw"] = sum_kw
    board[u"mdl_kw"] = sum_kw * df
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
    voltage = panel_voltage(panel, texts)
    phase_system = u"TPN" if board[u"pole"] in (u"4P", u"") else (
        u"TP" if board[u"pole"] == u"3P" else u"SPN")
    board[u"busbar"] = u"{}A, {}V, {}, {} {}kA {}".format(
        fmt(bus) if bus is not None else u"?",
        fmt(voltage) if voltage else u"?", FREQUENCY, phase_system,
        fmt(fault) if fault is not None else u"?", FAULT_TIME)
    if bus is None or not voltage or fault is None:
        notes.append(u"busbar detail incomplete (busbar rating / voltage / "
                     u"fault rating not found)")
    board[u"breaker"] = BREAKER_TYPE
    return board


def sheet_rows(board):
    """The summary sheet rows of a board (first row = the board)."""
    out = [[board[u"name"], board[u"pole"], board[u"rating"], u"", u"",
            round(board[u"kva"], 2), round(board[u"mdl_kva"], 2),
            board[u"fed"], board[u"location"], board[u"fault"],
            board[u"spd"], board[u"busbar"], board[u"breaker"], u"", u"",
            u""]]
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


def sheet_xml(table):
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
            style = 1 if r == 1 else 2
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
    u'<fills count="3"><fill><patternFill patternType="none"/></fill><fill>'
    u'<patternFill patternType="gray125"/></fill><fill><patternFill '
    u'patternType="solid"><fgColor rgb="FFDDEBF7"/><bgColor indexed="64"/>'
    u'</patternFill></fill></fills><borders count="2"><border><left/><right/>'
    u'<top/><bottom/><diagonal/></border><border><left style="thin"><color '
    u'rgb="FFBFBFBF"/></left><right style="thin"><color rgb="FFBFBFBF"/>'
    u'</right><top style="thin"><color rgb="FFBFBFBF"/></top><bottom '
    u'style="thin"><color rgb="FFBFBFBF"/></bottom><diagonal/></border>'
    u'</borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" '
    u'fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="3"><xf '
    u'numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf '
    u'numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" '
    u'applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
    u'<alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    u'<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" '
    u'applyBorder="1"/></cellXfs><cellStyles count="1"><cellStyle '
    u'name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def write_xlsx(path, sheets):
    """sheets: [(name, [[value]])] - header row first"""
    used = set()
    names = [sheet_name(name, used) for name, _ in sheets]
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
    for i, (_, table) in enumerate(sheets):
        files["xl/worksheets/sheet{}.xml".format(i + 1)] = sheet_xml(table)
    archive = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
    try:
        for name in sorted(files):
            archive.writestr(name, files[name].encode("utf-8"))
    finally:
        archive.close()


# =============================================================================
# DXF (AutoCAD R12 text format - opens in any AutoCAD / BricsCAD / viewer)
# =============================================================================
class Dxf(object):
    LAYERS = [(u"JR-SCH-BUSBAR", 7, u"CONTINUOUS"),
              (u"JR-SCH-CIRCUIT", 7, u"CONTINUOUS"),
              (u"JR-SCH-SYMBOL", 7, u"CONTINUOUS"),
              (u"JR-SCH-TEXT", 7, u"CONTINUOUS"),
              (u"JR-SCH-BOUNDARY", 7, u"DASHED")]
    STYLE = u"JR_SCH"

    def __init__(self):
        self.entities = []
        self.blocks = []
        self.box = [None, None, None, None]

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

    def insert(self, name, x, y, layer):
        self._entity(u"INSERT", layer, [(2, name), (10, float(x)),
                                        (20, float(y)), (30, 0.0)])
        self._grow(x, y)

    def define_block(self, name, draw):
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
BREAKER_TOP = 10.4         # the feeder line starts here above the busbar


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
WAY = 36.0                 # distance between outgoing ways
SYMBOL_Y = 86.0            # load symbol base above the busbar
DASH_Y = 34.0              # dashed board outline crossing the feeders
MFM_Y = 22.0               # MFM on an outgoing way
TOP_SPACE = 115.0          # room above the busbar (labels)
BOARD_GAP = 30.0           # between boards stacked in one drawing
H_NAME, H_LOAD, H_BRK, H_CABLE, H_BUS, H_BOX = 2.5, 2.3, 2.3, 2.1, 2.4, 2.2


def wrap(text, width=14):
    words, lines = (text or u"").split(), [u""]
    for word in words:
        if lines[-1] and len(lines[-1]) + 1 + len(word) > width:
            lines.append(word)
        else:
            lines[-1] = (lines[-1] + u" " + word).strip()
    return [line for line in lines if line]


def load_text(kw, kva):
    if DRAWING_LOAD_UNIT.lower() == u"kva":
        return u"{} kVA".format(fixed(kva))
    return u"{} kW".format(fixed(kw))


def incomer_poles(board):
    return {u"4P": u"TP", u"3P": u"TP", u"2P": u"SP", u"1P": u"SP"}.get(
        board[u"pole"], board[u"pole"] or u"TP")


def draw_board(dxf, board, oy=0.0):
    """One board with its busbar at y = oy. -> lowest y used."""
    text, circuit, symbol = u"JR-SCH-TEXT", u"JR-SCH-CIRCUIT", \
        u"JR-SCH-SYMBOL"
    ways = board[u"rows"]
    count = max(1, len(ways))
    last_x = (count - 1) * WAY
    for i, row in enumerate(ways):
        x = i * WAY
        kind = row[u"kind"]
        if kind != u"space":
            dxf.insert(BLOCKS[u"breaker"], x, oy, symbol)
            for k, value in enumerate((row[u"breaker"],
                                       (fmt(row[u"rating"]) + u"A")
                                       if row[u"rating"] is not None else u"",
                                       row[u"pole"])):
                dxf.text(x + 3.8, oy + 11.0 - k * 3.4, H_BRK, value, text)
        if kind == u"load":
            dxf.line(x, oy + BREAKER_TOP, x, oy + SYMBOL_Y, circuit)
            if row[u"mfm"] == u"YES":
                dxf.insert(BLOCKS[u"mfm"], x, oy + MFM_Y, symbol)
            dxf.insert(BLOCKS[u"db" if row[u"db"] else u"isolator"], x,
                       oy + SYMBOL_Y, symbol)
            dxf.text(x - 3.6, oy + DASH_Y + 4.0, H_CABLE, row[u"cable"], text,
                     rotation=90.0)
            dxf.text(x - 0.9, oy + DASH_Y + 4.0, H_CABLE, row[u"ecc"], text,
                     rotation=90.0)
            label_y = oy + SYMBOL_Y + 9.5
            dxf.text(x, label_y, H_LOAD, u"TCL : " + load_text(
                row[u"kw"], row[u"kva"]), text, align=u"center")
            label_y += H_LOAD + 1.6
        elif kind == u"spare":                     # line with an arrow
            dxf.line(x, oy + BREAKER_TOP, x, oy + SYMBOL_Y + 2.0, circuit)
            dxf.solid([(x - 1.3, oy + SYMBOL_Y + 2.0),
                       (x + 1.3, oy + SYMBOL_Y + 2.0),
                       (x, oy + SYMBOL_Y + 6.0)], circuit)
            label_y = oy + SYMBOL_Y + 8.5
        else:
            label_y = oy + 14.0
        for line_text in reversed(wrap(row[u"name"].upper())):
            dxf.text(x, label_y, H_NAME, line_text, text, align=u"center")
            label_y += H_NAME + 1.2
    # busbar and its text
    dxf.pline([(-13.0, oy), (last_x + 13.0, oy)], 0.8, u"JR-SCH-BUSBAR")
    dxf.text(-12.0, oy - 4.6, H_BUS, board[u"busbar"], text)
    dxf.text(-12.0, oy - 8.2, H_BUS, BUSBAR_MATERIAL, text)
    # board box
    lines = [board[u"name"],
             u"TCL = " + load_text(board[u"kw"], board[u"kva"]).replace(
                 u" ", u""),
             u"MDL = " + load_text(board[u"mdl_kw"],
                                   board[u"mdl_kva"]).replace(u" ", u"")]
    if board.get(u"fos"):
        lines.append(u"FOS= " + board[u"fos"])
    if board.get(u"location"):
        lines.append(u"LOC : " + board[u"location"])
    box_w = max(46.0, max(len(t) for t in lines) * H_BOX * 0.68 + 4.0)
    top = oy - 14.0
    bottom = top - len(lines) * (H_BOX + 1.4) - 2.0
    dxf.pline([(-17.0, top), (-17.0 + box_w, top), (-17.0 + box_w, bottom),
               (-17.0, bottom)], 0.0, text, closed=True)
    for k, value in enumerate(lines):
        dxf.text(-15.5, top - 1.2 - (k + 1) * (H_BOX + 1.4) + 1.4, H_BOX,
                 value, text)
    # incomer below the busbar: MFM, MCCB (rating / poles / kA), lamps, feed
    xi = max(-17.0 + box_w + 14.0, min(2, count - 1) * WAY + WAY * 0.6)
    brk_y = oy - 26.4
    dxf.line(xi, oy, xi, brk_y + BREAKER_TOP, circuit)
    dxf.insert(BLOCKS[u"mfm"], xi, oy - 8.0, symbol)
    dxf.insert(BLOCKS[u"breaker"], xi, brk_y, symbol)
    for k, value in enumerate((
            board[u"breaker"],
            (fmt(board[u"rating"]) + u"A") if board[u"rating"] is not None
            else u"", incomer_poles(board),
            (fmt(board[u"fault"]) + u"kA") if board[u"fault"] is not None
            else u"")):
        dxf.text(xi + 3.8, brk_y + 8.0 - k * 3.4, H_BRK, value, text)
    lamps_y = brk_y - 6.0
    dxf.insert(BLOCKS[u"lamps"], xi, lamps_y, symbol)
    # SPD next to the incomer
    xs = xi + WAY * 0.75
    dxf.insert(BLOCKS[u"spd"], xs, oy, symbol)
    dxf.text(xs + 3.6, oy - 13.4, H_BRK, board[u"spd"], text)
    # dashed board outline, earth bar, incoming feed below it
    low = min(bottom, lamps_y - 4.0, oy - 22.0) - 4.0
    left, right = -22.0, max(last_x + 18.0, xs + 20.0)
    dxf.pline([(left, oy + DASH_Y), (right, oy + DASH_Y), (right, low),
               (left, low)], 0.0, u"JR-SCH-BOUNDARY", closed=True,
              ltype=u"DASHED")
    dxf.insert(BLOCKS[u"earth"], right - 12.0, low + 9.0, symbol)
    dxf.text(right - 12.0, low + 11.6, H_BRK, u"EARTH BAR", text,
             align=u"center")
    feed_y = low - 4.0
    dxf.line(xi, brk_y, xi, feed_y, circuit)
    dxf.line(xi - 1.5, feed_y, xi + 1.5, feed_y, circuit)
    if board.get(u"fed"):
        dxf.text(xi, feed_y - 4.0, H_BRK, u"FED FROM " + board[u"fed"], text,
                 align=u"center")
    return feed_y - 6.0


def make_drawing(boards, drawing):
    """Draw the boards (stacked top to bottom) on a Dxf or an Svg."""
    for key, draw in SYMBOLS:
        drawing.define_block(BLOCKS[key], draw)
    oy = 0.0
    for board in boards:
        low = draw_board(drawing, board, oy)
        oy = low - BOARD_GAP - TOP_SPACE
    return drawing


def write_dxf(boards, path):
    make_drawing(boards, Dxf()).save(path)


# ---- preview: the same drawing as SVG (output window / any browser) ----------
class Svg(object):
    """Takes the same calls as Dxf and gives an SVG picture of the drawing:
    dark background, white lines - as on the AutoCAD screen."""
    SCALE = 2.6                    # px per mm
    MARGIN = 14.0                  # px
    BACK, INK = u"#2b303b", u"#eef1f6"

    def __init__(self):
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

    def define_block(self, name, draw):
        self.blocks[name] = draw

    def insert(self, name, x, y, layer):
        self.origin = (x, y)
        try:
            self.blocks[name](self, self.items)
        finally:
            self.origin = None

    def line(self, x1, y1, x2, y2, layer, ltype=None, target=None):
        a, b = self._at(x1, y1, target), self._at(x2, y2, target)
        self.items.append((u"poly", [a, b], False, 0.0,
                           bool(ltype or u"BOUNDARY" in layer), False))

    def circle(self, x, y, r, layer, target=None):
        self.items.append((u"circle", self._at(x, y, target), r))

    def arc(self, x, y, r, start, end, layer, target=None):
        self.items.append((u"arc", self._at(x, y, target), r, start, end))

    def solid(self, points, layer, target=None):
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


def preview_svg(boards):
    return make_drawing(boards, Svg()).markup()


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


BOARD_TYPES = [u"SMDB", u"MDB", u"DB", u"Other"]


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
    for kind in BOARD_TYPES:
        members = [item for item, panel in entries
                   if board_type(panel_name(panel)) == kind]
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
def run():
    import datetime
    bind()
    views = schedule_views()
    boards = selected_boards(views)
    config = script.get_config()
    folder = config.get_option("sch_folder", u"") or u""
    while True:
        names = u", ".join(panel_name(p) for p in boards[:12]) + (
            u" ..." if len(boards) > 12 else u"")
        message = (u"Boards ({}): {}\nFolder: {}".format(
            len(boards), names or u"none selected", folder or u"(choose)"))
        switches = {
            u"Excel summary sheet": bool(config.get_option("sch_excel", True)),
            u"DXF schematic (one per board)":
                bool(config.get_option("sch_dxf", True)),
            u"Open the folder when done":
                bool(config.get_option("sch_open", True))}
        buttons = [u"Pick boards from a list", u"Choose folder"]
        if boards and folder and os.path.isdir(folder):
            buttons.insert(0, u"Create")
        result = forms.CommandSwitchWindow.show(
            buttons, switches=switches, message=message)
        picked, switches = result if isinstance(result, tuple) else (
            result, switches)
        if not picked:
            return
        config.sch_excel = bool(switches.get(u"Excel summary sheet"))
        config.sch_dxf = bool(switches.get(u"DXF schematic (one per board)"))
        config.sch_open = bool(switches.get(u"Open the folder when done"))
        script.save_config()
        if picked == u"Pick boards from a list":
            boards = pick_boards(views, boards) or boards
            continue
        if picked == u"Choose folder":
            chosen = forms.pick_folder(title=u"Folder for the summary sheet "
                                             u"and schematics")
            if chosen:
                folder = chosen
                config.sch_folder = folder
                script.save_config()
            continue
        break
    if not (config.sch_excel or config.sch_dxf):
        forms.alert(u"Switch on the Excel summary sheet or the DXF "
                    u"schematic.", title=TITLE)
        return
    output.print_md(u"## Schematics - {}".format(VERSION))
    read, problems = [], []
    for panel in boards:
        try:
            read.append(read_board(panel, views.get(id_value(panel.Id))))
        except Exception:
            problems.append((panel_name(panel), traceback.format_exc()))
    files = []
    stamp = datetime.date.today().strftime("%Y%m%d")
    if config.sch_excel and read:
        path = free_path(os.path.join(
            folder, u"summary-schematics-{}.xlsx".format(stamp)))
        try:
            write_xlsx(path, [(b[u"name"], [HEADINGS] + sheet_rows(b))
                              for b in read])
            files.append(path)
        except Exception:
            problems.append((u"Excel", traceback.format_exc()))
    if config.sch_dxf:
        for board in read:
            path = free_path(os.path.join(folder, u"{} - schematic.dxf".format(
                safe_file_name(board[u"name"]))))
            try:
                write_dxf([board], path)
                files.append(path)
            except Exception:
                problems.append((board[u"name"], traceback.format_exc()))
        if len(read) > 1:
            path = free_path(os.path.join(
                folder, u"schematics-{}.dxf".format(stamp)))
            try:
                write_dxf(read, path)
                files.append(path)
            except Exception:
                problems.append((u"all boards", traceback.format_exc()))
    for board in read:
        output.print_md(u"### {} - {} ways, fed from {}".format(
            board[u"name"], len(board[u"rows"]), board[u"fed"] or u"?"))
        for note in board[u"notes"]:
            output.print_md(u"- " + note)
        try:
            picture = preview_svg([board])
            if config.sch_dxf:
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
        output.print_md(u"DXF: open it in AutoCAD, or Insert / copy-paste it "
                        u"into your schematic drawing - blocks with the same "
                        u"names as {} use your drawing's blocks.".format(
                            u", ".join(sorted(BLOCKS.values()))))
        if config.sch_open:
            try:
                os.startfile(folder)
            except Exception:
                pass
    forms.alert(u"{} board(s) read, {} file(s) written{}.".format(
        len(read), len(files), u", {} problem(s) - see the output window"
        .format(len(problems)) if problems else u""), title=TITLE)
