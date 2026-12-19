# -*- coding: utf-8 -*-
__title__ = "Family Power\nFactor Audit"
__doc__ = (
    "Lists the power factor of every family (and type) in the model that "
    "has an electrical power connector, with its apparent load, load "
    "classification and number of instances. Low power factors are "
    "flagged. Selected families can then be set to a new power factor in "
    "one go - without touching the fixtures one by one."
)

# =============================================================================
# FAMILY POWER FACTOR AUDIT
# -----------------------------------------------------------------------------
# What it does
#   1. Finds every loadable family placed in the model that has an electrical
#      POWER connector (sockets, HVAC units, lights, equipment ...).
#   2. Opens each family in the background (nothing is saved) and reads every
#      power connector: Power Factor, Apparent Load, Load Classification,
#      Poles and Voltage, and WHICH FAMILY PARAMETER drives each of them
#      (type / instance parameter, its formula, or fixed on the connector).
#      Instance-driven loads and power factors are read from the placed
#      instances.
#   3. Shows everything in a WPF window (ui.xaml, next to this script):
#      summary tiles, search, "only off-target" filter, colour-coded power
#      factor badges (red = below target, amber = above, green = on target),
#      CSV export.
#   4. Tick the families to correct, pick a target power factor and Apply.
#      The tool sets it the quickest way possible:
#        - PF driven by a TYPE parameter      -> set on the types in the
#                                                project (no family reload)
#        - PF driven by an INSTANCE parameter -> set on every instance
#        - PF fixed on the connector, or driven by a formula
#                                             -> the family is edited and
#                                                loaded back into the project
#   Every placed fixture picks the new value up automatically.
#
# Files: script.py + ui.xaml in the same .pushbutton folder.
# MODIFIES THE MODEL only in step 4, after you confirm. One Undo per family
# reload, one for the parameter changes.
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

from Autodesk.Revit.DB import (
    BuiltInParameter, ConnectorElement, Domain, ElementId, FamilyInstance,
    FamilySource, FilteredElementCollector, IFamilyLoadOptions,
    MEPSystemClassification, StorageType, Transaction, UnitTypeId,
    UnitUtils,
)
import codecs
import os

import clr
clr.AddReference("System")
clr.AddReference("WindowsBase")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
from System.Collections.ObjectModel import ObservableCollection
from System.Windows import Visibility, WindowState
from pyrevit import forms, script
from pyrevit.forms import Reactive, reactive

doc = __revit__.ActiveUIDocument.Document
output = script.get_output()

DEFAULT_TARGET_PF = 1.0            # starting target in the window
TOLERANCE = 0.005                  # |PF - target| below this = on target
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


def describe_link(assoc):
    """Text saying which family parameter drives a connector value."""
    if assoc is None:
        return "fixed on connector"
    text = "%s  %s" % ("Instance" if assoc.IsInstance else "Type",
                       assoc.Definition.Name)
    if assoc.Formula:
        text += "  =  " + assoc.Formula
    return text


class KeepProjectValues(IFamilyLoadOptions):
    """Reload a family, keep the parameter values set in the project."""

    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        overwriteParameterValues.Value = False
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source,
                            overwriteParameterValues):
        source.Value = FamilySource.Family
        overwriteParameterValues.Value = False
        return True


# ----------------------------------------------------------------------------
# collect families placed in the model
# ----------------------------------------------------------------------------
def placed_families():
    """{family id: {"family": Family, "types": {type name: count}}}"""
    fams = {}
    for inst in FilteredElementCollector(doc).OfClass(FamilyInstance) \
            .WhereElementIsNotElementType():
        sym = inst.Symbol
        if sym is None or not has_power_connector(inst):
            continue
        fam = sym.Family
        if fam is None or not fam.IsEditable:
            continue
        key = element_id_value(fam.Id)
        entry = fams.setdefault(key, {"family": fam, "types": {}})
        tname = sym.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
        entry["types"][tname] = entry["types"].get(tname, 0) + 1
    return fams


