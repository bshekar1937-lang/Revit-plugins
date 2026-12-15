# -*- coding: utf-8 -*-
__title__ = "Restore Load Classifications"
__doc__ = (
    "Rebuild electrical Load Classifications after they were deleted, and "
    "assign them again PER FAMILY TYPE. Step 1 exports every fixture type "
    "that has a power connector to a CSV file (with a suggested "
    "classification). Step 2 reads the edited CSV, recreates any missing "
    "classifications, links each family's power connector to a type "
    "parameter, sets the value for every type and reloads the family. "
    "Option 3 reads the values straight from an older backup of the model "
    "(before the deletion) and applies them - no CSV editing needed."
)

# =============================================================================
# RESTORE LOAD CLASSIFICATIONS  -  per family type
# -----------------------------------------------------------------------------
# Why per type needs a family edit
#   The Load Classification of an electrical fixture lives on the POWER
#   CONNECTOR inside the family, so by default every type of a family shares
#   one value. To let each type carry its own classification the tool:
#     a. adds a type parameter "Fixture Load Classification" to the family
#        (or re-uses the family parameter the connector is already linked
#        to),
#     b. links (associates) the connector's Load Classification to it,
#     c. sets the value for every family type from your CSV,
#     d. reloads the family into the project, overwriting parameter values,
#     e. sets the value once more on the project types / instances, so types
#        that were created inside the project are covered too.
#
# Comparison window (options 4, 5, 6) and family list
#   Before anything changes a window shows every fixture family of the
#   filter (tick the ones to update, search, counts of elements / changes)
#   and, per element, the CURRENT value, the NEW value and a status:
#   CHANGE (orange), ADD - not set now (blue), SAME (green), NOT IN LIST
#   (grey). Show only differences, search, export the comparison to CSV,
#   select / zoom to rows in the model, then Apply to ticked families.
#   "Fixture family list" opens the same window view-only.
#
# Filter (every option)
#   After picking an option you choose the categories to work on - only
#   Electrical Fixtures is ticked by default - and, optionally, a text the
#   family name must contain (e.g. JAC_EL). Elements outside the filter are
#   never changed; option 6 lists them as "filtered out".
#
# From your own list (option 6)
#   Pick an .xlsx (read directly, Excel need not be installed) or .csv,
#   the sheet, the Element ID column and the Load Classification column.
#   Values are cleaned: "X (TYPE)" -> "X", "Revit connector [..] = X" -> "X";
#   "<no parameter>", "-" and blanks are skipped. Each element found by its
#   Element ID (or UniqueId) gets its value through the instance parameter
#   "Fixture Load Classification (Instance)", as in option 4.
#
# Check first (option 0)
#   Opens every placed fixture family (read only, nothing is saved) and
#   reports why "Load Classification" is or is not visible:
#     OK - linked            parameter exists and is linked to the connector
#     NOT LINKED (normal)    power connector, value hidden in the family ->
#                            options 4 / 5 add and link the parameter
#     NOT A POWER CONNECTOR  connector System Type is Data, Controls ...
#     CONNECTOR IN NESTED    the power connector is in a nested family
#     NO ELECTRICAL CONNECTOR
#
# No backup: from the circuits / DB schedules (option 5)
#   Every power circuit still reports the load classification(s) of its
#   elements (ElectricalSystem.LoadClassifications - what the panel / DB
#   schedules show). The values are READ AND SAVED TO CSV FIRST, before
#   anything changes, because Revit may drop them when it recalculates.
#     - circuit with one classification -> every element on it gets it
#     - circuit with several (mixed)    -> each element gets the value its
#       type has on single-classification circuits, if the circuit lists
#       it; otherwise it is reported as unresolved and left as it is
#   Then apply per element (instance parameter, as option 4) or per type.
#
# Per element: from a backup (option 4)
#   Like option 3, but the connector is linked to an INSTANCE parameter
#   "Fixture Load Classification (Instance)", so every element carries its
#   own value. Each element gets the value the SAME element had in the
#   backup (matched by UniqueId - the backup is an older save of this same
#   model). Elements placed after the backup get their type's value. The
#   backup is opened with all worksets so its elements can be read.
#   Elements borrowed by another user are skipped and counted in the report.
#
# Quickest: from a backup (option 3)
#   Run the tool -> "Copy load classifications from a backup model" and pick
#   an older .rvt saved BEFORE the deletion (MyProject.0003.rvt, a file from
#   Collaborate > Restore Backup, or a downloaded cloud version). The backup
#   is opened in the background (detached, worksets closed, never saved);
#   for every fixture family also loaded in this model, the classification
#   of each type is read from the family's power connector.
#   Deleted classifications are added back to the PROJECT (copied from the
#   backup with their demand factors, or created if copying is refused) and
#   to every FAMILY (created, or copied in from the project), then each
#   type's value is set and the family reloaded, as in step 4 below.
#   If a family cannot be updated in place you may let the tool reload that
#   family exactly as it was in the backup. A CSV copy of the values can be
#   saved for your records.
#
# Without a backup (options 1 and 2)
#   1. Run the tool -> "Export fixture types to CSV". Every placed fixture
#      type that has a power connector is listed (optionally unplaced types
#      too) with a SUGGESTED classification guessed from the type name,
#      family name and category (see KEYWORD_RULES below).
#   2. Open the CSV in Excel, correct the "Load Classification" column.
#        - leave a cell empty to leave that type untouched
#        - put * in the Type column to give every type of a family one value
#        - any new name you type is created as a Load Classification
#   3. Save the CSV (CSV UTF-8 or normal CSV, comma or semicolon separated).
#   4. Run the tool -> "Apply load classifications from CSV".
#
# MODIFIES THE MODEL - creates load classifications, edits and reloads the
# listed families and sets parameter values. Save (or back up) the model
# first: family reloads are separate undo steps. In a workshared model the
# families must be editable by you (not borrowed by someone else).
# Options 1-2: demand factors of recreated classifications are NOT restored
# - set them in Manage > MEP Settings > Electrical Settings. Option 3 copies
# them from the backup.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine). Uses the
# ForgeTypeId overload of FamilyManager.AddParameter (Revit 2022+).
# =============================================================================

import csv
import io
import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    ElectricalDemandFactorDefinition, ElectricalLoadClassification,
    ElectricalSystem, ElectricalSystemType
)
from pyrevit import forms, revit, script

import clr
clr.AddReference("System")
clr.AddReference("System.Xml")
import System
from System.Collections.Generic import List

TITLE = "Restore Load Classifications"
FAMILY_PARAM_NAME = "Fixture Load Classification"
INSTANCE_PARAM_NAME = "Fixture Load Classification (Instance)"

doc = revit.doc
output = script.get_output()

# Categories whose families may carry a power connector.
CATEGORY_NAMES = [
    "OST_ElectricalFixtures",
    "OST_LightingFixtures",
    "OST_LightingDevices",
    "OST_ElectricalEquipment",
    "OST_MechanicalEquipment",
    "OST_SpecialityEquipment",
    "OST_PlumbingFixtures",
    "OST_FireAlarmDevices",
    "OST_CommunicationDevices",
    "OST_DataDevices",
    "OST_SecurityDevices",
    "OST_NurseCallDevices",
    "OST_TelephoneDevices",
]
CATEGORIES = []
for _name in CATEGORY_NAMES:
    try:
        CATEGORIES.append(getattr(DB.BuiltInCategory, _name))
    except AttributeError:
        pass

LIGHTING_CATEGORIES = set(
    c for c in CATEGORIES
    if str(c) in ("OST_LightingFixtures", "OST_LightingDevices")
)

# Suggestions written into the CSV. The first rule whose keyword appears as a
# whole word in the TYPE name wins; then the FAMILY name is tried; then the
# category. Edit freely to match your office naming.
KEYWORD_RULES = [
    ("HVAC", ["hvac", "ac", "aircon", "vrf", "vrv", "ahu", "split",
              "ventilation", "exhaust", "fan", "cooling", "chiller"]),
    ("Heating", ["heater", "heating", "geyser", "boiler"]),
    ("Motor", ["motor", "pump", "lift", "elevator", "compressor"]),
    ("Lighting", ["light", "lights", "lighting", "lamp", "luminaire",
                  "downlight", "led", "exit", "emergency", "batten",
                  "floodlight", "streetlight"]),
    ("Power", ["socket", "sockets", "receptacle", "outlet", "power", "sso",
               "dso", "usb", "plug", "spur", "isolator", "duplex", "gfci",
               "rcd"]),
]

CSV_HEADER = ["Category", "Family", "Type", "Placed",
              "Load Classification", "Suggested From"]


# -----------------------------------------------------------------------------
# Small helpers
# -----------------------------------------------------------------------------
def symbol_name(symbol):
    param = symbol.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    if param is not None and param.AsString():
        return param.AsString()
    return DB.Element.Name.GetValue(symbol)


def category_name(element):
    return element.Category.Name if element.Category is not None else ""


def tokens(text):
    return set(t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if t)


def guess_classification(symbol):
    for source, text in (("type name", symbol_name(symbol)),
                         ("family name", symbol.Family.Name)):
        words = tokens(text)
        for classification, keywords in KEYWORD_RULES:
            if words.intersection(keywords):
                return classification, source
    category = symbol.Category
    if category is not None:
        for bic in LIGHTING_CATEGORIES:
            if category.Id == DB.ElementId(bic):
                return "Lighting", "category"
    return "", ""


def has_power_connector(instance):
    mep = instance.MEPModel
    if mep is None or mep.ConnectorManager is None:
        return False
    for connector in mep.ConnectorManager.Connectors:
        try:
            if (connector.Domain == DB.Domain.DomainElectrical
                    and connector.ElectricalSystemType
                    == ElectricalSystemType.PowerCircuit):
                return True
        except Exception:
            continue
    return False


def is_power_connector_element(connector):
    try:
        if connector.Domain != DB.Domain.DomainElectrical:
            return False
        power = [DB.MEPSystemClassification.PowerBalanced,
                 DB.MEPSystemClassification.PowerUnBalanced]
        try:
            power.append(DB.MEPSystemClassification.PowerCircuit)
        except AttributeError:
            pass
        return connector.SystemClassification in power
    except Exception:
        return False


