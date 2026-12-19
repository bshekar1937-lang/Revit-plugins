# -*- coding: utf-8 -*-
__title__ = "Panel Phase\nLoad kW"
__doc__ = (
    "Writes R / Y / B phase loads in kW for every power circuit of the "
    "selected panels (or all panels) into shared parameters, so that "
    "R + Y + B always equals the circuit True Load. Also writes the panel "
    "incoming totals (R, Y, B, TOTAL kW and TOTAL kVA)."
)

# =============================================================================
# PANEL PHASE LOAD kW
# -----------------------------------------------------------------------------
# Why this tool exists
#   Revit's own phase columns (<Val> in the panel schedule circuit table) show
#   the LINE loading. For a load connected between two phases (2-pole, 400 V
#   single phase) Revit puts S/sqrt(3) on each of the two phases, so
#   R + Y + B = 1.155 x the real load and never matches True Load.
#
# What it does
#   For every power circuit of a panel:
#     1. Reads the circuit True Load (kW) and its per-phase apparent loads.
#     2. Feeder to a sub-DB: takes the sub-DB's phase kW, worked out from
#        the sub-DB's own circuits (recursively). Loads with a different
#        power factor (e.g. sockets and HVAC) therefore stay on their own
#        phase. Branch circuit: shares the True Load over the phases in
#        proportion to the per-phase apparent loads (a balanced 3-pole load
#        1/3 each). R + Y + B = True Load exactly.
#     3. Writes the result into the circuit parameters
#            JAC_R_PH_kW, JAC_Y_PH_kW, JAC_B_PH_kW
#   For the panel it writes
#            JAC_IN_R_PH_kW, JAC_IN_Y_PH_kW, JAC_IN_B_PH_kW,
#            JAC_IN_TOTAL_kW, JAC_IN_TOTAL_kVA
#   (sum of its circuits; kVA is Revit's Total Connected).
#
# Shared parameters are created automatically
#   On every run the tool checks that these Instance parameters (type Number,
#   group Electrical - Loads) are in the project and adds any that are
#   missing:
#     Electrical Circuits  : JAC_R_PH_kW, JAC_Y_PH_kW, JAC_B_PH_kW
#     Electrical Equipment : JAC_IN_R_PH_kW, JAC_IN_Y_PH_kW, JAC_IN_B_PH_kW,
#                            JAC_IN_TOTAL_kW, JAC_IN_TOTAL_kVA
#   Definitions are taken from (or added to) group "JAC_PanelLoads" of the
#   shared parameter file set in Revit. If none is set, the file
#   %APPDATA%\JAC_SharedParameters.txt is created and used for this run
#   only; Revit's own setting is restored afterwards.
#   No family or fixture needs editing: the values live on the circuits and
#   panels.
#
# Once per panel schedule template
#   In the panel schedule template (Edit Template) point the R/Y/B-PH
#   (kW) cells of the circuit table at JAC_R/Y/B_PH_kW, and the incoming row
#   cells at the JAC_IN_... parameters.
#
# Re-run the tool whenever loads change (values are not live).
# MODIFIES THE MODEL - only the parameters listed above, in one transaction.
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import os

from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, Category, ElementId,
    ExternalDefinitionCreationOptions, FamilyInstance,
    FilteredElementCollector, SpecTypeId, StorageType, Transaction,
    UnitTypeId, UnitUtils,
)
from Autodesk.Revit.DB.Electrical import (
    ElectricalSystem, ElectricalSystemType, PanelScheduleView,
)
from pyrevit import forms, script

app = __revit__.Application
doc = __revit__.ActiveUIDocument.Document
uidoc = __revit__.ActiveUIDocument
output = script.get_output()

CIRCUIT_PARAMS = ("JAC_R_PH_kW", "JAC_Y_PH_kW", "JAC_B_PH_kW")
PANEL_PHASE_PARAMS = ("JAC_IN_R_PH_kW", "JAC_IN_Y_PH_kW", "JAC_IN_B_PH_kW")
PANEL_TOTAL_KW = "JAC_IN_TOTAL_kW"
PANEL_TOTAL_KVA = "JAC_IN_TOTAL_kVA"

PHASE_NAMES = ("R", "Y", "B")

SHARED_GROUP = "JAC_PanelLoads"
FALLBACK_SP_FILE = os.path.join(os.environ.get("APPDATA") or
                                os.path.expanduser("~"),
                                "JAC_SharedParameters.txt")


# ----------------------------------------------------------------------------
# shared parameters: create and bind automatically
# ----------------------------------------------------------------------------
def required_params():
    """{parameter name: [BuiltInCategory, ...]}"""
    req = {}
    for name in CIRCUIT_PARAMS:
        req[name] = [BuiltInCategory.OST_ElectricalCircuit]
    for name in PANEL_PHASE_PARAMS + (PANEL_TOTAL_KW, PANEL_TOTAL_KVA):
        req[name] = [BuiltInCategory.OST_ElectricalEquipment]
    return req


