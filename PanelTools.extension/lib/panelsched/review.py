# -*- coding: utf-8 -*-
# =============================================================================
# MDB REVIEW FIXES
# -----------------------------------------------------------------------------
# Applies the review comments of the MDB panel schedule mark-up in one go.
#
#   PART 1 - TEMPLATES (switchboard / MDB templates you pick)
#     * Panel Location   -> becomes the panel's Location parameter
#                           (filled automatically by part 2)
#     * Voltage (V)      -> "400/230 V"                      (VOLTAGE_TEXT)
#     * IP Rating        -> "IP41"                           (IP_RATING_TEXT)
#     * Fault Rating     -> struck out: label + value cleared (FAULT_RATING)
#     * SP/TP            -> "TP/SP"                          (POLES_HEADING)
#     * ACB/MCCB/ISOLATOR OR RATING AMPS -> "BREAKER RATING (A)"
#     * Size (mm²)       -> "Phase Cable Size (mm²)" / "ECC Cable Size (mm²)"
#     * INCOMER rows     -> No. of runs ... ECC size merged into one cell
#                           showing the busbar rating (the value used next
#                           to "Busbar Rating")
#     * Text alignment   -> headings and values centred (H + V), double
#                           spaces removed ("Y-PH   (kW)" -> "Y-PH (kW)").
#                           The panel information block stays as it is.
#
#   PART 2 - SCHEDULES (panel schedules you pick, i.e. the real data)
#     * Panel Location   -> filled from the room / space the panel stands in
#                           (this model, MEP spaces or linked models)
#     * SPARE and SPACE  -> no cable size, no runs / cores, no cable type,
#                           no fault duty, no load (spare load set to 0,
#                           text parameters set to SPARE_SPACE_TEXT).
#                           SPACE rows also lose the breaker rating.
#     * Fault duty kA    -> empty cells (e.g. PFC / AHF feeders) get the
#                           value the other circuits of that panel use.
#
# Cells are found by their heading text, not by position, so the script
# works on every template that uses these headings. Everything it changed
# and everything it could not find is listed at the end.
# One undoable step per part (Ctrl+Z). Revit 2024, pyRevit (IronPython or
# CPython engine).
# =============================================================================

# ---------------------------------------------------------------- SETTINGS ---
VOLTAGE_TEXT = u"400/230 V"         # u"" = leave the voltage cell alone
IP_RATING_TEXT = u"IP41"            # u"" = leave alone
FAULT_RATING = u"clear"             # u"clear" | u"keep" | text, e.g. u"50 kA"
POLES_HEADING = u"TP/SP"
BREAKER_HEADING = u"BREAKER RATING (A)"
PHASE_CABLE_HEADING = u"Phase Cable Size (mm²)"
ECC_CABLE_HEADING = u"ECC Cable Size (mm²)"
INCOMER_BUSBAR_PREFIX = u"BUSBAR "  # text in front of the busbar rating
CENTER_TEXT = True                  # centre headings and values

LOCATION_FORMAT = u"{name}"         # also {number}, {level}: u"{name} - {number}"
OVERWRITE_LOCATION = False          # True = replace locations already typed
SPARE_SPACE_TEXT = u"-"             # shown in text cells of spare/space rows
SET_SPARE_LOAD_TO_ZERO = True
FAULT_DUTY_DEFAULT = u""            # used when no circuit of a panel has one
# ------------------------------------------------------------------------------

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import PanelScheduleTemplate, PanelScheduleView
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()
TITLE = "MDB Review Fixes"


def bind():
    global doc, output
    doc = revit.doc
    output = script.get_output()


SECTIONS = [("Header", DB.SectionType.Header),
            ("Body", DB.SectionType.Body),
            ("Summary", DB.SectionType.Summary),
            ("Footer", DB.SectionType.Footer)]

# Labels of the panel information block (left and right of the header).
INFO_LABELS = ("paneltagno", "paneltag", "panelname", "panellocation",
               "location", "fedfrom", "suppliedfrom", "voltage", "voltagev",
               "spdtypeatincomer", "spdtype", "busbarrating", "faultrating",
               "iprating", "noofways", "ways")

# Headings of the columns emptied on SPARE / SPACE rows.
SPARE_COLUMNS = ("noofruns", "noofcores", "sizemm", "cabletype",
                 "faultduty", "elcb", "rphkw", "yphkw", "bphkw",
                 "totalkw", "totalkva")