# ----------------------------------------------------------------------------
# read the power connectors of one family
# ----------------------------------------------------------------------------
def read_family(fam):
    """Return list of connector dicts, one per power connector."""
    fdoc = doc.EditFamily(fam)
    result = []
    try:
        fm = fdoc.FamilyManager
        for ce in FilteredElementCollector(fdoc).OfClass(ConnectorElement):
            try:
                if ce.SystemClassification not in POWER_CLASSES:
                    continue
            except Exception:
                continue
            pf_p = bip(ce, "RBS_ELEC_POWER_FACTOR")
            if pf_p is None:
                continue
            assoc = fm.GetAssociatedFamilyParameter(pf_p)

            va_p = bip(ce, "RBS_ELEC_APPARENT_LOAD")
            va_assoc = fm.GetAssociatedFamilyParameter(va_p) if va_p else None

            lc_name = ""
            lc_p = bip(ce, "RBS_ELEC_LOAD_CLASSIFICATION")
            if lc_p is not None and lc_p.StorageType == StorageType.ElementId:
                lc = fdoc.GetElement(lc_p.AsElementId())
                lc_name = lc.Name if lc is not None else ""

            poles_p = bip(ce, "RBS_ELEC_NUMBER_OF_POLES")
            volt_p = bip(ce, "RBS_ELEC_VOLTAGE")

            per_type = {}
            for ftype in fm.Types:
                pf = (ftype.AsDouble(assoc) if assoc is not None
                      else pf_p.AsDouble())
                va = (ftype.AsDouble(va_assoc) if va_assoc is not None
                      else (va_p.AsDouble() if va_p else 0.0))
                per_type[ftype.Name] = (
                    pf,
                    UnitUtils.ConvertFromInternalUnits(
                        va or 0.0, UnitTypeId.VoltAmperes))

            driver = describe_link(assoc)
            load_driver = describe_link(va_assoc)

            # every connector value and the family parameter driving it
            links = []
            for label, prm in (("Apparent Load", va_p),
                               ("Power Factor", pf_p),
                               ("Voltage", volt_p),
                               ("Number of Poles", poles_p),
                               ("Load Classification", lc_p),
                               ("Load Sub-Classification",
                                bip(ce, "RBS_ELEC_LOAD_SUB_CLASSIFICATION"))):
                if prm is None:
                    continue
                try:
                    a = fm.GetAssociatedFamilyParameter(prm)
                except Exception:
                    a = None
                links.append("%s  ->  %s" % (label, describe_link(a)))

            result.append({
                "connector_id": element_id_value(ce.Id),
                "assoc_name": assoc.Definition.Name if assoc else None,
                "assoc_instance": bool(assoc and assoc.IsInstance),
                "assoc_formula": bool(assoc and assoc.Formula),
                "driver": driver,
                "load_driver": load_driver,
                "load_assoc_name": va_assoc.Definition.Name if va_assoc else None,
                "load_assoc_instance": bool(va_assoc and va_assoc.IsInstance),
                "links": "\n".join(links),
                "load_class": lc_name,
                "poles": poles_p.AsInteger() if poles_p else 0,
                "voltage": UnitUtils.ConvertFromInternalUnits(
                    volt_p.AsDouble(), UnitTypeId.Volts) if volt_p else 0.0,
                "per_type": per_type,
            })
    finally:
        fdoc.Close(False)
    return result


def instance_va_values(fam, param_name):
    """Apparent loads (VA) actually used by the instances."""
    vals = set()
    for inst in FilteredElementCollector(doc).OfClass(FamilyInstance) \
            .WhereElementIsNotElementType():
        if inst.Symbol is None or inst.Symbol.Family.Id != fam.Id:
            continue
        p = inst.LookupParameter(param_name)
        if p is not None and p.HasValue:
            vals.add(round(UnitUtils.ConvertFromInternalUnits(
                p.AsDouble(), UnitTypeId.VoltAmperes), 1))
    return vals


def instance_pf_values(fam, param_name):
    """PF values actually used by the instances (instance-driven PF)."""
    vals = set()
    for inst in FilteredElementCollector(doc).OfClass(FamilyInstance) \
            .WhereElementIsNotElementType():
        if inst.Symbol is None or inst.Symbol.Family.Id != fam.Id:
            continue
        p = inst.LookupParameter(param_name)
        if p is not None and p.HasValue:
            vals.add(round(p.AsDouble(), 3))
    return vals


