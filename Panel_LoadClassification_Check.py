# -*- coding: utf-8 -*-
__title__ = "Panel Load\nClass Check"
__doc__ = (
    "Explains every load classification shown in a panel (DB) schedule: "
    "lists each circuit, spare and fixture on the panel with the "
    "classification its connector really reports, finds the ones that are "
    "not the panel's classification and why, and can set them all."
)

# =============================================================================
# PANEL LOAD CLASSIFICATION CHECK
# -----------------------------------------------------------------------------
# Why a panel schedule can still show "EL_Lighting" after the fixtures were
# changed: the schedule's Load Classification summary is built from the
# Load Classification of every CONNECTOR on every circuit of the panel - not
# from the JAC_EL_Load Classification parameter. A row stays when:
#   A. a fixture's parameter is changed but its connector is NOT linked to it
#      (2nd connector, connector in a nested family, family not updated);
#   B. a fixture on the panel still has the parameter = EL_Lighting (e.g. the
#      "Emergency Luminaire" box is not ticked although it is on an
#      emergency panel);
#   C. a spare circuit (or another device) on the panel has its own
#      classification and load.
#
# What it does
#   1. Panel = the panel of the active panel schedule view, or the selected
#      electrical equipment, or picked from a list.
#   2. Report: every circuit (number, name, classification Revit uses for
#      it) and every element on it (parameter value, connector value) -
#      mismatches marked, with the reason (A/B/C) and a clickable id.
#   3. For case A the family is opened read-only and each electrical
#      connector is listed: its Load Classification value and the family
#      parameter it is linked to (or "NOT linked").
#   4. FIX (optional): sets JAC_EL_Load Classification of every fixture on
#      the panel to the panel's classification you choose (e.g.
#      JAC_EL_Lighting for an emergency DB). Case A / C items still need the
#      family / the spare fixed - they are listed.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    ElectricalLoadClassification, PanelScheduleView
)
from pyrevit import forms, revit, script

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

TITLE = "Panel Load Classification Check"
PARAM_NAME = "JAC_EL_Load Classification"
# Old spelling still accepted when reading.
PARAM_ALIASES = ["JAC_EL_Load Classification", "JAC_EL_Load Classsification"]


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def element_name(element):
    try:
        return DB.Element.Name.GetValue(element)
    except Exception:
        return "?"


def classification_text(parameter):
    """Readable value of a Load Classification (ElementId) parameter."""
    if parameter is None or not parameter.HasValue:
        return None
    if parameter.StorageType == DB.StorageType.ElementId:
        element = doc.GetElement(parameter.AsElementId())
        return element.Name if element is not None else None
    return parameter.AsString() or parameter.AsValueString()


def jac_parameter(element):
    """(parameter, owner) - instance first, then type, any spelling."""
    owners = [element]
    if isinstance(element, DB.FamilyInstance) and element.Symbol is not None:
        owners.append(element.Symbol)
    for owner in owners:
        for name in PARAM_ALIASES:
            parameter = owner.LookupParameter(name)
            if parameter is not None:
                return parameter, owner
    return None, None


def connector_classification(element):
    """What the fixture's connector reports (Electrical - Loads)."""
    parameter = element.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION)
    if parameter is None:
        parameter = element.LookupParameter("Load Classification")
    return classification_text(parameter)


def circuit_classifications(circuit):
    """Classification name(s) Revit uses for the circuit."""
    try:
        text = circuit.LoadClassifications
        if text:
            return [t.strip() for t in text.split(";") if t.strip()]
    except Exception:
        pass
    parameter = circuit.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_CIRCUIT_LOAD_CLASSIFICATION_PARAM) \
        if hasattr(DB.BuiltInParameter,
                   "RBS_ELEC_CIRCUIT_LOAD_CLASSIFICATION_PARAM") else None
    value = classification_text(parameter)
    return [value] if value else []


def circuit_type_name(circuit):
    try:
        return str(circuit.CircuitType)      # Circuit / Spare / Space
    except Exception:
        return "Circuit"


def panel_circuits(panel):
    """Circuits FED BY the panel (not the one feeding it)."""
    mep = panel.MEPModel
    circuits = []
    try:
        circuits = list(mep.GetAssignedElectricalSystems())
    except Exception:
        try:
            circuits = list(mep.GetElectricalSystems())
        except Exception:
            circuits = list(mep.ElectricalSystems or [])
    result = []
    for circuit in circuits:
        base = circuit.BaseEquipment
        if base is not None and base.Id == panel.Id:
            result.append(circuit)
    return sorted(result, key=lambda c: (circuit_sort_key(c.CircuitNumber)))


