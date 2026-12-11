# -*- coding: utf-8 -*-
__title__ = "Lighting Load\nClassification"
__doc__ = (
    "One click: every lighting fixture family gets the shared parameter "
    "JAC_EL_Load Classification = EL_Lighting, its electrical connector's "
    "Load Classification is linked to it, the family is reloaded, every "
    "placed fixture is filled and the result is verified fixture by fixture."
)

# =============================================================================
# LIGHTING FIXTURE LOAD CLASSIFICATION  -  one click
# -----------------------------------------------------------------------------
# Result, for EVERY lighting fixture (as in the Family Types / connector /
# Properties screenshots):
#   Family Types      JAC_EL_Load Classification (default) = EL_Lighting
#   Connector         Load Classification  -> linked to that parameter
#   Project fixture   JAC_EL_Load Classification            = EL_Lighting
#                     Electrical - Loads > Load Classification = EL_Lighting
#
# Why this is the most reliable way - the value is put in THREE places:
#   1. FAMILY DEFAULT: set in the family for every type. Fixtures placed
#      LATER (and families loaded into other projects) are right
#      automatically.
#   2. CONNECTOR LINK: the connector's Load Classification follows the
#      parameter, so panel schedules / circuits / demand factors use it.
#   3. PROJECT VALUES: every fixture already placed is written, because an
#      instance value already stored in the project is NOT replaced by a
#      family reload.
#   4. VERIFY: every fixture is read back - parameter AND connector - and
#      anything that is not right is listed with a clickable id.
#
# Steps per family (opened in the background, never shown):
#   - shared parameter present (same GUID)  -> used as is;
#   - otherwise the shared parameter is ADDED (instance). An old
#     "JAC_EL_Load Classsification" (any spelling) is NOT converted: a new
#     parameter takes the family value on every placed fixture, a converted
#     one would keep empty stored values (read-only on nested fixtures)
#     and Revit would refuse the reload. Its links move to the shared
#     parameter and it is removed;
#   - the value is set for EVERY family type FIRST, then every power
#     connector's Load Classification is associated to it (Revit refuses a
#     connector linked to an empty parameter: "The load classification
#     parameter cannot be empty");
#   - the family is reloaded. Before that, empty values of the old
#     parameter on placed fixtures are filled, for the same reason.
#   - leftover family parameters with the same name in another spelling
#     are removed (their links move to the shared parameter);
#   - a PROJECT parameter with the same name (any spelling) shows as a
#     duplicate on every fixture: after confirmation its schedule columns
#     are switched to the shared parameter and it is deleted;
#   - FIX BY PANEL: pick the DB(s) - e.g. the open panel schedule - and
#     ONE classification. Every load on their circuits (ANY category, e.g.
#     exit signs modelled as Electrical Fixtures) and every spare / space
#     with its own load gets it; only fixtures on those panels are written.
#     Each circuit is then read back and anything still different listed.
#   - if the direct reload fails or does not bring the parameter in, the
#     family is saved to %TEMP% and loaded from that file; the placed
#     fixtures are checked after each reload;
#   - workshared model: a family / type / fixture BORROWED by another user
#     makes Revit keep the old family silently - the owner is named;
#   - Revit errors never block: the family is skipped and the error text is
#     shown in the report.
#
# Settings: edit the SETTINGS block below. Run = one confirmation. The
# "Change settings..." button picks other categories / families /
# classifications for this run only.
#
# MODIFIES THE MODEL - each family reload is its own undo step (Revit cannot
# load families inside one transaction). Save / sync the project first.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import re

import clr

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    ElectricalLoadClassification, PanelScheduleView
)
from pyrevit import forms, revit, script

doc = revit.doc
app = doc.Application
output = script.get_output()

# ----------------------------------------------------------------- SETTINGS
PARAM_NAME = "JAC_EL_Load Classification"
LOAD_CLASSIFICATION = "EL_Lighting"
# Emergency fittings: None = same as LOAD_CLASSIFICATION (all lights the
# same). Put a name, e.g. "EL_Emergency Lighting", to give them their own.
EMERGENCY_LOAD_CLASSIFICATION = None
CATEGORIES = [DB.BuiltInCategory.OST_LightingFixtures]
# Extra categories offered under "Change settings..." (emergency lights /
# exit signs are sometimes modelled in these).
OPTIONAL_CATEGORIES = [
    DB.BuiltInCategory.OST_LightingDevices,
    DB.BuiltInCategory.OST_ElectricalFixtures,
    DB.BuiltInCategory.OST_FireAlarmDevices,
    DB.BuiltInCategory.OST_SecurityDevices,
]
# Yes/No parameter(s) marking an emergency fitting; if a family has none,
# its family / type name is checked for these words (case ignored).
EMERGENCY_PARAM_NAMES = ["Emergency Luminaire"]
EMERGENCY_NAME_KEYWORDS = ["emergency", "emex", "exit", "escape"]
SHARED_GROUP_NAME = "Electrical"
NEW_PARAM_IS_INSTANCE = True
# --------------------------------------------------------------------------

TITLE = "Lighting Fixture Load Classification"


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


def name_has_emergency_word(text):
    text = (text or "").lower()
    return any(k in text for k in EMERGENCY_NAME_KEYWORDS)


def find_classification(document, name):
    for c in DB.FilteredElementCollector(document) \
            .OfClass(ElectricalLoadClassification):
        if c.Name.lower() == name.lower():
            return c
    return None


class FamilyLoadOptions(DB.IFamilyLoadOptions):
    """Reload over the project copy, KEEPING the project's existing parameter
    values (e.g. type values edited in the project). The new parameter gets
    the family default; stored values are written by the project step."""

    called = False      # set when Revit asks - proves the reload reached
                        # the project's existing family

    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        FamilyLoadOptions.called = True
        try:
            overwriteParameterValues.Value = False
        except Exception:
            pass
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source,
                            overwriteParameterValues):
        FamilyLoadOptions.called = True
        try:
            source.Value = DB.FamilySource.Project
            overwriteParameterValues.Value = False
        except Exception:
            pass
        return True


class NamedItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item.Name


class CategoryItem(forms.TemplateListItem):
    @property
    def name(self):
        return "{}  ({} families)".format(self.item[1], len(self.item[2]))


class FamilyListItem(forms.TemplateListItem):
    @property
    def name(self):
        mark = "  [EM]" if name_has_emergency_word(self.item.Name) else ""
        return "{}  -  {}{}".format(self.item.FamilyCategory.Name,
                                    self.item.Name, mark)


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
    """Return (shared FamilyParameter, changed, pending_links).

    The shared parameter is ADDED as a NEW parameter - the old one
    ('JAC_EL_Load Classsification', any spelling) is NOT converted.
    A new parameter takes the family's value on every placed fixture,
    whereas a converted one keeps the fixtures' stored values - and empty
    stored values (often read-only on nested fixtures) make Revit refuse
    the reload: 'The load classification parameter cannot be empty'.
    The old parameter's links are moved and the old one removed later,
    once the new one has a value (remove_duplicate_family_parameters)."""
    manager = family_doc.FamilyManager
    existing = find_shared_parameter(manager, definition.GUID)
    if existing is not None:
        notes.append("shared parameter already present")
        return existing, False, []

    pending_links = []
    key = normalise_name(definition.Name)
    for old in list(manager.Parameters):
        if old.Definition.BuiltInParameter != DB.BuiltInParameter.INVALID \
                or old.Definition.Name != definition.Name:
            continue
        # Exact same name blocks AddParameter - free the name.
        if not old.IsShared:
            # trailing '_' keeps the normalised name, so it is still
            # found and removed as a duplicate later
            manager.RenameParameter(old, old.Definition.Name + "_")
        else:
            pending_links.extend(list(old.AssociatedParameters))
            manager.RemoveParameter(old)
            notes.append("old shared '{}' (other GUID) removed".format(
                definition.Name))
    if any(normalise_name(p.Definition.Name) == key
           for p in manager.Parameters):
        notes.append("old parameter found - replaced by the shared one")

    new = manager.AddParameter(definition, electrical_group(),
                               NEW_PARAM_IS_INSTANCE)
    notes.append("added shared parameter ({})".format(
        "instance" if NEW_PARAM_IS_INSTANCE else "type"))
    return new, True, pending_links


def remove_duplicate_family_parameters(family_doc, family_parameter, notes):
    """Remove other family parameters with the same name in any spelling
    (e.g. 'JAC_EL_Load Classsification') once the shared one exists.
    Returns True if anything was removed."""
    manager = family_doc.FamilyManager
    key = normalise_name(family_parameter.Definition.Name)
    removed = False
    for other in list(manager.Parameters):
        if other.Id == family_parameter.Id or \
                other.Definition.BuiltInParameter != \
                DB.BuiltInParameter.INVALID or \
                normalise_name(other.Definition.Name) != key:
            continue
        name = other.Definition.Name
        # Anything linked to the duplicate moves to the shared parameter.
        for element_parameter in list(other.AssociatedParameters):
            try:
                manager.AssociateElementParameterToFamilyParameter(
                    element_parameter, family_parameter)
            except Exception:
                pass
        try:
            manager.RemoveParameter(other)
            notes.append("duplicate '{}' removed".format(name))
            removed = True
        except Exception as error:
            notes.append("duplicate '{}' could NOT be removed ({})".format(
                name, error))
    return removed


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


def family_is_emergency(family_doc, family_name):
    """Emergency Luminaire Yes/No of the family's current type, else name."""
    manager = family_doc.FamilyManager
    current = manager.CurrentType
    for name in EMERGENCY_PARAM_NAMES:
        parameter = manager.get_Parameter(name)
        if parameter is not None and current is not None and \
                parameter.StorageType == DB.StorageType.Integer:
            value = current.AsInteger(parameter)
            if value is not None:
                return value == 1
    return name_has_emergency_word(family_name)


class CollectFailures(DB.IFailuresPreprocessor):
    """Transaction failure handler: warnings are deleted, an error rolls the
    transaction back and is reported - no blocking Revit dialog."""

    def __init__(self):
        self.errors = []

    def PreprocessFailures(self, accessor):
        has_error = False
        for message in accessor.GetFailureMessages():
            if message.GetSeverity() == DB.FailureSeverity.Warning:
                accessor.DeleteWarning(message)
            else:
                has_error = True
                self.errors.append(message.GetDescriptionText())
        if has_error:
            return DB.FailureProcessingResult.ProceedWithRollBack
        return DB.FailureProcessingResult.Continue


def start_quiet_transaction(document, name):
    """Transaction whose failures are collected instead of shown."""
    transaction = DB.Transaction(document, name)
    collector = CollectFailures()
    options = transaction.GetFailureHandlingOptions()
    options.SetFailuresPreprocessor(collector)
    options.SetClearAfterRollback(True)
    transaction.SetFailureHandlingOptions(options)
    transaction.Start()
    return transaction, collector


def commit_quiet(transaction, collector):
    """Commit; raise with Revit's own error text if it was rolled back."""
    status = transaction.Commit()
    if status != DB.TransactionStatus.Committed:
        raise Exception("; ".join(collector.errors) or
                        "Revit rolled the change back")


class LoadFailureCatcher(object):
    """While loading a family into the project, warnings are deleted and
    errors roll the load back and are reported instead of shown."""

    def __init__(self):
        self.errors = []

    def handle(self, sender, args):
        try:
            accessor = args.GetFailuresAccessor()
            if accessor.GetDocument().IsFamilyDocument:
                return
            has_error = False
            for message in accessor.GetFailureMessages():
                if message.GetSeverity() == DB.FailureSeverity.Warning:
                    accessor.DeleteWarning(message)
                else:
                    has_error = True
                    self.errors.append(message.GetDescriptionText())
            if has_error:
                args.SetProcessingResult(
                    DB.FailureProcessingResult.ProceedWithRollBack)
        except Exception:
            pass


