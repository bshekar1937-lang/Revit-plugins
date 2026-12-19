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

from System.Collections.ObjectModel import ObservableCollection
from System.Windows import Visibility, WindowState

from Autodesk.Revit.DB import (
    BuiltInParameter, ConnectorElement, Domain, ElementId, FamilyInstance,
    FamilySource, FilteredElementCollector, GroupTypeId,
    IFamilyLoadOptions, MEPSystemClassification, SpecTypeId, StorageType,
    Transaction, UnitTypeId, UnitUtils, WorksharingUtils,
)
from pyrevit import forms, script
from pyrevit.forms import Reactive, reactive

doc = __revit__.ActiveUIDocument.Document
output = script.get_output()


def log(text):
    try:
        output.print_md(text)
    except Exception:
        pass

LOAD_PARAM = "JAC_EL_Apparent_Load"          # new instance parameters
CLASS_PARAM = "JAC_EL_Load_Classification"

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
            for name in ("RBS_ELEC_APPARENT_LOAD",
                         "RBS_ELEC_LOAD_CLASSIFICATION"):
                p = bip(ce, name)
                a = fm.GetAssociatedFamilyParameter(p) if p else None
                if a is not None:
                    linked.add(a.Definition.Name)
        loose = [fp.Definition.Name
                 for fp in loose_instance_load_params(fm, linked)]
        for ce in conns:
            try:
                if ce.SystemClassification not in POWER_CLASSES:
                    continue
            except Exception:
                continue
            va_p = bip(ce, "RBS_ELEC_APPARENT_LOAD")
            lc_p = bip(ce, "RBS_ELEC_LOAD_CLASSIFICATION")
            if va_p is None or lc_p is None:
                continue
            va_a = fm.GetAssociatedFamilyParameter(va_p)
            lc_a = fm.GetAssociatedFamilyParameter(lc_p)
            va_state, va_text = describe(va_a)
            lc_state, lc_text = describe(lc_a)
            if va_state == "fixed" and len(loose) == 1:
                va_state = "loose"
                va_text = "Fixed - unlinked instance '%s' found" % loose[0]
            result.append({
                "connector_id": element_id_value(ce.Id),
                "va_state": va_state, "va_text": va_text,
                "va_name": va_a.Definition.Name if va_a else None,
                "lc_state": lc_state, "lc_text": lc_text,
                "lc_name": lc_a.Definition.Name if lc_a else None,
                "loose": loose[0] if len(loose) == 1 else None,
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
    return "; ".join(parts) if parts else "Nothing to do"


# ----------------------------------------------------------------------------
# conversion of one family
# ----------------------------------------------------------------------------
def record_type_values(fam, connectors):
    """{type id: {param name: value}} - current PROJECT values of the type
    parameters about to become instance parameters."""
    names = set()
    for c in connectors:
        if c["va_state"] == "type":
            names.add(c["va_name"])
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


def new_instance_param(fm, base, spec, conn_param):
    """Create an instance parameter, give it the connector's value for every
    type and link it to the connector parameter."""
    fp = fm.get_Parameter(base)
    if fp is None or not fp.IsInstance or spec_of(fp) != spec:
        fp = fm.AddParameter(unique_name(fm, base), GroupTypeId.ElectricalLoads,
                             spec, True)
    if conn_param.StorageType == StorageType.ElementId:
        value = conn_param.AsElementId()
    else:
        value = conn_param.AsDouble()
    # link first: the parameter then takes the connector's current value
    fm.AssociateElementParameterToFamilyParameter(conn_param, fp)
    types = list(fm.Types)
    for ftype in types:
        fm.CurrentType = ftype
        try:
            fm.Set(fp, value)
        except Exception:
            pass
    if not types and fm.CurrentType is not None:
        try:
            fm.Set(fp, value)
        except Exception:
            pass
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


def convert_family(fam, connectors):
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
        t.Start()
        ensure_type(fm, fam)
        made_instance = set()
        for info in connectors:
            ce = fdoc.GetElement(ElementId(info["connector_id"]))
            if ce is None:
                raise Exception("connector %s not found in family"
                                % info["connector_id"])
            for key, bip_name, base, spec in (
                    ("va", "RBS_ELEC_APPARENT_LOAD", LOAD_PARAM,
                     SpecTypeId.ApparentPower),
                    ("lc", "RBS_ELEC_LOAD_CLASSIFICATION", CLASS_PARAM,
                     load_class_spec())):
                state = info[key + "_state"]
                conn_param = bip(ce, bip_name)
                label = "Load" if key == "va" else "Classification"
                if state == "type":
                    name = info[key + "_name"]
                    if name in made_instance:
                        continue
                    step = "make '%s' instance" % name
                    fp = fm.get_Parameter(name)
                    if fp is None:
                        raise Exception("parameter '%s' not found" % name)
                    if not fp.IsInstance:
                        fm.MakeInstance(fp)
                    made_instance.add(name)
                    notes.append("%s: '%s' made instance" % (label, name))
                elif state == "loose" and key == "va":
                    step = "link '%s' to connector" % info["loose"]
                    fp = fm.get_Parameter(info["loose"])
                    fm.AssociateElementParameterToFamilyParameter(
                        conn_param, fp)
                    notes.append("Load: linked existing '%s'"
                                 % info["loose"])
                elif state in ("fixed", "loose"):
                    step = "create + link %s parameter" % label
                    fp = new_instance_param(fm, base, spec, conn_param)
                    notes.append("%s: new instance '%s' linked"
                                 % (label, fp.Definition.Name))
        step = "commit family changes"
        t.Commit()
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
    return notes


def verify_family(fam):
    """Re-read the family: list of connector values still not instance."""
    problems = []
    for c in analyse_family(fam):
        for key, label in (("va", "Apparent Load"),
                           ("lc", "Load Classification")):
            if c[key + "_state"] not in ("instance", "formula"):
                problems.append("%s is still %s" % (label,
                                                    c[key + "_text"]))
    return problems


def copy_type_values(fam, recorded):
    """Give every instance the value its type had before the conversion."""
    n = 0
    t = Transaction(doc, "Copy type load values to instances - %s"
                    % fam.Name)
    t.Start()
    try:
        skipped = 0
        for inst in family_instances(fam):
            vals = recorded.get(element_id_value(inst.Symbol.Id), {})
            for name, value in vals.items():
                p = inst.LookupParameter(name)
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
def worst(states):
    for s in ("fixed", "loose", "type", "formula", "instance"):
        if s in states:
            return s
    return "instance"


class FamRow(Reactive):

    on_check = None

    def __init__(self, fam, connectors, types, instances):
        self.fam = fam
        self.connectors = connectors
        self._checked = False
        self._family = fam.Name
        self._types = types
        self._instances = instances
        self._load_state = worst([c["va_state"] for c in connectors])
        self._load_text = " | ".join(sorted(set(c["va_text"]
                                                for c in connectors)))
        self._class_state = worst([c["lc_state"] for c in connectors])
        self._class_text = " | ".join(sorted(set(c["lc_text"]
                                                 for c in connectors)))
        self._plan = plan_text(connectors)
        self._result = ""

    @property
    def needs_action(self):
        return any(c["va_state"] in ACTION_STATES or
                   c["lc_state"] in ACTION_STATES for c in self.connectors)

    @reactive
    def checked(self):
        return self._checked

    @checked.setter
    def checked(self, value):
        self._checked = bool(value)
        if FamRow.on_check is not None:
            FamRow.on_check()

    @reactive
    def family(self):
        return self._family

    @reactive
    def types(self):
        return self._types

    @reactive
    def instances(self):
        return self._instances

    @reactive
    def load_state(self):
        return self._load_state

    @load_state.setter
    def load_state(self, value):
        self._load_state = value

    @reactive
    def load_text(self):
        return self._load_text

    @load_text.setter
    def load_text(self, value):
        self._load_text = value

    @reactive
    def class_state(self):
        return self._class_state

    @class_state.setter
    def class_state(self, value):
        self._class_state = value

    @reactive
    def class_text(self):
        return self._class_text

    @class_text.setter
    def class_text(self, value):
        self._class_text = value

    @reactive
    def plan(self):
        return self._plan

    @plan.setter
    def plan(self, value):
        self._plan = value

    def matches(self, text):
        text = (text or "").lower()
        return (not text or text in self._family.lower()
                or text in self._load_text.lower()
                or text in self._class_text.lower())


def collect_rows():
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
                rows.append(FamRow(e["family"], conns, len(e["types"]),
                                   e["count"]))
    return rows


# ----------------------------------------------------------------------------
# window
# ----------------------------------------------------------------------------
class SetupWindow(forms.WPFWindow):

    def __init__(self, rows):
        forms.WPFWindow.__init__(
            self, os.path.join(os.path.dirname(__file__), "ui.xaml"))
        self.rows = rows
        FamRow.on_check = self.update_selection
        self.subtitle_tb.Text = "%s  -  connector Apparent Load and Load " \
                                "Classification" % doc.Title
        self.refresh()

    def refresh(self):
        self.families_tb.Text = str(len(self.rows))
        self.instance_tb.Text = str(len([
            r for r in self.rows
            if r.load_state == "instance" and r.class_state == "instance"]))
        self.type_tb.Text = str(len([
            r for r in self.rows
            if "type" in (r.load_state, r.class_state)]))
        self.fixed_tb.Text = str(len([
            r for r in self.rows
            if set(("fixed", "loose")) & set((r.load_state,
                                               r.class_state))]))
        self.apply_filter()
        self.update_selection()

    def apply_filter(self):
        text = (self.search_tb.Text or "").strip()
        self.search_hint.Visibility = (Visibility.Collapsed if text
                                       else Visibility.Visible)
        only = bool(self.only_action_cb.IsChecked)
        shown = ObservableCollection[object]()
        for r in self.rows:
            if not r.matches(text):
                continue
            if only and not r.needs_action:
                continue
            shown.Add(r)
        self.rows_dg.ItemsSource = shown

    def update_selection(self):
        n = len([r for r in self.rows if r.checked])
        self.selection_tb.Text = ("No family selected" if n == 0 else
                                  "%d %s selected" % (n, "family" if n == 1
                                                      else "families"))
        self.apply_btn.IsEnabled = n > 0

    def set_checked(self, predicate):
        FamRow.on_check = None
        for r in self.rows:
            r.checked = predicate(r)
        FamRow.on_check = self.update_selection
        self.update_selection()

    # events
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
        self.apply_filter()

    def select_action_click(self, sender, args):
        self.set_checked(lambda r: r.needs_action)

    def clear_click(self, sender, args):
        self.set_checked(lambda r: False)

    def apply_click(self, sender, args):
        picked = [r for r in self.rows if r.checked and r.needs_action]
        if not picked:
            self.status_tb.Text = "The selected families need no change."
            return
        skipped = [r for r in self.rows if r.checked and not r.needs_action]
        if skipped:
            log("Skipped (already instance or formula): " +
                ", ".join(r.family for r in skipped))
        if not forms.alert(
                "Convert %d %s?\n\n- Type load / classification parameters "
                "become instance parameters and every instance gets its "
                "type's value.\n- Values fixed on the connector get an "
                "instance parameter linked to the connector.\n\nCircuit "
                "loads stay the same. Each family is edited and reloaded."
                % (len(picked), "family" if len(picked) == 1
                   else "families"), yes=True, no=True):
            return

        done, failed = 0, []
        for r in picked:
            self.status_tb.Text = "Converting %s ..." % r.family
            log("### %s" % r.family)
            try:
                recorded = record_type_values(r.fam, r.connectors)
                notes = convert_family(r.fam, r.connectors)
                for note in notes:
                    log("- " + note)
                copied = copy_type_values(r.fam, recorded)
                log("- %d instance values copied from their types" % copied)
                problems = verify_family(r.fam)
                if problems:
                    raise Exception("check after reload: " +
                                    "; ".join(problems))
                log("- **verified**: connector Apparent Load and Load "
                    "Classification are instance-driven")
                r.load_state = "done"
                r.class_state = "done"
                r.load_text = "Instance (converted)"
                r.class_text = "Instance (converted)"
                r.plan = "; ".join(notes) + (
                    "; %d instance values copied" % copied if copied else "")
                r.connectors = [dict(c, va_state="instance",
                                     lc_state="instance")
                                for c in r.connectors]
                done += 1
            except Exception as err:
                r.plan = "FAILED: %s" % err
                failed.append(r.family)
                log('- <b style="color:#BE123C">FAILED</b>: %s' % err)
                log("```\n%s\n```" % traceback.format_exc())
        self.set_checked(lambda x: False)
        self.refresh()
        self.status_tb.Text = "%d converted and verified%s. Details are in " \
                              "the pyRevit output window." % (
                                  done, (", FAILED: " + ", ".join(failed))
                                  if failed else "")
        if failed:
            forms.alert("%d %s failed:\n\n%s\n\nSee the ACTION column "
                        "and the pyRevit output window for the reason."
                        % (len(failed), "family" if len(failed) == 1
                           else "families", "\n".join(failed)))


def main():
    rows = collect_rows()
    if not rows:
        forms.alert("No placed family with an electrical power connector "
                    "was found.", exitscript=True)
    SetupWindow(rows).ShowDialog()


main()
