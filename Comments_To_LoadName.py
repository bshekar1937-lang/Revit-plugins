# -*- coding: utf-8 -*-
__title__ = "Comments to\nLoad Name"
__doc__ = (
    "Copy the Comments value of electrical fixtures into their Load Name. "
    "If a fixture has its own writable 'Load Name' parameter it is written "
    "there; otherwise the Load Name of the circuit(s) the fixture is "
    "connected to is written."
)

# =============================================================================
# COMMENTS -> LOAD NAME  (Electrical Fixtures)
# -----------------------------------------------------------------------------
# What it does
#   1. Collects Electrical Fixtures from the current selection, or - if no
#      fixtures are selected - from the active view or the whole model
#      (you choose).
#   2. Reads the built-in instance Comments parameter of each fixture.
#      Fixtures with empty Comments are skipped.
#   3. Writes the text to the Load Name:
#        - the fixture's own 'Load Name' instance parameter, if the family
#          has a writable text parameter of that name, otherwise
#        - the Load Name (RBS_ELEC_CIRCUIT_NAME) of every electrical circuit
#          the fixture is connected to.
#      When several fixtures on one circuit have DIFFERENT comments, the
#      unique values are joined with the separator below (e.g. "A, B").
#   4. You choose whether existing Load Names are overwritten or only empty
#      ones are filled.
#   5. A report lists every change, with clickable element ids.
#
# MODIFIES THE MODEL - one transaction; a single Undo (Ctrl+Z) reverts it.
#
# Revit versions: 2021 - 2027 (pyRevit, IronPython or CPython engine).
#   - Circuits are read with MEPModel.GetElectricalSystems() (2021+), with a
#     fallback to the older MEPModel.ElectricalSystems property.
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
# =============================================================================

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

FIXTURE_CAT = int(DB.BuiltInCategory.OST_ElectricalFixtures)
LOAD_NAME_PARAM = "Load Name"      # instance parameter name on the fixture
JOIN_SEPARATOR = ", "              # used when one circuit gets several values


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def element_id_value(eid):
    try:
        return eid.Value               # Revit 2024+
    except AttributeError:
        return eid.IntegerValue        # Revit 2023 and older


def is_fixture(el):
    return (isinstance(el, DB.FamilyInstance)
            and el.Category is not None
            and element_id_value(el.Category.Id) == FIXTURE_CAT)


def get_comment(el):
    p = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if p is None or not p.HasValue:
        return ""
    return (p.AsString() or "").strip()


def get_fixture_load_param(el):
    """Writable text 'Load Name' parameter on the fixture itself, or None."""
    p = el.LookupParameter(LOAD_NAME_PARAM)
    if p is None or p.IsReadOnly or p.StorageType != DB.StorageType.String:
        return None
    return p


def get_circuits(fi):
    """Electrical circuits the fixture is connected to."""
    mep = fi.MEPModel
    if mep is None:
        return []
    systems = None
    try:
        systems = mep.GetElectricalSystems()          # Revit 2021+
    except AttributeError:
        try:
            systems = mep.ElectricalSystems           # older Revit
        except AttributeError:
            systems = None
    return list(systems) if systems else []


def get_circuit_load_param(circuit):
    p = circuit.get_Parameter(DB.BuiltInParameter.RBS_ELEC_CIRCUIT_NAME)
    if p is None or p.IsReadOnly:
        return None
    return p


def circuit_label(circuit):
    try:
        return "{} / {}".format(circuit.PanelName or "-",
                                circuit.CircuitNumber or "-")
    except Exception:
        return "-"


# -----------------------------------------------------------------------------
# 1. Collect fixtures
# -----------------------------------------------------------------------------
fixtures = [el for el in revit.get_selection().elements if is_fixture(el)]

if not fixtures:
    scope = forms.CommandSwitchWindow.show(
        ["Active view", "Whole model"],
        message="No electrical fixtures selected. Process fixtures in:",
    )
    if not scope:
        script.exit()
    if scope == "Active view":
        collector = DB.FilteredElementCollector(doc, doc.ActiveView.Id)
    else:
        collector = DB.FilteredElementCollector(doc)
    fixtures = [el for el in collector
                .OfCategory(DB.BuiltInCategory.OST_ElectricalFixtures)
                .WhereElementIsNotElementType()
                .ToElements()
                if isinstance(el, DB.FamilyInstance)]

if not fixtures:
    forms.alert("No electrical fixtures found.", exitscript=True)

mode = forms.CommandSwitchWindow.show(
    ["Overwrite existing Load Names", "Only fill empty Load Names"],
    message="{} electrical fixture(s) found. Existing Load Names:".format(
        len(fixtures)),
)
if not mode:
    script.exit()
overwrite = mode.startswith("Overwrite")


# -----------------------------------------------------------------------------
# 2. Work out what to write
# -----------------------------------------------------------------------------
fixture_jobs = []         # (fixture, param, new_value)
circuit_values = {}       # circuit id value -> [circuit, [unique comments]]
skipped = []              # (fixture, reason)

for fx in fixtures:
    comment = get_comment(fx)
    if not comment:
        skipped.append((fx, "Comments empty"))
        continue

    p = get_fixture_load_param(fx)
    if p is not None:
        fixture_jobs.append((fx, p, comment))
        continue

    circuits = get_circuits(fx)
    if not circuits:
        skipped.append((fx, "No '{}' parameter and not on a circuit"
                        .format(LOAD_NAME_PARAM)))
        continue

    for c in circuits:
        key = element_id_value(c.Id)
        entry = circuit_values.setdefault(key, [c, []])
        if comment not in entry[1]:
            entry[1].append(comment)


# -----------------------------------------------------------------------------
# 3. Write
# -----------------------------------------------------------------------------
changes = []              # rows for the report

with revit.Transaction("Comments to Load Name"):
    for fx, p, value in fixture_jobs:
        old = (p.AsString() or "").strip()
        if old == value:
            continue
        if old and not overwrite:
            skipped.append((fx, "Load Name already set: " + old))
            continue
        p.Set(value)
        changes.append([output.linkify(fx.Id), "Fixture", "-", old, value])

    for key, (circuit, values) in circuit_values.items():
        p = get_circuit_load_param(circuit)
        if p is None:
            skipped.append((circuit, "Circuit Load Name is read-only"))
            continue
        value = JOIN_SEPARATOR.join(values)
        old = (p.AsString() or "").strip()
        if old == value:
            continue
        if old and not overwrite:
            skipped.append((circuit, "Load Name already set: " + old))
            continue
        p.Set(value)
        note = "Circuit" + (" (multiple comments)" if len(values) > 1 else "")
        changes.append([output.linkify(circuit.Id), note,
                        circuit_label(circuit), old, value])


# -----------------------------------------------------------------------------
# 4. Report
# -----------------------------------------------------------------------------
output.print_md("## Comments to Load Name")
output.print_md("**{}** Load Name(s) written, **{}** item(s) skipped."
                .format(len(changes), len(skipped)))

if changes:
    output.print_table(
        table_data=changes,
        columns=["Element", "Target", "Panel / Circuit", "Old Load Name",
                 "New Load Name"],
        title="Changes",
    )

if skipped:
    output.print_table(
        table_data=[[output.linkify(el.Id), reason] for el, reason in skipped],
        columns=["Element", "Reason skipped"],
        title="Skipped",
    )
