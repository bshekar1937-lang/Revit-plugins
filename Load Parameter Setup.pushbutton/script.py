# -*- coding: utf-8 -*-
__title__ = "Load Param\nSetup"
__doc__ = (
    "Checks whether the electrical connector Apparent Load and Load "
    "Classification of every placed family are driven by INSTANCE "
    "parameters. Type parameters are converted to instance parameters "
    "(the connector link is kept) and each type's value is copied to all "
    "its instances. Values fixed on the connector get a new instance "
    "parameter, linked to the connector automatically."
)

# =============================================================================
# LOAD PARAMETER SETUP
# -----------------------------------------------------------------------------
# For every loadable family placed in the model with a POWER connector:
#
#   CHECK  (window opens, nothing changes yet)
#     Apparent Load and Load Classification of each power connector:
#       Instance  <name>     already instance - nothing to do
#       Type  <name>         -> made instance, values copied
#       Fixed on connector   -> new instance parameter created and linked
#       Formula              -> left alone (formula-driven values cannot be
#                               typed per instance)
#
#   CONVERT  (ticked families, after you confirm)
#     1. Before anything changes, the CURRENT PROJECT VALUE of every type
#        parameter is recorded for every family type (so values edited in
#        the project, not only in the .rfa, are kept).
#     2. The family is opened and:
#          type parameter  -> FamilyManager.MakeInstance (connector stays
#                             linked to it)
#          fixed value     -> an existing UNLINKED instance Apparent Power
#                             parameter is linked if the family has exactly
#                             one; otherwise a new instance parameter
#                             (LOAD_PARAM / CLASS_PARAM below) is created
#                             with the connector's value and linked.
#     3. The family is loaded back into the project.
#     4. Every instance gets the value its type had in step 1.
#     Circuit and panel loads therefore stay exactly the same - but from now
#     on each instance can carry its own load and classification.
#
# MODIFIES FAMILIES AND THE MODEL - only for the families you tick.
# Undo: Ctrl+Z once per family plus once for the copied values.
# Files: script.py + ui.xaml in the same .pushbutton folder.
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import clr
clr.AddReference("System")
clr.AddReference("WindowsBase")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
import os
import traceback

from System.Collections.Generic import List
from System.Collections.ObjectModel import ObservableCollection
from System.Windows import Visibility, WindowState

from Autodesk.Revit.DB import (
    BuiltInParameter, ConnectorElement, Domain, ElementId, FamilyInstance,
    FamilySource, FilteredElementCollector, GroupTypeId,
    IFamilyLoadOptions, MEPSystemClassification, SpecTypeId, StorageType,
    FailureProcessingResult, FailureSeverity, IFailuresPreprocessor,
    Transaction, TransactionStatus, UnitTypeId, UnitUtils, WorksharingUtils,
)
from Autodesk.Revit.DB.Electrical import ElectricalLoadClassification
from pyrevit import forms, script
from pyrevit.forms import Reactive, reactive

doc = __revit__.ActiveUIDocument.Document
output = script.get_output()


def log(text):
    try:
        output.print_md(text)
    except Exception:
        pass

KEEP = "(keep per instance)"                 # classification choice
BULK_KEEP = "(keep current)"                 # same, in the bulk dropdown
# standard names: every load / classification parameter linked to a power
# connector ends up with these names (new ones are created with them, old
# type or instance parameters with other names are renamed).
LOAD_PARAM = "Apparent Load (Instance)"
CLASS_PARAM = "Load Classification (Instance)"

POWER_CLASSES = (MEPSystemClassification.PowerBalanced,
                 MEPSystemClassification.PowerUnBalanced)


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def element_id_value(eid):
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def bip(element, name):
    b = getattr(BuiltInParameter, name, None)
    return element.get_Parameter(b) if b is not None else None


def spec_of(fp):
    try:
        return fp.Definition.GetDataType()
    except Exception:
        return None


def load_class_spec():
    return SpecTypeId.Reference.LoadClassification


def has_power_connector(inst):
    mep = inst.MEPModel
    if mep is None or mep.ConnectorManager is None:
        return False
    for c in mep.ConnectorManager.Connectors:
        try:
            if c.Domain == Domain.DomainElectrical:
                return True
        except Exception:
            pass
    return False


class KeepProjectValues(IFamilyLoadOptions):

    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        overwriteParameterValues.Value = False
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source,
                            overwriteParameterValues):
        source.Value = FamilySource.Family
        overwriteParameterValues.Value = False
        return True


def family_instances(fam):
    fid = element_id_value(fam.Id)
    return [i for i in FilteredElementCollector(doc).OfClass(FamilyInstance)
            .WhereElementIsNotElementType()
            if i.Symbol is not None
            and element_id_value(i.Symbol.Family.Id) == fid]


# ----------------------------------------------------------------------------
# analysis of one family
# ----------------------------------------------------------------------------
def describe(assoc):
    """(state, text) for a connector value's driving parameter."""
    if assoc is None:
        return "fixed", "Fixed on connector"
    if assoc.Formula:
        return "formula", "Formula  %s = %s" % (assoc.Definition.Name,
                                               assoc.Formula)
    if assoc.IsInstance:
        return "instance", "Instance  " + assoc.Definition.Name
    return "type", "Type  " + assoc.Definition.Name


def loose_instance_load_params(fm, linked_names):
    """Instance Apparent Power parameters not driving any connector."""
    result = []
    for fp in fm.Parameters:
        if fp.Definition.Name in linked_names or not fp.IsInstance:
            continue
        if fp.Formula:
            continue
        if spec_of(fp) == SpecTypeId.ApparentPower:
            result.append(fp)
    return result


PHASE_BIPS = ("RBS_ELEC_APPARENT_LOAD_PHASE1", "RBS_ELEC_APPARENT_LOAD_PHASE2",
              "RBS_ELEC_APPARENT_LOAD_PHASE3")


def can_link(fm, prm):
    try:
        return prm is not None and fm.CanElementParameterBeAssociated(prm)
    except Exception:
        return False


def load_targets(fm, ce):
    """Connector load parameters that CAN be linked to a family parameter.

    Power - Balanced   : [("", Apparent Load)]
    Power - Unbalanced : the total Apparent Load is calculated by Revit and
                         cannot be linked -> [("Ph1", Apparent Load Phase 1),
                         ...] for the connector's number of poles.
    """
    total = bip(ce, "RBS_ELEC_APPARENT_LOAD")
    if can_link(fm, total):
        return [("", "RBS_ELEC_APPARENT_LOAD", total)]
    phases = []
    for i, name in enumerate(PHASE_BIPS):
        prm = bip(ce, name)
        if prm is None:
            prm = ce.LookupParameter("Apparent Load Phase %d" % (i + 1))
        if can_link(fm, prm):
            phases.append(("Ph%d" % (i + 1), name, prm))
    poles_p = bip(ce, "RBS_ELEC_NUMBER_OF_POLES")
    poles = poles_p.AsInteger() if poles_p is not None else 0
    if poles and len(phases) > poles:
        phases = phases[:poles]
    return phases


def find_target(fm, ce, bip_name, suffix):
    for t in load_targets(fm, ce):
        if t[1] == bip_name and t[0] == suffix:
            return t[2]
    return None


def power_connectors(fdoc):
    out = []
    for ce in FilteredElementCollector(fdoc).OfClass(ConnectorElement):
        try:
            if ce.SystemClassification in POWER_CLASSES:
                out.append(ce)
        except Exception:
            pass
    return out


def standard_name_map(fm, power_ces):
    """{current name: standard name} for the load / classification family
    parameters linked to the power connectors that do not have the standard
    name yet. Shared parameters cannot be renamed and are left out."""
    wanted = {}
    multi = len(power_ces) > 1
    for i, ce in enumerate(power_ces):
        tag = (" C%d" % (i + 1)) if multi else ""
        by_param = {}
        order = []
        for suffix, bip_name, prm in load_targets(fm, ce):
            a = fm.GetAssociatedFamilyParameter(prm)
            if a is None or a.IsShared:
                continue
            name = a.Definition.Name
            if name not in by_param:
                order.append(name)
            by_param.setdefault(name, []).append(suffix)
        if len(order) == 1:
            wanted.setdefault(order[0], LOAD_PARAM + tag)
        else:
            for name in order:
                sfx = [x for x in by_param[name] if x]
                wanted.setdefault(name, LOAD_PARAM + " " + "+".join(sfx) +
                                  tag)
        lc_p = bip(ce, "RBS_ELEC_LOAD_CLASSIFICATION")
        a = fm.GetAssociatedFamilyParameter(lc_p) if lc_p else None
        if a is not None and not a.IsShared:
            wanted.setdefault(a.Definition.Name, CLASS_PARAM + tag)
    return dict((k, v) for k, v in wanted.items() if k != v)


def rename_to_standard(fm, power_ces):
    """Rename linked parameters to the standard names. Returns
    ({old: new}, notes)."""
    done, notes = {}, []
    for old, new in sorted(standard_name_map(fm, power_ces).items()):
        fp = fm.get_Parameter(old)
        if fp is None:
            continue
        if fm.get_Parameter(new) is not None:
            notes.append("Rename: '%s' kept - a parameter '%s' already "
                         "exists" % (old, new))
            continue
        fm.RenameParameter(fp, new)
        done[old] = new
        notes.append("Rename: '%s' ➜ '%s'" % (old, new))
    return done, notes