# ----------------------------------------------------------------------------
# fixing
# ----------------------------------------------------------------------------
def set_pf_in_family(fam, connectors, new_pf):
    """Edit the family, set PF on the connectors / driving params, reload."""
    fdoc = doc.EditFamily(fam)
    try:
        fm = fdoc.FamilyManager
        t = Transaction(fdoc, "Set power factor")
        t.Start()
        for info in connectors:
            ce = fdoc.GetElement(ElementId(info["connector_id"]))
            pf_p = bip(ce, "RBS_ELEC_POWER_FACTOR")
            assoc = fm.GetAssociatedFamilyParameter(pf_p)
            if assoc is None:
                pf_p.Set(new_pf)
                continue
            if assoc.Formula:
                fm.SetFormula(assoc, None)
            for ftype in fm.Types:
                fm.CurrentType = ftype
                fm.Set(assoc, new_pf)
        t.Commit()
        fdoc.LoadFamily(doc, KeepProjectValues())
    finally:
        fdoc.Close(False)


def set_pf_in_project(fam, connectors, new_pf):
    """Set PF through type / instance parameters. Returns False if the
    family has to be edited instead."""
    for info in connectors:
        if info["assoc_name"] is None or info["assoc_formula"]:
            return False
    t = Transaction(doc, "Set power factor - %s" % fam.Name)
    t.Start()
    try:
        for info in connectors:
            name = info["assoc_name"]
            if info["assoc_instance"]:
                targets = [i for i in FilteredElementCollector(doc)
                           .OfClass(FamilyInstance)
                           .WhereElementIsNotElementType()
                           if i.Symbol is not None
                           and i.Symbol.Family.Id == fam.Id]
            else:
                targets = [doc.GetElement(sid)
                           for sid in fam.GetFamilySymbolIds()]
            for el in targets:
                p = el.LookupParameter(name)
                if p is None or p.IsReadOnly:
                    t.RollBack()
                    return False
                p.Set(new_pf)
        t.Commit()
    except Exception:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        return False
    return True


# ----------------------------------------------------------------------------
# rows shown in the window
# ----------------------------------------------------------------------------
class PFRow(Reactive):
    """One row = one family type x one power connector."""

    on_check = None                # set by the window: refresh selection

    def __init__(self, fam, info, type_name, count, pf_values, va_values):
        self.fam = fam
        self.info = info
        self.fam_key = element_id_value(fam.Id)
        self._checked = False
        self._family = fam.Name
        self._type_name = type_name
        self._instances = count
        self._pf_values = sorted(pf_values)
        self._va_values = sorted(va_values)
        self._load_source = info["load_driver"]
        self._links = info["links"]
        self._load_class = info["load_class"] or "-"
        self._poles_text = "%dP / %.0f V" % (info["poles"], info["voltage"])
        self._source = info["driver"]
        self._status = "ok"
        self._done = False

    # -- bound properties --------------------------------------------------
    @reactive
    def checked(self):
        return self._checked

    @checked.setter
    def checked(self, value):
        self._checked = bool(value)
        if PFRow.on_check is not None:
            PFRow.on_check()

    @reactive
    def family(self):
        return self._family

    @reactive
    def type_name(self):
        return self._type_name

    @reactive
    def instances(self):
        return self._instances

    @reactive
    def pf_text(self):
        if not self._pf_values:
            return "?"
        return " / ".join("%.2f" % v for v in self._pf_values)

    @pf_text.setter
    def pf_text(self, value):
        pass

    @reactive
    def pf_sort(self):
        return self._pf_values[0] if self._pf_values else -1.0

    @reactive
    def va_text(self):
        if not self._va_values:
            return "0"
        if len(self._va_values) == 1:
            return "{:,.0f}".format(self._va_values[0])
        return "{:,.0f} - {:,.0f}".format(self._va_values[0],
                                         self._va_values[-1])

    @reactive
    def w_text(self):
        if len(self._va_values) == 1 and len(self._pf_values) == 1:
            return "{:,.0f}".format(self._va_values[0] * self._pf_values[0])
        if not self._va_values:
            return "0"
        return "varies"

    @w_text.setter
    def w_text(self, value):
        pass

    @reactive
    def load_class(self):
        return self._load_class

    @reactive
    def poles_text(self):
        return self._poles_text

    @reactive
    def load_source(self):
        return self._load_source

    @reactive
    def links(self):
        return self._links

    @reactive
    def source(self):
        return self._source

    @source.setter
    def source(self, value):
        self._source = value

    @reactive
    def status(self):
        return self._status

    @status.setter
    def status(self, value):
        self._status = value

    # -- logic -------------------------------------------------------------
    def evaluate(self, target):
        if self._done:
            self.status = "done"
        elif not self._pf_values:
            self.status = "ok"
        elif min(self._pf_values) < target - TOLERANCE:
            self.status = "low"
        elif max(self._pf_values) > target + TOLERANCE:
            self.status = "high"
        else:
            self.status = "ok"
        return self.status

    def mark_done(self, new_pf, how):
        self._pf_values = [new_pf]
        self._done = True
        self.pf_text = None            # raise change notifications
        self.w_text = None
        self.source = how
        self.status = "done"

    def matches(self, text):
        if not text:
            return True
        text = text.lower()
        return (text in self._family.lower()
                or text in self._type_name.lower()
                or text in self._load_class.lower()
                or text in self._load_source.lower()
                or text in self._source.lower())