def project_bindings():
    """{name: (definition, binding)} for parameters already in the project."""
    found = {}
    it = doc.ParameterBindings.ForwardIterator()
    it.Reset()
    while it.MoveNext():
        found[it.Key.Name] = (it.Key, it.Current)
    return found


def open_shared_file():
    """Open the shared parameter file; returns (file, original_path)."""
    original = app.SharedParametersFilename or ""
    path = original
    if not path or not os.path.isfile(path):
        path = FALLBACK_SP_FILE
        if not os.path.isfile(path):
            folder = os.path.dirname(path)
            if folder and not os.path.isdir(folder):
                os.makedirs(folder)
            open(path, "w").close()
        app.SharedParametersFilename = path
    sp_file = app.OpenSharedParameterFile()
    if sp_file is None:
        raise Exception("Cannot open shared parameter file: %s" % path)
    return sp_file, original


def external_definition(sp_file, name):
    for group in sp_file.Groups:
        d = group.Definitions.get_Item(name)
        if d is not None:
            return d
    group = sp_file.Groups.get_Item(SHARED_GROUP)
    if group is None:
        group = sp_file.Groups.Create(SHARED_GROUP)
    opts = ExternalDefinitionCreationOptions(name, SpecTypeId.Number)
    opts.Description = "Phase load in kW - written by Panel Phase Load kW"
    return group.Definitions.Create(opts)


def category_set(bics):
    cats = app.Create.NewCategorySet()
    for bic in bics:
        cats.Insert(Category.GetCategory(doc, bic))
    return cats


def bind(definition, bics, existing_binding=None):
    cats = category_set(bics)
    if existing_binding is not None:
        for c in existing_binding.Categories:
            cats.Insert(c)
    binding = app.Create.NewInstanceBinding(cats)
    try:                                   # Revit 2024+
        from Autodesk.Revit.DB import GroupTypeId
        group = GroupTypeId.ElectricalLoads
    except ImportError:                    # Revit 2023
        from Autodesk.Revit.DB import BuiltInParameterGroup
        group = BuiltInParameterGroup.PG_ELECTRICAL_LOADS
    if existing_binding is not None:
        return doc.ParameterBindings.ReInsert(definition, binding, group)
    return doc.ParameterBindings.Insert(definition, binding, group)


def ensure_shared_parameters():
    """Add missing parameters / categories. Returns list of names added."""
    req = required_params()
    existing = project_bindings()
    todo = []
    for name, bics in sorted(req.items()):
        if name not in existing:
            todo.append((name, bics, None, None))
            continue
        definition, binding = existing[name]
        have = set(element_id_value(c.Id) for c in binding.Categories)
        if any(int(b) not in have for b in bics):
            todo.append((name, bics, definition, binding))
    if not todo:
        return []

    sp_file, original = None, None
    added = []
    t = Transaction(doc, "Add Panel Phase Load kW parameters")
    t.Start()
    try:
        for name, bics, definition, binding in todo:
            if definition is None:
                if sp_file is None:
                    sp_file, original = open_shared_file()
                definition = external_definition(sp_file, name)
            if bind(definition, bics, binding):
                added.append(name)
        t.Commit()
    except Exception:
        t.RollBack()
        raise
    finally:
        if original is not None and original != app.SharedParametersFilename:
            app.SharedParametersFilename = original
    return added


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def element_id_value(eid):
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def to_watts(internal_value):
    return UnitUtils.ConvertFromInternalUnits(internal_value, UnitTypeId.Watts)


def to_volt_amperes(internal_value):
    return UnitUtils.ConvertFromInternalUnits(
        internal_value, UnitTypeId.VoltAmperes)


def bip_double(element, bip_name):
    """Value of a built-in parameter by name, or None."""
    bip = getattr(BuiltInParameter, bip_name, None)
    if bip is None:
        return None
    p = element.get_Parameter(bip)
    if p is None or not p.HasValue or p.StorageType != StorageType.Double:
        return None
    return p.AsDouble()


def bip_int(element, bip_name):
    bip = getattr(BuiltInParameter, bip_name, None)
    if bip is None:
        return None
    p = element.get_Parameter(bip)
    if p is None or not p.HasValue or p.StorageType != StorageType.Integer:
        return None
    return p.AsInteger()


def named_double(element, name):
    p = element.LookupParameter(name)
    if p is None or not p.HasValue or p.StorageType != StorageType.Double:
        return None
    return p.AsDouble()