def set_family_default(family_doc, family_parameter, classification_name,
                       notes, only_empty=False):
    """Write the classification into the parameter for EVERY family type
    (only_empty: only types without a value - used by 'Fix by panel', where
    the same family may also feed other panels).
    Returns (ok, changed). ok = every type now has a valid value, so the
    connector may be linked (Revit refuses an empty linked value)."""
    manager = family_doc.FamilyManager
    if family_parameter.Formula:
        notes.append("value driven by formula '{}' - left as is".format(
            family_parameter.Formula))
        return True, False
    target = find_classification(family_doc, classification_name)
    changed = False
    if target is None:
        try:
            target = ElectricalLoadClassification.Create(
                family_doc, classification_name)
            changed = True
        except Exception as error:
            notes.append("could not create '{}' in family ({})".format(
                classification_name, error))
            return False, False
    if manager.Types.Size == 0:
        manager.NewType(family_doc.Title.replace(".rfa", ""))
        notes.append("family had no type - one was created")
        changed = True
    original = manager.CurrentType
    count = 0
    for family_type in list(manager.Types):
        current_value = family_type.AsElementId(family_parameter)
        if current_value == target.Id:
            continue
        if only_empty and current_value is not None and \
                current_value != DB.ElementId.InvalidElementId:
            continue
        manager.CurrentType = family_type
        manager.Set(family_parameter, target.Id)
        count += 1
    if original is not None:
        manager.CurrentType = original
    if count:
        notes.append("default '{}' set on {} type(s)".format(
            classification_name, count))
    return True, changed or bool(count)


def process_family(family, definition, normal_name, emergency_name,
                   load_options, only_empty_defaults=False):
    """Open, update and reload one family.
    Returns (status, notes, family id AFTER the reload) - Revit can replace
    the Family element by a new one with a NEW id when it is reloaded."""
    notes = []
    family_id = family.Id
    family_category = family.FamilyCategory.Id if family.FamilyCategory \
        else None
    family_name = family.Name
    family_doc = doc.EditFamily(family)
    try:
        transaction, collector = start_quiet_transaction(
            family_doc, "Load classification")
        try:
            family_parameter, changed, pending_links = \
                prepare_family_parameter(family_doc, definition, notes)
            wanted = normal_name
            if emergency_name and family_is_emergency(family_doc,
                                                      family.Name):
                wanted = emergency_name
                notes.append("emergency fitting")
            # 1st the VALUE on every type, 2nd the connector link -
            # a connector may never be linked to an empty parameter.
            ok, value_changed = set_family_default(
                family_doc, family_parameter, wanted, notes,
                only_empty_defaults)
            changed = changed or value_changed
            if ok:
                # links of the old parameter -> new one, old one removed
                for element_parameter in pending_links:
                    try:
                        family_doc.FamilyManager \
                            .AssociateElementParameterToFamilyParameter(
                                element_parameter, family_parameter)
                    except Exception:
                        pass
                if remove_duplicate_family_parameters(
                        family_doc, family_parameter, notes):
                    changed = True
                if associate_connectors(family_doc, family_parameter, notes):
                    changed = True
            else:
                notes.append("connector NOT linked (value could not be set)")
            if changed:
                commit_quiet(transaction, collector)
            else:
                transaction.RollBack()
        except Exception:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            raise
        if not changed:
            return "already OK", notes, family_id
        error_text, new_id = reload_family(family_doc, load_options)
        family_id = current_family_id(new_id, family_id, family_name,
                                      family_category)
        if error_text is None and not project_has_parameter(
                family_id, definition.GUID):
            error_text = "reload did not bring the parameter in"
        if error_text is not None:
            # 2nd way: save the family to a temp .rfa and load that file
            notes.append("direct reload failed ({}) - loading from "
                         "file".format(error_text))
            file_error, new_id = reload_family_from_file(family_doc,
                                                         load_options)
            family_id = current_family_id(new_id, family_id, family_name,
                                          family_category)
            if file_error is not None:
                raise Exception("not reloaded - " + file_error)
            if not project_has_parameter(family_id, definition.GUID):
                raise Exception("reloaded, but the placed fixtures still "
                                "have no parameter - " +
                                same_name_report(family_id, definition.GUID))
        return "updated", notes, family_id
    finally:
        family_doc.Close(False)


def current_family_id(new_id, old_id, name, category_id):
    """The family's id after a reload: the id Revit returned, else the old
    one if still valid, else the family with the same name and category."""
    if new_id is not None and doc.GetElement(new_id) is not None:
        return new_id
    if doc.GetElement(old_id) is not None:
        return old_id
    for family in DB.FilteredElementCollector(doc).OfClass(DB.Family):
        if family.Name == name and (
                category_id is None or (family.FamilyCategory is not None
                                        and family.FamilyCategory.Id ==
                                        category_id)):
            return family.Id
    return old_id


def reload_family(family_doc, load_options):
    """Load the open family into the project.
    Returns (None or error text, id of the loaded family or None)."""
    FamilyLoadOptions.called = False
    catcher = LoadFailureCatcher()
    handler = catcher.handle       # one reference: added and removed
    app.FailuresProcessing += handler
    try:
        loaded = family_doc.LoadFamily(doc, load_options)
    except Exception as error:
        return str(error), None
    finally:
        app.FailuresProcessing -= handler
    if catcher.errors:
        return "; ".join(catcher.errors), None
    if loaded is None:
        return "Revit did not load it", None
    return None, loaded.Id