def analyse_family(fam):
    """List of connector dicts (power connectors only)."""
    fdoc = doc.EditFamily(fam)
    result = []
    try:
        fm = fdoc.FamilyManager
        conns = [ce for ce in FilteredElementCollector(fdoc)
                 .OfClass(ConnectorElement)]
        linked = set()
        for ce in conns:
            prms = [t[2] for t in load_targets(fm, ce)]
            prms.append(bip(ce, "RBS_ELEC_LOAD_CLASSIFICATION"))
            for prm in prms:
                a = fm.GetAssociatedFamilyParameter(prm) if prm else None
                if a is not None:
                    linked.add(a.Definition.Name)
        loose = [fp.Definition.Name
                 for fp in loose_instance_load_params(fm, linked)]
        renames = standard_name_map(fm, power_connectors(fdoc))
        for ce in conns:
            try:
                if ce.SystemClassification not in POWER_CLASSES:
                    continue
            except Exception:
                continue
            targets = load_targets(fm, ce)
            lc_p = bip(ce, "RBS_ELEC_LOAD_CLASSIFICATION")

            va_targets = []
            for suffix, bip_name, prm in targets:
                a = fm.GetAssociatedFamilyParameter(prm)
                st, txt = describe(a)
                va_targets.append({
                    "suffix": suffix, "bip": bip_name, "state": st,
                    "assoc": a.Definition.Name if a else None,
                    "value": prm.AsDouble()})
            if not va_targets:
                va_state, va_text = "na", "Load cannot be linked"
            else:
                va_state = worst([t["state"] for t in va_targets])
                names = sorted(set(t["assoc"] for t in va_targets
                                   if t["assoc"]))
                if va_state == "fixed":
                    va_text = "Fixed on connector"
                else:
                    va_text = describe(None)[1] if not names else \
                        "%s  %s" % ({"instance": "Instance", "type": "Type",
                                     "formula": "Formula"}.get(va_state,
                                                               va_state),
                                    ", ".join(names))
                if targets[0][0]:
                    va_text += "  (per phase: %s)" % ", ".join(
                        t[0] for t in targets)
            single = len(va_targets) == 1
            if va_state == "fixed" and len(loose) == 1 and single:
                va_state = "loose"
                va_text = "Fixed - unlinked instance '%s' found" % loose[0]

            lc_current = ""
            try:
                lc_el = fdoc.GetElement(lc_p.AsElementId())
                lc_current = lc_el.Name if lc_el is not None else ""
            except Exception:
                pass
            if can_link(fm, lc_p):
                lc_a = fm.GetAssociatedFamilyParameter(lc_p)
                lc_state, lc_text = describe(lc_a)
                if lc_state == "fixed":
                    lc_text = "Fixed on connector  = %s" % (
                        lc_current or "(empty)")
            else:
                lc_a = None
                lc_state, lc_text = "na", "Cannot be linked"

            result.append({
                "connector_id": element_id_value(ce.Id),
                "va_state": va_state, "va_text": va_text,
                "va_targets": va_targets,
                "va_names": sorted(set(t["assoc"] for t in va_targets
                                       if t["state"] == "type")),
                "lc_state": lc_state, "lc_text": lc_text,
                "lc_name": lc_a.Definition.Name if lc_a else None,
                "lc_current": lc_current,
                "loose": loose[0] if len(loose) == 1 else None,
                "renames": renames,
                "sys_text": ("Power - Balanced"
                             if ce.SystemClassification ==
                             MEPSystemClassification.PowerBalanced
                             else "Power - Unbalanced"),
                "poles": (bip(ce, "RBS_ELEC_NUMBER_OF_POLES").AsInteger()
                          if bip(ce, "RBS_ELEC_NUMBER_OF_POLES") else 0),
                "volts": (UnitUtils.ConvertFromInternalUnits(
                    bip(ce, "RBS_ELEC_VOLTAGE").AsDouble(), UnitTypeId.Volts)
                    if bip(ce, "RBS_ELEC_VOLTAGE") else 0.0),
            })
    finally:
        fdoc.Close(False)
    return result


ACTION_STATES = ("type", "fixed", "loose")


def plan_text(connectors):
    parts = []
    for c in connectors:
        for key, label in (("va", "Load"), ("lc", "Class")):
            st = c[key + "_state"]
            if st == "type":
                parts.append("%s: make instance + copy values" % label)
            elif st == "loose":
                parts.append("%s: link '%s'" % (label, c["loose"]))
            elif st == "fixed":
                parts.append("%s: new instance param + link" % label)
            elif st == "na":
                parts.append("%s: cannot be linked (skipped)" % label)
    return "; ".join(parts) if parts else "Nothing to do"


# ----------------------------------------------------------------------------
# conversion of one family
# ----------------------------------------------------------------------------
def record_type_values(fam, connectors):
    """{type id: {param name: value}} - current PROJECT values of the type
    parameters about to become instance parameters."""
    names = set()
    for c in connectors:
        for name in c.get("va_names", []):
            names.add(name)
        if c["lc_state"] == "type":
            names.add(c["lc_name"])
    values = {}
    for sid in fam.GetFamilySymbolIds():
        sym = doc.GetElement(sid)
        vals = {}
        for name in names:
            p = sym.LookupParameter(name)
            if p is None or not p.HasValue:
                continue
            if p.StorageType == StorageType.Double:
                vals[name] = p.AsDouble()
            elif p.StorageType == StorageType.ElementId:
                vals[name] = p.AsElementId()
        values[element_id_value(sid)] = vals
    return values


def unique_name(fm, base):
    existing = set(fp.Definition.Name for fp in fm.Parameters)
    if base not in existing:
        return base
    n = 2
    while "%s_%d" % (base, n) in existing:
        n += 1
    return "%s_%d" % (base, n)


class CollectErrors(IFailuresPreprocessor):
    """Roll back silently on errors and keep their text (no Revit dialog)."""

    def __init__(self):
        self.messages = []

    def PreprocessFailures(self, accessor):
        has_error = False
        for f in accessor.GetFailureMessages():
            if f.GetSeverity() == FailureSeverity.Warning:
                accessor.DeleteWarning(f)
            else:
                has_error = True
                self.messages.append(f.GetDescriptionText())
        if has_error:
            return FailureProcessingResult.ProceedWithRollBack
        return FailureProcessingResult.Continue


def start_quiet(t):
    collector = CollectErrors()
    t.Start()
    opts = t.GetFailureHandlingOptions()
    opts.SetFailuresPreprocessor(collector)
    opts.SetClearAfterRollback(True)
    t.SetFailureHandlingOptions(opts)
    return collector


def commit_or_raise(t, collector, what):
    status = t.Commit()
    if status != TransactionStatus.Committed:
        raise Exception("%s rolled back by Revit: %s" % (
            what, "; ".join(collector.messages) or str(status)))


def project_classifications():
    return sorted(set(lc.Name for lc in FilteredElementCollector(doc)
                      .OfClass(ElectricalLoadClassification)))


def classification_id(document, name, create=True):
    """Id of the load classification called name (created if missing)."""
    for lc in FilteredElementCollector(document).OfClass(
            ElectricalLoadClassification):
        if lc.Name == name:
            return lc.Id
    if not create:
        return None
    return ElectricalLoadClassification.Create(document, name).Id


def new_instance_param(fm, base, spec, conn_param, fp=None, value=None):
    """Create an instance parameter (or reuse fp), give it the connector's
    value for every type and link it to the connector parameter."""
    if conn_param is None:
        raise Exception("connector parameter for %s not found" % base)
    if not can_link(fm, conn_param):
        raise Exception("Revit does not allow linking '%s' on this "
                        "connector" % conn_param.Definition.Name)
    if fp is None:
        fp = fm.get_Parameter(base)
    if fp is None or not fp.IsInstance or spec_of(fp) != spec:
        fp = fm.AddParameter(unique_name(fm, base), GroupTypeId.ElectricalLoads,
                             spec, True)
    if value is None:
        if conn_param.StorageType == StorageType.ElementId:
            value = conn_param.AsElementId()
        else:
            value = conn_param.AsDouble()
    if isinstance(value, ElementId) and \
            element_id_value(value) <= 0:
        raise Exception("the connector has no load classification - choose "
                        "one in the SET CLASSIFICATION column")
    # give the parameter its value in every type FIRST, then link it: the
    # connector takes the parameter's value when they are linked, and an
    # empty load classification is not allowed
    for ftype in list(fm.Types):
        fm.CurrentType = ftype
        fm.Set(fp, value)
    fm.AssociateElementParameterToFamilyParameter(conn_param, fp)
    return fp


def ownership_problem(fam):
    """Text if another user owns the family in a workshared model."""
    if not doc.IsWorkshared:
        return None
    try:
        status = WorksharingUtils.GetCheckoutStatus(doc, fam.Id)
        if str(status) == "OwnedByOtherUser":
            info = WorksharingUtils.GetWorksharingTooltipInfo(doc, fam.Id)
            return ("family is owned by %s - ask them to Synchronize / "
                    "relinquish, then try again" % info.Owner)
    except Exception:
        pass
    return None


