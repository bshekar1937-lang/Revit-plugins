# -*- coding: utf-8 -*-
__title__ = "Lighting / Emergency\nLoad Classification"
__doc__ = (
    "For every lighting fixture and emergency light family (any of the "
    "categories you tick): adds (or converts) the shared parameter "
    "JAC_EL_Load Classification, links the electrical connector's Load "
    "Classification to it, reloads the family, then fills the parameter on "
    "every placed fixture - emergency fittings get their own load "
    "classification."
)

# =============================================================================
# LIGHTING FIXTURE LOAD CLASSIFICATION
# -----------------------------------------------------------------------------
# What it does
#   1. You tick the categories (Lighting Fixtures by default; add Lighting
#      Devices / Electrical Fixtures / Fire Alarm Devices... if your emergency
#      lights and exit signs live there), then the families (all ticked;
#      emergency ones are marked [EM]), the shared
#      parameter name and the load classification to write into the project.
#   2. The shared parameter is found in - or created in - the active shared
#      parameter file (group "Electrical", data type Load Classification).
#   3. FAMILY STEP - each family is opened in the background and:
#        a. if it already has the shared parameter (same GUID) it is used;
#        b. otherwise an existing family parameter with the same name, or a
#           close misspelling such as "JAC_EL_Load Classsification", of type
#           Load Classification is CONVERTED to the shared parameter with
#           FamilyManager.ReplaceParameter - its values, formulas and
#           connector link are kept;
#        c. otherwise the shared parameter is added (instance parameter).
#        d. the Load Classification of every electrical (power) connector is
#           associated to the shared parameter - the same as clicking the
#           small "Associate Family Parameter" button in the connector's
#           Properties.
#      The family is then loaded back into the project. Project values of
#      existing parameters are KEPT (overwriteParameterValues = False).
#   4. PROJECT STEP - every placed fixture of those families gets the chosen
#      load classification in the shared parameter (only empty values, or
#      all values - your choice). Type parameters are set on the type.
#      EMERGENCY: fixtures whose "Emergency Luminaire" Yes/No parameter is
#      ticked (instance or type) can get a different classification, e.g.
#      "EL_Emergency Lighting". It can be picked or created in the dialog.
#   5. A report lists what was done for every family.
#
# MODIFIES THE MODEL - every family is reloaded separately (Revit does not
# allow family loading inside one transaction), so Undo works per family.
# Save / sync the project first.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalLoadClassification
from pyrevit import forms, revit, script

doc = revit.doc
app = doc.Application
output = script.get_output()

TITLE = "Lighting Fixture Load Classification"
DEFAULT_PARAM_NAME = "JAC_EL_Load Classification"
SHARED_GROUP_NAME = "Electrical"
NEW_PARAM_IS_INSTANCE = True
# Categories offered in the dialog. Emergency lights / exit signs are often
# modelled as Lighting Devices, Electrical Fixtures or Fire Alarm Devices -
# tick them to treat them exactly like the lighting fixtures.
CANDIDATE_CATEGORIES = [
    DB.BuiltInCategory.OST_LightingFixtures,
    DB.BuiltInCategory.OST_LightingDevices,
    DB.BuiltInCategory.OST_ElectricalFixtures,
    DB.BuiltInCategory.OST_FireAlarmDevices,
    DB.BuiltInCategory.OST_SecurityDevices,
    DB.BuiltInCategory.OST_CommunicationDevices,
]
DEFAULT_CATEGORY = DB.BuiltInCategory.OST_LightingFixtures
# Yes/No parameter(s) that mark an emergency luminaire (first one found).
EMERGENCY_PARAM_NAMES = ["Emergency Luminaire"]
# Used only when a fixture has none of the Yes/No parameters above: an
# emergency fixture is recognised by its family or type name (case ignored),
# e.g. "EL-LG-LTF-EmExSignPendant..." matches "emex".
EMERGENCY_NAME_KEYWORDS = ["emergency", "emex", "exit", "escape"]
DEFAULT_EMERGENCY_CLASSIFICATION = "EL_Emergency Lighting"


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> int on Revit 2023 - 2027 (IntegerValue removed in 2026)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def load_classification_spec():
    return DB.SpecTypeId.Reference.LoadClassification


def electrical_group():
    return DB.GroupTypeId.Electrical


def normalise_name(name):
    """Lower case, letters/digits only, repeated letters collapsed, so that
    'JAC_EL_Load Classsification' matches 'JAC_EL_Load Classification'."""
    text = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    return re.sub(r"(.)\1+", r"\1", text)


def is_load_classification(definition):
    try:
        return definition.GetDataType() == load_classification_spec()
    except Exception:
        return False