def reload_family_from_file(family_doc, load_options):
    """Save the family to %TEMP% and load the file in a project
    transaction (Revit's errors are collected).
    Returns (None or error text, id of the loaded family or None)."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(),
                        re.sub(r'[\\/:*?"<>|]', "_", family_doc.Title)
                        .replace(".rfa", "") + ".rfa")
    options = DB.SaveAsOptions()
    options.OverwriteExistingFile = True
    try:
        family_doc.SaveAs(path, options)
    except Exception as error:
        return "could not save temp file: {}".format(error), None
    FamilyLoadOptions.called = False
    loaded = clr.Reference[DB.Family]()
    transaction, collector = start_quiet_transaction(doc, "Reload family")
    try:
        if not doc.LoadFamily(path, load_options, loaded):
            transaction.RollBack()
            return "Revit refused to load the file", None
        commit_quiet(transaction, collector)
    except Exception as error:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        return str(error), None
    finally:
        try:
            os.remove(path)
        except Exception:
            pass
    try:
        return None, loaded.Value.Id
    except Exception:
        return None, None


def project_has_parameter(family_id, guid):
    """True if a placed fixture (or a type) of the family has the shared
    parameter after the reload - or nothing is placed to check."""
    if doc.GetElement(family_id) is None:
        return False
    key = element_id_value(family_id)
    instance = None
    for i in DB.FilteredElementCollector(doc).OfClass(DB.FamilyInstance):
        if i.Symbol is not None and \
                element_id_value(i.Symbol.Family.Id) == key:
            instance = i
            break
    if instance is None:
        return True
    return instance.get_Parameter(guid) is not None or \
        instance.Symbol.get_Parameter(guid) is not None


# =============================================================================
# Project step + verification
# =============================================================================
def yes_no_value(element, names):
    for name in names:
        parameter = element.LookupParameter(name)
        if parameter is not None and parameter.HasValue and \
                parameter.StorageType == DB.StorageType.Integer:
            return parameter.AsInteger() == 1
    return None


def instance_is_emergency(instance):
    value = yes_no_value(instance, EMERGENCY_PARAM_NAMES)
    if value is None:
        value = yes_no_value(instance.Symbol, EMERGENCY_PARAM_NAMES)
    if value is None:
        value = name_has_emergency_word("{} {}".format(
            instance.Symbol.Family.Name,
            DB.Element.Name.GetValue(instance.Symbol)))
    return value


def placed_instances(family_ids):
    """Placed fixtures of the families, read FRESH from the model.
    By ElementId - not by name (two families in different categories can
    share a name) and not by Family object (it becomes invalid after the
    family is reloaded: 'The referenced object is not valid')."""
    keys = set(element_id_value(i) for i in family_ids)
    return [i for i in DB.FilteredElementCollector(doc)
            .OfClass(DB.FamilyInstance)
            if i.Symbol is not None
            and element_id_value(i.Symbol.Family.Id) in keys]


def family_label(family):
    category = family.FamilyCategory.Name if family.FamilyCategory else "?"
    return "{}  [{}, id {}]".format(family.Name, category,
                                    element_id_value(family.Id))


def owner_of(element_id):
    try:
        return DB.WorksharingUtils.GetWorksharingTooltipInfo(
            doc, element_id).Owner or "?"
    except Exception:
        return "?"


def borrowed_report(family_id, with_instances=True):
    """Workshared model: family / types / fixtures borrowed by OTHER users.
    Revit then keeps the old family without an error. None = all free."""
    if not doc.IsWorkshared:
        return None
    family = doc.GetElement(family_id)
    if family is None:
        return None
    ids = [family.Id] + list(family.GetFamilySymbolIds())
    if with_instances:
        key = element_id_value(family_id)
        ids += [i.Id for i in DB.FilteredElementCollector(doc)
                .OfClass(DB.FamilyInstance)
                if i.Symbol is not None
                and element_id_value(i.Symbol.Family.Id) == key]
    owners = {}
    for element_id in ids:
        try:
            status = DB.WorksharingUtils.GetCheckoutStatus(doc, element_id)
        except Exception:
            continue
        if status == DB.CheckoutStatus.OwnedByOtherUser:
            owner = owner_of(element_id)
            owners[owner] = owners.get(owner, 0) + 1
    if not owners:
        return None
    return "BORROWED by another user: " + ", ".join(
        "{} ({} element(s))".format(o, n) for o, n in sorted(owners.items())
    ) + " - ask them to Synchronize with 'Relinquish all', then run again"


def project_family_has_parameter(family_id, guid):
    """Open the PROJECT's copy of the family and look for the parameter:
    tells whether the family definition or only the fixtures are stuck."""
    family = doc.GetElement(family_id)
    if family is None:
        return None
    try:
        family_doc = doc.EditFamily(family)
    except Exception:
        return None
    try:
        return find_shared_parameter(family_doc.FamilyManager, guid) \
            is not None
    finally:
        family_doc.Close(False)


def same_name_report(family_id, guid=None):
    """Explain a reload that did not reach the placed fixtures."""
    family = doc.GetElement(family_id)
    if family is None:
        return "the family element was replaced on reload and its new " \
               "id could not be found"
    facts = []
    twins = [f for f in DB.FilteredElementCollector(doc).OfClass(DB.Family)
             if f.Name == family.Name and f.Id != family.Id]
    if twins:
        facts.append("another family with the SAME NAME exists: " +
                     ", ".join(family_label(f) for f in twins))
    borrowed = borrowed_report(family_id)
    if borrowed:
        facts.append(borrowed)
    facts.append("Revit {} asked to overwrite the project family".format(
        "WAS" if FamilyLoadOptions.called else "was NOT"))
    if guid is not None:
        has = project_family_has_parameter(family_id, guid)
        if has is True:
            facts.append("the project's family HAS the parameter - only the "
                         "placed fixtures are stuck")
        elif has is False:
            facts.append("the project's family still has NO parameter - "
                         "Revit did not take the new version")
    return "; ".join(facts)


def load_parameter(instance, guid):
    """(parameter, owner) - instance parameter, else type parameter."""
    parameter = instance.get_Parameter(guid)
    if parameter is not None:
        return parameter, instance
    return instance.Symbol.get_Parameter(guid), instance.Symbol


def expected_classification(instance, normal, emergency):
    if emergency is not None and instance_is_emergency(instance):
        return emergency
    return normal


def prefill_old_values(instances, param_key, normal, emergency):
    """BEFORE the families are reloaded: fill every EMPTY Load
    Classification parameter whose name matches (any spelling, e.g.
    'JAC_EL_Load Classsification') on placed fixtures and their types.
    Once that parameter drives the connector, Revit refuses empty values
    ('The load classification parameter cannot be empty')."""
    count = 0
    done = set()
    transaction, collector = start_quiet_transaction(
        doc, "Fill empty load classification")
    try:
        for instance in instances:
            wanted = expected_classification(instance, normal, emergency)
            for owner in (instance, instance.Symbol):
                key = element_id_value(owner.Id)
                if key in done:
                    continue
                if owner is not instance:
                    done.add(key)
                for parameter in owner.Parameters:
                    definition = parameter.Definition
                    if definition is None or \
                            normalise_name(definition.Name) != param_key or \
                            not is_load_classification(definition) or \
                            parameter.IsReadOnly:
                        continue
                    if parameter.AsElementId() == \
                            DB.ElementId.InvalidElementId:
                        parameter.Set(wanted.Id)
                        count += 1
        commit_quiet(transaction, collector)
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    return count


def duplicate_project_parameters(guid, param_key):
    """Project parameters (Manage > Project Parameters) whose name matches
    the shared parameter in any spelling but which are NOT it - they show
    as a 2nd 'JAC_EL_Load Classsification' on every fixture."""
    found = []
    iterator = doc.ParameterBindings.ForwardIterator()
    iterator.Reset()
    while iterator.MoveNext():
        definition = iterator.Key
        if definition is None or \
                normalise_name(definition.Name) != param_key:
            continue
        element = doc.GetElement(definition.Id)
        if isinstance(element, DB.SharedParameterElement) and \
                element.GuidValue == guid:
            continue          # that IS the shared parameter
        found.append((element, definition))
    return found


def switch_schedule_fields(old_id, new_id, notes):
    """Every schedule column using the old parameter is replaced by the
    shared parameter at the same position, same heading; its sorting /
    grouping / filters are moved over."""
    for schedule in DB.FilteredElementCollector(doc) \
            .OfClass(DB.ViewSchedule):
        try:
            definition = schedule.Definition
        except Exception:
            continue
        old_fields = [definition.GetField(i)
                      for i in range(definition.GetFieldCount())
                      if definition.GetField(i).ParameterId == old_id]
        for old in old_fields:
            try:
                index = definition.GetFieldOrder().IndexOf(old.FieldId)
                new = definition.InsertField(old.FieldType, new_id, index)
                new.ColumnHeading = old.ColumnHeading
                new.IsHidden = old.IsHidden
                sort_fields = list(definition.GetSortGroupFields())
                for sort_field in sort_fields:
                    if sort_field.FieldId == old.FieldId:
                        sort_field.FieldId = new.FieldId
                definition.SetSortGroupFields(sort_fields)
                try:
                    filters = list(definition.GetFilters())
                    for schedule_filter in filters:
                        if schedule_filter.FieldId == old.FieldId:
                            schedule_filter.FieldId = new.FieldId
                    definition.SetFilters(filters)
                except Exception:
                    notes.append("schedule '{}': re-check its filter on "
                                 "that column".format(schedule.Name))
                definition.RemoveField(old.FieldId)
                notes.append("schedule '{}': column switched".format(
                    schedule.Name))
            except Exception as error:
                notes.append("schedule '{}': column NOT switched ({}) - "
                             "add '{}' by hand".format(
                                 schedule.Name, error, PARAM_NAME))


def remove_duplicate_project_parameters(duplicates, guid):
    """Switch schedules to the shared parameter, then delete the duplicate
    project parameter(s). Returns notes."""
    notes = []
    shared = DB.SharedParameterElement.Lookup(doc, guid)
    if shared is None:
        return ["shared parameter not found in the project - nothing "
                "removed"]
    filters_using = []
    for element, definition in duplicates:
        for view_filter in DB.FilteredElementCollector(doc) \
                .OfClass(DB.ParameterFilterElement):
            try:
                used = [element_id_value(i) for i in
                        view_filter.GetElementFilterParameters()]
                if element_id_value(definition.Id) in used:
                    filters_using.append(view_filter.Name)
            except Exception:
                pass
    transaction, collector = start_quiet_transaction(
        doc, "Remove duplicate load classification")
    try:
        for element, definition in duplicates:
            switch_schedule_fields(definition.Id, shared.Id, notes)
            name = definition.Name
            doc.Delete(definition.Id)
            notes.append("project parameter '{}' deleted".format(name))
        commit_quiet(transaction, collector)
    except Exception as error:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        return ["NOT removed: {}".format(error)]
    for name in sorted(set(filters_using)):
        notes.append("view filter '{}' used the old parameter - edit its "
                     "rule to '{}'".format(name, PARAM_NAME))
    return notes


def fill_project_values(instances, guid, normal, emergency):
    counts = {"set": 0, "already": 0, "missing": 0, "locked": 0}
    done = set()
    transaction, collector = start_quiet_transaction(
        doc, "Fill load classification")
    try:
        for instance in instances:
            parameter, owner = load_parameter(instance, guid)
            if parameter is None:
                counts["missing"] += 1
                continue
            key = element_id_value(owner.Id)
            if key in done:
                continue
            done.add(key)
            wanted = expected_classification(instance, normal, emergency)
            if parameter.AsElementId() == wanted.Id:
                counts["already"] += 1
                continue
            if parameter.IsReadOnly:
                counts["locked"] += 1
                continue
            parameter.Set(wanted.Id)
            counts["set"] += 1
        commit_quiet(transaction, collector)
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    return counts


def classification_name_of(parameter):
    if parameter is None or not parameter.HasValue:
        return None
    if parameter.StorageType == DB.StorageType.ElementId:
        element = doc.GetElement(parameter.AsElementId())
        return element.Name if element is not None else None
    return parameter.AsString() or parameter.AsValueString()


def connector_classification(instance):
    """The fixture's Electrical - Loads > Load Classification (connector)."""
    parameter = instance.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION)
    if parameter is None:
        parameter = instance.LookupParameter("Load Classification")
    return classification_name_of(parameter)