def ensure_type(fm, fam):
    """Families without a named type have no current type: create one."""
    if fm.CurrentType is None and fm.Types.Size == 0:
        fm.NewType(fam.Name)


def convert_family(fam, connectors, class_choice=KEEP):
    """Edit + reload one family. Returns list of messages. Raises with the
    step that failed."""
    problem = ownership_problem(fam)
    if problem:
        raise Exception(problem)

    notes = []
    step = "open family"
    fdoc = doc.EditFamily(fam)
    t = None
    try:
        fm = fdoc.FamilyManager
        t = Transaction(fdoc, "Load parameters to instance")
        collector = start_quiet(t)
        ensure_type(fm, fam)
        class_param = None
        made_instance = set()
        for info in connectors:
            ce = fdoc.GetElement(ElementId(info["connector_id"]))
            if ce is None:
                raise Exception("connector %s not found in family"
                                % info["connector_id"])
            # ---------------- apparent load ----------------
            for tgt in info["va_targets"]:
                if tgt["state"] != "type":
                    continue
                name = tgt["assoc"]
                if name in made_instance:
                    continue
                step = "make '%s' instance" % name
                fp = fm.get_Parameter(name)
                if fp is None:
                    raise Exception("parameter '%s' not found" % name)
                if not fp.IsInstance:
                    fm.MakeInstance(fp)
                made_instance.add(name)
                notes.append("Load: '%s' made instance" % name)

            fixed = [tg for tg in info["va_targets"] if tg["state"] == "fixed"]
            if info["va_state"] == "loose" and len(info["va_targets"]) == 1:
                tgt = info["va_targets"][0]
                step = "link '%s' to connector" % info["loose"]
                prm = find_target(fm, ce, tgt["bip"], tgt["suffix"])
                fm.AssociateElementParameterToFamilyParameter(
                    prm, fm.get_Parameter(info["loose"]))
                notes.append("Load: linked existing '%s'" % info["loose"])
            elif fixed:
                step = "create + link Load parameter"
                values = set(round(tg["value"], 6) for tg in fixed)
                if len(fixed) == 1 or len(values) == 1:
                    # one parameter drives the load (all phases the same)
                    base = LOAD_PARAM
                    fp = None
                    for tg in fixed:
                        prm = find_target(fm, ce, tg["bip"], tg["suffix"])
                        fp = new_instance_param(
                            fm, base, SpecTypeId.ApparentPower, prm, fp)
                    notes.append("Load: new instance '%s' linked to %s"
                                 % (fp.Definition.Name,
                                    ", ".join("Apparent Load " +
                                              (tg["suffix"] or "")
                                              for tg in fixed)))
                else:
                    for tg in fixed:
                        prm = find_target(fm, ce, tg["bip"], tg["suffix"])
                        fp = new_instance_param(
                            fm, LOAD_PARAM + " " + tg["suffix"],
                            SpecTypeId.ApparentPower, prm)
                        notes.append("Load: new instance '%s' linked to "
                                     "Apparent Load %s"
                                     % (fp.Definition.Name, tg["suffix"]))

            # ---------------- load classification ----------------
            state = info["lc_state"]
            conn_param = bip(ce, "RBS_ELEC_LOAD_CLASSIFICATION")
            if state == "type":
                name = info["lc_name"]
                if name not in made_instance:
                    step = "make '%s' instance" % name
                    fp = fm.get_Parameter(name)
                    if fp is None:
                        raise Exception("parameter '%s' not found" % name)
                    if not fp.IsInstance:
                        fm.MakeInstance(fp)
                    made_instance.add(name)
                    notes.append("Classification: '%s' made instance"
                                 % name)
                class_param = name
            elif state == "fixed":
                step = "create + link Classification parameter"
                value = None
                if class_choice != KEEP:
                    value = classification_id(fdoc, class_choice)
                fp = new_instance_param(fm, CLASS_PARAM, load_class_spec(),
                                        conn_param, value=value)
                class_param = fp.Definition.Name
                notes.append("Classification: new instance '%s' linked%s"
                             % (class_param, "" if class_choice == KEEP
                                else " (= %s)" % class_choice))
            elif state == "instance":
                class_param = info["lc_name"]
            elif state == "na":
                notes.append("Classification: cannot be linked on this "
                             "connector - left as it is")
        step = "rename parameters to standard names"
        renames, rnotes = rename_to_standard(fm, power_connectors(fdoc))
        notes.extend(rnotes)
        if class_param in renames:
            class_param = renames[class_param]
        step = "commit family changes"
        commit_or_raise(t, collector, "family changes")
        step = "load family into project"
        loaded = fdoc.LoadFamily(doc, KeepProjectValues())
        if loaded is None:
            raise Exception("Revit did not load the family back")
    except Exception as err:
        if t is not None and t.HasStarted() and not t.HasEnded():
            t.RollBack()
        try:
            fdoc.Close(False)
        except Exception:
            pass
        raise Exception("%s failed: %s" % (step, err))
    try:
        fdoc.Close(False)
    except Exception:
        pass
    return notes, class_param, renames


def set_instance_classification(fam, param_name, class_name):
    """Set the chosen load classification on every instance."""
    lc_id = classification_id(doc, class_name, create=False)
    if lc_id is None:
        raise Exception("load classification '%s' not in the project"
                        % class_name)
    n = 0
    t = Transaction(doc, "Set load classification - %s" % fam.Name)
    t.Start()
    try:
        for inst in family_instances(fam):
            p = inst.LookupParameter(param_name)
            if p is None or p.IsReadOnly:
                continue
            try:
                p.Set(lc_id)
                n += 1
            except Exception:
                pass
        t.Commit()
    except Exception:
        t.RollBack()
        raise
    return n


def kva_to_internal(value_kva):
    return UnitUtils.ConvertToInternalUnits(value_kva * 1000.0,
                                            UnitTypeId.VoltAmperes)


def set_instance_loads(fam, connectors, value_kva, only_ids=None):
    """Write the load (kVA, total per instance) into the instance load
    parameters. Per-phase parameters share the load equally. Returns
    (instances set, instances skipped)."""
    plan = []          # (param name, share of the total)
    for c in connectors:
        if c["va_state"] != "instance":
            continue
        n_targets = len(c["va_targets"]) or 1
        counts = {}
        for tg in c["va_targets"]:
            if tg["assoc"]:
                counts[tg["assoc"]] = counts.get(tg["assoc"], 0) + 1
        for name in counts:
            # one parameter linked to k of n phases gets 1/n of the load
            plan.append((name, 1.0 / n_targets))
    if not plan:
        raise Exception("load is not an instance parameter yet - convert "
                        "the family first")
    total = kva_to_internal(value_kva)
    done, skipped = 0, 0
    t = Transaction(doc, "Set instance load - %s" % fam.Name)
    t.Start()
    try:
        for inst in family_instances(fam):
            if only_ids is not None and \
                    element_id_value(inst.Id) not in only_ids:
                continue
            ok = True
            for name, share in plan:
                p = inst.LookupParameter(name)
                try:
                    if p is None or p.IsReadOnly:
                        raise Exception()
                    p.Set(total * share)
                except Exception:
                    ok = False
            if ok:
                done += 1
            else:
                skipped += 1
        t.Commit()
    except Exception:
        t.RollBack()
        raise
    return done, skipped


def verify_family(fam):
    """Re-read the family: (problems, fresh connector list)."""
    problems = []
    fresh = analyse_family(fam)
    for c in fresh:
        for key, label in (("va", "Apparent Load"),
                           ("lc", "Load Classification")):
            if c[key + "_state"] not in ("instance", "formula", "na"):
                problems.append("%s is still %s" % (label,
                                                    c[key + "_text"]))
    return problems, fresh


def copy_type_values(fam, recorded, renames=None):
    """Give every instance the value its type had before the conversion."""
    renames = renames or {}
    n = 0
    t = Transaction(doc, "Copy type load values to instances - %s"
                    % fam.Name)
    t.Start()
    try:
        skipped = 0
        for inst in family_instances(fam):
            vals = recorded.get(element_id_value(inst.Symbol.Id), {})
            for name, value in vals.items():
                p = inst.LookupParameter(renames.get(name, name))
                if p is None or p.IsReadOnly:
                    skipped += 1
                    continue
                try:
                    p.Set(value)
                    n += 1
                except Exception:
                    skipped += 1
        t.Commit()
        if skipped:
            log("- %d instance values could not be set (read-only, in a "
                "group, or owned by another user)" % skipped)
    except Exception:
        t.RollBack()
        raise
    return n


# ----------------------------------------------------------------------------
# rows for the window
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# loads in the project (for "before" values and the panel load impact)
# ----------------------------------------------------------------------------
def kva(internal):
    return UnitUtils.ConvertFromInternalUnits(
        internal or 0.0, UnitTypeId.VoltAmperes) / 1000.0


def va_text(internal):
    return "{:,.0f} VA".format(kva(internal) * 1000.0)


def _conn_value(info, bip_name):
    try:
        v = info.GetConnectorParameterValue(
            ElementId(getattr(BuiltInParameter, bip_name)))
        return getattr(v, "Value", None)
    except Exception:
        return None


def _param_text(el, bip_name):
    p = bip(el, bip_name)
    if p is None or not p.HasValue:
        return ""
    try:
        return p.AsString() or p.AsValueString() or ""
    except Exception:
        return ""