SPACE_ONLY_COLUMNS = ("breaker", "mccb", "isolato")
LOAD_PARAMS = ("RBS_ELEC_APPARENT_LOAD", "RBS_ELEC_APPARENT_LOAD_PHASEA",
               "RBS_ELEC_APPARENT_LOAD_PHASEB", "RBS_ELEC_APPARENT_LOAD_PHASEC")


# =============================================================================
# Helpers
# =============================================================================
def norm(text):
    """'Panel Location.' -> 'panellocation' (letters and digits only)."""
    return re.sub(r"[^a-z0-9]", u"", (text or u"").lower())


def id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def is_valid(element_id):
    return element_id is not None and \
        element_id != DB.ElementId.InvalidElementId


def element_name(element):
    try:
        return element.Name
    except Exception:
        return DB.Element.Name.GetValue(element)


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


def text_of(section, r, c):
    try:
        if section.GetCellType(r, c) == DB.CellType.Text:
            return section.GetCellText(r, c) or u""
    except Exception:
        pass
    return u""


def set_text(section, r, c, text):
    try:
        section.SetCellType(r, c, DB.CellType.Text)
    except Exception:
        pass
    if text:
        section.SetCellText(r, c, text)
    else:
        section.ClearCell(r, c)


def text_cells(data):
    """[(section name, section, row, col, text)] of every text cell."""
    found = []
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                text = text_of(section, r, c)
                if text.strip():
                    found.append((name, section, r, c, text))
    return found


def value_cell(section, r, c):
    """The cell right of a label (after the label's merged area)."""
    _, _, _, right = merged_area(section, r, c)
    if right + 1 > section.LastColumnNumber:
        return None
    top, left, _, _ = merged_area(section, r, right + 1)
    return top, left


def find_labels(cells, keys):
    return [cell for cell in cells if norm(cell[4]) in keys]


def equipment_category():
    return DB.ElementId(DB.BuiltInCategory.OST_ElectricalEquipment)


def set_builtin_param(section, r, c, bip):
    pid = DB.ElementId(bip)
    candidates = []
    try:
        candidates.append(section.GetCellCategoryId(r, c))
    except Exception:
        pass
    candidates.append(equipment_category())
    for cid in candidates:
        if not is_valid(cid):
            continue
        try:
            if section.IsAcceptableParamIdAndCategoryId(r, pid, cid):
                section.SetCellParamIdAndCategoryId(r, c, pid, cid)
                return True
        except Exception:
            pass
    return False


def snapshot(section, r, c):
    """Content of a cell, to copy it elsewhere."""
    cell_type = section.GetCellType(r, c)
    if cell_type == DB.CellType.CombinedParameter:
        return ("combined", list(section.GetCellCombinedParameters(r, c)))
    if cell_type in (DB.CellType.Parameter, DB.CellType.Inherited):
        pid = section.GetCellParamId(r, c)
        if is_valid(pid):
            return ("param", (pid, section.GetCellCategoryId(r, c)))
    return ("text", section.GetCellText(r, c) or u"")


def write_snapshot(section, r, c, snap, prefix=u""):
    from System.Collections.Generic import List
    kind, value = snap
    if kind == "text":
        set_text(section, r, c, (prefix + value).strip())
        return True
    if kind == "param" and not prefix:
        pid, cid = value
        for category in (cid, equipment_category()):
            try:
                if is_valid(category) and section.IsAcceptableParamIdAndCategoryId(
                        r, pid, category):
                    section.SetCellParamIdAndCategoryId(r, c, pid, category)
                    return True
            except Exception:
                pass
        return False
    if kind == "param":
        pid, cid = value
        part = DB.TableCellCombinedParameterData.Create()
        part.ParamId = pid
        part.CategoryId = cid if is_valid(cid) else equipment_category()
        part.Prefix = prefix
        part.Suffix = u""
        part.Separator = u""
        part.SampleValue = u""
        parts = [part]
    else:
        parts = []
        for index, old in enumerate(value):
            part = DB.TableCellCombinedParameterData.Create()
            part.ParamId = old.ParamId
            part.CategoryId = old.CategoryId
            part.Prefix = (prefix if index == 0 else u"") + (old.Prefix or u"")
            part.Suffix = old.Suffix or u""
            part.Separator = old.Separator or u""
            part.SampleValue = old.SampleValue or u""
            parts.append(part)
    items = List[DB.TableCellCombinedParameterData]()
    for part in parts:
        items.Add(part)
    try:
        section.SetCellType(r, c, DB.CellType.CombinedParameter)
    except Exception:
        pass
    section.SetCellCombinedParameters(r, c, items)
    return True


