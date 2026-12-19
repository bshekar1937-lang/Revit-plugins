# -*- coding: utf-8 -*-
__title__ = "Load Class\nCheck"
__doc__ = (
    "Finds why the Load Classification table of a panel schedule does not "
    "add up to the panel total. Rebuilds every classification from the "
    "connectors of all elements fed by the panel (sub-DBs included), "
    "compares it with the table and lists the elements behind every "
    "difference: double counting, DB families carrying their own load, "
    "families with two power connectors, spares with load and circuits "
    "whose load differs from their elements."
)

# =============================================================================
# LOAD CLASSIFICATION CHECK
# -----------------------------------------------------------------------------
# Run it with a panel schedule open (or a panel selected).
#
# What it does
#   1. Walks every circuit of the panel, and of every sub-DB below it, down
#      to the elements. For each element it reads the POWER CONNECTOR that
#      sits on that circuit: Apparent Load, Power Factor, Load
#      Classification.
#   2. Adds those loads up per classification ("rebuilt") and reads the
#      Load Classification table printed in the panel schedule ("table").
#   3. Prints, per classification: rebuilt | table | difference.
#   4. Prints every suspect that adds load twice or adds load that is not on
#      a circuit:
#        - the same element counted more than once
#        - a DB / panel family whose own connector carries a load
#        - an element with more than one power connector on circuits
#        - spare circuits that carry a load
#        - circuits whose load differs from the sum of their elements
#      Element ids are links: click one to select it in the model.
#
# READ ONLY - changes nothing in the model.
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import re

from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, Domain, ElementId, FamilyInstance,
    FilteredElementCollector, SectionType, StorageType, UnitTypeId,
    UnitUtils,
)
from Autodesk.Revit.DB.Electrical import (
    ElectricalLoadClassification, ElectricalSystemType, PanelScheduleView,
)
from pyrevit import forms, script

doc = __revit__.ActiveUIDocument.Document
uidoc = __revit__.ActiveUIDocument
output = script.get_output()

TOL_KVA = 0.05                     # differences below this are ignored


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def element_id_value(eid):
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def bip_id(name):
    b = getattr(BuiltInParameter, name)
    return ElementId(b)


def to_kva(internal):
    return UnitUtils.ConvertFromInternalUnits(
        internal, UnitTypeId.VoltAmperes) / 1000.0


def bip_double(element, name):
    b = getattr(BuiltInParameter, name, None)
    if b is None:
        return None
    p = element.get_Parameter(b)
    if p is None or not p.HasValue or p.StorageType != StorageType.Double:
        return None
    return p.AsDouble()


def link(eid):
    try:
        return output.linkify(eid)
    except Exception:
        return str(element_id_value(eid))


def is_panel_category(el):
    return (el is not None and el.Category is not None
            and element_id_value(el.Category.Id)
            == int(BuiltInCategory.OST_ElectricalEquipment))


def power_circuits(panel):
    mep = getattr(panel, "MEPModel", None)
    if mep is None:
        return []
    try:
        systems = mep.GetAssignedElectricalSystems()
    except AttributeError:
        systems = mep.AssignedElectricalSystems
    if systems is None:
        return []
    return [s for s in systems
            if s.SystemType == ElectricalSystemType.PowerCircuit]


def element_label(el):
    try:
        sym = el.Symbol
        return "%s : %s" % (sym.Family.Name, el.Name)
    except Exception:
        return el.Name


# ----------------------------------------------------------------------------
# connector data
# ----------------------------------------------------------------------------
LC_NAMES = {}


def classification_name(lc_id):
    key = element_id_value(lc_id)
    if key not in LC_NAMES:
        lc = doc.GetElement(lc_id) if key > 0 else None
        LC_NAMES[key] = lc.Name if lc is not None else "(none)"
    return LC_NAMES[key]


def connector_value(info, bip_name):
    try:
        v = info.GetConnectorParameterValue(bip_id(bip_name))
    except Exception:
        return None
    if v is None:
        return None
    return getattr(v, "Value", None)


def power_connectors(el):
    """[(connector, apparent kVA, pf, classification, circuit id)]"""
    result = []
    mep = getattr(el, "MEPModel", None)
    if mep is None or mep.ConnectorManager is None:
        return result
    for c in mep.ConnectorManager.Connectors:
        try:
            if c.Domain != Domain.DomainElectrical:
                continue
            info = c.GetMEPConnectorInfo()
        except Exception:
            continue
        va = connector_value(info, "RBS_ELEC_APPARENT_LOAD")
        if va is None:
            continue
        pf = connector_value(info, "RBS_ELEC_POWER_FACTOR")
        lc = connector_value(info, "RBS_ELEC_LOAD_CLASSIFICATION")
        lc_name = classification_name(lc) if isinstance(lc, ElementId) \
            else "(none)"
        sys_id = None
        try:
            if c.MEPSystem is not None:
                sys_id = element_id_value(c.MEPSystem.Id)
        except Exception:
            pass
        result.append((c, to_kva(va), pf if pf is not None else 1.0,
                       lc_name, sys_id))
    return result