def family_result_text(family_id):
    """Why a family has no parameter: its line from the families table."""
    entry = results_by_id.get(element_id_value(family_id))
    if entry is None:
        return "not in this run's family list"
    status, notes = entry
    return "{}{}".format(status, (": " + "; ".join(notes)) if notes else "")


def verify(instances, guid, normal, emergency):
    """Read every fixture back. Returns (ok_count, grouped problem rows):
    one row per family + problem, with the count and the first ids."""
    ok = 0
    groups = {}
    for instance in instances:
        wanted = expected_classification(instance, normal, emergency).Name
        parameter, _ = load_parameter(instance, guid)
        value = classification_name_of(parameter)
        connector = connector_classification(instance)
        issue = None
        if parameter is None:
            issue = "parameter missing - family " + family_result_text(
                instance.Symbol.Family.Id)
            host = instance.SuperComponent
            if host is not None:
                issue += " | NESTED in '{}' - update that host family" \
                    .format(host.Symbol.Family.Name)
        elif value != wanted:
            issue = "parameter = '{}'".format(value or "<empty>")
        elif connector is not None and connector != wanted:
            issue = "connector = '{}' (not linked?)".format(connector)
        if issue:
            key = (family_label(instance.Symbol.Family), wanted, issue)
            groups.setdefault(key, []).append(instance.Id)
        else:
            ok += 1
    problems = []
    for (family_name, wanted, issue), ids in sorted(groups.items()):
        shown = " ".join(output.linkify(i) for i in ids[:5])
        if len(ids) > 5:
            shown += " +{} more".format(len(ids) - 5)
        problems.append([family_name, len(ids), wanted, issue, shown])
    return ok, problems