def center(section, r, c):
    try:
        if not section.AllowOverrideCellStyle(r, c):
            return False
    except Exception:
        pass
    style = section.GetTableCellStyle(r, c)
    options = style.GetCellStyleOverrideOptions()
    style.FontHorizontalAlignment = DB.HorizontalAlignmentStyle.Center
    style.FontVerticalAlignment = DB.VerticalAlignmentStyle.Middle
    options.HorizontalAlignment = True
    options.VerticalAlignment = True
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, style)
    return True


# =============================================================================
# PART 1 - templates
# =============================================================================
def fix_template(template, log, problems):
    name = element_name(template)
    data = template.GetTableData()

    def note(text):
        log.append(u"{}: {}".format(name, text))

    def missing(text):
        problems.append(u"{}: {}".format(name, text))

    cells = text_cells(data)

    # ---- panel information block ------------------------------------------
    def label_value(keys, what, quiet=False):
        labels = find_labels(cells, keys)
        if not labels and not quiet:
            missing(u"no '{}' label found".format(what))
        result = []
        for _, section, r, c, _ in labels:
            target = value_cell(section, r, c)
            if target is None:
                missing(u"nothing right of '{}'".format(what))
                continue
            result.append((section, r, c, target[0], target[1]))
        return result

    for section, _, _, r, c in label_value(("panellocation",),
                                           "Panel Location"):
        if set_builtin_param(section, r, c,
                             DB.BuiltInParameter.RBS_ELEC_PANEL_LOCATION_PARAM):
            note(u"Panel Location -> Location parameter")
        else:
            missing(u"Revit did not accept the Location parameter")

    if VOLTAGE_TEXT:
        for section, _, _, r, c in label_value(("voltage", "voltagev"),
                                               "Voltage"):
            set_text(section, r, c, VOLTAGE_TEXT)
            note(u"Voltage -> " + VOLTAGE_TEXT)

    if IP_RATING_TEXT:
        for section, _, _, r, c in label_value(("iprating",), "IP Rating"):
            set_text(section, r, c, IP_RATING_TEXT)
            note(u"IP Rating -> " + IP_RATING_TEXT)

    if FAULT_RATING and FAULT_RATING.lower() != u"keep":
        for section, lr, lc, r, c in label_value(("faultrating",),
                                                 "Fault Rating", quiet=True):
            if FAULT_RATING.lower() == u"clear":
                set_text(section, lr, lc, u"")
                set_text(section, r, c, u"")
                note(u"Fault Rating row cleared")
            else:
                set_text(section, r, c, FAULT_RATING)
                note(u"Fault Rating -> " + FAULT_RATING)

    # ---- headings ----------------------------------------------------------
    for _, section, r, c, text in cells:
        key = norm(text)
        if key in ("sptp", "tpsp") and text != POLES_HEADING:
            set_text(section, r, c, POLES_HEADING)
            note(u"'{}' -> '{}'".format(text, POLES_HEADING))
        elif ("mccb" in key or "isolato" in key) and text != BREAKER_HEADING:
            set_text(section, r, c, BREAKER_HEADING)
            note(u"'{}' -> '{}'".format(text.replace(u"\n", u" "),
                                         BREAKER_HEADING))

    size_cells = {}
    for _, section, r, c, text in cells:
        if "sizemm" in norm(text):
            size_cells.setdefault((id(section), r), []).append(
                (c, section, text))
    for (_, row), group in size_cells.items():
        group.sort(key=lambda item: item[0])
        for (c, section, text), new in zip(
                group, (PHASE_CABLE_HEADING, ECC_CABLE_HEADING)):
            if text != new:
                set_text(section, row, c, new)
                note(u"'{}' -> '{}'".format(text.replace(u"\n", u" "), new))

    # tidy double spaces ("Y-PH   (kW)")
    for name_, section, r, c, text in text_cells(data):
        tidy = u"\n".join(re.sub(u"[ \t]{2,}", u" ", line).strip()
                          for line in text.split(u"\n"))
        if tidy != text:
            section.SetCellText(r, c, tidy)
    cells = text_cells(data)

    # ---- incomer rows: merge runs ... ECC size, show busbar rating --------
    busbar = None
    for _, section, r, c, _ in find_labels(cells, ("busbarrating",)):
        target = value_cell(section, r, c)
        if target:
            busbar = snapshot(section, target[0], target[1])
            break
    incomers = [cell for cell in cells if norm(cell[4]).startswith("incomer")]
    if incomers and busbar is None:
        missing(u"no 'Busbar Rating' value to show in the incomer rows")
    for _, section, r, c, text in incomers if busbar else []:
        runs = [cell for cell in cells if cell[1] is section and cell[2] < r
                and norm(cell[4]) == "noofruns"]
        sizes = [cell for cell in cells if cell[1] is section and cell[2] < r
                 and "sizemm" in norm(cell[4])]
        if not runs or not sizes:
            missing(u"'{}': 'No of Runs' / 'Size (mm²)' headings not found "
                    u"above it in the same section".format(text.strip()))
            continue
        left = max(runs, key=lambda cell: cell[2])[3]
        last = max(cell[2] for cell in sizes)
        right_cell = max([cell for cell in sizes if cell[2] == last],
                         key=lambda cell: cell[3])
        right = merged_area(section, right_cell[2], right_cell[3])[3]
        if right <= left:
            continue
        if merged_area(section, r, left) != (r, left, r, right):
            for col in range(left, right + 1):
                try:
                    section.ClearCell(r, col)
                except Exception:
                    pass
            section.MergeCells(DB.TableMergedCell(r, left, r, right))
        if write_snapshot(section, r, left, busbar, INCOMER_BUSBAR_PREFIX):
            center(section, r, left)
            note(u"'{}': columns {}-{} merged, shows busbar rating".format(
                text.strip(), left, right))
        else:
            missing(u"'{}': busbar rating could not be placed".format(
                text.strip()))

    # ---- alignment ---------------------------------------------------------
    if CENTER_TEXT:
        count = 0
        for section_name, section_type in SECTIONS[:2]:
            section = data.GetSectionData(section_type)
            if section is None or section.NumberOfRows == 0:
                continue
            for r in rows(section):
                row_texts = [norm(text_of(section, r, c)) for c in cols(section)]
                if any(t in INFO_LABELS for t in row_texts):
                    continue          # panel information row - keep as is
                for c in cols(section):
                    if is_child(section, r, c):
                        continue
                    if norm(text_of(section, r, c)).startswith("incomer"):
                        continue
                    try:
                        if center(section, r, c):
                            count += 1
                    except Exception:
                        pass
        note(u"{} heading / value cells centred".format(count))

    template.SetTableData(data)


