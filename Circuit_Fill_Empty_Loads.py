# -*- coding: utf-8 -*-
"""Fill Empty Loads - pyRevit (IronPython 2.7), Revit 2023 - 2027.

Why panel schedule load formulas show 0:
  A calculated value such as
      P1-Count * P1-Load + P2-Count * P2-Load + ...
  is only worked out when EVERY parameter in it has a value. On a circuit
  that uses only group 1 (e.g. EM4 / 8 / 5.00), the group 2 ... 7 Count and
  Load parameters are EMPTY (not 0), so the whole result shows 0.
  A Count / Load parameter of type TEXT cannot be calculated with at all.

What this does:
  1. Finds the Count / Load parameters of the electrical circuits (names
     ending in "Count" or "Load", e.g. JCB_LS_P1-Count, JCB_LS_P3-Load).
  2. Shows a report: per parameter its type and how many circuits have it
     empty; TEXT parameters are flagged (they must be Number / Integer).
  3. After you confirm: writes 0 into every EMPTY numeric Count / Load
     parameter. Values already filled in are never changed.
     One transaction - Ctrl+Z in Revit undoes it.
"""
import re

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

TITLE = "Fill Empty Loads"
VERSION = "1.0"
# parameter names to look at: ...Count / ...Load (case-insensitive),
# e.g. JCB_LS_P1-Count, JCB_LS_P7-Load
NAME_PATTERN = re.compile(r"(count|load)\s*$", re.IGNORECASE)
# Revit's own load parameters are calculated by Revit - never touched
SKIP_NAMES = ("apparent load", "true load", "load classification",
              "load name", "connected load", "demand load")

doc = revit.doc
output = script.get_output()


def wanted(name):
    low = (name or "").lower()
    if not NAME_PATTERN.search(low):
        return False
    return not any(skip in low for skip in SKIP_NAMES)


def circuits(document):
    return list(DB.FilteredElementCollector(document)
                .OfCategory(DB.BuiltInCategory.OST_ElectricalCircuit)
                .WhereElementIsNotElementType())


def survey(items):
    """{name: {"type": storage type, "empty": [params], "filled": n,
    "readonly": n}} for the Count / Load parameters of the circuits."""
    found = {}
    for element in items:
        for parameter in element.Parameters:
            try:
                name = parameter.Definition.Name
            except Exception:
                continue
            if not wanted(name):
                continue
            info = found.setdefault(name, {
                "type": str(parameter.StorageType), "empty": [],
                "filled": 0, "readonly": 0})
            if parameter.IsReadOnly:
                info["readonly"] += 1
            elif parameter.HasValue:
                info["filled"] += 1
            else:
                info["empty"].append(parameter)
    return found


def natural_key(name):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", name)]


def report_lines(found):
    lines = []
    for name in sorted(found, key=natural_key):
        info = found[name]
        kind = info["type"]
        text = u"{}  ({}): {} filled, {} empty".format(
            name, "TEXT" if kind == "String" else kind, info["filled"],
            len(info["empty"]))
        if info["readonly"]:
            text += u", {} read-only".format(info["readonly"])
        if kind == "String":
            text += u"  <- TEXT: a formula cannot calculate with it"
        lines.append(text)
    return lines


def fill(found):
    """0 into every empty numeric parameter. Returns (filled, failed)."""
    done, failed = 0, 0
    for info in found.values():
        if info["type"] not in ("Double", "Integer"):
            continue
        for parameter in info["empty"]:
            try:
                ok = parameter.Set(0.0 if info["type"] == "Double" else 0)
                if ok is False:
                    failed += 1
                else:
                    done += 1
            except Exception:
                failed += 1
    return done, failed


def main():
    items = circuits(doc)
    if not items:
        forms.alert("This model has no electrical circuits.", title=TITLE)
        return
    found = survey(items)
    if not found:
        forms.alert(u"No Count / Load parameters found on the {} circuits."
                    .format(len(items)),
                    sub_msg=u"The script looks for parameter names ending in "
                    u"“Count” or “Load” (e.g. "
                    u"JCB_LS_P1-Count).", title=TITLE)
        return
    lines = report_lines(found)
    output.print_md(u"## {} v{} - {} circuits".format(TITLE, VERSION,
                                                     len(items)))
    for line in lines:
        print(line)
    texts = [n for n, i in found.items() if i["type"] == "String"]
    empty = sum(len(i["empty"]) for i in found.values()
                if i["type"] in ("Double", "Integer"))
    warning = (u"\n\n{} parameter(s) are TEXT ({}). A formula cannot "
               u"calculate with text - change them to Number in Manage > "
               u"Project Parameters (or the shared parameter file)."
               .format(len(texts), u", ".join(sorted(texts, key=natural_key)))
               if texts else u"")
    if not empty:
        forms.alert(u"No empty numeric Count / Load values - nothing to "
                    u"fill." + warning, expanded=u"\n".join(lines),
                    title=TITLE, warn_icon=bool(texts))
        return
    if not forms.alert(
            u"{} empty Count / Load value(s) found on {} circuits.".format(
                empty, len(items)),
            sub_msg=u"Fill them with 0? Values already filled in are not "
                    u"changed. One Ctrl+Z undoes it." + warning,
            expanded=u"\n".join(lines), title=TITLE, yes=True, no=True):
        return
    with revit.Transaction(TITLE):
        done, failed = fill(found)
    message = u"{} empty value(s) set to 0.".format(done)
    if failed:
        message += u" {} could not be set.".format(failed)
    print(message)
    forms.alert(message, sub_msg=u"Open the panel schedule again - the load "
                u"formulas now have a value for every circuit." + warning,
                title=TITLE, warn_icon=bool(failed or texts))


if __name__ == "__main__":
    main()