# =============================================================================
# Fix by panel
# =============================================================================
def panel_label(panel):
    parameter = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    name = parameter.AsString() if parameter is not None else None
    return name or panel.Name


def panel_circuits(panel):
    """Circuits FED BY the panel (spares and spaces included)."""
    mep = panel.MEPModel
    try:
        circuits = list(mep.GetAssignedElectricalSystems())
    except Exception:
        circuits = list(mep.GetElectricalSystems())
    return [c for c in circuits
            if c.BaseEquipment is not None and c.BaseEquipment.Id == panel.Id]


def is_spare_or_space(circuit):
    try:
        return str(circuit.CircuitType) != "Circuit"
    except Exception:
        return False


def circuit_classifications(circuit):
    try:
        text = circuit.LoadClassifications or ""
    except Exception:
        text = ""
    return sorted(set(t.strip() for t in text.split(";") if t.strip()))


def circuit_classification_parameter(circuit):
    """Editable Load Classification parameter of a spare / space."""
    for parameter in circuit.Parameters:
        if not parameter.IsReadOnly and \
                is_load_classification(parameter.Definition):
            return parameter
    return None


class PanelItem(forms.TemplateListItem):
    @property
    def name(self):
        return panel_label(self.item)


def choose_panels():
    """Panels to fix: the open panel schedule is pre-ticked."""
    current = None
    if isinstance(doc.ActiveView, PanelScheduleView):
        current = doc.ActiveView.GetPanel()
    panels = sorted(
        DB.FilteredElementCollector(doc)
        .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
        .WhereElementIsNotElementType(),
        key=lambda p: panel_label(p).lower())
    usable = []
    for panel in panels:
        try:
            if panel.MEPModel is not None and panel_circuits(panel):
                usable.append(panel)
        except Exception:
            pass
    panels = usable
    return forms.SelectFromList.show(
        [PanelItem(p, checked=(current is not None and p.Id == current))
         for p in panels],
        title="Panels (DBs) - every load on them gets ONE classification",
        multiselect=True, button_name="Next", width=500, height=600)


def fix_spares(circuit_ids, target):
    """Spares / spaces with their own classification -> target."""
    count = 0
    transaction, collector = start_quiet_transaction(
        doc, "Spare load classification")
    try:
        for circuit_id in circuit_ids:
            circuit = doc.GetElement(circuit_id)
            if circuit is None:
                continue
            parameter = circuit_classification_parameter(circuit)
            if parameter is not None and parameter.AsElementId() != target.Id:
                parameter.Set(target.Id)
                count += 1
        commit_quiet(transaction, collector)
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    return count


# =============================================================================
# Main
# =============================================================================
if doc.IsFamilyDocument:
    forms.alert("Run this tool in a project, not in the Family Editor.",
                title=TITLE, exitscript=True)

by_category = {}
for f in DB.FilteredElementCollector(doc).OfClass(DB.Family):
    if f.FamilyCategory is not None and f.IsEditable and not f.IsInPlace:
        by_category.setdefault(element_id_value(f.FamilyCategory.Id),
                               []).append(f)


def families_of(category_ids):
    return sorted([f for c in category_ids for f in by_category.get(c, [])],
                  key=lambda f: (f.FamilyCategory.Name, f.Name.lower()))


param_name = PARAM_NAME
normal_name = LOAD_CLASSIFICATION
emergency_name = EMERGENCY_LOAD_CLASSIFICATION
selected = families_of([int(c) for c in CATEGORIES])
panel_mode = False
panel_instance_ids = set()     # fixtures on the chosen panels
panel_spare_ids = []           # spare / space circuits on them
panel_ids = []
not_editable = []              # families on the panels that cannot be opened