def set_kw(element, name, value, unit_id, missing):
    """Write value (in the unit given by unit_id) to a shared parameter.

    Number parameters get the plain number; Power/Apparent Power parameters
    get the value converted to Revit internal units.
    """
    p = element.LookupParameter(name)
    if p is None or p.IsReadOnly or p.StorageType != StorageType.Double:
        missing.add(name)
        return
    try:
        spec = p.Definition.GetDataType()
        measurable = UnitUtils.IsMeasurableSpec(spec)
    except Exception:
        measurable = False
    if measurable:
        p.Set(UnitUtils.ConvertToInternalUnits(value, unit_id))
    else:
        p.Set(round(value, 4))


def assigned_circuits(panel):
    mep = panel.MEPModel
    if mep is None:
        return []
    try:
        systems = mep.GetAssignedElectricalSystems()
    except AttributeError:
        systems = mep.AssignedElectricalSystems
    if systems is None:
        return []
    return [s for s in systems
            if s.SystemType == ElectricalSystemType.PowerCircuit]


# ----------------------------------------------------------------------------
# phase of each pole (fallback when Revit gives no per-phase loads)
# ----------------------------------------------------------------------------
def panel_layout(panel):
    """Return ('one' | 'across' | 'down', max_slots) for the panel."""
    max_slots = bip_int(panel, "RBS_ELEC_MAX_POLE_BREAKERS") or 0
    layout = "across"
    pid = element_id_value(panel.Id)
    for view in FilteredElementCollector(doc).OfClass(PanelScheduleView):
        try:
            if element_id_value(view.GetPanel()) != pid:
                continue
            template = doc.GetElement(view.GetTemplate())
            config = str(template.GetPanelConfiguration())
        except Exception:
            continue
        if "OneColumn" in config:
            layout = "one"
        elif "Down" in config:
            layout = "down"
        else:
            layout = "across"
        break
    return layout, max_slots