def run_templates():
    templates = sorted(
        DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate),
        key=lambda t: (str(t.GetPanelScheduleType()) != "Switchboard",
                       element_name(t).lower()))
    if not templates:
        forms.alert("No panel schedule templates in this project.",
                    title=TITLE)
        return

    class Item(object):
        def __init__(self, template):
            self.template = template
            self.display = u"[{}]  {}".format(
                str(template.GetPanelScheduleType()), element_name(template))

    chosen = forms.SelectFromList.show(
        [Item(t) for t in templates], name_attr="display", multiselect=True,
        title="Templates to fix (switchboard / MDB templates first)",
        button_name="Fix templates", width=650, height=550)
    if not chosen:
        return
    log, problems = [], []
    transaction = DB.Transaction(doc, "MDB review fixes - templates")
    transaction.Start()
    try:
        for item in chosen:
            try:
                fix_template(item.template, log, problems)
            except Exception as error:
                problems.append(u"{}: failed - {}".format(
                    element_name(item.template), error))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report(u"Templates fixed: {}".format(len(chosen)), log, problems)


# =============================================================================
# PART 2 - schedules (data)
# =============================================================================
def column_x_ranges(section):
    edges, x = {}, 0.0
    for c in cols(section):
        width = section.GetColumnWidth(c)
        edges[c] = (x, x + width)
        x += width
    return edges


def body_columns_by_heading(data):
    """heading key -> [body column] found from the heading text, wherever
    it is (Body itself, or Header matched by horizontal position)."""
    body = data.GetSectionData(DB.SectionType.Body)
    body_x = column_x_ranges(body)
    result = {}
    for section_name, section, r, c, text in text_cells(data):
        key = norm(text)
        if section_name == "Body":
            top, left, bottom, right = merged_area(section, r, c)
            columns = list(range(left, right + 1))
        elif section_name == "Header":
            x_ranges = column_x_ranges(section)
            _, left, _, right = merged_area(section, r, c)
            x0, x1 = x_ranges[left][0], x_ranges[right][1]
            columns = [bc for bc, (b0, b1) in body_x.items()
                       if (b0 + b1) / 2.0 > x0 and (b0 + b1) / 2.0 < x1]
        else:
            continue
        result.setdefault(key, set()).update(columns)
    return result