while True:
    choice = forms.alert(
        "{} famil{} will be updated:\n\n"
        "  Shared parameter:   {}\n"
        "  Lighting:           {}\n"
        "  Emergency fittings: {}\n\n"
        "Family default, connector link and every placed fixture are set, "
        "then each fixture is verified.\n\n"
        "Save / sync the project first.".format(
            len(selected), "y" if len(selected) == 1 else "ies",
            param_name, normal_name,
            emergency_name or "same ({})".format(normal_name)),
        title=TITLE,
        options=["Run", "Fix by panel...", "Change settings...", "Cancel"],
    )
    if choice == "Fix by panel...":
        panels = choose_panels()
        if not panels:
            continue
        names = sorted(c.Name for c in DB.FilteredElementCollector(doc)
                       .OfClass(ElectricalLoadClassification))
        found = {}
        for panel in panels:
            for circuit in panel_circuits(panel):
                for name in circuit_classifications(circuit):
                    found[name] = found.get(name, 0) + 1
        value = forms.ask_for_one_item(
            names,
            default=max(found, key=found.get) if found else None,
            prompt="Panel(s) now show: {}\n\nONE load classification for "
                   "every load and spare on: {}".format(
                       ", ".join("{} ({} circuits)".format(n, c)
                                 for n, c in sorted(found.items())) or "-",
                       ", ".join(panel_label(p) for p in panels)),
            title=TITLE)
        if not value:
            continue
        family_map = {}
        panel_instance_ids = set()
        panel_spare_ids = []
        not_editable = []
        for panel in panels:
            for circuit in panel_circuits(panel):
                if is_spare_or_space(circuit):
                    panel_spare_ids.append(circuit.Id)
                    continue
                for element in (circuit.Elements or []):
                    if not isinstance(element, DB.FamilyInstance):
                        continue
                    panel_instance_ids.add(element_id_value(element.Id))
                    family = element.Symbol.Family
                    if family.IsEditable and not family.IsInPlace:
                        family_map[element_id_value(family.Id)] = family
                    else:
                        not_editable.append(family.Name)
        panel_mode = True
        panel_ids = [p.Id for p in panels]
        normal_name = value
        emergency_name = None
        selected = sorted(family_map.values(), key=lambda f: f.Name.lower())
        forms.alert(
            "Fix by panel: {} fixture(s) of {} famil(ies), any category, "
            "and {} spare/space circuit(s) on {} will be set to '{}'.\n\n"
            "Only fixtures ON these panels are written; family defaults "
            "are only filled where empty (the families may feed other "
            "panels too).".format(
                len(panel_instance_ids), len(selected), len(panel_spare_ids),
                ", ".join(panel_label(p) for p in panels), value),
            title=TITLE)
        continue
    if choice == "Run":
        if selected or (panel_mode and panel_spare_ids):
            break
        forms.alert("No families selected.", title=TITLE)
        continue
    if choice != "Change settings...":
        script.exit()

    # ---- categories
    items = []
    for bic in CATEGORIES + OPTIONAL_CATEGORIES:
        fams = by_category.get(int(bic), [])
        if fams:
            items.append(CategoryItem(
                (int(bic), fams[0].FamilyCategory.Name, fams),
                checked=any(element_id_value(f.FamilyCategory.Id) == int(bic)
                            for f in selected)))
    picked = forms.SelectFromList.show(
        items, title="Categories", multiselect=True, button_name="Next",
        width=500, height=380)
    if not picked:
        continue
    # ---- families
    picked = forms.SelectFromList.show(
        [FamilyListItem(f, checked=True)
         for f in families_of([c[0] for c in picked])],
        title="Families  ([EM] = emergency by name)", multiselect=True,
        button_name="Next", width=700, height=650)
    if not picked:
        continue
    selected = picked
    # ---- classifications
    names = sorted(c.Name for c in DB.FilteredElementCollector(doc)
                   .OfClass(ElectricalLoadClassification))
    value = forms.ask_for_one_item(
        names, default=normal_name if normal_name in names else None,
        prompt="Load classification for LIGHTING:",
        title=TITLE)
    if value:
        normal_name = value
    value = forms.ask_for_one_item(
        ["(same as lighting)"] + names,
        default=emergency_name if emergency_name in names
        else "(same as lighting)",
        prompt="Load classification for EMERGENCY fittings:", title=TITLE)
    if value:
        emergency_name = None if value.startswith("(same") else value

definition_file = open_shared_parameter_file()
definition, created = get_or_create_definition(definition_file, param_name)

# ---- project classifications (created if missing)
transaction = DB.Transaction(doc, "Load classifications")
transaction.Start()
created_names = []
normal = find_classification(doc, normal_name)
if normal is None:
    normal = ElectricalLoadClassification.Create(doc, normal_name)
    created_names.append(normal_name)
emergency = None
if emergency_name and emergency_name.lower() != normal_name.lower():
    emergency = find_classification(doc, emergency_name)
    if emergency is None:
        emergency = ElectricalLoadClassification.Create(doc, emergency_name)
        created_names.append(emergency_name)
transaction.Commit()

def scope_instances(family_ids):
    """Fixtures to write: all of the families, or - by panel - only the
    fixtures on the chosen panels."""
    if panel_mode:
        # read FRESH from the panels' circuits - ids of reloaded families
        # (and of their fixtures) can change
        instances = {}
        for panel_id in panel_ids:
            panel = doc.GetElement(panel_id)
            if panel is None:
                continue
            for circuit in panel_circuits(panel):
                if is_spare_or_space(circuit):
                    continue
                for element in (circuit.Elements or []):
                    if isinstance(element, DB.FamilyInstance):
                        instances[element_id_value(element.Id)] = element
        return list(instances.values())
    return placed_instances(family_ids)


# Ids only from here on - Family objects go stale when families reload,
# and names are not unique (same name in two categories).
selected_ids = [f.Id for f in selected]
selected_labels = dict((element_id_value(f.Id), family_label(f))
                       for f in selected)
selected = None
results_by_id = {}

# ---- placed fixtures: no empty old values left before the reload
prefilled = 0
prefill_error = None
try:
    prefilled = prefill_old_values(scope_instances(selected_ids),
                                   normalise_name(param_name), normal,
                                   emergency)
except Exception as error:
    prefill_error = str(error)