def slot_phase(slot, layout, max_slots):
    """0 = R, 1 = Y, 2 = B for a 1-based slot number."""
    if layout == "one":
        return (slot - 1) % 3
    if layout == "down" and max_slots:
        half = max(1, max_slots // 2)
        return ((slot - 1) % half) % 3
    return ((slot - 1) // 2) % 3        # two columns, circuits across


def pole_phases(circuit, layout, max_slots):
    poles = max(1, circuit.PolesNumber)
    if poles >= 3:
        return [0, 1, 2]
    try:
        start = circuit.StartSlot
    except Exception:
        start = 0
    if start <= 0:
        return list(range(poles))
    step = 2 if layout == "across" else 1
    return [slot_phase(start + k * step, layout, max_slots)
            for k in range(poles)]


# ----------------------------------------------------------------------------
# per-circuit calculation
# ----------------------------------------------------------------------------
def circuit_true_kw(circuit):
    true_internal = bip_double(circuit, "RBS_ELEC_TRUE_LOAD")
    if true_internal is None:
        true_internal = named_double(circuit, "True Load") or 0.0
    return to_watts(true_internal) / 1000.0


def fed_panels(circuit):
    """Panels (sub-DBs) supplied by this circuit."""
    panels = []
    try:
        elements = circuit.Elements
    except Exception:
        return panels
    if elements is None:
        return panels
    for el in elements:
        if is_panel(el):
            panels.append(el)
    return panels


def panel_phase_totals(panel, cache, stack):
    """[R, Y, B] kW of a panel = sum of its circuits (recursive, cached)."""
    pid = element_id_value(panel.Id)
    if pid in cache:
        return cache[pid]
    if pid in stack:                       # feed loop - do not recurse
        return [0.0, 0.0, 0.0]
    stack.add(pid)
    layout, max_slots = panel_layout(panel)
    totals = [0.0, 0.0, 0.0]
    for c in assigned_circuits(panel):
        ph = circuit_phase_kw(c, layout, max_slots, cache, stack)[0]
        for i in range(3):
            totals[i] += ph[i]
    stack.discard(pid)
    cache[pid] = totals
    return totals


def circuit_phase_kw(circuit, layout, max_slots, cache, stack):
    """Return ([R, Y, B] kW, true_kw, source) with R + Y + B == true_kw.

    Feeder to a sub-DB: the sub-DB's own phase kW (worked out from ITS
    circuits), so loads with different power factors stay on the right
    phase. Branch circuit: True Load shared in proportion to the circuit's
    per-phase apparent loads (or equally over its poles).
    """
    true_kw = circuit_true_kw(circuit)

    subs = fed_panels(circuit)
    if subs:
        ph = [0.0, 0.0, 0.0]
        for sub in subs:
            sub_ph = panel_phase_totals(sub, cache, stack)
            for i in range(3):
                ph[i] += sub_ph[i]
        fed = sum(ph)
        rest = true_kw - fed               # any non-panel load on the feeder
        if fed > 0.0 and abs(rest) > 1e-6:
            ph = [v + rest * v / fed for v in ph]
        if fed > 0.0:
            return ph, true_kw, "sub-DB " + ", ".join(p.Name for p in subs)

    # 1st choice: Revit's own per-phase apparent loads as weights
    weights = []
    for letter in ("A", "B", "C"):
        v = bip_double(circuit, "RBS_ELEC_APPARENT_LOAD_PHASE" + letter)
        if v is None:
            v = named_double(circuit, "Apparent Load Phase " + letter)
        weights.append(v or 0.0)
    source = "phase loads"

    # fallback: equal share over the phases the circuit's poles sit on
    if sum(weights) <= 0.0:
        weights = [0.0, 0.0, 0.0]
        for ph in pole_phases(circuit, layout, max_slots):
            weights[ph] += 1.0
        source = "poles/slots"

    total = sum(weights)
    if total <= 0.0:
        return [0.0, 0.0, 0.0], true_kw, source
    return [true_kw * w / total for w in weights], true_kw, source


# ----------------------------------------------------------------------------
# panels to process
# ----------------------------------------------------------------------------
def is_panel(el):
    return (isinstance(el, FamilyInstance) and el.Category is not None
            and element_id_value(el.Category.Id)
            == int(BuiltInCategory.OST_ElectricalEquipment)
            and len(assigned_circuits(el)) > 0)


def pick_panels():
    panels = []
    for eid in uidoc.Selection.GetElementIds():
        el = doc.GetElement(eid)
        if isinstance(el, PanelScheduleView):
            el = doc.GetElement(el.GetPanel())
        if el is not None and is_panel(el):
            panels.append(el)
    active = doc.ActiveView
    if not panels and isinstance(active, PanelScheduleView):
        el = doc.GetElement(active.GetPanel())
        if el is not None and is_panel(el):
            panels.append(el)
    if panels:
        return panels
    if not forms.alert("No panel selected.\n\nUpdate ALL panels in the model?",
                       yes=True, no=True):
        return []
    return [el for el in FilteredElementCollector(doc)
            .OfCategory(BuiltInCategory.OST_ElectricalEquipment)
            .WhereElementIsNotElementType() if is_panel(el)]


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def main():
    panels = pick_panels()
    if not panels:
        script.exit()

    added = ensure_shared_parameters()

    missing = set()
    rows = []
    cache, stack = {}, set()
    t = Transaction(doc, "Panel Phase Load kW")
    t.Start()
    try:
        for panel in panels:
            layout, max_slots = panel_layout(panel)
            panel_ph = [0.0, 0.0, 0.0]
            panel_kw = 0.0
            circuits = sorted(assigned_circuits(panel),
                              key=lambda c: c.StartSlot)
            for c in circuits:
                ph, true_kw, source = circuit_phase_kw(
                    c, layout, max_slots, cache, stack)
                for i, name in enumerate(CIRCUIT_PARAMS):
                    set_kw(c, name, ph[i], UnitTypeId.Kilowatts, missing)
                    panel_ph[i] += ph[i]
                panel_kw += true_kw
                if true_kw:
                    rows.append([panel.Name, c.CircuitNumber, c.LoadName,
                                 "%.2f" % ph[0], "%.2f" % ph[1],
                                 "%.2f" % ph[2], "%.2f" % sum(ph),
                                 "%.2f" % true_kw, source])

            for i, name in enumerate(PANEL_PHASE_PARAMS):
                set_kw(panel, name, panel_ph[i], UnitTypeId.Kilowatts, missing)
            set_kw(panel, PANEL_TOTAL_KW, panel_kw,
                   UnitTypeId.Kilowatts, missing)
            kva_internal = bip_double(panel, "RBS_ELEC_PANEL_TOTALLOAD_PARAM")
            if kva_internal is not None:
                set_kw(panel, PANEL_TOTAL_KVA,
                       to_volt_amperes(kva_internal) / 1000.0,
                       UnitTypeId.KilovoltAmperes, missing)
            rows.append(["<b>%s TOTAL</b>" % panel.Name, "", "",
                         "%.2f" % panel_ph[0], "%.2f" % panel_ph[1],
                         "%.2f" % panel_ph[2], "%.2f" % sum(panel_ph),
                         "%.2f" % panel_kw, ""])
        t.Commit()
    except Exception:
        t.RollBack()
        raise

    output.print_md("## Panel Phase Load kW")
    if added:
        output.print_md("**Shared parameters added to the project:** %s"
                        % ", ".join(added))
    output.print_table(
        rows, columns=["Panel", "Circuit", "Load Name", "R kW", "Y kW",
                       "B kW", "R+Y+B", "True Load kW", "Split by"])
    if missing:
        output.print_md(
            "**Not written - parameter missing, read-only or not a "
            "Number/Power parameter:** %s" % ", ".join(sorted(missing)))
    else:
        output.print_md("All parameters written. R + Y + B = True Load.")


main()
