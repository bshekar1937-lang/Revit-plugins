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
#      Poles and Voltage, and which family parameter (if any) drives the
#      Power Factor.
#   3. Prints a report per family type. Power factors below LOW_PF are
#      flagged in red.
#   4. Optionally: pick the families to correct and enter a new power factor.
#      The tool sets it the quickest way possible:
#        - PF driven by a TYPE parameter      -> set on the types in the
#                                                project (no family reload)
#        - PF driven by an INSTANCE parameter -> set on every instance
#        - PF fixed on the connector, or driven by a formula
#                                             -> the family is edited and
#                                                loaded back into the project
#   Every placed fixture picks the new value up automatically.
#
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
from pyrevit import forms, script

doc = __revit__.ActiveUIDocument.Document
output = script.get_output()

LOW_PF = 1.0                       # flag power factors below this (target PF = 1)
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

            driver = "connector (fixed)"
            if assoc is not None:
                kind = "instance" if assoc.IsInstance else "type"
                driver = "%s param '%s'" % (kind, assoc.Definition.Name)
                if assoc.Formula:
                    driver += " = " + assoc.Formula

            result.append({
                "connector_id": element_id_value(ce.Id),
                "assoc_name": assoc.Definition.Name if assoc else None,
                "assoc_instance": bool(assoc and assoc.IsInstance),
                "assoc_formula": bool(assoc and assoc.Formula),
                "driver": driver,
                "load_class": lc_name,
                "poles": poles_p.AsInteger() if poles_p else 0,
                "voltage": UnitUtils.ConvertFromInternalUnits(
                    volt_p.AsDouble(), UnitTypeId.Volts) if volt_p else 0.0,
                "per_type": per_type,
            })
    finally:
        fdoc.Close(False)
    return result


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
# main
# ----------------------------------------------------------------------------
def main():
    fams = placed_families()
    if not fams:
        forms.alert("No placed family with an electrical power connector "
                    "was found.", exitscript=True)

    data = []                      # (family, connectors, types)
    rows = []
    with forms.ProgressBar(title="Reading families ({value} of {max_value})",
                           cancellable=True) as pb:
        for n, entry in enumerate(sorted(fams.values(),
                                         key=lambda e: e["family"].Name)):
            if pb.cancelled:
                break
            pb.update_progress(n + 1, len(fams))
            fam = entry["family"]
            try:
                connectors = read_family(fam)
            except Exception as err:
                rows.append([fam.Name, "", "", "", "", "", "", "",
                             "could not open: %s" % err])
                continue
            if not connectors:
                continue
            data.append((fam, connectors, entry["types"]))
            for tname, count in sorted(entry["types"].items()):
                for info in connectors:
                    pf, va = info["per_type"].get(tname, (None, 0.0))
                    if info["assoc_instance"]:
                        used = instance_pf_values(fam, info["assoc_name"])
                        pf_text = ", ".join("%.2f" % v for v in sorted(used))
                        low = any(v < LOW_PF for v in used)
                    else:
                        pf_text = "%.2f" % pf if pf is not None else "?"
                        low = pf is not None and pf < LOW_PF
                    if low:
                        pf_text = '<span style="color:red"><b>%s</b></span>' \
                                  % pf_text
                    rows.append([fam.Name, tname, str(count), pf_text,
                                 "%.0f" % va,
                                 "%.0f" % (va * (pf or 0.0)),
                                 info["load_class"],
                                 "%dP / %.0f V" % (info["poles"],
                                                   info["voltage"]),
                                 info["driver"]])

    output.print_md("## Family Power Factor Audit")
    output.print_md("Power factors below **%.2f** are shown in red." % LOW_PF)
    output.print_table(rows, columns=[
        "Family", "Type", "Instances", "Power Factor", "Apparent Load (VA)",
        "True Load (W)", "Load Classification", "Poles / Voltage",
        "PF set by"])

    # ---------------- optional fix ----------------
    low = []
    for fam, connectors, types in data:
        flag = any(pf is not None and pf < LOW_PF
                   for info in connectors
                   for pf, _ in info["per_type"].values())
        label = "%s%s" % ("[LOW]  " if flag else "", fam.Name)
        low.append((label, fam, connectors))
    low.sort(key=lambda x: (not x[0].startswith("[LOW]"), x[0]))

    picked = forms.SelectFromList.show(
        [x[0] for x in low], multiselect=True,
        title="Families to correct (Cancel = report only)",
        button_name="Set power factor")
    if not picked:
        return
    value = forms.ask_for_string(
        default="1.0", prompt="New power factor for the %d selected "
        "families (0.1 - 1.0):" % len(picked), title="Power factor")
    try:
        new_pf = float(value)
    except (TypeError, ValueError):
        forms.alert("Not a number - nothing changed.", exitscript=True)
    if not 0.1 <= new_pf <= 1.0:
        forms.alert("Power factor must be between 0.1 and 1.0 - nothing "
                    "changed.", exitscript=True)

    done = []
    for label, fam, connectors in low:
        if label not in picked:
            continue
        try:
            if set_pf_in_project(fam, connectors, new_pf):
                done.append([fam.Name, "type / instance parameter"])
            else:
                set_pf_in_family(fam, connectors, new_pf)
                done.append([fam.Name, "family edited and reloaded"])
        except Exception as err:
            done.append([fam.Name, "FAILED: %s" % err])

    output.print_md("### Power factor set to %.2f" % new_pf)
    output.print_table(done, columns=["Family", "How"])
    output.print_md("Run **Panel Phase Load kW** again to refresh the panel "
                    "schedules.")


main()