# ---- families
load_options = FamilyLoadOptions()
results = []
with forms.ProgressBar(title="Updating families ({value} of {max_value})",
                       cancellable=True) as progress:
    for index, family_id in enumerate(selected_ids):
        label = selected_labels[element_id_value(family_id)]
        if progress.cancelled:
            results.append((label, "cancelled", []))
            continue
        notes = []
        try:
            family = doc.GetElement(family_id)
            if family is None:
                raise Exception("family no longer in the project")
            # family / types borrowed by someone else: Revit cannot take
            # the new version - say who, instead of failing silently
            borrowed = borrowed_report(family_id, with_instances=False)
            if borrowed:
                raise Exception("skipped - " + borrowed)
            status, notes, new_id = process_family(
                family, definition, normal.Name,
                emergency.Name if emergency else None, load_options,
                only_empty_defaults=panel_mode)
            if element_id_value(new_id) != element_id_value(family_id):
                notes.append("Revit gave the family a new id {}".format(
                    element_id_value(new_id)))
                selected_ids[index] = new_id
                results_by_id[element_id_value(new_id)] = (status, notes)
        except Exception as error:
            status, notes = "FAILED", [str(error)]
        results.append((label, status, notes))
        results_by_id[element_id_value(family_id)] = (status, notes)
        progress.update_progress(index + 1, len(selected_ids))

# ---- project values + verification
instances = scope_instances(selected_ids)
fill_error = None
counts = None
try:
    counts = fill_project_values(instances, definition.GUID, normal,
                                 emergency)
except Exception as error:
    fill_error = str(error)

# ---- duplicate project parameter ('JAC_EL_Load Classsification')
duplicate_notes = []
duplicates = duplicate_project_parameters(definition.GUID,
                                          normalise_name(param_name))
if duplicates and not fill_error and forms.alert(
        "The project ALSO has project parameter(s):\n\n  {}\n\n"
        "They show as a duplicate of '{}' on every fixture. The connector "
        "now follows '{}', and every fixture already has the value there."
        "\n\nDelete the duplicate project parameter(s)? Schedule columns "
        "using them are switched to '{}' first (same position and "
        "heading). Tags and view filters using them are listed.".format(
            "\n  ".join(d.Name for _, d in duplicates), param_name,
            param_name, param_name),
        title=TITLE, yes=True, no=True):
    duplicate_notes = remove_duplicate_project_parameters(
        duplicates, definition.GUID)
elif duplicates:
    duplicate_notes = ["kept (not deleted): " + ", ".join(
        d.Name for _, d in duplicates)]

ok_count, problems = verify(instances, definition.GUID, normal, emergency)

# ---- by panel: spares, then what each panel reports now
spare_note = None
panel_rows = []
if panel_mode:
    try:
        spare_note = "{} spare/space circuit(s) set to '{}'".format(
            fix_spares(panel_spare_ids, normal), normal.Name)
    except Exception as error:
        spare_note = "spares NOT set: {}".format(error)
    for panel_id in panel_ids:
        panel = doc.GetElement(panel_id)
        for circuit in panel_circuits(panel):
            if is_spare_or_space(circuit):
                # Revit just reports 'Spare' / 'Space' - only a real
                # classification on the spare counts.
                parameter = circuit_classification_parameter(circuit)
                value = classification_name_of(parameter)
                classes = [value] if value else []
            else:
                classes = circuit_classifications(circuit)
            if classes and classes != [normal.Name]:
                elements = [e for e in (circuit.Elements or [])]
                panel_rows.append([
                    panel_label(panel), circuit.CircuitNumber,
                    str(circuit.CircuitType), ", ".join(classes),
                    ", ".join(sorted(set(
                        e.Symbol.Family.Name for e in elements
                        if isinstance(e, DB.FamilyInstance)))) or "-"])

# ---- report
output.print_md("## {}".format(TITLE))
output.print_md(
    "Shared parameter **{}**{}  `{}`  \nLighting **{}**, emergency **{}**"
    .format(param_name, " (new in shared parameter file)" if created else "",
            definition.GUID, normal.Name,
            emergency.Name if emergency else "same"))
if created_names:
    output.print_md("Created load classification(s): **{}**".format(
        ", ".join(created_names)))

if prefill_error:
    output.print_md("**Pre-fill of empty values FAILED:** {}".format(
        prefill_error))
elif prefilled:
    output.print_md("{} empty value(s) filled on placed fixtures before "
                    "the reload.".format(prefilled))

output.print_md("### Families")
output.print_table(
    table_data=[[f, s, "; ".join(n)] for f, s, n in results],
    columns=["Family", "Result", "Details"])

if duplicate_notes:
    output.print_md("### Duplicate parameter")
    for note in duplicate_notes:
        output.print_md("- " + note)
    output.print_md("- Tags: a tag label using the OLD parameter must be "
                    "re-pointed to '{}' in the tag family.".format(
                        param_name))

if panel_mode:
    output.print_md("### Panels")
    if spare_note:
        output.print_md("- " + spare_note)
    for name in sorted(set(not_editable)):
        output.print_md("- family **{}** cannot be edited (in-place or "
                        "locked) - fix its connector by hand".format(name))
    if panel_rows:
        output.print_md("**Circuits still NOT '{}':**".format(normal.Name))
        output.print_table(
            table_data=panel_rows,
            columns=["Panel", "Circuit", "Type", "Reports", "Families"])
    else:
        output.print_md("**Every circuit on the panel(s) reports '{}'.** "
                        "Close and reopen the panel schedule if it still "
                        "shows another row.".format(normal.Name))

output.print_md("### Placed fixtures")
if fill_error:
    output.print_md("**Filling FAILED:** {}".format(fill_error))
elif counts:
    output.print_md(
        "{} written, {} already correct, {} without the parameter, "
        "{} read-only.".format(counts["set"], counts["already"],
                               counts["missing"], counts["locked"]))
if problems:
    output.print_md("**{} of {} fixtures are NOT correct:**".format(
        sum(r[1] for r in problems), len(instances)))
    output.print_table(
        table_data=problems,
        columns=["Family", "Fixtures", "Expected", "Problem", "Ids"])
else:
    output.print_md("**All {} fixtures verified OK** - parameter and "
                    "connector = expected classification.".format(ok_count))

failed = [r for r in results if r[1] == "FAILED"]
forms.alert(
    "{} famil(ies) updated, {} already OK, {} failed.\n"
    "{} of {} fixtures verified OK.\n\nSee the output window for details."
    .format(sum(1 for r in results if r[1] == "updated"),
            sum(1 for r in results if r[1] == "already OK"),
            len(failed), ok_count, len(instances)),
    title=TITLE, warn_icon=bool(failed or problems))
