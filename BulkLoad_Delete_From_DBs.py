# -*- coding: utf-8 -*-
__title__ = "Delete Bulk Loads\nfrom DBs"
__doc__ = (
    "Find every bulk load connected to the distribution boards (DBs) in the "
    "whole project and delete it - or only disconnect it from its DB. "
    "A bulk load is matched by text (default 'Bulk Load') in its family "
    "name, type name or circuit Load Name. A preview lists everything "
    "before anything is changed; one Undo reverts it."
)

# =============================================================================
# DELETE BULK LOADS FROM DBs
# -----------------------------------------------------------------------------
# What it does
#   1. Asks for the text that marks a bulk load (default "Bulk Load") and
#      where to look for it: family name, type name, circuit Load Name.
#   2. Lists every DB (electrical equipment that feeds circuits) in the
#      project, all ticked. Untick any DB you want to leave alone.
#   3. Asks what to do:
#        - Delete the bulk load elements (their circuits go with them), or
#        - Disconnect only: remove the bulk loads from their circuits and
#          leave the elements in the model.
#   4. Shows a preview table (DB, circuit, load name, element) in the
#      pyRevit output window and asks you to confirm.
#   5. Optionally also deletes bulk loads that are not on any DB circuit.
#
# MODIFIES THE MODEL - everything runs in ONE transaction, so a single Undo
# (Ctrl+Z) restores it all. Elements that cannot be changed are skipped and
# reported, never forced:
#   - members of a model group,
#   - elements borrowed by another user (workshared models),
#   - anything Revit refuses to delete.
# Only the open (host) model is changed; linked models are never touched.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026.
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()

TITLE = "Delete Bulk Loads from DBs"
DEFAULT_KEYWORD = "Bulk Load"

MATCH_FAMILY = "Family name"
MATCH_TYPE = "Type name"
MATCH_LOAD_NAME = "Circuit Load Name"

ACTION_DELETE = "Delete bulk load elements"
ACTION_DISCONNECT = "Disconnect from DB only (keep elements)"


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    """Integer value of an ElementId on every Revit version."""
    try:
        return element_id.Value            # Revit 2024+
    except AttributeError:
        return element_id.IntegerValue     # Revit 2023


def param_text(element, built_in):
    if element is None:
        return ""
    parameter = element.get_Parameter(built_in)
    if parameter is None:
        return ""
    return parameter.AsString() or parameter.AsValueString() or ""