def circuit_sort_key(number):
    digits = "".join(ch if ch.isdigit() else " " for ch in (number or ""))
    parts = [int(p) for p in digits.split()]
    return (parts or [0], number or "")


# =============================================================================
# Pick the panel
# =============================================================================
def pick_panel():
    view = doc.ActiveView
    if isinstance(view, PanelScheduleView):
        panel = doc.GetElement(view.GetPanel())
        if panel is not None:
            return panel
    for element_id in uidoc.Selection.GetElementIds():
        element = doc.GetElement(element_id)
        if element is not None and element.Category is not None and \
                element_id_value(element.Category.Id) == \
                int(DB.BuiltInCategory.OST_ElectricalEquipment):
            return element
    panels = sorted(
        DB.FilteredElementCollector(doc)
        .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
        .WhereElementIsNotElementType(),
        key=lambda p: (p.Name or "").lower())
    names = {}
    for panel in panels:
        label = panel.LookupParameter("Panel Name")
        label = label.AsString() if label is not None else None
        names["{}  [{}]".format(label or panel.Name,
                                element_id_value(panel.Id))] = panel
    if not names:
        forms.alert("No electrical equipment in the project.", title=TITLE,
                    exitscript=True)
    choice = forms.ask_for_one_item(sorted(names), title=TITLE,
                                    prompt="Panel (DB) to check:")
    if not choice:
        script.exit()
    return names[choice]


# =============================================================================
# Family connector check (read-only)
# =============================================================================
family_cache = {}


def family_connector_report(family):
    """List each electrical connector of the family: value + link."""
    key = family.Name
    if key in family_cache:
        return family_cache[key]
    lines = []
    if not family.IsEditable:
        lines.append("family cannot be opened")
    else:
        family_doc = doc.EditFamily(family)
        try:
            manager = family_doc.FamilyManager
            connectors = [
                c for c in DB.FilteredElementCollector(family_doc)
                .OfClass(DB.ConnectorElement)
                if c.Domain == DB.Domain.DomainElectrical]
            for index, connector in enumerate(connectors, 1):
                parameter = connector.get_Parameter(
                    DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION)
                if parameter is None:
                    continue
                value = None
                element = family_doc.GetElement(parameter.AsElementId())
                if element is not None:
                    value = element.Name
                linked = manager.GetAssociatedFamilyParameter(parameter)
                lines.append("connector {}: '{}', {}".format(
                    index, value or "<empty>",
                    "linked to '{}'".format(linked.Definition.Name)
                    if linked is not None else "NOT linked"))
            nested = [f for f in DB.FilteredElementCollector(family_doc)
                      .OfClass(DB.Family)
                      if f.FamilyCategory is not None
                      and not f.IsInPlace and f.Name != family.Name]
            nested_with_connectors = []
            for f in nested:
                try:
                    if f.FamilyCategory.CategoryType == \
                            DB.CategoryType.Model:
                        nested_with_connectors.append(f.Name)
                except Exception:
                    pass
            if not connectors:
                lines.append("no electrical connector in this family")
            if nested_with_connectors:
                lines.append("nested families (may hold their own "
                             "connector): " + ", ".join(
                                 nested_with_connectors))
        finally:
            family_doc.Close(False)
    family_cache[key] = lines
    return lines


# =============================================================================
# Main
# =============================================================================
panel = pick_panel()
panel_label = panel.LookupParameter("Panel Name")
panel_label = (panel_label.AsString() if panel_label is not None else None) \
    or panel.Name
circuits = panel_circuits(panel)
if not circuits:
    forms.alert("No circuits found on panel '{}'.".format(panel_label),
                title=TITLE, exitscript=True)

# Totals per classification, as the schedule shows them.
totals = {}
for circuit in circuits:
    for name in circuit_classifications(circuit) or ["<none>"]:
        totals.setdefault(name, []).append(circuit)

names_in_project = sorted(
    c.Name for c in DB.FilteredElementCollector(doc)
    .OfClass(ElectricalLoadClassification))
most_common = max(totals, key=lambda n: len(totals[n]))
target_name = forms.ask_for_one_item(
    names_in_project,
    default=most_common if most_common in names_in_project else None,
    prompt="Panel '{}' shows: {}.\n\nWhich load classification SHOULD "
           "every load on this panel have?".format(
               panel_label, ", ".join(
                   "{} ({} circuits)".format(n, len(c))
                   for n, c in sorted(totals.items()))),
    title=TITLE)