class FamilyLoadOptions(DB.IFamilyLoadOptions):
    """Reload over the project copy, keep the project's parameter values."""

    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        overwriteParameterValues.Value = False
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source,
                            overwriteParameterValues):
        source.Value = DB.FamilySource.Project
        overwriteParameterValues.Value = False
        return True


class ClassificationItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item.Name


# =============================================================================
# Shared parameter file
# =============================================================================
def open_shared_parameter_file():
    """Return the DefinitionFile, asking for one if none is set."""
    path = app.SharedParametersFilename
    definition_file = None
    if path:
        try:
            definition_file = app.OpenSharedParameterFile()
        except Exception:
            definition_file = None
    if definition_file is not None:
        return definition_file

    choice = forms.alert(
        "No shared parameter file is set (or it cannot be opened).\n\n"
        "Pick an existing file, or create a new one?",
        title=TITLE,
        options=["Pick existing file", "Create new file", "Cancel"],
    )
    if choice == "Pick existing file":
        path = forms.pick_file(file_ext="txt", title="Shared parameter file")
    elif choice == "Create new file":
        path = forms.save_file(file_ext="txt",
                               default_name="SharedParameters.txt",
                               title="New shared parameter file")
        if path:
            open(path, "w").close()
    else:
        path = None
    if not path:
        script.exit()

    app.SharedParametersFilename = path
    definition_file = app.OpenSharedParameterFile()
    if definition_file is None:
        forms.alert("Could not open the shared parameter file:\n" + path,
                    title=TITLE, exitscript=True)
    return definition_file


def get_or_create_definition(definition_file, name):
    """Find the shared parameter by name in any group, or create it."""
    for group in definition_file.Groups:
        for definition in group.Definitions:
            if definition.Name == name:
                if not is_load_classification(definition):
                    forms.alert(
                        "Shared parameter '{}' already exists in group '{}' "
                        "of the shared parameter file, but its data type is "
                        "not Load Classification.\n\nThe connector's Load "
                        "Classification can only be linked to a Load "
                        "Classification parameter. Use another name."
                        .format(name, group.Name),
                        title=TITLE, exitscript=True)
                return definition, False

    group = definition_file.Groups.get_Item(SHARED_GROUP_NAME)
    if group is None:
        group = definition_file.Groups.Create(SHARED_GROUP_NAME)
    options = DB.ExternalDefinitionCreationOptions(
        name, load_classification_spec()
    )
    options.Description = "Electrical load classification of the fixture. " \
                          "Drives the electrical connector."
    return group.Definitions.Create(options), True


# =============================================================================
# Family step
# =============================================================================
def find_shared_parameter(manager, guid):
    for parameter in manager.Parameters:
        if parameter.IsShared and parameter.GUID == guid:
            return parameter
    return None


def electrical_connectors(family_doc):
    result = []
    collector = DB.FilteredElementCollector(family_doc) \
        .OfClass(DB.ConnectorElement)
    for connector in collector:
        try:
            if connector.Domain == DB.Domain.DomainElectrical:
                result.append(connector)
        except Exception:
            pass
    return result


def connector_load_parameter(connector):
    parameter = connector.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION
    )
    if parameter is not None:
        return parameter
    for parameter in connector.Parameters:
        if is_load_classification(parameter.Definition):
            return parameter
    return None


def prepare_family_parameter(family_doc, definition, notes):
    """Return (shared FamilyParameter, changed) - adding or converting it."""
    manager = family_doc.FamilyManager
    existing = find_shared_parameter(manager, definition.GUID)
    if existing is not None:
        notes.append("shared parameter already present")
        return existing, False

    target_key = normalise_name(definition.Name)
    candidates = [p for p in manager.Parameters
                  if not p.IsShared or p.GUID != definition.GUID]
    candidates = [p for p in candidates
                  if p.Definition.BuiltInParameter
                  == DB.BuiltInParameter.INVALID
                  and normalise_name(p.Definition.Name) == target_key]

    # Prefer a parameter of the right type: convert it to the shared one.
    for old in candidates:
        if not is_load_classification(old.Definition):
            continue
        old_name = old.Definition.Name
        if not old.IsShared:
            # Free the name first - ReplaceParameter refuses a name in use.
            manager.RenameParameter(old, old_name + "__tmp_replace")
        new = manager.ReplaceParameter(
            old, definition, old.Definition.GetGroupTypeId(), old.IsInstance
        )
        notes.append("converted '{}' to shared ({})".format(
            old_name, "instance" if new.IsInstance else "type"))
        return new, True

    # Same-name parameter of another type (e.g. Text) blocks the name.
    for old in candidates:
        if old.Definition.Name == definition.Name and not old.IsShared:
            manager.RenameParameter(old, old.Definition.Name + " (old)")
            notes.append("renamed non Load-Classification parameter "
                         "'{0}' to '{0} (old)'".format(definition.Name))

    new = manager.AddParameter(definition, electrical_group(),
                               NEW_PARAM_IS_INSTANCE)
    notes.append("added shared parameter ({})".format(
        "instance" if NEW_PARAM_IS_INSTANCE else "type"))
    return new, True