def load_classification_param(connector):
    param = connector.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION)
    if param is None:
        param = connector.LookupParameter("Load Classification")
    return param


def classifications_by_name(target_doc):
    result = {}
    for item in DB.FilteredElementCollector(target_doc).OfClass(
            ElectricalLoadClassification):
        result[item.Name.strip().lower()] = item
    return result


def copy_classification(source_doc, target_doc, name):
    """Copy one classification (with its demand factor) between documents.
    Returns the new element or None."""
    if source_doc is None:
        return None
    source = None
    for item in DB.FilteredElementCollector(source_doc).OfClass(
            ElectricalLoadClassification):
        if item.Name.strip().lower() == name.strip().lower():
            source = item
            break
    if source is None:
        return None
    DB.ElementTransformUtils.CopyElements(
        source_doc, List[DB.ElementId]([source.Id]), target_doc,
        DB.Transform.Identity, DB.CopyPasteOptions())
    return classifications_by_name(target_doc).get(name.strip().lower())


def ensure_classifications(target_doc, names, source_docs=(), strict=True):
    """Map every requested name to an ElementId in target_doc, adding the
    classifications that are missing: first copied from source_docs (in
    order, so demand factors come along), else created new.
    strict=False skips names that cannot be added instead of failing.
    Returns (ids, added, failed). Needs an open transaction."""
    existing = classifications_by_name(target_doc)
    ids, added, failed = {}, [], []
    for name in names:
        key = name.strip().lower()
        if key not in existing:
            element, errors = None, []
            for source_doc in source_docs:
                try:
                    element = copy_classification(source_doc, target_doc,
                                                  name)
                except Exception as error:
                    errors.append(str(error))
                if element is not None:
                    break
            if element is None:
                try:
                    element = ElectricalLoadClassification.Create(
                        target_doc, name.strip())
                except Exception as error:
                    errors.append(str(error))
            if element is None:
                if strict:
                    raise RuntimeError("could not add load classification "
                                       "'{}': {}".format(name,
                                                         "; ".join(errors)))
                failed.append(name.strip())
                continue
            existing[key] = element
            added.append(name.strip())
        ids[key] = existing[key].Id
    return ids, added, failed


def lookup(type_map, type_name):
    return type_map.get(type_name) or type_map.get("*")


class SilentFailures(DB.IFailuresPreprocessor):
    """Delete warnings; on an error roll back WITHOUT a Revit dialog and
    keep the message so it can be shown in the report."""

    def __init__(self):
        self.errors = []

    def PreprocessFailures(self, accessor):
        has_error = False
        for failure in accessor.GetFailureMessages():
            if failure.GetSeverity() == DB.FailureSeverity.Warning:
                accessor.DeleteWarning(failure)
            else:
                self.errors.append(failure.GetDescriptionText())
                has_error = True
        if has_error:
            return DB.FailureProcessingResult.ProceedWithRollBack
        return DB.FailureProcessingResult.Continue


def silent(transaction):
    """Attach SilentFailures to a transaction (before Start)."""
    handler = SilentFailures()
    options = transaction.GetFailureHandlingOptions()
    options.SetFailuresPreprocessor(handler)
    options.SetClearAfterRollback(True)
    transaction.SetFailureHandlingOptions(options)
    return handler


def commit(transaction, handler):
    """Commit; raise with Revit's message if it was rolled back."""
    status = transaction.Commit()
    if status != DB.TransactionStatus.Committed:
        raise RuntimeError("; ".join(handler.errors)
                           or "Revit rolled the change back")


class FamilyLoadOptions(DB.IFamilyLoadOptions):
    """Always overwrite the project family and its parameter values."""

    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        overwriteParameterValues.Value = True
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source,
                            overwriteParameterValues):
        source.Value = DB.FamilySource.Family
        overwriteParameterValues.Value = True
        return True


# -----------------------------------------------------------------------------
# CSV
# -----------------------------------------------------------------------------
def csv_field(value):
    text = u"{}".format(value if value is not None else "")
    return u'"' + text.replace(u'"', u'""') + u'"'


def write_csv(path, rows):
    lines = [u",".join(csv_field(v) for v in row) for row in rows]
    with io.open(path, "w", encoding="utf-8-sig", newline="") as handle:
        handle.write(u"\r\n".join(lines) + u"\r\n")