if not target_name:
    script.exit()
target = [c for c in DB.FilteredElementCollector(doc)
          .OfClass(ElectricalLoadClassification) if c.Name == target_name][0]

rows = []
fixable = []          # (element, parameter) with parameter != target
family_issues = {}    # family name -> Family (case A)
spare_issues = []
for circuit in circuits:
    kind = circuit_type_name(circuit)
    circuit_classes = circuit_classifications(circuit)
    circuit_ok = circuit_classes == [target_name] or not circuit_classes
    if kind != "Circuit":
        if not circuit_ok:
            spare_issues.append(circuit)
            rows.append([circuit.CircuitNumber, kind, "-", "-",
                         ", ".join(circuit_classes), "-",
                         "C: {} has its own classification - change it in "
                         "the panel schedule".format(kind.lower())])
        continue
    elements = list(circuit.Elements) if circuit.Elements else []
    for element in elements:
        parameter, owner = jac_parameter(element)
        value = classification_text(parameter)
        connector = connector_classification(element)
        family_name = element.Symbol.Family.Name \
            if isinstance(element, DB.FamilyInstance) else element_name(element)
        reason = ""
        if parameter is None:
            reason = "parameter missing - family not updated"
            if isinstance(element, DB.FamilyInstance):
                family_issues[family_name] = element.Symbol.Family
        elif value != target_name:
            reason = "B: parameter = '{}'".format(value or "<empty>")
            if not parameter.IsReadOnly:
                fixable.append((element, parameter))
        elif connector is not None and connector != target_name:
            reason = "A: connector = '{}' - not linked".format(connector)
            family_issues[family_name] = element.Symbol.Family
        elif not circuit_ok:
            reason = "A: circuit still reports {} - connector not " \
                     "linked / 2nd connector".format(
                         ", ".join(circuit_classes))
            if isinstance(element, DB.FamilyInstance):
                family_issues[family_name] = element.Symbol.Family
        if reason:
            rows.append([circuit.CircuitNumber, output.linkify(element.Id),
                         family_name, value or "-", ", ".join(circuit_classes),
                         connector or "-", reason])

output.print_md("## {} - {}".format(TITLE, panel_label))
output.print_md("Schedule summary now: " + ", ".join(
    "**{}** on {} circuit(s)".format(n, len(c))
    for n, c in sorted(totals.items())))
output.print_md("Expected for every load: **{}**".format(target_name))

if not rows:
    output.print_md("**Every circuit and fixture on this panel is {}.** If "
                    "the schedule still shows another row, close and reopen "
                    "the panel schedule view.".format(target_name))
else:
    output.print_md("### Items that are NOT {}".format(target_name))
    output.print_table(
        table_data=rows,
        columns=["Circuit", "Element", "Family", "JAC parameter",
                 "Circuit reports", "Connector", "Reason"])

if family_issues:
    output.print_md("### Families whose connector does not follow the "
                    "parameter (case A)")
    for name in sorted(family_issues):
        output.print_md("**{}**".format(name))
        for line in family_connector_report(family_issues[name]):
            output.print_md("- " + line)
    output.print_md(
        "Fix: open the family, select each connector marked NOT linked, "
        "click the small button next to Load Classification and pick "
        "'{}' - or run Lighting Load Classification on that family. A "
        "nested family needs the same in the nested family."
        .format(PARAM_NAME))

if fixable:
    if forms.alert(
            "{} fixture(s) on '{}' have the parameter set to something else "
            "than '{}' (case B).\n\nSet them all to '{}' now?".format(
                len(fixable), panel_label, target_name, target_name),
            title=TITLE, yes=True, no=True):
        done_types = set()
        with revit.Transaction("Panel load classification"):
            count = 0
            for element, parameter in fixable:
                owner_id = parameter.Element.Id
                key = element_id_value(owner_id)
                if key in done_types:
                    continue
                done_types.add(key)
                parameter.Set(target.Id)
                count += 1
        output.print_md("**{} value(s) set to {}.** Run this check again to "
                        "confirm the schedule.".format(count, target_name))

forms.alert(
    "{} item(s) on '{}' are not '{}':\n"
    "  B (parameter value): {}\n"
    "  A (connector not linked): {} famil(ies)\n"
    "  C (spare / space): {}\n\nSee the output window.".format(
        len(rows), panel_label, target_name, len(fixable),
        len(family_issues), len(spare_issues)),
    title=TITLE, warn_icon=bool(rows))