def columns_for(headings, keys):
    found = set()
    for key, columns in headings.items():
        if any(k in key for k in keys):
            found.update(columns)
    return found


def is_empty(parameter):
    if parameter is None:
        return False
    if not parameter.HasValue:
        return True
    if parameter.StorageType == DB.StorageType.String:
        return not (parameter.AsString() or u"").strip()
    return False


def value_text(parameter):
    if parameter.StorageType == DB.StorageType.String:
        return parameter.AsString() or u""
    return parameter.AsValueString() or u""


def column_parameter_ids(body, columns, circuit_rows):
    """Parameter ids shown in the given body columns."""
    ids = set()
    for r in circuit_rows[:3]:
        for c in columns:
            try:
                cell_type = body.GetCellType(r, c)
                if cell_type == DB.CellType.CombinedParameter:
                    for part in body.GetCellCombinedParameters(r, c):
                        ids.add(id_value(part.ParamId))
                else:
                    pid = body.GetCellParamId(r, c)
                    if is_valid(pid):
                        ids.add(id_value(pid))
            except Exception:
                pass
    return ids


def parameters_by_id(element, ids):
    return [p for p in element.Parameters if id_value(p.Id) in ids]


def clear_parameter(parameter):
    if parameter.IsReadOnly:
        return False
    if parameter.StorageType == DB.StorageType.String:
        if (parameter.AsString() or u"") == SPARE_SPACE_TEXT:
            return False
        return parameter.Set(SPARE_SPACE_TEXT)
    if not parameter.HasValue:
        return False
    try:
        return parameter.ClearValue()
    except Exception:
        return False


def find_room(panel):
    """Room or space the panel stands in (this model, then linked models)."""
    for attr in ("Space", "Room"):
        try:
            found = getattr(panel, attr)
            if found is not None:
                return found
        except Exception:
            pass
    try:
        point = panel.Location.Point
    except Exception:
        return None
    points = [point, point + DB.XYZ(0, 0, 1.0), point - DB.XYZ(0, 0, 1.0)]
    for p in points:
        for getter in ("GetSpaceAtPoint", "GetRoomAtPoint"):
            try:
                found = getattr(doc, getter)(p)
                if found is not None:
                    return found
            except Exception:
                pass
    for link in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance):
        link_doc = link.GetLinkDocument()
        if link_doc is None:
            continue
        inverse = link.GetTotalTransform().Inverse
        for p in points:
            try:
                found = link_doc.GetRoomAtPoint(inverse.OfPoint(p))
                if found is not None:
                    return found
            except Exception:
                pass
    return None


def room_text(room):
    def param(bip):
        try:
            value = room.get_Parameter(bip)
            return value.AsString() or u"" if value else u""
        except Exception:
            return u""
    name = param(DB.BuiltInParameter.ROOM_NAME)
    number = param(DB.BuiltInParameter.ROOM_NUMBER)
    level = u""
    try:
        level = room.Level.Name if room.Level else u""
    except Exception:
        pass
    if not name:
        name = element_name(room)
    return LOCATION_FORMAT.format(name=name, number=number,
                                  level=level).strip(u" -")