def read_csv(path):
    text = None
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            with io.open(path, "r", encoding=encoding) as handle:
                text = handle.read()
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("The CSV file could not be read.")
    lines = text.splitlines()
    if not lines:
        raise ValueError("The CSV file is empty.")
    first = lines[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","
    return list(csv.reader(lines, delimiter=delimiter))


def parse_mapping(rows):
    """Return {family name: {type name or '*': classification}}."""
    header = [h.strip().lower() for h in rows[0]]
    try:
        i_family = header.index("family")
        i_type = header.index("type")
        i_class = header.index("load classification")
    except ValueError:
        raise ValueError(
            "The CSV needs the columns Family, Type and Load Classification "
            "(use the file exported by this tool).")
    mapping = {}
    for row in rows[1:]:
        if len(row) <= max(i_family, i_type, i_class):
            continue
        family = row[i_family].strip()
        type_name = row[i_type].strip() or "*"
        classification = row[i_class].strip()
        if family and classification:
            mapping.setdefault(family, {})[type_name] = classification
    return mapping


# -----------------------------------------------------------------------------
# Collect fixture types
# -----------------------------------------------------------------------------
def category_filter():
    return DB.ElementMulticategoryFilter(List[DB.BuiltInCategory](CATEGORIES))


# Filter chosen by the user at start (see choose_filter).
FAMILY_TEXT = [""]
# Text shown at the top of the comparison window (where values came from).
COMPARE_SOURCE = ["New values"]


def family_passes(family_name):
    text = FAMILY_TEXT[0].strip().lower()
    return not text or text in (family_name or "").lower()


def element_filter_problem(element):
    """None if the element passes the category / family filter, else the
    reason it is skipped."""
    category = element.Category
    if category is None or not any(
            category.Id == DB.ElementId(bic) for bic in CATEGORIES):
        return "filtered out - category {}".format(
            category.Name if category is not None else "?")
    symbol = getattr(element, "Symbol", None)
    if symbol is not None and not family_passes(symbol.Family.Name):
        return "filtered out - family name"
    return None


class CategoryOption(forms.TemplateListItem):
    label = ""

    @property
    def name(self):
        return self.label


def choose_filter():
    """Ask which categories (default Electrical Fixtures only) and an
    optional family-name text. Returns False if cancelled."""
    items = []
    for bic in list(CATEGORIES):
        try:
            name = DB.Category.GetCategory(doc, bic).Name
        except Exception:
            name = str(bic).replace("OST_", "")
        item = CategoryOption(
            bic, checked=(str(bic) == "OST_ElectricalFixtures"))
        item.label = name
        items.append(item)
    items.sort(key=lambda i: (not i.checked, i.name))
    picked = forms.SelectFromList.show(
        items, title="Filter - categories to update", multiselect=True,
        button_name="Use these categories", width=450)
    if not picked:
        return False
    CATEGORIES[:] = picked
    text = forms.ask_for_string(
        default="", prompt="Optional: only families whose NAME contains "
                           "this text (e.g. JAC_EL). Leave empty for all.",
        title="Filter - family name")
    if text is None:
        return False
    FAMILY_TEXT[0] = text
    output.print_md("**Filter:** {}{}".format(
        ", ".join(i.name for i in items if i.item in picked),
        "; family name contains '{}'".format(text) if text.strip() else ""))
    return True


def collect_symbols(include_unplaced):
    """Return {symbol id int: (symbol, placed count)}."""
    found = {}
    instances = (DB.FilteredElementCollector(doc)
                 .WherePasses(category_filter())
                 .OfClass(DB.FamilyInstance))
    powered = set()
    for instance in instances:
        symbol = instance.Symbol
        if symbol is None:
            continue
        key = symbol.Id.ToString()
        if key not in powered:
            if not has_power_connector(instance):
                continue
            powered.add(key)
        entry = found.get(key)
        found[key] = (symbol, (entry[1] if entry else 0) + 1)
    if include_unplaced:
        symbols = (DB.FilteredElementCollector(doc)
                   .WherePasses(category_filter())
                   .OfClass(DB.FamilySymbol))
        for symbol in symbols:
            key = symbol.Id.ToString()
            if key not in found:
                found[key] = (symbol, 0)
    result = []
    for symbol, count in found.values():
        family = symbol.Family
        if (family is None or family.IsInPlace or not family.IsEditable
                or not family_passes(family.Name)):
            continue
        result.append((symbol, count))
    result.sort(key=lambda sc: (category_name(sc[0]), sc[0].Family.Name,
                                symbol_name(sc[0])))
    return result


# -----------------------------------------------------------------------------
# Step 1 - export
# -----------------------------------------------------------------------------
def run_export():
    include_unplaced = forms.alert(
        "Also list fixture types that are NOT placed in the model?\n\n"
        "No = only placed types that have a power connector (recommended).",
        title=TITLE, yes=True, no=True)
    symbols = collect_symbols(include_unplaced)
    if not symbols:
        forms.alert("No electrical fixture types with a power connector "
                    "were found.", title=TITLE)
        return
    path = forms.save_file(file_ext="csv",
                           default_name="Load_Classifications.csv")
    if not path:
        return
    rows = [CSV_HEADER]
    for symbol, count in symbols:
        classification, source = guess_classification(symbol)
        rows.append([category_name(symbol), symbol.Family.Name,
                     symbol_name(symbol), count, classification, source])
    write_csv(path, rows)

    existing = sorted(c.Name for c in
                      classifications_by_name(doc).values())
    output.print_md("## Load classification list exported")
    output.print_md("**{}** fixture types written to `{}`".format(
        len(rows) - 1, path))
    output.print_md("Load classifications currently in the project: "
                    "**{}**".format(", ".join(existing) or "none"))
    output.print_md(
        "Next: open the CSV, correct the *Load Classification* column "
        "(empty = leave untouched, `*` in Type = all types of the family), "
        "save it, then run this tool again and choose **Apply**.")


# -----------------------------------------------------------------------------
# Step 2 - apply
# -----------------------------------------------------------------------------
def get_or_create_family_param(family_manager, is_instance=False):
    name = INSTANCE_PARAM_NAME if is_instance else FAMILY_PARAM_NAME
    existing = family_manager.get_Parameter(name)
    if existing is not None:
        return existing, False
    created = family_manager.AddParameter(
        name,
        DB.GroupTypeId.ElectricalLoads,
        DB.SpecTypeId.Reference.LoadClassification,
        is_instance)
    return created, True


def process_family(family, type_map, names, instance_mode=False):
    """Edit one family, set the classification per type and reload it.
    instance_mode links the connector to an INSTANCE parameter, so every
    element can carry its own value (the per-type value becomes the
    default for new elements).
    Returns (list of (param name, is instance), warnings, types set)."""
    warnings, params, types_set = [], [], 0
    family_doc = doc.EditFamily(family)
    try:
        connectors = [c for c in DB.FilteredElementCollector(family_doc)
                      .OfClass(DB.ConnectorElement)
                      if is_power_connector_element(c)]
        if not connectors:
            raise RuntimeError(
                "no power connector in the family itself (it may be inside "
                "a nested family - edit that one instead)")
        if len(connectors) > 1:
            warnings.append("{} power connectors - all get the same "
                            "classification".format(len(connectors)))
        manager = family_doc.FamilyManager
        if manager.Types.Size == 0:
            raise RuntimeError("the family has no types")
        original_type = manager.CurrentType

        transaction = DB.Transaction(family_doc, "Load classification")
        handler = silent(transaction)
        transaction.Start()
        try:
            # Revit cannot copy between a family and a project, so the
            # classifications are created by name inside the family.
            class_ids, _, failed = ensure_classifications(
                family_doc, names, strict=False)
            if failed:
                warnings.append(
                    "could not add {} inside the family - set on the "
                    "project types instead".format(", ".join(failed)))
            targets = {}
            for connector in connectors:
                param = load_classification_param(connector)
                if param is None:
                    warnings.append("a connector has no Load Classification "
                                    "parameter")
                    continue
                family_param = manager.GetAssociatedFamilyParameter(param)
                if instance_mode and family_param is not None \
                        and not family_param.IsInstance:
                    family_param = None     # re-link to an instance param
                if family_param is None:
                    old_value = param.AsElementId()
                    family_param, created = get_or_create_family_param(
                        manager, instance_mode)
                    if instance_mode and not family_param.IsInstance:
                        raise RuntimeError(
                            "'{}' exists as a TYPE parameter".format(
                                INSTANCE_PARAM_NAME))
                    if not manager.CanElementParameterBeAssociated(param):
                        warnings.append("connector parameter cannot be "
                                        "linked to a family parameter")
                        continue
                    manager.AssociateElementParameterToFamilyParameter(
                        param, family_param)
                    if created and old_value != DB.ElementId.InvalidElementId:
                        # keep the old value on types that are not in the CSV
                        for family_type in manager.Types:
                            manager.CurrentType = family_type
                            manager.Set(family_param, old_value)
                targets[family_param.Definition.Name] = family_param

            if not targets:
                raise RuntimeError("no connector could be linked")

            for family_type in manager.Types:
                classification = lookup(type_map, family_type.Name)
                if not classification:
                    continue
                value = class_ids.get(classification.strip().lower())
                if value is None:
                    continue
                manager.CurrentType = family_type
                for family_param in targets.values():
                    manager.Set(family_param, value)
                types_set += 1
            if original_type is not None:
                manager.CurrentType = original_type
            commit(transaction, handler)
        except Exception:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            raise

        loaded = family_doc.LoadFamily(doc, FamilyLoadOptions())
        if loaded is None:
            raise RuntimeError(
                "Revit did not reload the family into the project (it may "
                "be borrowed by another user, or the model is read-only)")
        params = [(p.Definition.Name, p.IsInstance) for p in targets.values()]
    finally:
        family_doc.Close(False)
    return params, warnings, types_set


def set_project_values(processed, mapping, class_ids):
    """Write the values on the project types / instances after reload."""
    count = 0
    symbols = (DB.FilteredElementCollector(doc)
               .WherePasses(category_filter())
               .OfClass(DB.FamilySymbol))
    by_symbol = {}
    for symbol in symbols:
        family_name = symbol.Family.Name
        if family_name not in processed:
            continue
        classification = lookup(mapping[family_name], symbol_name(symbol))
        if not classification:
            continue
        value = class_ids.get(classification.strip().lower())
        if value is None:
            continue
        for param_name, is_instance in processed[family_name]:
            if is_instance:
                by_symbol[symbol.Id.ToString()] = (param_name, value)
                continue
            param = symbol.LookupParameter(param_name)
            if param is not None and not param.IsReadOnly:
                param.Set(value)
                count += 1
    if by_symbol:
        instances = (DB.FilteredElementCollector(doc)
                     .WherePasses(category_filter())
                     .OfClass(DB.FamilyInstance))
        for instance in instances:
            entry = by_symbol.get(instance.Symbol.Id.ToString())
            if entry is None:
                continue
            param = instance.LookupParameter(entry[0])
            if param is not None and not param.IsReadOnly:
                param.Set(entry[1])
                count += 1
    return count


def family_owner_problem(family):
    """Text if another user has borrowed the family, else None."""
    if not doc.IsWorkshared:
        return None
    try:
        status = DB.WorksharingUtils.GetCheckoutStatus(doc, family.Id)
        if status == DB.CheckoutStatus.OwnedByOtherUser:
            owner = DB.WorksharingUtils.GetWorksharingTooltipInfo(
                doc, family.Id).Owner
            return ("family is borrowed by {} - ask them to Synchronize "
                    "with Central and Relinquish All".format(owner))
    except Exception:
        pass
    return None


def parameter_in_project(family_name, params):
    """'yes' / 'NO' - does the linked parameter show on a project element
    (instance params) or type (type params) of the family?"""
    instances = (DB.FilteredElementCollector(doc)
                 .WherePasses(category_filter())
                 .OfClass(DB.FamilyInstance))
    for instance in instances:
        symbol = instance.Symbol
        if symbol is None or symbol.Family.Name != family_name:
            continue
        for name, is_instance in params:
            owner = instance if is_instance else symbol
            if owner.LookupParameter(name) is not None:
                return "yes"
        return "NO"
    return "-"


def set_instance_values(processed, mapping, element_values, class_ids):
    """Set the instance parameter of every element: the value the SAME
    element (same UniqueId) had in the backup, else its type's value.
    Returns (counts dict, list of skipped element notes)."""
    counts = {"element": 0, "type": 0, "none": 0, "owned": 0,
              "no_param": 0, "refused": 0}
    per_family = {}
    workshared = doc.IsWorkshared
    instances = (DB.FilteredElementCollector(doc)
                 .WherePasses(category_filter())
                 .OfClass(DB.FamilyInstance))
    for instance in instances:
        symbol = instance.Symbol
        if symbol is None or symbol.Family.Name not in processed:
            continue
        family_name = symbol.Family.Name
        classification = element_values.get(instance.UniqueId)
        source = "element"
        if not classification:
            classification = lookup(mapping.get(family_name, {}),
                                    symbol_name(symbol))
            source = "type"
        value = (class_ids.get(classification.strip().lower())
                 if classification else None)
        if value is None:
            counts["none"] += 1
            continue
        if workshared and (DB.WorksharingUtils.GetCheckoutStatus(
                doc, instance.Id) == DB.CheckoutStatus.OwnedByOtherUser):
            counts["owned"] += 1
            continue
        written = found = False
        for param_name, is_instance in processed[family_name]:
            if not is_instance:
                continue
            param = instance.LookupParameter(param_name)
            if param is None:
                continue
            found = True
            try:
                if not param.IsReadOnly and param.Set(value):
                    written = True
            except Exception:
                pass
        if written:
            counts[source] += 1
            per_family[family_name] = per_family.get(family_name, 0) + 1
        elif found:
            counts["refused"] += 1
        else:
            counts["no_param"] += 1
    counts["per_family"] = per_family
    return counts


def run_apply():
    path = forms.pick_file(file_ext="csv")
    if not path:
        return
    try:
        mapping = parse_mapping(read_csv(path))
    except Exception as error:
        forms.alert(str(error), title=TITLE, warn_icon=True)
        return
    if not mapping:
        forms.alert("No row in the CSV has a Load Classification filled in.",
                    title=TITLE)
        return
    apply_mapping(mapping)


def apply_mapping(mapping, backup_doc=None, element_values=None):
    """Create the classifications and set them per family type.
    With backup_doc, missing classifications and demand factors are copied
    from the backup model first."""
    families = {}
    for family in DB.FilteredElementCollector(doc).OfClass(DB.Family):
        if family.Name in mapping:
            families[family.Name] = family
    missing = sorted(set(mapping) - set(families))
    instance_mode = element_values is not None
    if instance_mode:
        picked = show_comparison(element_values, COMPARE_SOURCE[0])
        if picked is None:
            return
        element_values, ticked = picked
        if not element_values:
            forms.alert("Nothing to apply for the ticked families.",
                        title=TITLE)
            return
        mapping = dict((f, mapping.get(f, {})) for f in ticked)
        families = {}
        for family in DB.FilteredElementCollector(doc).OfClass(DB.Family):
            if family.Name in mapping:
                families[family.Name] = family
        missing = sorted(set(mapping) - set(families))
    all_names = set(c for m in mapping.values() for c in m.values())
    if instance_mode:
        all_names.update(element_values.values())
    names = sorted(all_names, key=lambda n: n.lower())
    names_unique = []
    for name in names:
        if name.strip().lower() not in [n.strip().lower()
                                        for n in names_unique]:
            names_unique.append(name)

    if not forms.alert(
            "{} families will be edited and reloaded, and these load "
            "classifications used (missing ones are copied from the backup "
            "if there is one, otherwise created):\n\n{}\n\n"
            "Save or back up the model first - family reloads are separate "
            "undo steps. Continue?".format(len(families),
                                           ", ".join(names_unique)),
            title=TITLE, yes=True, no=True):
        return
    reload_failed = False
    if backup_doc is not None:
        reload_failed = forms.alert(
            "If a family cannot be updated in place (for example its power "
            "connector is in a nested family), reload that family exactly "
            "as it was in the backup?\n\nYes = reload it (changes made to "
            "that family after the backup date are lost)\nNo = skip it and "
            "list it in the report",
            title=TITLE, yes=True, no=True)

    transaction = DB.Transaction(doc, "Create load classifications")
    transaction.Start()
    try:
        demand_notes = []
        sources = (backup_doc,) if backup_doc is not None else ()
        class_ids, created, _ = ensure_classifications(
            doc, names_unique, source_docs=sources)
        if backup_doc is not None:
            demand_notes = restore_demand_factors(backup_doc, names_unique)
        transaction.Commit()
    except Exception as error:
        transaction.RollBack()
        forms.alert("Could not create load classifications:\n{}".format(
            error), title=TITLE, warn_icon=True)
        return

    processed, report = {}, []
    with forms.ProgressBar(title="Updating families ({value} of {max_value})",
                           cancellable=True) as progress:
        ordered = sorted(families)
        for index, family_name in enumerate(ordered):
            if progress.cancelled:
                report.append((family_name, "skipped (cancelled)", ""))
                continue
            owner_problem = family_owner_problem(families[family_name])
            if owner_problem:
                report.append((family_name, "FAILED", owner_problem))
                progress.update_progress(index + 1, len(ordered))
                continue
            try:
                params, warnings, types_set = process_family(
                    families[family_name], mapping[family_name],
                    names_unique, instance_mode)
                processed[family_name] = params
                report.append((family_name,
                               "{} types set".format(types_set),
                               "; ".join(warnings)))
            except Exception as error:
                if reload_failed and backup_doc is not None:
                    try:
                        if reload_from_backup(backup_doc, family_name):
                            report.append((family_name,
                                           "reloaded from backup",
                                           "in-place update failed: "
                                           "{}".format(error)))
                            progress.update_progress(index + 1,
                                                     len(ordered))
                            continue
                    except Exception as reload_error:
                        error = "{} / reload from backup: {}".format(
                            error, reload_error)
                report.append((family_name, "FAILED", str(error)))
            progress.update_progress(index + 1, len(ordered))

    # Re-read ids: family reloads can bring classifications in by name.
    class_ids = dict((k, v.Id) for k, v in
                     classifications_by_name(doc).items())
    project_count = 0
    if processed:
        transaction = DB.Transaction(doc, "Set load classifications")
        handler = silent(transaction)
        transaction.Start()
        try:
            if instance_mode:
                counts = set_instance_values(processed, mapping,
                                             element_values, class_ids)
                project_count = counts["element"] + counts["type"]
            else:
                project_count = set_project_values(processed, mapping,
                                                   class_ids)
            commit(transaction, handler)
        except Exception as error:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            report.append(("(project values)", "FAILED", str(error)))

    output.print_md("## Load classifications restored")
    if created:
        output.print_md("Created: **{}**".format(", ".join(created)))
    if backup_doc is not None:
        for note in demand_notes:
            output.print_md("- {}".format(note))
    per_family = (counts.get("per_family", {})
                  if instance_mode and "counts" in locals() else {})
    table = []
    for family_name, result, notes in report:
        params = processed.get(family_name)
        shown = parameter_in_project(family_name, params) if params else "-"
        table.append([family_name, result,
                      per_family.get(family_name, "-") if instance_mode
                      else "-", shown, notes])
    failed = [r for r in table if r[1] == "FAILED" or r[3] == "NO"]
    if failed:
        output.print_md("### {} families NOT updated - see Notes".format(
            len(failed)))
    output.print_table(
        table_data=table,
        columns=["Family", "Result", "Elements set",
                 "Parameter in Properties", "Notes"])
    output.print_md("Project values written: **{}**".format(project_count))
    if instance_mode and processed and "counts" in locals():
        output.print_md(
            "Per element: **{element}** matched the same element in the "
            "backup, **{type}** took their type's value (new since the "
            "backup), **{none}** had no value, **{owned}** skipped "
            "(borrowed by another user), **{no_param}** without the "
            "parameter (family not updated), **{refused}** refused by "
            "Revit.".format(**counts))
    if missing:
        output.print_md("Not found in the project (check spelling): "
                        "{}".format(", ".join(missing)))
    output.print_md(
        "Check: set the **demand factors** of recreated classifications in "
        "*Manage > MEP Settings > Electrical Settings*, then review your "
        "panel schedules.")


# -----------------------------------------------------------------------------
# Step 3 - read the values from an older backup of the model
# -----------------------------------------------------------------------------
def open_backup(path, open_worksets=False):
    """Open the backup in the background. Returns (document, opened_here).
    open_worksets=True is needed to read the elements themselves."""
    app = doc.Application
    for open_doc in app.Documents:
        if (open_doc.PathName or "").lower() == path.lower():
            return open_doc, False
    model_path = DB.ModelPathUtils.ConvertUserVisiblePathToModelPath(path)
    options = DB.OpenOptions()
    options.Audit = False
    try:
        if DB.BasicFileInfo.Extract(path).IsWorkshared:
            options.DetachFromCentralOption = (
                DB.DetachFromCentralOption.DetachAndPreserveWorksets)
            options.SetOpenWorksetsConfiguration(DB.WorksetConfiguration(
                DB.WorksetConfigurationOption.OpenAllWorksets
                if open_worksets
                else DB.WorksetConfigurationOption.CloseAllWorksets))
    except Exception:
        pass
    return app.OpenDocumentFile(model_path, options), True


def read_family_classifications(backup_doc, family, info=None):
    """Return {type name or '*': classification name} from the backup.
    If info is a dict, info[family name] = (linked parameter name,
    is instance) is recorded when the connector is linked to one."""
    family_doc = backup_doc.EditFamily(family)
    try:
        names = {}
        for item in DB.FilteredElementCollector(family_doc).OfClass(
                ElectricalLoadClassification):
            names[item.Id.ToString()] = item.Name
        for connector in DB.FilteredElementCollector(family_doc).OfClass(
                DB.ConnectorElement):
            if not is_power_connector_element(connector):
                continue
            param = load_classification_param(connector)
            if param is None:
                continue
            manager = family_doc.FamilyManager
            family_param = manager.GetAssociatedFamilyParameter(param)
            if family_param is None:
                name = names.get(param.AsElementId().ToString())
                return {"*": name} if name else {}
            if info is not None:
                info[family.Name] = (family_param.Definition.Name,
                                     family_param.IsInstance)
            result = {}
            for family_type in manager.Types:
                value = family_type.AsElementId(family_param)
                name = names.get(value.ToString()) if value else None
                if name:
                    result[family_type.Name] = name
            return result
        return {}
    finally:
        family_doc.Close(False)


def read_backup_mapping(backup_doc, info=None):
    """Read classifications of every fixture family that is also loaded in
    the current model. Returns (mapping, problems)."""
    current = set()
    for symbol in (DB.FilteredElementCollector(doc)
                   .WherePasses(category_filter()).OfClass(DB.FamilySymbol)):
        if family_passes(symbol.Family.Name):
            current.add(symbol.Family.Name)
    families = {}
    for symbol in (DB.FilteredElementCollector(backup_doc)
                   .WherePasses(category_filter()).OfClass(DB.FamilySymbol)):
        family = symbol.Family
        if (family is None or family.IsInPlace or not family.IsEditable
                or family.Name not in current):
            continue
        families[family.Name] = family
    mapping, problems = {}, []
    with forms.ProgressBar(title="Reading backup ({value} of {max_value})",
                           cancellable=True) as progress:
        ordered = sorted(families)
        for index, name in enumerate(ordered):
            if progress.cancelled:
                break
            try:
                values = read_family_classifications(backup_doc,
                                                     families[name], info)
                if values:
                    mapping[name] = values
            except Exception as error:
                problems.append((name, str(error)))
            progress.update_progress(index + 1, len(ordered))
    return mapping, problems


def read_backup_elements(backup_doc, mapping, info):
    """Return {UniqueId: classification name} for every fixture element in
    the backup: its own instance value if the family used one, else the
    value of its type."""
    result = {}
    current = set()
    for symbol in (DB.FilteredElementCollector(doc)
                   .WherePasses(category_filter()).OfClass(DB.FamilySymbol)):
        if family_passes(symbol.Family.Name):
            current.add(symbol.Family.Name)
    instances = (DB.FilteredElementCollector(backup_doc)
                 .WherePasses(category_filter())
                 .OfClass(DB.FamilyInstance))
    for instance in instances:
        symbol = instance.Symbol
        if symbol is None or symbol.Family.Name not in current:
            continue
        family_name = symbol.Family.Name
        name = None
        param_name, is_instance = info.get(family_name, (None, False))
        if is_instance and param_name:
            param = instance.LookupParameter(param_name)
            if param is not None:
                element = backup_doc.GetElement(param.AsElementId())
                if element is not None:
                    name = element.Name
        if not name:
            name = lookup(mapping.get(family_name, {}), symbol_name(symbol))
        if name:
            result[instance.UniqueId] = name
    return result


def find_by_name(target_doc, element_class, name):
    for item in DB.FilteredElementCollector(target_doc).OfClass(
            element_class):
        if item.Name.strip().lower() == name.strip().lower():
            return item
    return None


def restore_demand_factors(backup_doc, names):
    """Give classifications that exist in this model the demand factor they
    had in the backup. Needs an open transaction in doc."""
    notes = []
    for name in names:
        source = find_by_name(backup_doc, ElectricalLoadClassification, name)
        target = find_by_name(doc, ElectricalLoadClassification, name)
        if source is None or target is None:
            continue
        try:
            source_factor = backup_doc.GetElement(source.DemandFactorId)
            if source_factor is None:
                continue
            current_factor = doc.GetElement(target.DemandFactorId)
            if (current_factor is not None
                    and current_factor.Name == source_factor.Name):
                continue
            factor = find_by_name(doc, ElectricalDemandFactorDefinition,
                                  source_factor.Name)
            if factor is None:
                DB.ElementTransformUtils.CopyElements(
                    backup_doc, List[DB.ElementId]([source_factor.Id]), doc,
                    DB.Transform.Identity, DB.CopyPasteOptions())
                factor = find_by_name(doc, ElectricalDemandFactorDefinition,
                                      source_factor.Name)
            if factor is not None:
                target.DemandFactorId = factor.Id
                notes.append("{}: demand factor '{}' restored".format(
                    name, source_factor.Name))
        except Exception as error:
            notes.append("{}: demand factor not restored ({})".format(
                name, error))
    return notes


def reload_from_backup(backup_doc, family_name):
    """Last resort: load the family exactly as it was in the backup."""
    for family in DB.FilteredElementCollector(backup_doc).OfClass(DB.Family):
        if family.Name == family_name:
            family_doc = backup_doc.EditFamily(family)
            try:
                family_doc.LoadFamily(doc, FamilyLoadOptions())
            finally:
                family_doc.Close(False)
            return True
    return False


def run_from_backup(instance_mode=False):
    path = forms.pick_file(
        file_ext="rvt",
        title="Pick the backup model saved BEFORE the deletion")
    if not path:
        return
    if path.lower() == (doc.PathName or "").lower():
        forms.alert("Pick the older backup file, not the current model.",
                    title=TITLE)
        return
    try:
        backup_doc, opened_here = open_backup(path, instance_mode)
    except Exception as error:
        forms.alert("Could not open the backup:\n{}".format(error),
                    title=TITLE, warn_icon=True)
        return
    try:
        info = {}
        mapping, problems = read_backup_mapping(backup_doc, info)
        element_values = None
        if instance_mode:
            element_values = read_backup_elements(backup_doc, mapping, info)
            for unique_id in element_values:
                element = backup_doc.GetElement(unique_id)
                if element is not None:
                    mapping.setdefault(element.Symbol.Family.Name, {})
        if not mapping:
            forms.alert("No load classifications were found on fixture "
                        "families in the backup that are also loaded in "
                        "this model.", title=TITLE)
            return
        output.print_md("## Values read from backup")
        output.print_md("`{}`".format(path))
        rows = []
        for family in sorted(mapping):
            for type_name in sorted(mapping[family]):
                rows.append([family, type_name, mapping[family][type_name]])
        output.print_table(table_data=rows,
                           columns=["Family", "Type", "Load Classification"])
        for family, error in problems:
            output.print_md("- Could not read **{}**: {}".format(
                family, error))

        csv_path = forms.save_file(
            file_ext="csv", default_name="Load_Classifications_Backup.csv",
            title="Save a copy of these values as CSV (Cancel to skip)")
        if instance_mode:
            output.print_md("Elements read from the backup: **{}**".format(
                len(element_values)))
        if csv_path:
            if instance_mode:
                element_rows = [["UniqueId", "Family", "Type",
                                 "Load Classification"]]
                for unique_id in sorted(element_values):
                    element = backup_doc.GetElement(unique_id)
                    element_rows.append([
                        unique_id, element.Symbol.Family.Name,
                        symbol_name(element.Symbol),
                        element_values[unique_id]])
                write_csv(csv_path, element_rows)
            else:
                write_csv(csv_path,
                          [["Family", "Type", "Load Classification"]] + rows)
        COMPARE_SOURCE[0] = "New values from the backup: {}".format(path)
        apply_mapping(mapping, backup_doc, element_values)
    finally:
        if opened_here:
            backup_doc.Close(False)


# -----------------------------------------------------------------------------
# Step 5 - read the values from the circuits (what the DB schedules show)
# -----------------------------------------------------------------------------
def circuit_classifications(circuit):
    """Names of the load classifications a circuit still reports."""
    text = ""
    try:
        text = circuit.LoadClassifications or ""
    except Exception:
        pass
    if not text:
        param = circuit.LookupParameter("Load Classification")
        if param is not None:
            text = param.AsString() or param.AsValueString() or ""
    names = []
    for part in re.split(r"[,;]", text):
        part = part.strip()
        if part and part.lower() not in [n.lower() for n in names]:
            names.append(part)
    return names


def read_circuit_values():
    """Return (element values {UniqueId: name}, type mapping, report rows,
    unresolved rows)."""
    element_values, element_info = {}, {}
    mixed = []          # (circuit label, names, [instances])
    report = []
    circuits = DB.FilteredElementCollector(doc).OfClass(ElectricalSystem)
    for circuit in circuits:
        try:
            if circuit.SystemType != ElectricalSystemType.PowerCircuit:
                continue
        except Exception:
            continue
        names = circuit_classifications(circuit)
        panel = circuit.PanelName or ""
        label = "{} / {}".format(panel, circuit.CircuitNumber or "")
        members = []
        for element in circuit.Elements:
            if not isinstance(element, DB.FamilyInstance):
                continue
            symbol = element.Symbol
            if (symbol is None or symbol.Family.IsInPlace
                    or not symbol.Family.IsEditable
                    or element_filter_problem(element)):
                continue
            members.append(element)
            element_info[element.UniqueId] = (symbol.Family.Name,
                                              symbol_name(symbol))
        report.append([label, ", ".join(names) or "(none)", len(members)])
        if len(names) == 1:
            for element in members:
                element_values[element.UniqueId] = names[0]
        elif len(names) > 1:
            mixed.append((label, names, members))

    # Per type: the most common value found on single-classification
    # circuits.
    votes = {}
    for unique_id, name in element_values.items():
        key = element_info[unique_id]
        votes.setdefault(key, {})
        votes[key][name] = votes[key].get(name, 0) + 1
    type_values = {}
    for key, counts in votes.items():
        type_values[key] = sorted(counts.items(),
                                  key=lambda kv: -kv[1])[0][0]

    # Mixed circuits: use the type value when it is one of the circuit's.
    unresolved = []
    for label, names, members in mixed:
        lowered = [n.lower() for n in names]
        for element in members:
            key = element_info[element.UniqueId]
            guess = type_values.get(key)
            if guess and guess.lower() in lowered:
                element_values[element.UniqueId] = guess
            else:
                unresolved.append([label, key[0], key[1], ", ".join(names),
                                   element.UniqueId])

    mapping = {}
    for (family_name, type_name), name in type_values.items():
        mapping.setdefault(family_name, {})[type_name] = name
    for unique_id in element_values:
        mapping.setdefault(element_info[unique_id][0], {})
    return element_values, element_info, mapping, report, unresolved


def run_from_circuits():
    element_values, element_info, mapping, report, unresolved = \
        read_circuit_values()
    if not element_values:
        forms.alert(
            "The circuits report no load classifications any more, so they "
            "cannot be read from the DB schedules. Use a backup model "
            "(option 3 or 4) or fill in the CSV (options 1 and 2).",
            title=TITLE)
        return

    output.print_md("## Values read from circuits / DB schedules")
    output.print_table(table_data=sorted(report),
                       columns=["Panel / Circuit", "Load Classification",
                                "Elements"])
    if unresolved:
        output.print_md(
            "### Not resolved - mixed circuits ({} elements)".format(
                len(unresolved)))
        output.print_md("These keep their current value; set them by hand "
                        "or with options 1 and 2.")
        output.print_table(table_data=unresolved,
                           columns=["Panel / Circuit", "Family", "Type",
                                    "Circuit shows", "UniqueId"])

    # Save first: the schedules may lose the names once Revit recalculates.
    csv_path = forms.save_file(
        file_ext="csv", default_name="Load_Classifications_From_DB.csv",
        title="Save the values read from the circuits (recommended)")
    if csv_path:
        rows = [["UniqueId", "Family", "Type", "Load Classification"]]
        for unique_id in sorted(element_values):
            family_name, type_name = element_info[unique_id]
            rows.append([unique_id, family_name, type_name,
                         element_values[unique_id]])
        write_csv(csv_path, rows)

    COMPARE_SOURCE[0] = ("New values read from the circuits / DB "
                         "schedules")
    per_element = "Per element (instance parameter) - recommended"
    per_type = "Per type (type parameter)"
    choice = forms.CommandSwitchWindow.show(
        [per_element, per_type],
        message="{} elements read. Assign the values:".format(
            len(element_values)))
    if choice == per_element:
        apply_mapping(mapping, None, element_values)
    elif choice == per_type:
        apply_mapping(dict((k, v) for k, v in mapping.items() if v))


# -----------------------------------------------------------------------------
# Step 6 - diagnose: why is "Load Classification" missing?
# -----------------------------------------------------------------------------
def diagnose_family(family):
    """Return (status, detail, fix) for one family."""
    family_doc = doc.EditFamily(family)
    try:
        manager = family_doc.FamilyManager
        electrical, power = [], []
        for connector in DB.FilteredElementCollector(family_doc).OfClass(
                DB.ConnectorElement):
            try:
                if connector.Domain != DB.Domain.DomainElectrical:
                    continue
            except Exception:
                continue
            electrical.append(connector)
            if is_power_connector_element(connector):
                power.append(connector)

        if power:
            linked, unlinked, no_param = [], 0, 0
            for connector in power:
                param = load_classification_param(connector)
                if param is None:
                    no_param += 1
                    continue
                family_param = manager.GetAssociatedFamilyParameter(param)
                if family_param is None:
                    unlinked += 1
                else:
                    linked.append("{} ({})".format(
                        family_param.Definition.Name,
                        "instance" if family_param.IsInstance else "type"))
            if no_param:
                return ("CONNECTOR HAS NO LOAD CLASSIFICATION",
                        "{} power connector(s) without the parameter".format(
                            no_param),
                        "Edit family, select the connector, set System Type "
                        "to Power - Balanced / Unbalanced again")
            if linked:
                return ("OK - linked", ", ".join(sorted(set(linked))),
                        "Shown in Properties under Electrical - Loads")
            return ("NOT LINKED (normal)",
                    "{} power connector(s); the value is hidden inside the "
                    "family".format(unlinked),
                    "Run option 4 or 5 - it adds the parameter and links it")

        if electrical:
            systems = sorted(set(str(c.SystemClassification)
                                 for c in electrical))
            return ("NOT A POWER CONNECTOR",
                    "electrical connector system: {}".format(
                        ", ".join(systems)),
                    "Only Power connectors have Load Classification. Edit "
                    "family > connector > System Type = Power - Balanced "
                    "(if the fixture really takes power)")

        nested = []
        for nested_family in DB.FilteredElementCollector(family_doc).OfClass(
                DB.Family):
            if nested_family.IsEditable and not nested_family.IsInPlace:
                nested.append(nested_family.Name)
        if nested:
            return ("CONNECTOR IN NESTED FAMILY",
                    "nested: {}".format(", ".join(sorted(nested))),
                    "Make the nested family Shared (it then appears in the "
                    "project and is fixed on its own), or edit the nested "
                    "family / reload this family from the backup")
        return ("NO ELECTRICAL CONNECTOR", "",
                "Add a Power electrical connector in the family editor")
    finally:
        family_doc.Close(False)


def run_diagnose():
    families = {}
    instances = (DB.FilteredElementCollector(doc)
                 .WherePasses(category_filter())
                 .OfClass(DB.FamilyInstance))
    for instance in instances:
        symbol = instance.Symbol
        if symbol is None:
            continue
        family = symbol.Family
        if (family.IsInPlace or not family.IsEditable
                or not family_passes(family.Name)):
            continue
        families[family.Name] = (family, category_name(symbol))
    if not families:
        forms.alert("No placed fixture families found.", title=TITLE)
        return
    rows = []
    with forms.ProgressBar(title="Checking families ({value} of "
                                 "{max_value})", cancellable=True) as progress:
        ordered = sorted(families)
        for index, name in enumerate(ordered):
            if progress.cancelled:
                break
            family, category = families[name]
            try:
                status, detail, fix = diagnose_family(family)
            except Exception as error:
                status, detail, fix = "COULD NOT OPEN", str(error), ""
            rows.append([category, name, status, detail, fix])
            progress.update_progress(index + 1, len(ordered))
    rows.sort(key=lambda r: (r[2], r[0], r[1]))
    output.print_md("## Load Classification check - placed fixture families")
    output.print_table(table_data=rows,
                       columns=["Category", "Family", "Status", "Detail",
                                "How to fix"])
    path = forms.save_file(file_ext="csv",
                           default_name="Load_Classification_Check.csv",
                           title="Save the check as CSV (Cancel to skip)")
    if path:
        write_csv(path, [["Category", "Family", "Status", "Detail",
                          "How to fix"]] + rows)


# -----------------------------------------------------------------------------
# Step 7 - apply from your own Excel / CSV list of Element IDs
# -----------------------------------------------------------------------------
XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = ("http://schemas.openxmlformats.org/officeDocument/2006/"
          "relationships")


def _zip_text(archive, name):
    entry = archive.GetEntry(name)
    if entry is None:
        return None
    reader = System.IO.StreamReader(entry.Open())
    try:
        return reader.ReadToEnd()
    finally:
        reader.Close()


def _xml(text):
    document = System.Xml.XmlDocument()
    document.LoadXml(text)
    manager = System.Xml.XmlNamespaceManager(document.NameTable)
    manager.AddNamespace("m", XLSX_NS)
    manager.AddNamespace("r", REL_NS)
    manager.AddNamespace(
        "p", "http://schemas.openxmlformats.org/package/2006/relationships")
    return document, manager


def _column_index(reference):
    letters = re.match(r"[A-Z]+", reference).group(0)
    index = 0
    for letter in letters:
        index = index * 26 + (ord(letter) - 64)
    return index - 1


def read_xlsx(path):
    """Return {sheet name: rows} using .NET only (no Excel needed)."""
    try:
        clr.AddReference("System.IO.Compression")
    except Exception:
        pass
    from System.IO.Compression import ZipArchive, ZipArchiveMode
    stream = System.IO.File.Open(path, System.IO.FileMode.Open,
                                 System.IO.FileAccess.Read,
                                 System.IO.FileShare.ReadWrite)
    try:
        archive = ZipArchive(stream, ZipArchiveMode.Read)
        shared = []
        text = _zip_text(archive, "xl/sharedStrings.xml")
        if text:
            document, ns = _xml(text)
            for item in document.SelectNodes("//m:si", ns):
                shared.append(u"".join(
                    t.InnerText for t in item.SelectNodes(".//m:t", ns)))
        workbook, ns = _xml(_zip_text(archive, "xl/workbook.xml"))
        rels, rns = _xml(_zip_text(archive, "xl/_rels/workbook.xml.rels"))
        targets = {}
        for rel in rels.SelectNodes("//p:Relationship", rns):
            targets[rel.GetAttribute("Id")] = rel.GetAttribute("Target")
        sheets = {}
        for sheet in workbook.SelectNodes("//m:sheets/m:sheet", ns):
            target = targets.get(sheet.GetAttribute("id", REL_NS), "")
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            sheet_text = _zip_text(archive, target)
            if sheet_text is None:
                continue
            document, sns = _xml(sheet_text)
            rows = []
            for row in document.SelectNodes("//m:sheetData/m:row", sns):
                values = []
                for cell in row.SelectNodes("m:c", sns):
                    index = _column_index(cell.GetAttribute("r"))
                    kind = cell.GetAttribute("t")
                    if kind == "inlineStr":
                        value = u"".join(t.InnerText for t in
                                         cell.SelectNodes(".//m:t", sns))
                    else:
                        node = cell.SelectSingleNode("m:v", sns)
                        value = node.InnerText if node is not None else u""
                        if kind == "s" and value:
                            value = shared[int(value)]
                    while len(values) < index:
                        values.append(u"")
                    values.append(value)
                rows.append(values)
            sheets[sheet.GetAttribute("name")] = rows
        return sheets
    finally:
        stream.Close()


def clean_classification(text):
    """'JAC_EL_Small Power - General (TYPE)' -> 'JAC_EL_Small Power -
    General'; 'Revit connector [...] = X' -> 'X'; blanks / '<no parameter>'
    / '-' -> ''."""
    text = (text or u"").strip()
    if "=" in text:
        text = text.split("=")[-1].strip()
    text = re.sub(r"\s*\((type|instance)\)\s*$", "", text,
                  flags=re.IGNORECASE).strip()
    if text in ("-", "--") or text.startswith("<"):
        return ""
    return text


def element_from_id(text):
    text = (text or u"").strip()
    if not text:
        return None
    if re.match(r"^-?\d+(\.0+)?$", text):
        number = int(float(text))
        try:
            element_id = DB.ElementId(System.Int64(number))
        except Exception:
            element_id = DB.ElementId(int(number))
        return doc.GetElement(element_id)
    return doc.GetElement(text)        # UniqueId


def pick_column(headers, keywords, title):
    labels = [u"{}: {}".format(i + 1, h) for i, h in enumerate(headers)]
    guesses = [l for l, h in zip(labels, headers)
               if any(k in h.lower().replace(" ", "") for k in keywords)]
    ordered = guesses + [l for l in labels if l not in guesses]
    choice = forms.SelectFromList.show(ordered, title=title,
                                       multiselect=False, width=600)
    if not choice:
        return None
    return int(choice.split(":")[0]) - 1


def run_from_list():
    path = forms.pick_file(files_filter="Excel or CSV (*.xlsx;*.csv)|"
                                        "*.xlsx;*.csv")
    if not path:
        return
    try:
        if path.lower().endswith(".xlsx"):
            sheets = read_xlsx(path)
            if not sheets:
                raise ValueError("No sheet found in the workbook.")
            names = sorted(sheets)
            sheet = names[0] if len(names) == 1 else \
                forms.SelectFromList.show(names, title="Pick the sheet",
                                          multiselect=False)
            if not sheet:
                return
            rows = sheets[sheet]
        else:
            rows = read_csv(path)
    except Exception as error:
        forms.alert("Could not read the file (close it in Excel and try "
                    "again):\n{}".format(error), title=TITLE, warn_icon=True)
        return
    rows = [r for r in rows if any((c or u"").strip() for c in r)]
    if len(rows) < 2:
        forms.alert("The sheet has no data rows.", title=TITLE)
        return
    headers = [(h or u"").strip() for h in rows[0]]
    id_col = pick_column(headers, ["elementid", "id"],
                         "Which column has the ELEMENT ID?")
    if id_col is None:
        return
    class_col = pick_column(headers, ["loadclassification", "classification"],
                            "Which column has the LOAD CLASSIFICATION?")
    if class_col is None:
        return

    element_values, element_info, problems = {}, {}, []
    blank = filtered = 0
    for number, row in enumerate(rows[1:], start=2):
        id_text = row[id_col] if id_col < len(row) else u""
        value = clean_classification(
            row[class_col] if class_col < len(row) else u"")
        if not value:
            blank += 1
            continue
        try:
            element = element_from_id(id_text)
        except Exception:
            element = None
        if element is None:
            problems.append([number, id_text, value, "element not found"])
            continue
        if not isinstance(element, DB.FamilyInstance) or \
                element.Symbol is None:
            problems.append([number, id_text, value,
                             "not a family instance"])
            continue
        reason = element_filter_problem(element)
        if reason:
            filtered += 1
            problems.append([number, id_text, value, reason])
            continue
        family = element.Symbol.Family
        if family.IsInPlace or not family.IsEditable:
            problems.append([number, id_text, value,
                             "in-place / not editable family"])
            continue
        element_values[element.UniqueId] = value
        element_info[element.UniqueId] = (family.Name,
                                          symbol_name(element.Symbol))

    output.print_md("## Values read from `{}`".format(path))
    output.print_md("**{}** elements found, **{}** rows without a value "
                    "skipped, **{}** outside the filter, **{}** other "
                    "problems.".format(len(element_values), blank, filtered,
                                       len(problems) - filtered))
    if problems:
        output.print_table(table_data=problems,
                           columns=["Row", "Element ID", "Value", "Problem"])
    if not element_values:
        forms.alert("No element in the list could be matched.", title=TITLE)
        return

    # Type defaults (for new elements): most common value per type.
    votes = {}
    for unique_id, name in element_values.items():
        key = element_info[unique_id]
        votes.setdefault(key, {})
        votes[key][name] = votes[key].get(name, 0) + 1
    mapping = {}
    for (family_name, type_name), counts in votes.items():
        best = sorted(counts.items(), key=lambda kv: -kv[1])[0][0]
        mapping.setdefault(family_name, {})[type_name] = best
    COMPARE_SOURCE[0] = "New values from your list: {}".format(path)
    summary = sorted(set(element_values.values()))
    output.print_md("Load classifications in the list: **{}**".format(
        ", ".join(summary)))
    apply_mapping(mapping, None, element_values)


# -----------------------------------------------------------------------------
# Comparison window - fixture family list + current vs new values
# -----------------------------------------------------------------------------
clr.AddReference("System.Data")
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Data import DataRowVersion, DataTable

STATUS_CHANGE = "CHANGE"
STATUS_ADD = "ADD"
STATUS_SAME = "SAME"
STATUS_NOT_IN_LIST = "NOT IN LIST"
STATUS_CURRENT = "CURRENT"

COMPARE_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Load Classification - fixture families and comparison"
        Width="1280" Height="760" MinWidth="900" MinHeight="500"
        WindowStartupLocation="CenterScreen" Background="#FFF7F8FA"
        FontFamily="Segoe UI" FontSize="12">
  <Window.Resources>
    <Style TargetType="Button">
      <Setter Property="Padding" Value="14,5"/>
      <Setter Property="Margin" Value="6,0,0,0"/>
      <Setter Property="MinWidth" Value="90"/>
    </Style>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#FFDDE1E6"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="6"/>
      <Setter Property="Padding" Value="10"/>
    </Style>
  </Window.Resources>
  <Grid Margin="12">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <StackPanel Grid.Row="0" Margin="2,0,0,8">
      <TextBlock x:Name="title_text" FontSize="18" FontWeight="SemiBold"
                 Foreground="#FF1F2937" Text="Load Classification"/>
      <TextBlock x:Name="source_text" Foreground="#FF6B7280"
                 TextWrapping="Wrap" Margin="0,2,0,0"/>
    </StackPanel>

    <!-- summary tiles -->
    <UniformGrid Grid.Row="1" Rows="1" Margin="0,0,0,10">
      <Border Style="{StaticResource Card}" Margin="0,0,8,0">
        <StackPanel>
          <TextBlock Text="Families" Foreground="#FF6B7280"/>
          <TextBlock x:Name="tile_families" FontSize="20"
                     FontWeight="SemiBold" Text="0"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Card}" Margin="0,0,8,0">
        <StackPanel>
          <TextBlock Text="Elements" Foreground="#FF6B7280"/>
          <TextBlock x:Name="tile_elements" FontSize="20"
                     FontWeight="SemiBold" Text="0"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Card}" Margin="0,0,8,0"
              Background="#FFFFF4E0">
        <StackPanel>
          <TextBlock Text="Will change" Foreground="#FF92400E"/>
          <TextBlock x:Name="tile_change" FontSize="20"
                     FontWeight="SemiBold" Foreground="#FF92400E" Text="0"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Card}" Margin="0,0,8,0"
              Background="#FFE8F1FD">
        <StackPanel>
          <TextBlock Text="Will be added (not set now)"
                     Foreground="#FF1E40AF"/>
          <TextBlock x:Name="tile_add" FontSize="20" FontWeight="SemiBold"
                     Foreground="#FF1E40AF" Text="0"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Card}" Margin="0,0,8,0"
              Background="#FFE9F7EF">
        <StackPanel>
          <TextBlock Text="Already the same" Foreground="#FF166534"/>
          <TextBlock x:Name="tile_same" FontSize="20" FontWeight="SemiBold"
                     Foreground="#FF166534" Text="0"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Card}" Background="#FFF3F4F6">
        <StackPanel>
          <TextBlock Text="Not in the list" Foreground="#FF4B5563"/>
          <TextBlock x:Name="tile_missing" FontSize="20"
                     FontWeight="SemiBold" Foreground="#FF4B5563" Text="0"/>
        </StackPanel>
      </Border>
    </UniformGrid>

    <Grid Grid.Row="2">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="430" MinWidth="300"/>
        <ColumnDefinition Width="6"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <!-- family list -->
      <Border Grid.Column="0" Style="{StaticResource Card}">
        <DockPanel>
          <TextBlock DockPanel.Dock="Top" Text="Fixture families"
                     FontWeight="SemiBold" FontSize="14" Margin="0,0,0,6"/>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,6">
            <Button x:Name="none_button" DockPanel.Dock="Right"
                    Content="None" MinWidth="50"/>
            <Button x:Name="all_button" DockPanel.Dock="Right"
                    Content="All" MinWidth="50"/>
            <TextBox x:Name="family_search" Padding="4,3"
                     ToolTip="Type to search family names"/>
          </DockPanel>
          <TextBlock DockPanel.Dock="Bottom" Foreground="#FF6B7280"
                     TextWrapping="Wrap" Margin="0,6,0,0"
                     Text="Tick the families to update. Click a family to see only its elements."/>
          <DataGrid x:Name="family_grid" AutoGenerateColumns="False"
                    CanUserAddRows="False" CanUserDeleteRows="False"
                    HeadersVisibility="Column" SelectionMode="Single"
                    GridLinesVisibility="Horizontal" RowHeight="24"
                    HorizontalGridLinesBrush="#FFEEF0F3"
                    BorderThickness="0" Background="White">
            <DataGrid.Columns>
              <DataGridCheckBoxColumn Header="Update" Width="60"
                  Binding="{Binding Use, UpdateSourceTrigger=PropertyChanged}"/>
              <DataGridTextColumn Header="Family" Width="*" IsReadOnly="True"
                  Binding="{Binding Family}"/>
              <DataGridTextColumn Header="Elements" Width="65"
                  IsReadOnly="True" Binding="{Binding Elements}"/>
              <DataGridTextColumn Header="Changes" Width="65"
                  IsReadOnly="True" Binding="{Binding Changes}"/>
            </DataGrid.Columns>
          </DataGrid>
        </DockPanel>
      </Border>

      <GridSplitter Grid.Column="1" Width="6" HorizontalAlignment="Stretch"
                    Background="Transparent"/>

      <!-- comparison -->
      <Border Grid.Column="2" Style="{StaticResource Card}">
        <DockPanel>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,6">
            <TextBlock x:Name="compare_title" Text="Comparison - all families"
                       FontWeight="SemiBold" FontSize="14"
                       VerticalAlignment="Center"/>
            <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
              <CheckBox x:Name="diff_only" Content="Show only differences"
                        VerticalAlignment="Center" Margin="0,0,12,0"/>
              <TextBox x:Name="element_search" Width="200" Padding="4,3"
                       ToolTip="Search type, value or Element ID"/>
              <Button x:Name="show_all_button" Content="All families"/>
            </StackPanel>
          </DockPanel>
          <DataGrid x:Name="compare_grid" AutoGenerateColumns="False"
                    IsReadOnly="True" CanUserAddRows="False"
                    HeadersVisibility="Column" GridLinesVisibility="Horizontal"
                    HorizontalGridLinesBrush="#FFEEF0F3" RowHeight="24"
                    BorderThickness="0" Background="White"
                    EnableRowVirtualization="True">
            <DataGrid.RowStyle>
              <Style TargetType="DataGridRow">
                <Style.Triggers>
                  <DataTrigger Binding="{Binding Status}" Value="CHANGE">
                    <Setter Property="Background" Value="#FFFFF4E0"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Status}" Value="ADD">
                    <Setter Property="Background" Value="#FFE8F1FD"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Status}" Value="SAME">
                    <Setter Property="Background" Value="#FFE9F7EF"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Status}" Value="NOT IN LIST">
                    <Setter Property="Foreground" Value="#FF9CA3AF"/>
                  </DataTrigger>
                </Style.Triggers>
              </Style>
            </DataGrid.RowStyle>
            <DataGrid.Columns>
              <DataGridTextColumn Header="Status" Width="95"
                                  Binding="{Binding Status}"/>
              <DataGridTextColumn Header="Element ID" Width="85"
                                  Binding="{Binding ElementId}"/>
              <DataGridTextColumn Header="Family" Width="2*"
                                  Binding="{Binding Family}"/>
              <DataGridTextColumn Header="Type" Width="2*"
                                  Binding="{Binding Type}"/>
              <DataGridTextColumn Header="Current value" Width="2*"
                                  Binding="{Binding Current}"/>
              <DataGridTextColumn Header="From" Width="70"
                                  Binding="{Binding CurrentSource}"/>
              <DataGridTextColumn Header="New value" Width="2*"
                                  Binding="{Binding New}"/>
            </DataGrid.Columns>
          </DataGrid>
        </DockPanel>
      </Border>
    </Grid>

    <DockPanel Grid.Row="3" Margin="0,10,0,0">
      <TextBlock x:Name="footer_text" VerticalAlignment="Center"
                 Foreground="#FF374151"/>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="export_button" Content="Export CSV"/>
        <Button x:Name="zoom_button" Content="Select in model"/>
        <Button x:Name="cancel_button" Content="Cancel"/>
        <Button x:Name="apply_button" Content="Apply to ticked families"
                FontWeight="SemiBold" Background="#FF2563EB"
                Foreground="White" BorderBrush="#FF1D4ED8"/>
      </StackPanel>
    </DockPanel>
  </Grid>