def family_and_type(element):
    """(family name, type name) of an element, '' when unknown."""
    family_name = ""
    type_name = ""
    element_type = doc.GetElement(element.GetTypeId())
    if element_type is not None:
        try:
            family_name = element_type.FamilyName or ""
        except Exception:
            family_name = ""
        type_name = param_text(element_type,
                               DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    return family_name, type_name


def panel_name(equipment):
    name = param_text(equipment, DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    if not name:
        name = equipment.Name or "<unnamed>"
    return name


def assigned_circuits(equipment):
    """Circuits fed FROM this equipment (i.e. it is the DB)."""
    mep_model = getattr(equipment, "MEPModel", None)
    if mep_model is None:
        return []
    try:
        systems = mep_model.GetAssignedElectricalSystems()
    except Exception:
        return []
    if systems is None:
        return []
    return [system for system in systems
            if isinstance(system, ElectricalSystem)]


def circuit_members(system):
    members = []
    try:
        for element in system.Elements:
            members.append(element)
    except Exception:
        pass
    return members


def is_bulk_load(element, system, keyword, match_fields):
    keyword = keyword.lower()
    family_name, type_name = family_and_type(element)
    if MATCH_FAMILY in match_fields and keyword in family_name.lower():
        return True
    if MATCH_TYPE in match_fields and keyword in type_name.lower():
        return True
    if MATCH_LOAD_NAME in match_fields and system is not None:
        load_name = system.LoadName or ""
        if keyword in load_name.lower():
            return True
    return False


def blocked_reason(element):
    """Why this element cannot be changed, or None when it can."""
    if element.GroupId != DB.ElementId.InvalidElementId:
        return "in a model group"
    if doc.IsWorkshared:
        status = DB.WorksharingUtils.GetCheckoutStatus(doc, element.Id)
        if status == DB.CheckoutStatus.OwnedByOtherUser:
            owner = DB.WorksharingUtils.GetWorksharingTooltipInfo(
                doc, element.Id).Owner
            return "borrowed by {}".format(owner or "another user")
    return None


class PanelItem(forms.TemplateListItem):
    @property
    def name(self):
        equipment, circuits, hits = self.item
        return "{}   ({} circuits, {} bulk loads)".format(
            panel_name(equipment), len(circuits), hits)


# =============================================================================
# 1. Options
# =============================================================================
keyword = forms.ask_for_string(
    default=DEFAULT_KEYWORD,
    prompt="Text that marks a bulk load (not case sensitive):",
    title=TITLE,
)
if not keyword or not keyword.strip():
    script.exit()
keyword = keyword.strip()

match_fields = forms.SelectFromList.show(
    [MATCH_FAMILY, MATCH_TYPE, MATCH_LOAD_NAME],
    title="Look for '{}' in...".format(keyword),
    multiselect=True,
    button_name="Next",
)
if not match_fields:
    script.exit()


# =============================================================================
# 2. Collect DBs and their bulk loads
# =============================================================================
equipment_list = (
    DB.FilteredElementCollector(doc)
    .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
    .WhereElementIsNotElementType()
    .ToElements()
)

panels = []          # (equipment, circuits, bulk-load count)
for equipment in equipment_list:
    circuits = assigned_circuits(equipment)
    if not circuits:
        continue
    hits = 0
    for system in circuits:
        for member in circuit_members(system):
            if is_bulk_load(member, system, keyword, match_fields):
                hits += 1
    panels.append((equipment, circuits, hits))

if not panels:
    forms.alert("No DBs with circuits were found in this project.",
                title=TITLE)
    script.exit()

panels.sort(key=lambda entry: panel_name(entry[0]).lower())
panel_items = [PanelItem(entry, checked=entry[2] > 0) for entry in panels]

chosen_panels = forms.SelectFromList.show(
    panel_items,
    title="DBs to clear (DBs with bulk loads are ticked)",
    multiselect=True,
    button_name="Next",
)
if not chosen_panels:
    script.exit()

action = forms.CommandSwitchWindow.show(
    [ACTION_DELETE, ACTION_DISCONNECT],
    message="What should happen to the bulk loads?",
)
if not action:
    script.exit()


# =============================================================================
# 3. Build the work list
# =============================================================================
rows = []                    # preview table rows
targets = {}                 # element id value -> element (to delete)
circuit_jobs = []            # (system, [bulk members], all_members_bulk)
skipped = []                 # (description, reason)

for equipment, circuits, _hits in chosen_panels:
    db_name = panel_name(equipment)
    for system in circuits:
        members = circuit_members(system)
        bulk = [member for member in members
                if is_bulk_load(member, system, keyword, match_fields)]
        if not bulk:
            continue
        circuit_jobs.append((system, bulk, len(bulk) == len(members)))
        for member in bulk:
            family_name, type_name = family_and_type(member)
            rows.append([
                db_name,
                system.CircuitNumber or "",
                system.LoadName or "",
                "{} : {}".format(family_name, type_name),
                output.linkify(member.Id),
            ])
            targets[element_id_value(member.Id)] = member

# Bulk loads on no DB circuit at all (only offered for the delete action).
loose = []
if action == ACTION_DELETE:
    candidates = (
        DB.FilteredElementCollector(doc)
        .OfClass(DB.FamilyInstance)
        .WhereElementIsNotElementType()
        .ToElements()
    )
    for element in candidates:
        if element_id_value(element.Id) in targets:
            continue
        mep_model = getattr(element, "MEPModel", None)
        if mep_model is None:
            continue
        try:
            on_circuit = mep_model.GetElectricalSystems()
        except Exception:
            continue
        if on_circuit is not None and on_circuit.Count > 0:
            continue
        if is_bulk_load(element, None, keyword, match_fields):
            loose.append(element)

if not rows and not loose:
    forms.alert("No bulk loads matching '{}' were found on the chosen DBs."
                .format(keyword), title=TITLE)
    script.exit()


# =============================================================================
# 4. Preview and confirm
# =============================================================================
output.print_md("# {}".format(TITLE))
output.print_md("**Match:** '{}' in {}  \n**Action:** {}".format(
    keyword, ", ".join(match_fields), action))
if rows:
    output.print_table(
        table_data=sorted(rows, key=lambda r: (r[0].lower(), r[1])),
        columns=["DB", "Circuit", "Load Name", "Family : Type", "Element"],
        title="Bulk loads on {} DB(s): {}".format(len(chosen_panels),
                                                  len(rows)),
    )

include_loose = False
if loose:
    include_loose = forms.alert(
        "{} bulk load(s) matching '{}' are not connected to any DB.\n\n"
        "Delete those too?".format(len(loose), keyword),
        title=TITLE, yes=True, no=True,
    )
    if include_loose:
        loose_rows = []
        for element in loose:
            family_name, type_name = family_and_type(element)
            loose_rows.append(["{} : {}".format(family_name, type_name),
                               output.linkify(element.Id)])
        output.print_table(table_data=loose_rows,
                           columns=["Family : Type", "Element"],
                           title="Unconnected bulk loads: {}".format(
                               len(loose)))

total = len(rows) + (len(loose) if include_loose else 0)
if total == 0:
    script.exit()

verb = "DELETE" if action == ACTION_DELETE else "DISCONNECT"
if not forms.alert(
        "{} {} bulk load(s)?\n\nThe full list is in the output window. "
        "One Undo (Ctrl+Z) reverts this.".format(verb, total),
        title=TITLE, yes=True, no=True):
    script.exit()


# =============================================================================
# 5. Apply
# =============================================================================
def describe(element):
    family_name, type_name = family_and_type(element)
    return "{} : {} [{}]".format(family_name, type_name,
                                 element_id_value(element.Id))


done = 0
circuits_removed = 0

with revit.Transaction(TITLE):
    if action == ACTION_DISCONNECT:
        for system, bulk, all_bulk in circuit_jobs:
            movable = []
            for member in bulk:
                reason = blocked_reason(member)
                if reason:
                    skipped.append((describe(member), reason))
                else:
                    movable.append(member)
            if not movable:
                continue
            try:
                if all_bulk and len(movable) == len(bulk):
                    # A circuit cannot be left empty: remove the circuit.
                    doc.Delete(system.Id)
                    circuits_removed += 1
                else:
                    element_set = DB.ElementSet()
                    for member in movable:
                        element_set.Insert(member)
                    system.Remove(element_set)
                done += len(movable)
            except Exception as error:
                for member in movable:
                    skipped.append((describe(member), str(error)))
    else:
        # Circuits made up only of bulk loads go first, so no empty
        # circuits are left behind on the DB schedules.
        for system, bulk, all_bulk in circuit_jobs:
            if all_bulk and not any(blocked_reason(m) for m in bulk):
                try:
                    doc.Delete(system.Id)
                    circuits_removed += 1
                except Exception:
                    pass   # the circuit goes anyway with its last load

        to_delete = list(targets.values())
        if include_loose:
            to_delete.extend(loose)
        for element in to_delete:
            if not element.IsValidObject:
                continue
            reason = blocked_reason(element)
            if reason:
                skipped.append((describe(element), reason))
                continue
            label = describe(element)
            try:
                doc.Delete(element.Id)
                done += 1
            except Exception as error:
                skipped.append((label, str(error)))


# =============================================================================
# 6. Report
# =============================================================================
past = "Deleted" if action == ACTION_DELETE else "Disconnected"
output.print_md("## Result")
output.print_md("**{}:** {} bulk load(s)  \n**Circuits removed:** {}".format(
    past, done, circuits_removed))
if skipped:
    output.print_table(table_data=[[d, r] for d, r in skipped],
                       columns=["Element", "Skipped because"],
                       title="Skipped: {}".format(len(skipped)))

message = "{} {} bulk load(s); {} circuit(s) removed.".format(
    past, done, circuits_removed)
if skipped:
    message += "\n{} skipped - see the output window.".format(len(skipped))
forms.alert(message, title=TITLE)