def fix_schedule(view, log, problems):
    label = element_name(view)
    panel = doc.GetElement(view.GetPanel())
    count = 0

    # ---- location ----------------------------------------------------------
    if panel is not None:
        location = panel.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_PANEL_LOCATION_PARAM)
        if location is not None and not location.IsReadOnly and \
                (OVERWRITE_LOCATION or is_empty(location)):
            room = find_room(panel)
            if room is None:
                problems.append(u"{}: panel is not inside a room / space - "
                                u"location left empty".format(label))
            else:
                text = room_text(room)
                if text and text != (location.AsString() or u""):
                    location.Set(text)
                    log.append(u"{}: Location = {}".format(label, text))

    # ---- circuit rows ------------------------------------------------------
    template = doc.GetElement(view.GetTemplate())
    data = view.GetTableData()
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return
    headings = body_columns_by_heading(
        template.GetTableData() if template is not None else data)
    spare_cols = columns_for(headings, SPARE_COLUMNS)
    space_cols = spare_cols | columns_for(headings, SPACE_ONLY_COLUMNS)
    fault_cols = columns_for(headings, ("faultduty",))

    circuit_rows = [r for r in rows(body)
                    if any(_safe(view.GetCircuitIdByCell, r, c)
                           for c in cols(body))]
    spare_ids = column_parameter_ids(body, sorted(spare_cols), circuit_rows)
    space_ids = column_parameter_ids(body, sorted(space_cols), circuit_rows)
    fault_ids = column_parameter_ids(body, sorted(fault_cols), circuit_rows)

    seen, normal = set(), []
    load_ids = []
    for name in LOAD_PARAMS:
        try:
            load_ids.append(DB.ElementId(getattr(DB.BuiltInParameter, name)))
        except Exception:
            pass
    for r in rows(body):
        for c in cols(body):
            spare = _safe(view.IsSpare, r, c)
            space = _safe(view.IsSpace, r, c)
            circuit = _safe(view.GetCircuitByCell, r, c)
            key = id_value(circuit.Id) if circuit is not None else (r, c)
            if key in seen or (circuit is None and not (spare or space)):
                continue
            seen.add(key)
            if spare and SET_SPARE_LOAD_TO_ZERO:
                for load_id in load_ids:
                    try:
                        if view.GetSpareLoadValue(r, c, load_id) > 0:
                            view.SetSpareLoadValue(r, c, load_id, 0.0)
                            count += 1
                    except Exception:
                        pass
            if circuit is None:
                continue
            if spare or space:
                for parameter in parameters_by_id(
                        circuit, space_ids if space else spare_ids):
                    try:
                        if clear_parameter(parameter):
                            count += 1
                    except Exception:
                        pass
            else:
                normal.append(circuit)

    # ---- fault duty --------------------------------------------------------
    if fault_ids and normal:
        values = {}
        for circuit in normal:
            for parameter in parameters_by_id(circuit, fault_ids):
                if not is_empty(parameter):
                    text = value_text(parameter)
                    values[text] = values.get(text, 0) + 1
        common = max(values, key=values.get) if values else FAULT_DUTY_DEFAULT
        if common:
            for circuit in normal:
                for parameter in parameters_by_id(circuit, fault_ids):
                    if is_empty(parameter) and not parameter.IsReadOnly:
                        try:
                            ok = parameter.Set(common) \
                                if parameter.StorageType == DB.StorageType.String \
                                else parameter.SetValueString(common)
                            if ok:
                                count += 1
                        except Exception:
                            pass
    elif not fault_cols:
        problems.append(u"{}: no 'FAULT DUTY' heading found".format(label))
    log.append(u"{}: {} spare/space/fault-duty value(s) changed".format(
        label, count))


def _safe(method, *args):
    try:
        return method(*args)
    except Exception:
        return None


def run_schedules():
    views = [v for v in DB.FilteredElementCollector(doc).OfClass(
        PanelScheduleView) if not v.IsPanelScheduleTemplate()]
    if not views:
        forms.alert("No panel schedules in this project.", title=TITLE)
        return
    views.sort(key=lambda v: element_name(v).lower())

    class Item(object):
        def __init__(self, view):
            self.view = view
            template = doc.GetElement(view.GetTemplate())
            self.display = u"{}   ({})".format(
                element_name(view),
                element_name(template) if template else u"no template")

    chosen = forms.SelectFromList.show(
        [Item(v) for v in views], name_attr="display", multiselect=True,
        title="Panel schedules to fix", button_name="Fix schedules",
        width=650, height=550)
    if not chosen:
        return
    log, problems = [], []
    transaction = DB.Transaction(doc, "MDB review fixes - schedules")
    transaction.Start()
    try:
        for item in chosen:
            try:
                fix_schedule(item.view, log, problems)
            except Exception as error:
                problems.append(u"{}: failed - {}".format(
                    element_name(item.view), error))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report(u"Schedules fixed: {}".format(len(chosen)), log, problems)


# =============================================================================
def report(title, log, problems):
    output.print_md(u"## " + title)
    for line in log:
        output.print_md(u"- " + line)
    if problems:
        output.print_md(u"### Not done / check these")
        for line in problems:
            output.print_md(u"- " + line)


OPT_TEMPLATES = "1. Fix templates (headings, location, voltage, IP, incomer busbar, alignment)"
OPT_SCHEDULES = "2. Fix schedules (spare / space rows, fault duty, panel location)"
OPT_BOTH = "3. Both"


def show_menu():
    bind()
    choice = forms.CommandSwitchWindow.show(
        [OPT_TEMPLATES, OPT_SCHEDULES, OPT_BOTH], message=TITLE)
    if choice in (OPT_TEMPLATES, OPT_BOTH):
        run_templates()
    if choice in (OPT_SCHEDULES, OPT_BOTH):
        run_schedules()