def associate_connectors(family_doc, family_parameter, notes):
    """Link every power connector's Load Classification. Returns the number
    of connectors newly linked."""
    manager = family_doc.FamilyManager
    connectors = electrical_connectors(family_doc)
    if not connectors:
        notes.append("NO electrical connector found")
        return 0
    linked = already = 0
    for connector in connectors:
        parameter = connector_load_parameter(connector)
        if parameter is None:
            continue   # e.g. data / telephone connectors
        current = manager.GetAssociatedFamilyParameter(parameter)
        if current is not None and current.Id == family_parameter.Id:
            already += 1
            continue
        if current is not None:
            notes.append("connector was linked to '{}' - relinked".format(
                current.Definition.Name))
        manager.AssociateElementParameterToFamilyParameter(
            parameter, family_parameter
        )
        linked += 1
    if linked:
        notes.append("{} connector(s) linked".format(linked))
    if already:
        notes.append("{} connector(s) already linked".format(already))
    if not linked and not already:
        notes.append("NO power connector with Load Classification")
    return linked


def process_family(family, definition, load_options):
    """Open, update and reload one family. Returns (status, notes)."""
    notes = []
    family_doc = doc.EditFamily(family)
    try:
        transaction = DB.Transaction(family_doc, "Load classification")
        transaction.Start()
        try:
            family_parameter, changed = prepare_family_parameter(
                family_doc, definition, notes)
            if associate_connectors(family_doc, family_parameter, notes):
                changed = True
            if changed:
                transaction.Commit()
            else:
                transaction.RollBack()
        except Exception:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            raise
        if not changed:
            return "unchanged", notes
        family_doc.LoadFamily(doc, load_options)
        return "updated", notes
    finally:
        family_doc.Close(False)


# =============================================================================
# Project step
# =============================================================================
def yes_no_value(element, names):
    """True / False from the first Yes/No parameter found, else None."""
    for name in names:
        parameter = element.LookupParameter(name)
        if parameter is not None and parameter.HasValue and \
                parameter.StorageType == DB.StorageType.Integer:
            return parameter.AsInteger() == 1
    return None


def name_says_emergency(symbol):
    text = "{} {}".format(symbol.Family.Name,
                          DB.Element.Name.GetValue(symbol)).lower()
    return any(k in text for k in EMERGENCY_NAME_KEYWORDS)


def is_emergency(instance, load_on_type):
    """Emergency Luminaire Yes/No on the instance first (unless the load
    parameter is a type parameter, which can only follow the type), then on
    the type; with no such parameter, the family / type name decides."""
    if not load_on_type:
        value = yes_no_value(instance, EMERGENCY_PARAM_NAMES)
        if value is not None:
            return value
    value = yes_no_value(instance.Symbol, EMERGENCY_PARAM_NAMES)
    if value is not None:
        return value
    return name_says_emergency(instance.Symbol)


def fill_project_values(families, guid, classification_id, only_empty,
                        emergency_id=None):
    family_ids = set(element_id_value(f.Id) for f in families)
    instances = [
        i for i in DB.FilteredElementCollector(doc)
        .OfClass(DB.FamilyInstance)
        if element_id_value(i.Symbol.Family.Id) in family_ids
    ]
    counts = {"set": 0, "set emergency": 0, "kept": 0, "missing": 0,
              "read only": 0}
    done_types = set()

    transaction = DB.Transaction(doc, "Fill load classification")
    transaction.Start()
    try:
        for instance in instances:
            owner = instance
            parameter = instance.get_Parameter(guid)
            if parameter is None:
                owner = instance.Symbol
                parameter = owner.get_Parameter(guid)
            if parameter is None:
                counts["missing"] += 1
                continue
            if owner is not instance:
                key = element_id_value(owner.Id)
                if key in done_types:
                    continue
                done_types.add(key)
            if parameter.IsReadOnly or \
                    parameter.StorageType != DB.StorageType.ElementId:
                counts["read only"] += 1
                continue
            emergency = emergency_id is not None and \
                is_emergency(instance, owner is not instance)
            wanted = emergency_id if emergency else classification_id
            current = parameter.AsElementId()
            if only_empty and current != DB.ElementId.InvalidElementId:
                counts["kept"] += 1
                continue
            if current == wanted:
                counts["kept"] += 1
                continue
            parameter.Set(wanted)
            counts["set emergency" if emergency else "set"] += 1
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    return len(instances), counts