def level_name(inst):
    try:
        lid = inst.LevelId
        if lid is not None and element_id_value(lid) > 0:
            return doc.GetElement(lid).Name
    except Exception:
        pass
    for name in ("INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM", "FAMILY_LEVEL_PARAM",
                 "INSTANCE_REFERENCE_LEVEL_PARAM"):
        p = bip(inst, name)
        if p is not None and p.HasValue:
            txt = p.AsValueString()
            if txt:
                return txt
    return ""


def circuit_text(inst):
    panel = _param_text(inst, "RBS_ELEC_CIRCUIT_PANEL_PARAM")
    number = _param_text(inst, "RBS_ELEC_CIRCUIT_NUMBER")
    if panel and number:
        return "%s / %s" % (panel, number)
    return panel or number or "not circuited"


def project_family_loads():
    """{family id: {"by_class": {classification: kVA}, "count": n,
    "types": {type id: {"name": type name, "items": [instance dicts]}}}}"""
    names = {}
    result = {}
    for inst in FilteredElementCollector(doc).OfClass(FamilyInstance) \
            .WhereElementIsNotElementType():
        sym = inst.Symbol
        mep = inst.MEPModel
        if sym is None or mep is None or mep.ConnectorManager is None:
            continue
        entry = None
        inst_classes = []
        for c in mep.ConnectorManager.Connectors:
            try:
                if c.Domain != Domain.DomainElectrical:
                    continue
                info = c.GetMEPConnectorInfo()
            except Exception:
                continue
            load = _conn_value(info, "RBS_ELEC_APPARENT_LOAD")
            if load is None:
                continue
            if not load:
                load = sum((_conn_value(info, b) or 0.0) for b in PHASE_BIPS)
            lc = _conn_value(info, "RBS_ELEC_LOAD_CLASSIFICATION")
            key = element_id_value(lc) if isinstance(lc, ElementId) else -1
            if key not in names:
                el = doc.GetElement(lc) if key > 0 else None
                names[key] = el.Name if el is not None else "(none)"
            if entry is None:
                entry = result.setdefault(
                    element_id_value(sym.Family.Id),
                    {"by_class": {}, "count": 0})
                entry["count"] += 1
            cname = names[key]
            entry["by_class"][cname] = entry["by_class"].get(cname, 0.0) + \
                kva(load)
            if cname not in inst_classes:
                inst_classes.append(cname)
        if entry is not None:
            grp = entry.setdefault("types", {}).setdefault(
                element_id_value(sym.Id),
                {"name": _param_text(sym, "SYMBOL_NAME_PARAM") or
                 getattr(sym, "Name", "") or "?", "items": []})
            grp["items"].append({
                "id": element_id_value(inst.Id),
                "level": level_name(inst),
                "cls": " + ".join(sorted(inst_classes)),
                "comment": _param_text(inst, "ALL_MODEL_INSTANCE_COMMENTS"),
                "circuit": circuit_text(inst),
            })
    return result


def type_groups(types):
    """Per-type classification breakdown, mixed types first."""
    groups = []
    for tid, g in types.items():
        counts = {}
        for it in g["items"]:
            counts[it["cls"]] = counts.get(it["cls"], 0) + 1
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        main = ordered[0][0] if ordered else ""
        groups.append({
            "id": tid, "name": g["name"], "items": g["items"],
            "counts": ordered, "main": main,
            "mixed": len(ordered) > 1,
            "odd": [it for it in g["items"] if it["cls"] != main],
        })
    groups.sort(key=lambda g: (not g["mixed"], g["name"]))
    return groups


# ----------------------------------------------------------------------------
# before / after texts
# ----------------------------------------------------------------------------
def worst(states):
    for s in ("fixed", "loose", "type", "formula", "na", "instance"):
        if s in states:
            return s
    return "instance"


STATE_WORD = {"instance": "Instance", "type": "Type", "formula": "Formula",
              "fixed": "Fixed", "loose": "Fixed", "na": "Not linkable",
              "done": "Converted"}


def planned_load_param(c):
    fixed = [tg for tg in c["va_targets"] if tg["state"] == "fixed"]
    if len(fixed) <= 1:
        return LOAD_PARAM
    if len(set(round(tg["value"], 6) for tg in fixed)) == 1:
        return LOAD_PARAM
    return ", ".join(LOAD_PARAM + " " + tg["suffix"] for tg in fixed)


def std(c, name):
    """Name a parameter will have after Convert."""
    return c.get("renames", {}).get(name, name)


def fixed_values_text(c):
    vals = []
    for tg in c["va_targets"]:
        txt = va_text(tg["value"])
        if txt not in vals:
            vals.append(txt)
    phases = [tg["suffix"] for tg in c["va_targets"] if tg["suffix"]]
    out = " / ".join(vals) or "0 VA"
    if phases:
        out += " (%s)" % ", ".join(phases)
    return out


def load_before(c):
    st = c["va_state"]
    names = ", ".join(sorted(set(tg["assoc"] for tg in c["va_targets"]
                                 if tg["assoc"])))
    if st == "fixed":
        return "fixed", "Fixed " + fixed_values_text(c)
    if st == "loose":
        return "fixed", "Fixed %s  ·  '%s' unlinked" % (
            fixed_values_text(c), c["loose"])
    if st == "na":
        return "na", "Not linkable"
    return st, "%s · %s" % (STATE_WORD[st], names)


def load_after(c):
    st = c["va_state"]
    names = ", ".join(sorted(set(tg["assoc"] for tg in c["va_targets"]
                                 if tg["assoc"])))
    new_names = ", ".join(sorted(set(std(c, tg["assoc"])
                                     for tg in c["va_targets"]
                                     if tg["assoc"])))
    if st == "instance":
        if new_names != names:
            return "done", "Rename ➜ " + new_names
        return "instance", "no change"
    if st == "type":
        return "instance", "Instance · " + new_names
    if st == "fixed":
        return "instance", "Inst · " + planned_load_param(c)
    if st == "loose":
        return "instance", "Inst · %s (linked)" % std(c, c["loose"])
    if st == "formula":
        return "formula", "skipped (formula)"
    return "na", "skipped (cannot link)"


def class_before(c, classes):
    st = c["lc_state"]
    if classes:
        value = classes[0] if len(classes) == 1 else \
            "%d classifications" % len(classes)
    else:
        value = c["lc_current"] or "(empty)"
    if st == "na":
        return "na", "Not linkable · " + value
    word = {"instance": "Inst", "type": "Type", "fixed": "Fixed",
            "formula": "Formula"}.get(st, st)
    return st, "%s · %s" % (word, value)


def plan_text(connectors, class_choice=KEEP):
    parts = []
    for c in connectors:
        st = c["va_state"]
        if st == "type":
            parts.append("Load: make instance + copy values")
        elif st == "fixed":
            parts.append("Load: new %s + link" % planned_load_param(c))
        elif st == "loose":
            parts.append("Load: link '%s'" % c["loose"])
        st = c["lc_state"]
        if st == "type":
            parts.append("Class: make instance + copy values")
        elif st == "fixed":
            parts.append("Class: new %s + link" % CLASS_PARAM)
    renames = connectors[0].get("renames", {}) if connectors else {}
    for old, new in sorted(renames.items()):
        parts.append("Rename '%s' -> '%s'" % (old, new))
    if class_choice != KEEP:
        parts.append("Classification of all instances -> " + class_choice)
    return "; ".join(parts) if parts else "Nothing to do"