</Window>
"""


def element_id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def circuit_value_map():
    """{UniqueId: classification text the element's circuit reports}."""
    result = {}
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        try:
            if circuit.SystemType != ElectricalSystemType.PowerCircuit:
                continue
            names = circuit_classifications(circuit)
            if not names:
                continue
            for element in circuit.Elements:
                result[element.UniqueId] = ", ".join(names)
        except Exception:
            continue
    return result


def current_value(instance, circuits):
    """(value, source) - the element's load classification as it is now."""
    symbol = instance.Symbol
    for owner, label in ((instance, "instance"), (symbol, "type")):
        for name in (INSTANCE_PARAM_NAME, FAMILY_PARAM_NAME):
            param = owner.LookupParameter(name)
            if param is None or param.StorageType != DB.StorageType.ElementId:
                continue
            element = doc.GetElement(param.AsElementId())
            if element is not None:
                return element.Name, label
    text = circuits.get(instance.UniqueId)
    if text:
        return text, "circuit"
    return "", ""


def _filter_text(value):
    return value.replace("'", "''")


def _like_text(value):
    out = []
    for char in value:
        out.append("[{}]".format(char) if char in "[]*%" else char)
    return "".join(out).replace("'", "''")


class CompareWindow(forms.WPFWindow):
    def __init__(self, element_values, source_label, view_only=False):
        forms.WPFWindow.__init__(self, COMPARE_XAML, literal_string=True)
        self.result = None
        self.view_only = view_only
        self.element_values = element_values or {}
        self.source_text.Text = source_label
        self.title_text.Text = ("Fixture families - current load "
                                "classifications" if view_only else
                                "Compare and apply load classifications")
        self._build_tables()
        self.family_grid.ItemsSource = self.families.DefaultView
        self.compare_grid.ItemsSource = self.rows.DefaultView
        self.selected_family = None

        self.family_search.TextChanged += self._on_family_search
        self.element_search.TextChanged += self._on_element_filter
        self.diff_only.Checked += self._on_element_filter
        self.diff_only.Unchecked += self._on_element_filter
        self.family_grid.SelectionChanged += self._on_family_selected
        self.families.ColumnChanged += self._on_use_changed
        self.all_button.Click += lambda s, e: self._set_all(True)
        self.none_button.Click += lambda s, e: self._set_all(False)
        self.show_all_button.Click += self._on_show_all
        self.export_button.Click += self._on_export
        self.zoom_button.Click += self._on_zoom
        self.cancel_button.Click += lambda s, e: self.Close()
        self.apply_button.Click += self._on_apply
        if view_only:
            self.apply_button.Visibility = \
                System.Windows.Visibility.Collapsed
        self._update_summary()

    # -- data ---------------------------------------------------------------
    def _build_tables(self):
        self.rows = DataTable("rows")
        for name in ("Status", "ElementId", "Family", "Type", "Current",
                     "CurrentSource", "New", "UniqueId"):
            self.rows.Columns.Add(name, System.String)
        self.families = DataTable("families")
        self.families.Columns.Add("Use", System.Boolean)
        self.families.Columns.Add("Family", System.String)
        self.families.Columns.Add("Elements", System.Int32)
        self.families.Columns.Add("Changes", System.Int32)

        circuits = circuit_value_map()
        per_family = {}
        instances = (DB.FilteredElementCollector(doc)
                     .WherePasses(category_filter())
                     .OfClass(DB.FamilyInstance))
        for instance in instances:
            symbol = instance.Symbol
            if symbol is None:
                continue
            family = symbol.Family
            if (family.IsInPlace or not family.IsEditable
                    or not family_passes(family.Name)):
                continue
            current, source = current_value(instance, circuits)
            new = self.element_values.get(instance.UniqueId, "")
            if self.view_only:
                status = STATUS_CURRENT
            elif not new:
                status = STATUS_NOT_IN_LIST
            elif not current:
                status = STATUS_ADD
            elif current.strip().lower() == new.strip().lower():
                status = STATUS_SAME
            else:
                status = STATUS_CHANGE
            row = self.rows.NewRow()
            row["Status"] = status
            row["ElementId"] = str(element_id_value(instance.Id))
            row["Family"] = family.Name
            row["Type"] = symbol_name(symbol)
            row["Current"] = current or "(not set)"
            row["CurrentSource"] = source
            row["New"] = new
            row["UniqueId"] = instance.UniqueId
            self.rows.Rows.Add(row)
            stats = per_family.setdefault(family.Name, [0, 0, 0])
            stats[0] += 1
            if status in (STATUS_CHANGE, STATUS_ADD):
                stats[1] += 1
            if new:
                stats[2] += 1
        for name in sorted(per_family, key=lambda n: n.lower()):
            elements, changes, listed = per_family[name]
            row = self.families.NewRow()
            row["Use"] = (not self.view_only) and listed > 0
            row["Family"] = name
            row["Elements"] = elements
            row["Changes"] = changes
            self.families.Rows.Add(row)
        self.families.DefaultView.Sort = "Changes DESC, Family ASC"

    def _ticked(self):
        ticked = set()
        for row in self.families.Rows:
            # a checkbox being edited holds its value as "Proposed"
            if row.HasVersion(DataRowVersion.Proposed):
                value = row["Use", DataRowVersion.Proposed]
            else:
                value = row["Use"]
            if value is True or str(value) == "True":
                ticked.add(row["Family"])
        return ticked

    # -- events -------------------------------------------------------------
    def _on_family_search(self, sender, args):
        text = self.family_search.Text.strip()
        self.families.DefaultView.RowFilter = (
            "Family LIKE '*{}*'".format(_like_text(text)) if text else "")

    def _on_family_selected(self, sender, args):
        item = self.family_grid.SelectedItem
        self.selected_family = item["Family"] if item is not None else None
        self._on_element_filter(None, None)

    def _on_show_all(self, sender, args):
        self.family_grid.SelectedItem = None
        self.selected_family = None
        self._on_element_filter(None, None)

    def _on_element_filter(self, sender, args):
        parts = []
        if self.selected_family:
            parts.append("Family = '{}'".format(
                _filter_text(self.selected_family)))
        if self.diff_only.IsChecked:
            parts.append("Status IN ('{}', '{}')".format(STATUS_CHANGE,
                                                         STATUS_ADD))
        text = self.element_search.Text.strip()
        if text:
            like = _like_text(text)
            parts.append("(Type LIKE '*{0}*' OR Current LIKE '*{0}*' OR "
                         "New LIKE '*{0}*' OR ElementId LIKE '*{0}*')"
                         .format(like))
        self.rows.DefaultView.RowFilter = " AND ".join(parts)
        self.compare_title.Text = "Comparison - {} ({} rows)".format(
            self.selected_family or "all families",
            self.rows.DefaultView.Count)

    def _on_use_changed(self, sender, args):
        if args.Column.ColumnName == "Use":
            self._update_summary()

    def _set_all(self, value):
        for row_view in self.families.DefaultView:
            row_view.Row["Use"] = value
        self._update_summary()

    def _update_summary(self):
        ticked = self._ticked()
        counts = {STATUS_CHANGE: 0, STATUS_ADD: 0, STATUS_SAME: 0,
                  STATUS_NOT_IN_LIST: 0}
        elements = 0
        for row in self.rows.Rows:
            if not self.view_only and row["Family"] not in ticked:
                continue
            elements += 1
            if row["Status"] in counts:
                counts[row["Status"]] += 1
        self.tile_families.Text = "{} / {}".format(
            len(ticked), self.families.Rows.Count) if not self.view_only \
            else str(self.families.Rows.Count)
        self.tile_elements.Text = str(elements)
        self.tile_change.Text = str(counts[STATUS_CHANGE])
        self.tile_add.Text = str(counts[STATUS_ADD])
        self.tile_same.Text = str(counts[STATUS_SAME])
        self.tile_missing.Text = str(counts[STATUS_NOT_IN_LIST])
        self.footer_text.Text = (
            "View only - nothing will be changed." if self.view_only else
            "{} elements in {} ticked families will get a value ({} change, "
            "{} added). Elements not in the list are left as they are."
            .format(counts[STATUS_CHANGE] + counts[STATUS_ADD]
                    + counts[STATUS_SAME], len(ticked),
                    counts[STATUS_CHANGE], counts[STATUS_ADD]))

    def _on_export(self, sender, args):
        path = forms.save_file(file_ext="csv",
                               default_name="Load_Classification_Compare.csv")
        if not path:
            return
        columns = ["Status", "ElementId", "Family", "Type", "Current",
                   "CurrentSource", "New", "UniqueId"]
        data = [["Status", "Element ID", "Family", "Type", "Current value",
                 "From", "New value", "UniqueId"]]
        for row in self.rows.DefaultView:
            data.append([row[c] for c in columns])
        write_csv(path, data)
        forms.alert("{} rows exported.".format(len(data) - 1), title=TITLE)

    def _on_zoom(self, sender, args):
        ids = List[DB.ElementId]()
        for row in self.compare_grid.SelectedItems:
            element = doc.GetElement(row["UniqueId"])
            if element is not None:
                ids.Add(element.Id)
        if ids.Count == 0:
            forms.alert("Select one or more rows in the comparison table "
                        "first.", title=TITLE)
            return
        revit.uidoc.Selection.SetElementIds(ids)
        try:
            revit.uidoc.ShowElements(ids)
        except Exception:
            pass

    def _on_apply(self, sender, args):
        self.family_grid.CommitEdit()
        ticked = self._ticked()
        if not ticked:
            forms.alert("Tick at least one family.", title=TITLE)
            return
        self.result = ticked
        self.Close()


def show_comparison(element_values, source_label):
    """Show the window. Returns (element values, ticked families) or None
    when cancelled."""
    window = CompareWindow(element_values, source_label)
    window.ShowDialog()
    if not window.result:
        return None
    ticked = window.result
    selected = {}
    for unique_id, name in element_values.items():
        element = doc.GetElement(unique_id)
        if element is None or getattr(element, "Symbol", None) is None:
            continue
        if element.Symbol.Family.Name in ticked:
            selected[unique_id] = name
    return selected, ticked


def run_family_list():
    window = CompareWindow({}, "All placed fixture families in the filter "
                               "with the load classification they have now "
                               "(from the instance / type parameter, or "
                               "from their circuit).", view_only=True)
    window.ShowDialog()


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------
EXPORT = "1. Export fixture types to CSV"
APPLY = "2. Apply load classifications from CSV"
BACKUP = "3. Copy load classifications from a backup model"
FAMILY_LIST = "Fixture family list - view current load classifications"
DIAGNOSE = "0. Check families - why is Load Classification missing?"
FROM_LIST = ("6. Apply from my Excel / CSV list of Element IDs "
             "(per element)")
CIRCUITS = ("5. Read load classifications from circuits / DB schedules "
            "(no backup needed)")
BACKUP_ELEMENTS = ("4. Copy load classifications PER ELEMENT from a backup "
                   "(instance parameter)")

if doc.IsFamilyDocument:
    forms.alert("Run this tool in a project, not in the family editor.",
                title=TITLE, exitscript=True)

choice = forms.CommandSwitchWindow.show(
    [FROM_LIST, FAMILY_LIST, DIAGNOSE, CIRCUITS, BACKUP_ELEMENTS, BACKUP, EXPORT,
     APPLY],
    message="Restore load classifications per fixture type:")
if choice and not choose_filter():
    choice = None
if choice == EXPORT:
    run_export()
elif choice == APPLY:
    run_apply()
elif choice == BACKUP:
    run_from_backup()
elif choice == BACKUP_ELEMENTS:
    run_from_backup(instance_mode=True)
elif choice == CIRCUITS:
    run_from_circuits()
elif choice == DIAGNOSE:
    run_diagnose()
elif choice == FROM_LIST:
    run_from_list()
elif choice == FAMILY_LIST:
    run_family_list()