# =============================================================================
# Main
# =============================================================================
if doc.IsFamilyDocument:
    forms.alert("Run this tool in a project, not in the Family Editor.",
                title=TITLE, exitscript=True)

all_families = [
    f for f in DB.FilteredElementCollector(doc).OfClass(DB.Family)
    if f.FamilyCategory is not None and f.IsEditable and not f.IsInPlace
]
by_category = {}
for f in all_families:
    by_category.setdefault(element_id_value(f.FamilyCategory.Id), []).append(f)


class CategoryItem(forms.TemplateListItem):
    @property
    def name(self):
        cat_id, label, count = self.item
        return "{}  ({} famil{})".format(label, count,
                                         "y" if count == 1 else "ies")


category_items = []
for bic in CANDIDATE_CATEGORIES:
    fams = by_category.get(int(bic), [])
    if fams:
        category_items.append(CategoryItem(
            (int(bic), fams[0].FamilyCategory.Name, len(fams)),
            checked=(bic == DEFAULT_CATEGORY)))
if not category_items:
    forms.alert("No editable lighting / emergency families are loaded.",
                title=TITLE, exitscript=True)

chosen_categories = forms.SelectFromList.show(
    category_items,
    title="Categories to process (tick the one(s) your emergency "
          "fittings use)",
    multiselect=True, button_name="Next", width=550, height=400,
)
if not chosen_categories:
    script.exit()

families = sorted(
    [f for cat_id, _, _ in chosen_categories for f in by_category[cat_id]],
    key=lambda f: (f.FamilyCategory.Name, f.Name.lower()),
)


class FamilyListItem(forms.TemplateListItem):
    @property
    def name(self):
        mark = "  [EM]" if any(k in self.item.Name.lower()
                               for k in EMERGENCY_NAME_KEYWORDS) else ""
        return "{}  -  {}{}".format(self.item.FamilyCategory.Name,
                                    self.item.Name, mark)


selected = forms.SelectFromList.show(
    [FamilyListItem(f, checked=True) for f in families],
    title="Families to update ({})  -  [EM] = emergency by name".format(
        len(families)),
    multiselect=True, button_name="Next", width=700, height=650,
)
if not selected:
    script.exit()

param_name = forms.ask_for_string(
    default=DEFAULT_PARAM_NAME,
    prompt="Shared parameter name (data type Load Classification):",
    title=TITLE,
)
if not param_name or not param_name.strip():
    script.exit()
param_name = param_name.strip()

classifications = sorted(
    DB.FilteredElementCollector(doc).OfClass(ElectricalLoadClassification),
    key=lambda c: (0 if "light" in c.Name.lower() else 1, c.Name.lower()),
)
classification = None
only_empty = True
if classifications:
    classification = forms.SelectFromList.show(
        [ClassificationItem(c) for c in classifications],
        title="Load classification to write into the project fixtures",
        multiselect=False, button_name="Next", width=500, height=500,
    )
if classification is None:
    if not forms.alert(
            "No load classification chosen - the families will be updated "
            "but no project values will be filled.\n\nContinue?",
            title=TITLE, yes=True, no=True):
        script.exit()
else:
    mode = forms.alert(
        "Write '{}' into which fixtures?".format(classification.Name),
        title=TITLE,
        options=["Only fixtures with an empty value",
                 "All fixtures (overwrite)", "Cancel"],
    )
    if mode not in ("Only fixtures with an empty value",
                    "All fixtures (overwrite)"):
        script.exit()
    only_empty = mode.startswith("Only")