# ----------------------------------------------------------------------------
# rows
# ----------------------------------------------------------------------------
class FamRow(Reactive):

    on_change = None

    def __init__(self, fam, connectors, types, instances, loads):
        self.fam = fam
        self.connectors = connectors
        self.type_count = types
        self.set_loads(loads)
        self._checked = False
        self._family = fam.Name
        self._instances = instances
        self._class_choice = KEEP
        self.refresh_texts()

    def set_loads(self, loads):
        """Project loads / per-type classification data for this family."""
        self.loads_by_class = dict(loads.get("by_class", {}))
        self.classes = sorted(k for k, v in self.loads_by_class.items())
        self.groups = type_groups(loads.get("types", {}))
        self.mixed_types = len([g for g in self.groups if g["mixed"]])
        self.all_classes = sorted(set(c for g in self.groups
                                      for c, n in g["counts"]))
        self._search_extra = " ".join(
            "%s %s %s" % (it["comment"], it["cls"], it["id"])
            for g in self.groups for it in g["items"]).lower()

    def refresh_texts(self):
        c0 = self.connectors[0]
        more = len(self.connectors) - 1
        sub = "%d type%s · %s" % (self.type_count,
                                  "" if self.type_count == 1 else "s",
                                  c0["sys_text"].replace("-", "–"))
        if more:
            sub += " · %d power connectors" % (more + 1)
        self._sub_text = sub
        self._lb_state, self._lb_text = load_before(c0)
        self._la_state, self._la_text = load_after(c0)
        self._cb_state, self._cb_text = class_before(c0, self.classes)
        if self.mixed_types:
            self._cb_state = "mixed"
            self._cb_text = "Mixed · %d classifications" % len(
                self.all_classes)
        self._plan = plan_text(self.connectors, self._class_choice)

    def notify_all(self):
        for name in ("mixed_text", "mixed_vis", "sub_text", "lb_text",
                     "lb_state", "la_text",
                     "la_state", "cb_text", "cb_state", "plan",
                     "class_choice", "can_set_class"):
            try:
                self.OnPropertyChanged(name)
            except Exception:
                pass

    # -- logic ---------------------------------------------------------------
    @property
    def needs_family_edit(self):
        return any(c["va_state"] in ACTION_STATES or
                   c["lc_state"] in ACTION_STATES or c.get("renames")
                   for c in self.connectors)

    @property
    def load_is_instance(self):
        return any(c["va_state"] == "instance" for c in self.connectors)

    @property
    def needs_action(self):
        return self.needs_family_edit or (
            self._class_choice != KEEP and self.can_set_class)

    @property
    def overall(self):
        st = worst([c["va_state"] for c in self.connectors] +
                   [c["lc_state"] for c in self.connectors])
        return "fixed" if st == "loose" else st

    def status_match(self, status):
        states = set([c["va_state"] for c in self.connectors] +
                     [c["lc_state"] for c in self.connectors])
        if status == "Needs change":
            return self.needs_action
        if status == "Fixed / not linked":
            return bool(states & set(("fixed", "loose")))
        if status == "Type parameter":
            return "type" in states
        if status == "Already instance":
            return states <= set(("instance", "done"))
        if status == "Formula / skipped":
            return bool(states & set(("formula", "na")))
        if status == "Mixed classification in a type":
            return self.mixed_types > 0
        return True

    def matches(self, text):
        text = (text or "").lower()
        if not text:
            return True
        hay = " ".join([self._family, self._lb_text, self._la_text,
                        self._cb_text] + self.classes).lower()
        return text in hay or text in self._search_extra

    # -- bound properties ----------------------------------------------------
    @reactive
    def checked(self):
        return self._checked

    @checked.setter
    def checked(self, value):
        self._checked = bool(value)
        if FamRow.on_change is not None:
            FamRow.on_change()

    @reactive
    def family(self):
        return self._family

    @reactive
    def sub_text(self):
        return self._sub_text

    @reactive
    def mixed_text(self):
        n = self.mixed_types
        if not n:
            return ""
        return "%d type%s mixed" % (n, "" if n == 1 else "s")

    @reactive
    def mixed_vis(self):
        return Visibility.Visible if self.mixed_types else \
            Visibility.Collapsed

    @reactive
    def instances(self):
        return "{:,}".format(self._instances)

    @reactive
    def lb_text(self):
        return self._lb_text

    @reactive
    def lb_state(self):
        return self._lb_state

    @reactive
    def la_text(self):
        return self._la_text

    @reactive
    def la_state(self):
        return self._la_state

    @reactive
    def cb_text(self):
        return self._cb_text

    @reactive
    def cb_state(self):
        return self._cb_state

    @reactive
    def plan(self):
        return self._plan

    @reactive
    def can_set_class(self):
        return any(c["lc_state"] in ("instance", "type", "fixed", "done")
                   for c in self.connectors)

    @reactive
    def class_options(self):
        return CLASS_OPTIONS

    @reactive
    def class_choice(self):
        return self._class_choice

    @class_choice.setter
    def class_choice(self, value):
        self._class_choice = str(value) if value else KEEP
        self._plan = plan_text(self.connectors, self._class_choice)
        try:
            self.OnPropertyChanged("plan")
        except Exception:
            pass
        if FamRow.on_change is not None:
            FamRow.on_change(self)


CLASS_OPTIONS = List[str]()


def collect_rows():
    CLASS_OPTIONS.Clear()
    CLASS_OPTIONS.Add(KEEP)
    for name in project_classifications():
        CLASS_OPTIONS.Add(name)

    fams = {}
    for inst in FilteredElementCollector(doc).OfClass(FamilyInstance) \
            .WhereElementIsNotElementType():
        sym = inst.Symbol
        if sym is None or not has_power_connector(inst):
            continue
        fam = sym.Family
        if fam is None or not fam.IsEditable or fam.IsInPlace:
            continue
        e = fams.setdefault(element_id_value(fam.Id),
                            {"family": fam, "types": set(), "count": 0})
        e["types"].add(element_id_value(sym.Id))
        e["count"] += 1

    loads = project_family_loads()
    rows = []
    with forms.ProgressBar(title="Checking families ({value} of {max_value})",
                           cancellable=True) as pb:
        entries = sorted(fams.values(), key=lambda e: e["family"].Name)
        for n, e in enumerate(entries):
            if pb.cancelled:
                break
            pb.update_progress(n + 1, len(entries))
            try:
                conns = analyse_family(e["family"])
            except Exception:
                continue
            if conns:
                rows.append(FamRow(
                    e["family"], conns, len(e["types"]), e["count"],
                    loads.get(element_id_value(e["family"].Id), {})))
    return rows


# ----------------------------------------------------------------------------
# window
# ----------------------------------------------------------------------------
from System.Windows import GridLength, GridUnitType, Thickness, \
    HorizontalAlignment, VerticalAlignment, TextWrapping, FontWeights, \
    CornerRadius, TextTrimming
from System.Windows.Controls import Grid, ColumnDefinition, TextBlock, \
    Border, StackPanel, Orientation, WrapPanel
from System.Windows.Shapes import Ellipse
from System.Windows import FontStyles
import io
from System.Windows.Media import BrushConverter

_BC = BrushConverter()


def brush(hex_color):
    return _BC.ConvertFromString(hex_color)


STATUS_OPTIONS = ["All", "Needs change", "Fixed / not linked",
                  "Type parameter", "Already instance", "Formula / skipped",
                  "Mixed classification in a type"]
SEGMENT_COLORS = ["#4F46E5", "#0EA5E9", "#F59E0B", "#10B981", "#EC4899",
                  "#8B5CF6", "#EF4444", "#14B8A6", "#64748B"]