# ----------------------------------------------------------------------------
# walk the panel tree
# ----------------------------------------------------------------------------
class Walk(object):

    def __init__(self, root):
        self.root = root
        self.by_class = {}             # classification -> kVA
        self.items = {}                # classification -> [(kVA, text, id)]
        self.counted = {}              # element id -> number of times
        self.suspects = []             # [kind, text, kVA, element id]
        self.visited_panels = set()

    def add(self, lc_name, kva, text, eid):
        self.by_class[lc_name] = self.by_class.get(lc_name, 0.0) + kva
        self.items.setdefault(lc_name, []).append((kva, text, eid))

    def run(self):
        self.walk_panel(self.root, self.root.Name)
        for key, n in self.counted.items():
            if n > 1:
                el = doc.GetElement(ElementId(key))
                self.suspects.append([
                    "Counted %d times" % n, element_label(el), None, el.Id])

    def walk_panel(self, panel, path):
        pid = element_id_value(panel.Id)
        if pid in self.visited_panels:
            self.suspects.append(["Feed loop / panel fed twice", path, None,
                                  panel.Id])
            return
        self.visited_panels.add(pid)
        for circuit in power_circuits(panel):
            self.walk_circuit(circuit, path)

    def walk_circuit(self, circuit, path):
        cid = element_id_value(circuit.Id)
        c_kva = to_kva(bip_double(circuit, "RBS_ELEC_APPARENT_LOAD") or 0.0)
        where = "%s / %s" % (path, circuit.CircuitNumber)
        elements = list(circuit.Elements) if circuit.Elements else []

        if not elements:
            if c_kva > TOL_KVA:
                self.suspects.append(["Spare / empty circuit with load",
                                      "%s  %s" % (where, circuit.LoadName),
                                      c_kva, circuit.Id])
                self.add("Spare (circuit)", c_kva, where, circuit.Id)
            return

        circuit_sum = 0.0
        for el in elements:
            key = element_id_value(el.Id)
            self.counted[key] = self.counted.get(key, 0) + 1
            conns = power_connectors(el)
            on_this = [x for x in conns if x[4] == cid] or conns[:1]
            on_any = [x for x in conns if x[4] is not None]
            if len(on_any) > 1:
                self.suspects.append([
                    "%d power connectors on circuits" % len(on_any),
                    "%s  (%s)" % (element_label(el), where),
                    sum(x[1] for x in on_any), el.Id])

            sub_db = is_panel_category(el) and power_circuits(el)
            for c, kva, pf, lc_name, _ in on_this:
                if sub_db:
                    if kva > TOL_KVA:
                        self.suspects.append([
                            "DB family carries its own load",
                            "%s  (%s)" % (element_label(el), where),
                            kva, el.Id])
                        self.add(lc_name, kva,
                                 "%s  [own load of DB]" % element_label(el),
                                 el.Id)
                        circuit_sum += kva
                    continue
                self.add(lc_name, kva, "%s  (%s)" % (element_label(el),
                                                    where), el.Id)
                circuit_sum += kva

            if sub_db:
                before = sum(self.by_class.values())
                self.walk_panel(el, "%s > %s" % (path, el.Name))
                circuit_sum += sum(self.by_class.values()) - before

        if abs(circuit_sum - c_kva) > TOL_KVA:
            self.suspects.append([
                "Circuit load %.2f <> elements %.2f" % (c_kva, circuit_sum),
                "%s  %s" % (where, circuit.LoadName), c_kva - circuit_sum,
                circuit.Id])


# ----------------------------------------------------------------------------
# read the Load Classification table printed in the panel schedule
# ----------------------------------------------------------------------------
NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*")