def collect_rows():
    fams = placed_families()
    rows = []
    with forms.ProgressBar(title="Reading families ({value} of {max_value})",
                           cancellable=True) as pb:
        entries = sorted(fams.values(), key=lambda e: e["family"].Name)
        for n, entry in enumerate(entries):
            if pb.cancelled:
                break
            pb.update_progress(n + 1, len(entries))
            fam = entry["family"]
            try:
                connectors = read_family(fam)
            except Exception:
                continue
            pf_cache, va_cache = {}, {}
            for tname, count in sorted(entry["types"].items()):
                for info in connectors:
                    pf, va = info["per_type"].get(tname, (None, 0.0))
                    if info["assoc_instance"]:
                        name = info["assoc_name"]
                        if name not in pf_cache:
                            pf_cache[name] = instance_pf_values(fam, name)
                        values = list(pf_cache[name])
                    else:
                        values = [pf] if pf is not None else []
                    if info["load_assoc_instance"]:
                        name = info["load_assoc_name"]
                        if name not in va_cache:
                            va_cache[name] = instance_va_values(fam, name)
                        vas = list(va_cache[name]) or [va]
                    else:
                        vas = [va]
                    rows.append(PFRow(fam, info, tname, count, values, vas))
    return rows


# ----------------------------------------------------------------------------
# window
# ----------------------------------------------------------------------------
class AuditWindow(forms.WPFWindow):

    def __init__(self, rows):
        forms.WPFWindow.__init__(
            self, os.path.join(os.path.dirname(__file__), "ui.xaml"))
        self.rows = rows
        self.target = DEFAULT_TARGET_PF
        PFRow.on_check = self.update_selection
        self.pf_tb.Text = "%.2f" % self.target

        self.families_tb.Text = str(len(set(r.fam_key for r in rows)))
        self.types_tb.Text = str(len(set((r.fam_key, r.type_name)
                                          for r in rows)))
        counted = {}
        for r in rows:
            counted[(r.fam_key, r.type_name)] = r.instances
        self.instances_tb.Text = "{:,}".format(sum(counted.values()))
        self.subtitle_tb.Text = "%s  -  power connectors of every placed " \
                                "family" % doc.Title
        self.refresh()

    # -- helpers -----------------------------------------------------------
    def refresh(self):
        off = 0
        off_fams = set()
        for r in self.rows:
            if r.evaluate(self.target) in ("low", "high"):
                off += 1
                off_fams.add(r.fam_key)
        self.offtarget_tb.Text = str(len(off_fams))
        self.target_badge_tb.Text = "target %.2f" % self.target
        self.apply_filter()
        self.update_selection()

    def apply_filter(self):
        text = (self.search_tb.Text or "").strip()
        self.search_hint.Visibility = (Visibility.Collapsed if text
                                       else Visibility.Visible)
        only_off = bool(self.only_off_cb.IsChecked)
        shown = ObservableCollection[object]()
        for r in self.rows:
            if not r.matches(text):
                continue
            if only_off and r.status not in ("low", "high"):
                continue
            shown.Add(r)
        self.rows_dg.ItemsSource = shown

    def checked_families(self):
        fams = {}
        for r in self.rows:
            if r.checked:
                fams.setdefault(r.fam_key, r)
        return fams

    def update_selection(self):
        n = len(self.checked_families())
        if n == 0:
            self.selection_tb.Text = "No family selected"
        else:
            self.selection_tb.Text = "%d %s selected" % (
                n, "family" if n == 1 else "families")
        self.apply_btn.IsEnabled = n > 0

    def read_target(self):
        try:
            value = float((self.pf_tb.Text or "").replace(",", "."))
        except ValueError:
            return None
        return value if 0.1 <= value <= 1.0 else None

    def set_checked(self, predicate):
        PFRow.on_check = None
        for r in self.rows:
            r.checked = predicate(r)
        PFRow.on_check = self.update_selection
        self.update_selection()

    # -- events ------------------------------------------------------------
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

    def chip_click(self, sender, args):
        self.pf_tb.Text = str(sender.Tag)

    def pf_changed(self, sender, args):
        value = self.read_target()
        if value is None:
            self.status_tb.Text = "Enter a power factor between 0.10 and 1.00."
            self.apply_btn.IsEnabled = False
            return
        self.target = value
        self.status_tb.Text = ("Tick the families to correct, then apply "
                               "power factor %.2f." % value)
        self.refresh()

    def select_off_click(self, sender, args):
        off = set(r.fam_key for r in self.rows
                  if r.status in ("low", "high"))
        self.set_checked(lambda r: r.fam_key in off)

    def select_all_click(self, sender, args):
        visible = set(r.fam_key for r in self.rows_dg.ItemsSource)
        self.set_checked(lambda r: r.fam_key in visible)

    def clear_click(self, sender, args):
        self.set_checked(lambda r: False)

    def export_click(self, sender, args):
        path = forms.save_file(file_ext="csv",
                               default_name="Family_Power_Factor_Audit")
        if not path:
            return
        with codecs.open(path, "w", "utf-8-sig") as f:
            f.write("Family,Type,Instances,Power Factor,Apparent Load (VA),"
                    "True Load (W),Load Classification,Poles / Voltage,"
                    "Load set by,PF set by,All connector links,Status\n")
            for r in self.rows:
                cells = [r.family, r.type_name, str(r.instances), r.pf_text,
                         r.va_text.replace(",", ""),
                         r.w_text.replace(",", ""), r.load_class,
                         r.poles_text, r.load_source, r.source,
                         r.links.replace("\n", " | "), r.status]
                f.write(",".join('"%s"' % c.replace('"', "'")
                                 for c in cells) + "\n")
        self.status_tb.Text = "Exported to %s" % path

    def apply_click(self, sender, args):
        new_pf = self.read_target()
        if new_pf is None:
            return
        fams = self.checked_families()
        if not fams:
            return
        if not forms.alert(
                "Set the power factor of %d %s to %.2f?\n\nEvery placed "
                "instance updates automatically. Undo is available."
                % (len(fams), "family" if len(fams) == 1 else "families",
                   new_pf), yes=True, no=True):
            return

        ok, failed = 0, []
        for key, row in fams.items():
            fam = row.fam
            connectors = [r.info for r in self.rows if r.fam_key == key]
            unique = {}
            for info in connectors:
                unique[info["connector_id"]] = info
            connectors = list(unique.values())
            self.status_tb.Text = "Updating %s ..." % fam.Name
            try:
                if set_pf_in_project(fam, connectors, new_pf):
                    how = "set on project %s" % (
                        "instances" if any(c["assoc_instance"]
                                           for c in connectors) else "types")
                else:
                    set_pf_in_family(fam, connectors, new_pf)
                    how = "family edited and reloaded"
                for r in self.rows:
                    if r.fam_key == key:
                        r.mark_done(new_pf, how)
                ok += 1
            except Exception as err:
                failed.append("%s: %s" % (fam.Name, err))

        self.set_checked(lambda r: False)
        self.refresh()
        msg = "%d %s set to %.2f." % (ok, "family" if ok == 1 else
                                      "families", new_pf)
        if failed:
            msg += "  Failed: " + "; ".join(failed)
        msg += "  Run Panel Phase Load kW / refresh the panel schedules."
        self.status_tb.Text = msg


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def main():
    rows = collect_rows()
    if not rows:
        forms.alert("No placed family with an electrical power connector "
                    "was found.", exitscript=True)
    AuditWindow(rows).ShowDialog()


main()