# Emergency luminaires: own classification, existing or new.
emergency_classification = None     # ElectricalLoadClassification
emergency_new_name = None           # created after the confirmation
if classification is not None:
    emergency_choice = forms.alert(
        "EMERGENCY fixtures - '{}' ticked (instance or type), or, where "
        "that parameter is missing, a family / type name containing {} - "
        "which load classification?".format(
            " / ".join(EMERGENCY_PARAM_NAMES),
            ", ".join("'{}'".format(k) for k in EMERGENCY_NAME_KEYWORDS)),
        title=TITLE,
        options=["Same as the others ('{}')".format(classification.Name),
                 "Pick an existing classification",
                 "Create a new classification"],
    )
    if not emergency_choice:
        script.exit()
    if emergency_choice.startswith("Pick"):
        emergency_classification = forms.SelectFromList.show(
            [ClassificationItem(c) for c in sorted(
                classifications,
                key=lambda c: (0 if "emerg" in c.Name.lower() else 1,
                               c.Name.lower()))],
            title="Load classification for EMERGENCY luminaires",
            multiselect=False, button_name="Next", width=500, height=500,
        )
        if emergency_classification is None:
            script.exit()
    elif emergency_choice.startswith("Create"):
        emergency_new_name = forms.ask_for_string(
            default=DEFAULT_EMERGENCY_CLASSIFICATION,
            prompt="Name of the new load classification for emergency "
                   "luminaires:",
            title=TITLE,
        )
        if not emergency_new_name or not emergency_new_name.strip():
            script.exit()
        emergency_new_name = emergency_new_name.strip()
        for c in classifications:     # already there - just use it
            if c.Name.lower() == emergency_new_name.lower():
                emergency_classification = c
                emergency_new_name = None
                break

if emergency_classification is not None:
    emergency_text = "'{}'".format(emergency_classification.Name)
elif emergency_new_name:
    emergency_text = "'{}' (new)".format(emergency_new_name)
else:
    emergency_text = "same as the others"

definition_file = open_shared_parameter_file()
definition, created = get_or_create_definition(definition_file, param_name)

if not forms.alert(
        "{} famil{} will be opened, updated and reloaded.\n\n"
        "Shared parameter: {}{}\nFile: {}\n\n"
        "Project values: {}\nEmergency luminaires: {}\n\n"
        "Save or sync the project first. Continue?".format(
            len(selected), "y" if len(selected) == 1 else "ies",
            param_name, " (new)" if created else "",
            app.SharedParametersFilename,
            "not filled" if classification is None else "'{}' -> {}".format(
                classification.Name,
                "empty values only" if only_empty else "all fixtures"),
            emergency_text if classification is not None else "-"),
        title=TITLE, yes=True, no=True):
    script.exit()

load_options = FamilyLoadOptions()
results = []
with forms.ProgressBar(title="Updating families ({value} of {max_value})",
                       cancellable=True) as progress:
    for index, family in enumerate(selected):
        if progress.cancelled:
            results.append((family.Name, "cancelled", []))
            continue
        try:
            status, notes = process_family(family, definition, load_options)
        except Exception as error:
            status, notes = "FAILED", [str(error)]
        results.append((family.Name, status, notes))
        progress.update_progress(index + 1, len(selected))

output.print_md("## {}".format(TITLE))
output.print_md("Shared parameter **{}**  `{}`".format(
    param_name, definition.GUID))
output.print_table(
    table_data=[[n, s, "; ".join(notes)] for n, s, notes in results],
    columns=["Family", "Result", "Details"],
)

if classification is not None:
    # Fill every selected family that now carries the parameter.
    ok_names = set(n for n, s, _ in results if s in ("updated", "unchanged"))
    ok_families = [f for f in selected if f.Name in ok_names]
    try:
        if emergency_new_name:
            create = DB.Transaction(doc, "Create load classification")
            create.Start()
            try:
                emergency_classification = ElectricalLoadClassification \
                    .Create(doc, emergency_new_name)
                create.Commit()
            except Exception:
                if create.GetStatus() == DB.TransactionStatus.Started:
                    create.RollBack()
                raise
            output.print_md("Created load classification **{}**.".format(
                emergency_new_name))
        emergency_id = None
        if emergency_classification is not None:
            emergency_id = emergency_classification.Id
        total, counts = fill_project_values(
            ok_families, definition.GUID, classification.Id, only_empty,
            emergency_id)
        output.print_md(
            "### Project fixtures\n"
            "{} fixture(s) checked - **{}** set to '{}', **{}** emergency "
            "set to '{}', {} kept, {} without the parameter, "
            "{} read-only / formula driven."
            .format(total, counts["set"], classification.Name,
                    counts["set emergency"],
                    emergency_classification.Name
                    if emergency_classification is not None else "-",
                    counts["kept"], counts["missing"], counts["read only"]))
    except Exception as error:
        output.print_md("### Project fixtures\n**FAILED:** {}".format(error))

failed = [r for r in results if r[1] == "FAILED"]
forms.alert(
    "Done.\n{} famil(ies) updated, {} unchanged, {} failed.\n"
    "See the output window for details.".format(
        sum(1 for r in results if r[1] == "updated"),
        sum(1 for r in results if r[1] == "unchanged"),
        len(failed)),
    title=TITLE, warn_icon=bool(failed))