def parse_number(text):
    m = NUM_RE.search(text or "")
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def schedule_table(view, known_names):
    """{classification: connected load as printed} from the schedule."""
    found = {}
    for section in (SectionType.Summary, SectionType.Footer,
                    SectionType.Body, SectionType.Header):
        try:
            data = view.GetTableData().GetSectionData(section)
        except Exception:
            continue
        if data is None:
            continue
        for r in range(data.NumberOfRows):
            texts = []
            for c in range(data.NumberOfColumns):
                try:
                    texts.append((view.GetCellText(section, r, c) or "")
                                 .strip())
                except Exception:
                    texts.append("")
            for i, t in enumerate(texts):
                if t in known_names and t not in found:
                    for nxt in texts[i + 1:]:
                        v = parse_number(nxt)
                        if v is not None:
                            found[t] = v
                            break
                    break
    return found


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def pick_panel():
    view = doc.ActiveView
    if isinstance(view, PanelScheduleView):
        return doc.GetElement(view.GetPanel()), view
    for eid in uidoc.Selection.GetElementIds():
        el = doc.GetElement(eid)
        if is_panel_category(el) and power_circuits(el):
            return el, find_schedule(el)
    panels = sorted([p for p in FilteredElementCollector(doc)
                     .OfCategory(BuiltInCategory.OST_ElectricalEquipment)
                     .WhereElementIsNotElementType() if power_circuits(p)],
                    key=lambda p: p.Name)
    name = forms.SelectFromList.show([p.Name for p in panels],
                                     title="Panel to check")
    if not name:
        script.exit()
    panel = [p for p in panels if p.Name == name][0]
    return panel, find_schedule(panel)


def find_schedule(panel):
    pid = element_id_value(panel.Id)
    for v in FilteredElementCollector(doc).OfClass(PanelScheduleView):
        try:
            if element_id_value(v.GetPanel()) == pid:
                return v
        except Exception:
            pass
    return None


def main():
    panel, view = pick_panel()
    walk = Walk(panel)
    walk.run()

    total_connected = to_kva(
        bip_double(panel, "RBS_ELEC_PANEL_TOTALLOAD_PARAM") or 0.0)
    rebuilt_total = sum(walk.by_class.values())

    known = set(walk.by_class.keys())
    for lc in FilteredElementCollector(doc).OfClass(
            ElectricalLoadClassification):
        known.add(lc.Name)
    known.add("Spare")
    table = schedule_table(view, known) if view is not None else {}
    table_total = sum(table.values())
    # the schedule may print VA instead of kVA
    if table_total > 0 and rebuilt_total > 0 and \
            table_total / rebuilt_total > 100:
        table = dict((k, v / 1000.0) for k, v in table.items())
        table_total /= 1000.0

    output.print_md("# Load Classification Check - %s" % panel.Name)
    output.print_md(
        "| | kVA (= kW at PF 1) |\n|---|---|\n"
        "| Revit panel Total Connected | **%.2f** |\n"
        "| Rebuilt from all elements | **%.2f** |\n"
        "| Load Classification table (schedule) | **%.2f** |\n"
        "| Table - Total Connected | **%+.2f** |"
        % (total_connected, rebuilt_total, table_total,
           table_total - total_connected))

    # per classification
    rows = []
    for name in sorted(set(walk.by_class) | set(table)):
        rebuilt = walk.by_class.get(name, 0.0)
        printed = table.get(name)
        diff = (printed - rebuilt) if printed is not None else None
        flag = ""
        if printed is None:
            flag = "not in table"
        elif abs(diff) > TOL_KVA:
            flag = '<b style="color:#BE123C">DIFFERS</b>'
        rows.append([name, "%.2f" % rebuilt,
                     "%.2f" % printed if printed is not None else "-",
                     "%+.2f" % diff if diff is not None else "-", flag])
    output.print_md("## Per classification")
    output.print_table(rows, columns=["Load Classification",
                                      "Rebuilt (kVA)", "Table (kVA)",
                                      "Table - Rebuilt", ""])

    # suspects
    output.print_md("## Suspects (load counted twice or not on a circuit)")
    if walk.suspects:
        output.print_table(
            [[k, t, "%.2f" % v if v is not None else "", link(i)]
             for k, t, v, i in sorted(walk.suspects,
                                      key=lambda s: -(abs(s[2] or 0)))],
            columns=["Problem", "Where", "kVA", "Element"])
    else:
        output.print_md("No double counting, no DB own loads, no multi-"
                        "connector elements, no loaded spares found.")

    # biggest contributors of differing classifications
    for name in sorted(walk.by_class):
        printed = table.get(name)
        if printed is None or abs(printed - walk.by_class[name]) <= TOL_KVA:
            continue
        items = sorted(walk.items.get(name, []), key=lambda x: -x[0])[:25]
        output.print_md("### %s - largest loads" % name)
        output.print_table([["%.2f" % k, t, link(i)] for k, t, i in items],
                           columns=["kVA", "Element (path)", "Id"])

    output.print_md(
        "_Table values are read from the panel schedule as printed. If the "
        "schedule shows only some classifications, scroll the table in "
        "Revit: rows that do not fit in the template are not printed._")


main()