class SetupWindow(forms.WPFWindow):

    def __init__(self, rows):
        forms.WPFWindow.__init__(
            self, os.path.join(os.path.dirname(__file__), "ui.xaml"))
        self.rows = rows
        self.current = None
        FamRow.on_change = self.on_row_change
        self.subtitle_tb.Text = "%s  ·  connector Apparent Load & Load " \
                                "Classification" % doc.Title

        self.bulk_class_cb.ItemsSource = [BULK_KEEP] + \
            [c for c in CLASS_OPTIONS if c != KEEP]
        self.bulk_class_cb.SelectedIndex = 0
        classes = sorted(set(c for r in rows for c in r.classes))
        self.class_filter_cb.ItemsSource = ["Load classification: All"] + \
            classes
        self.class_filter_cb.SelectedIndex = 0
        self.status_filter_cb.ItemsSource = ["Status: " + s
                                             for s in STATUS_OPTIONS]
        self.status_filter_cb.SelectedIndex = 0
        self.set_step(2)
        self.refresh()
        self.show_detail(None)

    # -- header steps --------------------------------------------------------
    def set_step(self, n):
        for i in range(1, 5):
            b = getattr(self, "step%d" % i)
            t = getattr(self, "step%d_tb" % i)
            if i == n:
                b.Background = brush("#FFFFFF")
                t.Foreground = brush("#312E81")
            else:
                b.Background = brush("#22FFFFFF")
                t.Foreground = brush("#C7D2FE")

    # -- tiles / filter --------------------------------------------------------
    def refresh(self):
        rows = self.rows
        self.families_tb.Text = str(len(rows))
        self.instance_tb.Text = str(len([r for r in rows
                                         if r.overall in ("instance",
                                                          "done")]))
        self.type_tb.Text = str(len([r for r in rows
                                     if r.overall == "type"]))
        self.fixed_tb.Text = str(len([r for r in rows
                                      if r.overall == "fixed"]))
        mixed = [r for r in rows if r.mixed_types]
        self.mixed_tb.Text = str(len(mixed))
        n_types = sum(r.mixed_types for r in mixed)
        self.mixed_sub_tb.Text = "%s · %d type%s" % (
            "family" if len(mixed) == 1 else "families", n_types,
            "" if n_types == 1 else "s")
        weights = {"instance": 0, "type": 0, "fixed": 0}
        for r in rows:
            key = r.overall if r.overall in weights else "instance"
            weights[key] += r._instances
        total = float(sum(weights.values())) or 1.0
        self.model_tb.Text = "MODEL STATUS  ·  {:,} instances".format(
            int(total))
        for key, col, tb in (("instance", self.bar_inst, self.leg_inst),
                             ("type", self.bar_type, self.leg_type),
                             ("fixed", self.bar_fixed, self.leg_fixed)):
            share = weights[key] / total
            col.Width = GridLength(max(share, 0.0001), GridUnitType.Star)
            tb.Text = "%s %d%%" % (key.capitalize(), round(share * 100))
        self.apply_filter()
        self.update_footer()

    def apply_filter(self):
        text = (self.search_tb.Text or "").strip()
        self.search_hint.Visibility = (Visibility.Collapsed if text
                                       else Visibility.Visible)
        only = bool(self.only_action_cb.IsChecked)
        only_mixed = bool(self.mixed_only_cb.IsChecked)
        cls = self.class_filter_cb.SelectedIndex
        cls_name = self.class_filter_cb.SelectedItem if cls > 0 else None
        status = STATUS_OPTIONS[max(self.status_filter_cb.SelectedIndex, 0)]
        shown = ObservableCollection[object]()
        for r in self.rows:
            if not r.matches(text):
                continue
            if only and not r.needs_action:
                continue
            if only_mixed and not r.mixed_types:
                continue
            if cls_name and cls_name not in r.classes:
                continue
            if not r.status_match(status):
                continue
            shown.Add(r)
        self.rows_dg.ItemsSource = shown

    def update_footer(self):
        picked = [r for r in self.rows if r.checked]
        n = len(picked)
        self.selection_tb.Text = ("No family selected" if n == 0 else
                                  "%d %s selected" % (n, "family" if n == 1
                                                      else "families"))
        changes = len([r for r in picked if r._class_choice != KEEP])
        copies = sum(r._instances for r in picked
                     if any(c["va_state"] == "type" or c["lc_state"] == "type"
                            for c in r.connectors))
        if n:
            self.summary_tb.Text = (
                "{} classification change{}  ·  {:,} instances will get "
                "their type's value  ·  total load unchanged".format(
                    changes, "" if changes == 1 else "s", copies))
        else:
            self.summary_tb.Text = "Tick families, choose classifications, " \
                                   "preview, then convert."
        self.apply_btn.IsEnabled = n > 0
        self.preview_btn.IsEnabled = n > 0

    def on_row_change(self, row=None):
        self.update_footer()
        if row is not None and row is self.current:
            self.show_detail(row)

    # -- side panel ------------------------------------------------------------
    def show_detail(self, r):
        self.preview_panel.Visibility = Visibility.Collapsed
        if r is None:
            self.detail_panel.Visibility = Visibility.Collapsed
            self.empty_panel.Visibility = Visibility.Visible
            return
        self.empty_panel.Visibility = Visibility.Collapsed
        self.detail_panel.Visibility = Visibility.Visible
        self.current = r
        c = r.connectors[0]
        self.d_title.Text = r._family
        self.d_sub.Text = "%s  ·  %dP / %.0f V  ·  %s instances" % (
            c["sys_text"].replace("-", "–"), c["poles"], c["volts"],
            r.instances)
        self.show_mixed(r)

        load_names = sorted(set(tg["assoc"] for tg in c["va_targets"]
                                if tg["assoc"]))
        phases = [tg["suffix"] for tg in c["va_targets"] if tg["suffix"]]
        load_label = "Apparent Load" + (" " + ", ".join(phases)
                                        if phases else "")
        current_class = r.classes[0] if len(r.classes) == 1 else (
            ", ".join(r.classes) if r.classes else c["lc_current"] or
            "(empty)")

        # BEFORE
        params = []
        if load_names:
            params.append("%s (%s)" % (", ".join(load_names),
                                       STATE_WORD.get(c["va_state"],
                                                      "").lower()))
        if c["lc_name"]:
            params.append("%s (%s)" % (c["lc_name"],
                                       STATE_WORD.get(c["lc_state"],
                                                      "").lower()))
        self.b_param.Text = "\n".join(params) or "— none —"
        linked = c["va_state"] not in ("fixed", "loose", "na") and \
            c["lc_state"] not in ("fixed", "na")
        self.b_link.Text = ("✓ linked (%s)" % STATE_WORD.get(
            worst([c["va_state"], c["lc_state"]]), "").lower()) if linked \
            else "✕ not linked"
        self.b_link.Foreground = brush("#16A34A" if linked else "#E11D48")
        self.b_conn.Text = "%s = %s\nClassification = %s" % (
            load_label, fixed_values_text(c), current_class)

        # AFTER
        if c["va_state"] in ("instance", "type"):
            after_load = ", ".join(std(c, n) for n in load_names)
        elif c["va_state"] == "fixed":
            after_load = planned_load_param(c)
        elif c["va_state"] == "loose":
            after_load = std(c, c["loose"])
        else:
            after_load = None
        if c["lc_state"] in ("instance", "type"):
            after_class = std(c, c["lc_name"])
        elif c["lc_state"] == "fixed":
            after_class = CLASS_PARAM
        else:
            after_class = None
        new_class = r._class_choice if r._class_choice != KEEP else \
            current_class
        lines = []
        if after_load:
            lines.append("%s = %s" % (after_load, fixed_values_text(c)))
        if after_class:
            lines.append("%s = %s" % (after_class, new_class))
        self.a_param.Text = "\n".join(lines) or "— unchanged —"
        ok = bool(after_load or after_class)
        self.a_link.Text = "✓ linked to connector" if ok else \
            "formula / not linkable - unchanged"
        self.a_conn.Text = "%s ⟵ %s\nClassification ⟵ %s" % (
            load_label, "param" if after_load else "unchanged",
            "param" if after_class else "unchanged")

        self.build_impact(r)
        if any(cc["va_state"] == "type" or cc["lc_state"] == "type"
               for cc in r.connectors):
            self.d_note.Text = "Instance values after convert: %s instances " \
                               "get their type's value (copied)." % r.instances
        else:
            self.d_note.Text = "Instance values after convert: current " \
                               "values kept (%s instances)." % r.instances

    # -- mixed classifications ------------------------------------------------
    def _text(self, text, size=12, color="#0F172A", bold=False,
              italic=False, wrap=False):
        t = TextBlock()
        t.Text = text
        t.FontSize = size
        t.Foreground = brush(color)
        if bold:
            t.FontWeight = FontWeights.SemiBold
        if italic:
            t.FontStyle = FontStyles.Italic
        t.VerticalAlignment = VerticalAlignment.Center
        if wrap:
            t.TextWrapping = TextWrapping.Wrap
        else:
            t.TextTrimming = TextTrimming.CharacterEllipsis
        return t

    def _pill(self, text, bg, dot, fg):
        b = Border()
        b.CornerRadius = CornerRadius(10)
        b.Background = brush(bg)
        b.Padding = Thickness(9, 2, 9, 2)
        b.HorizontalAlignment = HorizontalAlignment.Right
        sp = StackPanel()
        sp.Orientation = Orientation.Horizontal
        e = Ellipse()
        e.Width = e.Height = 7
        e.Fill = brush(dot)
        e.Margin = Thickness(0, 0, 6, 0)
        e.VerticalAlignment = VerticalAlignment.Center
        sp.Children.Add(e)
        sp.Children.Add(self._text(text, 11, fg, bold=True))
        b.Child = sp
        return b

    def class_color(self, r, name):
        try:
            i = r.all_classes.index(name)
        except ValueError:
            i = len(SEGMENT_COLORS) - 1
        return SEGMENT_COLORS[i % len(SEGMENT_COLORS)]

    def type_card(self, r, g):
        mixed = g["mixed"]
        card = Border()
        card.CornerRadius = CornerRadius(10)
        card.BorderThickness = Thickness(1)
        card.Background = brush("#FAF5FF" if mixed else "#F0FDF4")
        card.BorderBrush = brush("#E9D5FF" if mixed else "#BBF7D0")
        card.Padding = Thickness(12, 10, 12, 10)
        card.Margin = Thickness(0, 0, 0, 8)
        sp = StackPanel()
        head = Grid()
        head.ColumnDefinitions.Add(ColumnDefinition())
        cd = ColumnDefinition()
        cd.Width = GridLength.Auto
        head.ColumnDefinitions.Add(cd)
        head.Children.Add(self._text("%s  ·  %d instances" % (
            g["name"], len(g["items"])), 12.5, bold=True))
        pill = self._pill("Mixed", "#F3E8FF", "#9333EA", "#7E22CE") \
            if mixed else self._pill("All same", "#DCFCE7", "#16A34A",
                                     "#15803D")
        Grid.SetColumn(pill, 1)
        head.Children.Add(pill)
        sp.Children.Add(head)
        # stacked bar
        bar_b = Border()
        bar_b.CornerRadius = CornerRadius(5)
        bar_b.Height = 10
        bar_b.Margin = Thickness(0, 7, 0, 6)
        bar_b.ClipToBounds = True
        bar_b.Background = brush("#F1F5F9")
        bar = Grid()
        for i, (name, n) in enumerate(g["counts"]):
            col = ColumnDefinition()
            col.Width = GridLength(n, GridUnitType.Star)
            bar.ColumnDefinitions.Add(col)
            seg = Border()
            seg.Background = brush(self.class_color(r, name))
            Grid.SetColumn(seg, i)
            bar.Children.Add(seg)
        bar_b.Child = bar
        sp.Children.Add(bar_b)
        legend = WrapPanel()
        for name, n in g["counts"]:
            item = StackPanel()
            item.Orientation = Orientation.Horizontal
            item.Margin = Thickness(0, 0, 12, 2)
            e = Ellipse()
            e.Width = e.Height = 8
            e.Fill = brush(self.class_color(r, name))
            e.Margin = Thickness(0, 0, 5, 0)
            e.VerticalAlignment = VerticalAlignment.Center
            item.Children.Add(e)
            item.Children.Add(self._text("%s %s" % (name or "(none)",
                                                   "{:,}".format(n)),
                                         11, "#475569"))
            legend.Children.Add(item)
        sp.Children.Add(legend)
        card.Child = sp
        return card

    ODD_WIDTHS = (70, 48, 170, 0, 104)

    def odd_row(self, it, type_name, odd=True):
        g = Grid()
        g.Background = brush("#FFF7ED" if odd else "#FFFFFF")
        for w in self.ODD_WIDTHS:
            col = ColumnDefinition()
            col.Width = GridLength(1, GridUnitType.Star) if w == 0 else \
                GridLength(w)
            g.ColumnDefinitions.Add(col)
        cells = [self._text(str(it["id"]), 11.5),
                 self._text(it["level"] or "-", 11.5)]
        mini = Border()
        mini.CornerRadius = CornerRadius(7)
        mini.BorderBrush = brush("#C7D2FE")
        mini.BorderThickness = Thickness(1)
        mini.Background = brush("#FFFFFF")
        mini.Padding = Thickness(7, 1, 7, 1)
        mini.Margin = Thickness(0, 0, 8, 0)
        mini.HorizontalAlignment = HorizontalAlignment.Left
        mini.Child = self._text(it["cls"] or "(none)", 11)
        mini.ToolTip = "Type: " + type_name
        cells.append(mini)
        if it["comment"]:
            cells.append(self._text(it["comment"], 11.5, "#334155",
                                    italic=True))
        else:
            cells.append(self._text("(no comment)", 11.5, "#BE123C",
                                    italic=True))
        cells.append(self._text(it["circuit"], 11.5))
        for i, cell in enumerate(cells):
            cell.Margin = Thickness(6, 5, 6, 5)
            Grid.SetColumn(cell, i)
            g.Children.Add(cell)
        line = Border()
        line.BorderBrush = brush("#F1F5F9")
        line.BorderThickness = Thickness(0, 0, 0, 1)
        line.Child = g
        return line

    def odd_items(self, r):
        return [(it, g["name"]) for g in r.groups if g["mixed"]
                for it in g["odd"]]

    def show_mixed(self, r):
        if not r.mixed_types:
            self.mixed_panel.Visibility = Visibility.Collapsed
            return
        self.mixed_panel.Visibility = Visibility.Visible
        mixed = [g for g in r.groups if g["mixed"]]
        first = mixed[0]
        self.d_sub.Text = "{:,} instances · {} type{} · type \u201c{}\u201d " \
            "has {} different classifications{}".format(
                r._instances, r.type_count,
                "" if r.type_count == 1 else "s", first["name"],
                len(first["counts"]),
                "" if len(mixed) == 1 else
                " (+%d more mixed types)" % (len(mixed) - 1))
        self.types_panel.Children.Clear()
        for g in r.groups:
            self.types_panel.Children.Add(self.type_card(r, g))
        odd = self.odd_items(r)
        total = sum(len(g["items"]) for g in mixed)
        self.odd_count_tb.Text = "({:,} of {:,})".format(len(odd), total)
        self.odd_list.Children.Clear()
        limit = 400
        for it, tname in odd[:limit]:
            self.odd_list.Children.Add(self.odd_row(it, tname))
        if len(odd) > limit:
            self.odd_list.Children.Add(self._text(
                "… {:,} more - use Export list to see all".format(
                    len(odd) - limit), 11.5, "#64748B"))

    def select_odd_click(self, sender, args):
        r = self.current
        if r is None or not r.mixed_types:
            return
        ids = List[ElementId]()
        for it, tname in self.odd_items(r):
            ids.Add(ElementId(it["id"]))
        try:
            __revit__.ActiveUIDocument.Selection.SetElementIds(ids)
            self.summary_tb.Text = "{:,} elements selected in Revit - " \
                "close this window to see them.".format(ids.Count)
        except Exception as err:
            self.summary_tb.Text = "Could not select: %s" % err

    def export_odd_click(self, sender, args):
        r = self.current
        if r is None or not r.mixed_types:
            return
        path = forms.save_file(
            file_ext="csv",
            default_name="%s - mixed classifications" % r._family)
        if not path:
            return

        def q(v):
            v = u"%s" % (v if v is not None else "")
            return u'"%s"' % v.replace(u'"', u'""')

        lines = [u",".join(q(h) for h in (
            "Family", "Type", "Element ID", "Level", "Classification",
            "Main classification of type", "Differs", "Comments",
            "Circuit"))]
        for g in r.groups:
            if not g["mixed"]:
                continue
            for it in g["items"]:
                lines.append(u",".join(q(v) for v in (
                    r._family, g["name"], it["id"], it["level"], it["cls"],
                    g["main"], "yes" if it["cls"] != g["main"] else "",
                    it["comment"], it["circuit"])))
        with io.open(path, "w", encoding="utf-8-sig") as f:
            f.write(u"\r\n".join(lines))
        self.summary_tb.Text = "Exported %d rows to %s" % (len(lines) - 1,
                                                          path)

    def set_main_click(self, sender, args):
        r = self.current
        if r is None or not r.mixed_types:
            return
        lc_names = [c["lc_name"] for c in r.connectors
                    if c["lc_state"] == "instance" and c["lc_name"]]
        if not lc_names or len(r.connectors) > 1:
            forms.alert("Load Classification of '%s' is not a single "
                        "instance parameter linked to the connector yet.\n\n"
                        "Convert the family first (tick it, Convert to "
                        "instance & link), then try again." % r._family)
            return
        param = lc_names[0]
        odd = self.odd_items(r)
        mains = sorted(set(g["main"] for g in r.groups if g["mixed"]))
        if not forms.alert(
                "Set %d elements of '%s' to the main classification of "
                "their type?\n\n%s" % (len(odd), r._family,
                                        "\n".join("- " + m for m in mains)),
                yes=True, no=True):
            return
        main_of = {}
        for g in r.groups:
            if g["mixed"]:
                for it in g["odd"]:
                    main_of[it["id"]] = g["main"]
        ids = {}
        done, skipped = 0, 0
        t = Transaction(doc, "Set main load classification - %s" % r._family)
        t.Start()
        try:
            for eid, main in main_of.items():
                if main not in ids:
                    ids[main] = classification_id(doc, main, create=False)
                inst = doc.GetElement(ElementId(eid))
                p = inst.LookupParameter(param) if inst else None
                if ids[main] is None or p is None or p.IsReadOnly:
                    skipped += 1
                    continue
                try:
                    p.Set(ids[main])
                    done += 1
                except Exception:
                    skipped += 1
            t.Commit()
        except Exception:
            t.RollBack()
            raise
        log("### %s: %d elements set to the main classification of their "
            "type%s" % (r._family, done, (", %d skipped" % skipped)
                        if skipped else ""))
        self.reload_loads([r])
        self.summary_tb.Text = "%d elements set to the main classification" \
            "%s." % (done, (", %d skipped (read-only / group / owned by "
                            "another user)" % skipped) if skipped else "")

    def impact_row(self, label, base, delta, maxv, delta_color, bar_color):
        g = Grid()
        g.Margin = Thickness(0, 4, 0, 4)
        for w in (GridLength(150), GridLength(1, GridUnitType.Star),
                  GridLength(62)):
            cd = ColumnDefinition()
            cd.Width = w
            g.ColumnDefinitions.Add(cd)
        t = TextBlock()
        t.Text = label
        t.FontSize = 12
        t.Foreground = brush("#334155")
        t.TextTrimming = TextTrimming.CharacterEllipsis
        t.ToolTip = label
        g.Children.Add(t)

        track = Border()
        track.Height = 10
        track.CornerRadius = CornerRadius(5)
        track.Background = brush("#F1F5F9")
        track.VerticalAlignment = VerticalAlignment.Center
        track.Margin = Thickness(6, 0, 8, 0)
        inner = StackPanel()
        inner.Orientation = Orientation.Horizontal
        width = 200.0
        for value, color in ((base, "#94A3B8"), (abs(delta), bar_color)):
            if value <= 0:
                continue
            b = Border()
            b.Height = 10
            b.Width = max(2.0, width * value / maxv) if maxv else 0
            b.Background = brush(color)
            inner.Children.Add(b)
        track.Child = inner
        Grid.SetColumn(track, 1)
        g.Children.Add(track)

        v = TextBlock()
        v.Text = ("%+.2f" % delta) if abs(delta) > 0.004 else "±0.00"
        v.FontSize = 12
        v.FontWeight = FontWeights.SemiBold
        v.Foreground = brush(delta_color)
        v.HorizontalAlignment = HorizontalAlignment.Right
        Grid.SetColumn(v, 2)
        g.Children.Add(v)
        self.impact_panel.Children.Add(g)

    def build_impact(self, r):
        self.impact_panel.Children.Clear()
        by_class = r.loads_by_class
        total = sum(by_class.values())
        maxv = max([total] + list(by_class.values()) + [0.001])
        choice = r._class_choice
        if choice == KEEP or not r.can_set_class:
            for name in sorted(by_class):
                self.impact_row(name, by_class[name], 0.0, maxv, "#64748B",
                                "#94A3B8")
        else:
            moved = total - by_class.get(choice, 0.0)
            self.impact_row(choice, by_class.get(choice, 0.0), moved, maxv,
                            "#4F46E5", "#4F46E5")
            for name in sorted(by_class):
                if name == choice or by_class[name] <= 0:
                    continue
                self.impact_row(name, by_class[name], -by_class[name], maxv,
                                "#BE123C", "#FDA4AF")
        self.impact_row("Total connected", total, 0.0, maxv, "#15803D",
                        "#16A34A")

    # -- preview ---------------------------------------------------------------
    def preview_click(self, sender, args):
        picked = [r for r in self.rows if r.checked]
        self.preview_list.Children.Clear()
        for r in picked:
            card = Border()
            card.CornerRadius = CornerRadius(10)
            card.Background = brush("#F8FAFC")
            card.BorderBrush = brush("#E2E8F0")
            card.BorderThickness = Thickness(1)
            card.Padding = Thickness(12, 9, 12, 9)
            card.Margin = Thickness(0, 0, 0, 8)
            sp = StackPanel()
            t = TextBlock()
            t.Text = r._family
            t.FontWeight = FontWeights.SemiBold
            sp.Children.Add(t)
            for line in ("Load:  %s  ➜  %s" % (r._lb_text, r._la_text),
                         "Class:  %s  ➜  %s" % (
                             r._cb_text, r._class_choice
                             if r._class_choice != KEEP else "unchanged"),
                         r._plan):
                d = TextBlock()
                d.Text = line
                d.FontSize = 12
                d.Foreground = brush("#475569")
                d.TextWrapping = TextWrapping.Wrap
                d.Margin = Thickness(0, 3, 0, 0)
                sp.Children.Add(d)
            card.Child = sp
            self.preview_list.Children.Add(card)
        self.preview_title.Text = "Preview  ·  %d families" % len(picked)
        self.detail_panel.Visibility = Visibility.Collapsed
        self.empty_panel.Visibility = Visibility.Collapsed
        self.preview_panel.Visibility = Visibility.Visible
        self.set_step(3)

    # -- events ----------------------------------------------------------------
    def header_drag(self, sender, args):
        try:
            self.DragMove()
        except Exception:
            pass

    def minimize_click(self, sender, args):
        self.WindowState = WindowState.Minimized

    def close_click(self, sender, args):
        self.Close()

    def search_changed(self, sender, args):
        self.apply_filter()

    def filter_changed(self, sender, args):
        if hasattr(self, "rows"):
            self.apply_filter()

    def row_selected(self, sender, args):
        r = self.rows_dg.SelectedItem
        if r is not None:
            self.show_detail(r)
            if self.preview_panel.Visibility != Visibility.Visible:
                self.set_step(2)

    def set_checked(self, predicate):
        FamRow.on_change = None
        for r in self.rows:
            r.checked = predicate(r)
        FamRow.on_change = self.on_row_change
        self.update_footer()

    def bulk_class_click(self, sender, args):
        choice = self.bulk_class_cb.SelectedItem
        targets = [r for r in self.rows if r.checked and r.can_set_class]
        if choice is None or not targets:
            self.summary_tb.Text = "Tick the families first, then use " \
                                   "Set for ticked."
            return
        choice = str(choice)
        if choice == BULK_KEEP:
            choice = KEEP
        for r in targets:
            r.class_choice = choice
        self.update_footer()
        if self.current is not None:
            self.show_detail(self.current)

    def set_load_click(self, sender, args):
        text = (self.load_value_tb.Text or "").strip().replace(",", ".")
        try:
            value = float(text)
            if value < 0:
                raise ValueError()
        except ValueError:
            self.summary_tb.Text = "Type the load per instance in kVA " \
                                   "(e.g. 0.18), then Set load."
            return
        picked = [r for r in self.rows if r.checked]
        if not picked:
            self.summary_tb.Text = "Tick the families first, then Set load."
            return
        only_ids = None
        if self.only_sel_cb.IsChecked:
            only_ids = SELECTED_IDS
            if not only_ids:
                self.summary_tb.Text = "Nothing was selected in Revit " \
                    "before the tool opened - untick 'only selected'."
                return
        not_ready = [r._family for r in picked if not r.load_is_instance]
        ready = [r for r in picked if r.load_is_instance]
        if not ready:
            self.summary_tb.Text = "Load is not an instance parameter yet " \
                                   "in the ticked families - Convert first."
            return
        if not forms.alert(
                "Set Apparent Load = %s kVA on %s instances of %d "
                "%s?%s" % (
                    value, "the selected" if only_ids else "ALL",
                    len(ready), "family" if len(ready) == 1 else
                    "families",
                    ("\n\nSkipped (convert first): " +
                     ", ".join(not_ready)) if not_ready else ""),
                yes=True, no=True):
            return
        total_set, failed = 0, []
        log("### Set instance load = %s kVA" % value)
        for r in ready:
            try:
                n, skipped = set_instance_loads(r.fam, r.connectors, value,
                                                only_ids)
                total_set += n
                log("- %s: %d instances set%s" % (
                    r._family, n, (", %d skipped (read-only / group / "
                                   "owned by another user)" % skipped)
                    if skipped else ""))
            except Exception as err:
                failed.append(r._family)
                log("- %s: FAILED %s" % (r._family, err))
        self.reload_loads(ready)
        self.summary_tb.Text = "Load set on {:,} instances{}.".format(
            total_set, (" - FAILED: " + ", ".join(failed)) if failed else "")

    def reload_loads(self, rows):
        loads = project_family_loads()
        for r in rows:
            r.set_loads(loads.get(element_id_value(r.fam.Id), {}))
            if not getattr(r, "converted", False):
                r.refresh_texts()
            r.notify_all()
        self.refresh()
        if self.current is not None:
            self.show_detail(self.current)

    def select_action_click(self, sender, args):
        self.set_checked(lambda r: r.needs_action)

    def clear_click(self, sender, args):
        self.set_checked(lambda r: False)

    # -- convert ---------------------------------------------------------------
    def apply_click(self, sender, args):
        picked = [r for r in self.rows if r.checked and r.needs_action]
        if not picked:
            self.summary_tb.Text = "The ticked families need no change."
            return
        skipped = [r for r in self.rows if r.checked and not r.needs_action]
        if skipped:
            log("Skipped (nothing to change): " +
                ", ".join(r._family for r in skipped))
        if not forms.alert(
                "Convert %d %s?\n\n- Type load / classification parameters "
                "become instance parameters; every instance gets its type's "
                "value.\n- Values fixed on the connector get an instance "
                "parameter linked to the connector.\n- Chosen load "
                "classifications are set on every instance.\n- Linked parameters are renamed to the standard names '%s' / '%s'.\n\nEach family "
                "is edited and reloaded." % (
                    len(picked), "family" if len(picked) == 1
                    else "families", LOAD_PARAM, CLASS_PARAM),
                yes=True, no=True):
            return
        self.set_step(4)

        done, failed = 0, []
        for r in picked:
            self.summary_tb.Text = "Converting %s ..." % r._family
            log("### %s" % r._family)
            try:
                notes, class_param, copied = [], None, 0
                fresh = None
                if r.needs_family_edit:
                    recorded = record_type_values(r.fam, r.connectors)
                    notes, class_param, renames = convert_family(
                        r.fam, r.connectors, r._class_choice)
                    for note in notes:
                        log("- " + note)
                    copied = copy_type_values(r.fam, recorded, renames)
                    log("- %d instance values copied from their types"
                        % copied)
                    problems, fresh = verify_family(r.fam)
                    if problems:
                        raise Exception("check after reload: " +
                                        "; ".join(problems))
                    log("- **verified**: instance-driven and linked")
                else:
                    class_param = next((c["lc_name"] for c in r.connectors
                                        if c["lc_name"]), None)
                if r._class_choice != KEEP and class_param:
                    n = set_instance_classification(r.fam, class_param,
                                                    r._class_choice)
                    log("- %d instances: %s = %s" % (n, class_param,
                                                    r._class_choice))
                    total = sum(r.loads_by_class.values())
                    r.loads_by_class = {r._class_choice: total}
                    r.classes = [r._class_choice]
                if fresh:
                    r.connectors = fresh
                r._class_choice = KEEP
                r.refresh_texts()
                r._lb_state, r._cb_state = "done", "done"
                r._lb_text = "Converted"
                r._cb_text = "Converted · " + (", ".join(r.classes)
                                               or "-")
                r._plan = "; ".join(notes) or "Classification set"
                r.converted = True
                r.notify_all()
                done += 1
            except Exception as err:
                r._plan = "FAILED: %s" % err
                r.notify_all()
                failed.append(r._family)
                log('- <b style="color:#BE123C">FAILED</b>: %s' % err)
                log("```\n%s\n```" % traceback.format_exc())
        self.set_checked(lambda x: False)
        try:
            self.reload_loads(picked)
        except Exception:
            self.refresh()
        self.summary_tb.Text = "%d converted%s. Details are in the pyRevit " \
                               "output window." % (
                                   done, (", FAILED: " + ", ".join(failed))
                                   if failed else "")
        if failed:
            forms.alert("%d %s failed:\n\n%s\n\nSee the pyRevit output "
                        "window for the reason." % (
                            len(failed), "family" if len(failed) == 1
                            else "families", "\n".join(failed)))


SELECTED_IDS = set()


def main():
    try:
        for eid in __revit__.ActiveUIDocument.Selection.GetElementIds():
            SELECTED_IDS.add(element_id_value(eid))
    except Exception:
        pass
    rows = collect_rows()
    if not rows:
        forms.alert("No placed family with an electrical power connector "
                    "was found.", exitscript=True)
    SetupWindow(rows).ShowDialog()


main()
