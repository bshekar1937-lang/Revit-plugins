# -*- coding: utf-8 -*-
"""Load calculations from an Excel (CSV) formula sheet.

The Revit API cannot create formulas inside panel schedules, so this tool
calculates values itself and writes them into parameters that the schedule
shows as {Parameter}.

The formula sheet (edit in Excel, save as CSV UTF-8) has one row per
requirement:

    Enabled | Applies to | Target parameter | Formula | Unit | Decimals | Note
    Yes     | Panel      | JAC_EL_TDL_kVA   | {JAC_EL_MDL_kVA} * {JAC_EL_ODF} | kVA | 2 | ...

Formula language
    {Parameter}           a parameter of the panel / circuit (instance or type)
    {Parameter:kVA}       read it in a unit: VA kVA W kW A kA V mm m
    {@RBS_ELEC_...}       a built-in parameter by its API name (any language)
    {Target of an earlier row}  uses the value just calculated
    + - * / ^ ( )         arithmetic;  > < >= <= = <> comparisons
    sqrt(x) abs(x) round(x, n) ceil(x) floor(x) min(a, b, ...) max(a, b, ...)
    if(condition, value_if_true, value_if_false)
    sum_circuits(expr)  max_circuits(expr)  count_circuits()
                          (panel rows: over the circuits fed by the panel)

Order: for each panel, its circuit rows are calculated first (for each
circuit), then its panel rows - so panel rows can sum circuit results.
Rows run top to bottom, so a row can use the targets of rows above it.
Never start a formula with '=' in Excel (it would become an Excel formula).
"""

import io
import math
import os
import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalEquipment
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()
config = script.get_config()

TITLE = "Load Calculations"

UNIT_NAMES = {
    "va": "VoltAmperes", "kva": "KilovoltAmperes",
    "w": "Watts", "kw": "Kilowatts",
    "a": "Amperes", "ka": "Kiloamperes",
    "v": "Volts", "mm": "Millimeters", "m": "Meters",
}

COLUMNS = ["Enabled", "Applies to", "Target parameter", "Formula", "Unit",
           "Decimals", "Note"]

# Sample sheet. Parameter names starting JAC_EL_ are examples - rename them
# to your own shared parameters (add those to Electrical Equipment for
# Panel rows, Electrical Circuits for Circuit rows).
STARTER_ROWS = [
    ["Yes", "Panel", "JAC_EL_TCL_kVA", "{Total Connected:kVA}", "kVA", "2",
     "Total connected load (TCL) in kVA"],
    ["Yes", "Panel", "JAC_EL_MDL_kVA", "{Total Estimated Demand:kVA}",
     "kVA", "2", "Maximum demand load (MDL) = Revit total estimated demand"],
    ["Yes", "Panel", "JAC_EL_DemandFactor",
     "if({JAC_EL_TCL_kVA} > 0, {JAC_EL_MDL_kVA} / {JAC_EL_TCL_kVA}, 0)", "",
     "2", "Demand factor = MDL / TCL"],
    ["Yes", "Panel", "JAC_EL_TDL_kVA",
     "{JAC_EL_MDL_kVA} * {JAC_EL_OverallDiversityFactor}", "kVA", "2",
     "Total diversified load = MDL x overall diversity factor (typed per "
     "panel)"],
    ["Yes", "Panel", "JAC_EL_TDL_Current_A",
     "{JAC_EL_TDL_kVA} * 1000 / (sqrt(3) * 400)", "A", "1",
     "Diversified current, 3-phase 400 V"],
    ["No", "Panel", "JAC_EL_Spare_Percent",
     "if({Total Connected:kVA} > 0, 100 * (1 - {Total Estimated Demand:kVA} "
     "/ {Total Connected:kVA}), 0)", "", "0", "Example only"],
    ["No", "Panel", "JAC_EL_CircuitLoadSum_kVA",
     "sum_circuits({Apparent Load:kVA})", "kVA", "2",
     "Example: sum of the circuits fed by this panel"],
    ["No", "Panel", "JAC_EL_LargestCircuit_kVA",
     "max_circuits({Apparent Load:kVA})", "kVA", "2", "Example"],
    ["Yes", "Circuit", "JAC_EL_DesignCurrent_A",
     "if({Number of Poles} = 3, {Apparent Load:VA} / (sqrt(3) * 400), "
     "{Apparent Load:VA} / 230)", "A", "1",
     "Design current Ib: 3-phase at 400 V, else 230 V"],
    ["No", "Circuit", "JAC_EL_VoltDrop_Percent",
     "{JAC_EL_mV_per_A_m} * {JAC_EL_DesignCurrent_A} * {Length:m} / 1000 "
     "/ if({Number of Poles} = 3, 400, 230) * 100", "", "2",
     "Example: voltage drop % from cable mV/A/m"],
]


def bind():
    global doc, output, config
    doc = revit.doc
    output = script.get_output()
    config = script.get_config()


def element_name(element):
    try:
        return element.Name
    except Exception:
        return DB.Element.Name.GetValue(element)


# =============================================================================
# Formula parser (no eval - a small, safe expression language)
# =============================================================================
TOKEN_RE = re.compile(r"""\s*(?:
    (?P<num>\d+(?:\.\d*)?(?:[eE][-+]?\d+)?|\.\d+)
  | (?P<ref>\{[^{}]+\})
  | (?P<name>[A-Za-z_][A-Za-z_0-9]*)
  | (?P<op><=|>=|<>|!=|==|[-+*/^(),<>=])
)""", re.X)


class FormulaError(Exception):
    pass


def tokenize(text):
    tokens, pos = [], 0
    text = text.strip()
    if text.startswith("="):
        text = text[1:]
    while pos < len(text):
        match = TOKEN_RE.match(text, pos)
        if not match or match.end() == pos:
            if text[pos:].strip() == "":
                break
            raise FormulaError(u"cannot read '{}'".format(text[pos:pos + 15]))
        pos = match.end()
        kind = match.lastgroup
        tokens.append((kind, match.group(kind)))
    tokens.append(("end", None))
    return tokens


class Parser(object):
    def __init__(self, text):
        self.tokens = tokenize(text)
        self.i = 0

    def peek(self):
        return self.tokens[self.i]

    def take(self, value=None):
        token = self.tokens[self.i]
        if value is not None and token[1] != value:
            raise FormulaError(u"expected '{}'".format(value))
        self.i += 1
        return token

    def parse(self):
        node = self.comparison()
        if self.peek()[0] != "end":
            raise FormulaError(u"unexpected '{}'".format(self.peek()[1]))
        return node

    def comparison(self):
        left = self.additive()
        if self.peek()[1] in ("<", ">", "<=", ">=", "=", "==", "<>", "!="):
            op = self.take()[1]
            return ("cmp", op, left, self.additive())
        return left

    def additive(self):
        node = self.term()
        while self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            node = ("bin", op, node, self.term())
        return node

    def term(self):
        node = self.power()
        while self.peek()[1] in ("*", "/"):
            op = self.take()[1]
            node = ("bin", op, node, self.power())
        return node

    def power(self):
        node = self.unary()
        if self.peek()[1] == "^":
            self.take()
            return ("bin", "^", node, self.power())
        return node

    def unary(self):
        if self.peek()[1] == "-":
            self.take()
            return ("neg", self.unary())
        if self.peek()[1] == "+":
            self.take()
        return self.primary()

    def primary(self):
        kind, value = self.take()
        if kind == "num":
            return ("num", float(value))
        if kind == "ref":
            inner = value[1:-1].strip()
            unit = None
            if ":" in inner:
                head, tail = inner.rsplit(":", 1)
                if tail.strip().lower() in UNIT_NAMES:
                    inner, unit = head.strip(), tail.strip().lower()
            return ("ref", inner, unit)
        if kind == "name":
            name = value.lower()
            self.take("(")
            args = []
            if self.peek()[1] != ")":
                args.append(self.comparison())
                while self.peek()[1] == ",":
                    self.take()
                    args.append(self.comparison())
            self.take(")")
            if name not in FUNCTIONS:
                raise FormulaError(u"unknown function '{}'".format(value))
            return ("call", name, args)
        if value == "(":
            node = self.comparison()
            self.take(")")
            return node
        raise FormulaError(u"unexpected '{}'".format(value or "end"))


def compile_formula(text):
    return Parser(text).parse()


def evaluate(node, ctx):
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "ref":
        return ctx.value(node[1], node[2])
    if kind == "neg":
        return -evaluate(node[1], ctx)
    if kind == "bin":
        a, b = evaluate(node[2], ctx), evaluate(node[3], ctx)
        op = node[1]
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            if b == 0:
                raise FormulaError("division by zero")
            return a / b
        return a ** b
    if kind == "cmp":
        a, b = evaluate(node[2], ctx), evaluate(node[3], ctx)
        op = node[1]
        result = {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b,
                  "=": abs(a - b) < 1e-9, "==": abs(a - b) < 1e-9,
                  "<>": abs(a - b) >= 1e-9, "!=": abs(a - b) >= 1e-9}[op]
        return 1.0 if result else 0.0
    if kind == "call":
        return FUNCTIONS[node[1]](node[2], ctx)
    raise FormulaError("bad formula")


def _args(args, ctx, count=None):
    if count is not None and len(args) != count:
        raise FormulaError(u"needs {} value(s)".format(count))
    return [evaluate(a, ctx) for a in args]


def _if(args, ctx):
    if len(args) != 3:
        raise FormulaError("if needs 3 values: if(condition, yes, no)")
    return evaluate(args[1], ctx) if evaluate(args[0], ctx) \
        else evaluate(args[2], ctx)


def _over_circuits(args, ctx, combine):
    if len(args) != 1:
        raise FormulaError("needs one value")
    values = [evaluate(args[0], child) for child in ctx.circuits()]
    return combine(values) if values else 0.0


FUNCTIONS = {
    "sqrt": lambda a, c: math.sqrt(_args(a, c, 1)[0]),
    "abs": lambda a, c: abs(_args(a, c, 1)[0]),
    "ceil": lambda a, c: float(math.ceil(_args(a, c, 1)[0])),
    "floor": lambda a, c: float(math.floor(_args(a, c, 1)[0])),
    "round": lambda a, c: round(*(lambda v: (v[0], int(v[1]) if len(v) > 1
                                             else 0))(_args(a, c))),
    "min": lambda a, c: min(_args(a, c)),
    "max": lambda a, c: max(_args(a, c)),
    "if": lambda a, c: _if(a, c),
    "sum_circuits": lambda a, c: _over_circuits(a, c, sum),
    "max_circuits": lambda a, c: _over_circuits(a, c, max),
    "count_circuits": lambda a, c: float(len(c.circuits())),
}


# =============================================================================
# Revit values
# =============================================================================
def unit_id(name):
    return getattr(DB.UnitTypeId, UNIT_NAMES[name])


def find_parameter(element, name):
    """Instance parameter, then type parameter. '@NAME' = BuiltInParameter."""
    if name.startswith("@"):
        try:
            bip = getattr(DB.BuiltInParameter, name[1:])
        except AttributeError:
            raise FormulaError(u"no built-in parameter {}".format(name))
        getter = lambda e: e.get_Parameter(bip)
    else:
        getter = lambda e: e.LookupParameter(name)
    parameter = getter(element)
    if parameter is None:
        try:
            element_type = doc.GetElement(element.GetTypeId())
            if element_type is not None:
                parameter = getter(element_type)
        except Exception:
            parameter = None
    return parameter


def read_parameter(parameter, unit):
    storage = parameter.StorageType
    if storage == DB.StorageType.Double:
        raw = parameter.AsDouble()
        if unit:
            return DB.UnitUtils.ConvertFromInternalUnits(raw, unit_id(unit))
        try:
            return DB.UnitUtils.ConvertFromInternalUnits(
                raw, parameter.GetUnitTypeId())
        except Exception:
            return raw
    if storage == DB.StorageType.Integer:
        return float(parameter.AsInteger())
    if storage == DB.StorageType.String:
        text = (parameter.AsString() or u"").strip().replace(",", ".")
        text = re.sub(r"[^0-9.+\-eE]", "", text)
        if not text:
            return 0.0
        return float(text)
    raise FormulaError(u"'{}' is not a number".format(
        parameter.Definition.Name))


class Context(object):
    """Values of one panel or circuit, plus results calculated this run."""

    def __init__(self, element, label, children=None):
        self.element = element
        self.label = label
        self.computed = {}
        self._children = children or []

    def circuits(self):
        return self._children

    def value(self, name, unit):
        key = name.lower()
        if key in self.computed:     # result of an earlier row (its unit)
            return self.computed[key]
        parameter = find_parameter(self.element, name)
        if parameter is None:
            raise FormulaError(u"parameter '{}' not found".format(name))
        return read_parameter(parameter, unit)


def format_value(value, decimals):
    return u"{:.{}f}".format(value, decimals) if decimals is not None \
        else u"{}".format(value)


def write_parameter(parameter, value, unit, decimals):
    if parameter.IsReadOnly:
        raise FormulaError("parameter is read-only")
    if decimals is not None:
        value = round(value, decimals)
    storage = parameter.StorageType
    if storage == DB.StorageType.Double:
        if unit:
            internal = DB.UnitUtils.ConvertToInternalUnits(value,
                                                           unit_id(unit))
        else:
            try:
                internal = DB.UnitUtils.ConvertToInternalUnits(
                    value, parameter.GetUnitTypeId())
            except Exception:
                internal = value
        parameter.Set(internal)
    elif storage == DB.StorageType.Integer:
        parameter.Set(int(round(value)))
    elif storage == DB.StorageType.String:
        parameter.Set(format_value(value, decimals))
    else:
        raise FormulaError("target parameter type is not supported")


# =============================================================================
# Formula sheet
# =============================================================================
class Row(object):
    def __init__(self, number, values):
        values = list(values) + [u""] * (len(COLUMNS) - len(values))
        self.number = number
        self.enabled = values[0].strip().lower() in ("yes", "y", "1", "true",
                                                     "x")
        self.applies = values[1].strip().lower()
        self.target = values[2].strip()
        self.formula_text = values[3].strip()
        unit = values[4].strip().lower()
        self.unit = unit if unit in UNIT_NAMES else None
        self.unit_error = unit and unit not in UNIT_NAMES
        try:
            self.decimals = int(values[5]) if values[5].strip() else None
        except ValueError:
            self.decimals = None
        self.note = values[6]
        self.node = None
        self.error = None
        if self.enabled:
            if self.applies not in ("panel", "circuit"):
                self.error = u"Applies to must be Panel or Circuit"
            elif not self.target:
                self.error = u"no target parameter"
            elif self.unit_error:
                self.error = u"unknown unit '{}' (use {})".format(
                    unit, u", ".join(sorted(UNIT_NAMES)))
            else:
                try:
                    self.node = compile_formula(self.formula_text)
                except FormulaError as error:
                    self.error = u"formula: {}".format(error)


def csv_line(values):
    return u",".join(u'"' + (u"" if v is None else u"{}".format(v))
                     .replace(u'"', u'""') + u'"' for v in values)


def csv_rows(text):
    """Simple CSV reader (quotes, ',' or ';')."""
    first = text.split(u"\n", 1)[0]
    sep = u";" if first.count(u";") > first.count(u",") else u","
    rows, row, field, quoted, i = [], [], [], False, 0
    while i < len(text):
        ch = text[i]
        if quoted:
            if ch == u'"':
                if i + 1 < len(text) and text[i + 1] == u'"':
                    field.append(u'"')
                    i += 1
                else:
                    quoted = False
            else:
                field.append(ch)
        elif ch == u'"':
            quoted = True
        elif ch == sep:
            row.append(u"".join(field))
            field = []
        elif ch == u"\n":
            row.append(u"".join(field))
            rows.append(row)
            row, field = [], []
        elif ch != u"\r":
            field.append(ch)
        i += 1
    if field or row:
        row.append(u"".join(field))
        rows.append(row)
    return rows


def read_sheet(path):
    with io.open(path, "r", encoding="utf-8-sig") as handle:
        rows = csv_rows(handle.read())
    result = []
    for number, values in enumerate(rows, 1):
        if not values or all(not v.strip() for v in values):
            continue
        if values[0].strip().startswith("#") or \
                values[0].strip().lower() == "enabled":
            continue
        result.append(Row(number, values))
    return result


def write_starter(path):
    lines = [csv_line(COLUMNS)]
    lines.append(csv_line([
        u"# Rows run top to bottom. {Parameter} or {Parameter:kVA}. "
        u"Functions: sqrt abs round min max ceil floor if sum_circuits "
        u"max_circuits count_circuits. Never start a formula with '='."]))
    lines += [csv_line(r) for r in STARTER_ROWS]
    with io.open(path, "w", encoding="utf-8-sig") as handle:
        handle.write(u"\n".join(lines) + u"\n")


def get_sheet_path():
    return config.get_option("formula_sheet", u"")


def save_sheet_path(path):
    config.formula_sheet = path
    script.save_config()


# =============================================================================
# Calculation
# =============================================================================
def panel_name(panel):
    parameter = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    if parameter is not None and parameter.AsString():
        return parameter.AsString()
    return element_name(panel)


def collect_panels(name_filter=u""):
    text = (name_filter or u"").strip().lower()
    panels = []
    for panel in DB.FilteredElementCollector(doc) \
            .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment) \
            .WhereElementIsNotElementType():
        try:
            if not isinstance(panel.MEPModel, ElectricalEquipment):
                continue
        except Exception:
            continue
        name = panel_name(panel)
        if text and text not in name.lower():
            continue
        panels.append((name, panel))
    panels.sort(key=lambda p: p[0].lower())
    return panels


def circuit_label(circuit):
    for bip in ("RBS_ELEC_CIRCUIT_NUMBER", "RBS_ELEC_CIRCUIT_NAME"):
        try:
            parameter = circuit.get_Parameter(getattr(DB.BuiltInParameter,
                                                      bip))
            if parameter is not None and parameter.AsString():
                return parameter.AsString()
        except Exception:
            pass
    return u"#{}".format(circuit.Id)


def calculate(rows, name_filter=u"", write=False, results=None):
    """Run the sheet. Returns a list of result dicts:
    panel, circuit, target, value (text), status ('ok' / error)."""
    results = results if results is not None else []
    active = [r for r in rows if r.enabled]
    for row in active:
        if row.error:
            results.append({"panel": u"-", "circuit": u"",
                            "target": row.target or u"?",
                            "value": u"", "status": u"row {}: {}".format(
                                row.number, row.error)})
    active = [r for r in active if not r.error]
    circuit_rows = [r for r in active if r.applies == "circuit"]
    panel_rows = [r for r in active if r.applies == "panel"]

    for name, panel in collect_panels(name_filter):
        children = []
        try:
            systems = list(panel.MEPModel.GetAssignedElectricalSystems())
        except Exception:
            systems = []
        for circuit in systems:
            ctx = Context(circuit, circuit_label(circuit))
            for row in circuit_rows:
                run_row(row, ctx, name, ctx.label, write, results)
            children.append(ctx)
        ctx = Context(panel, name, children)
        for row in panel_rows:
            run_row(row, ctx, name, u"", write, results)
    return results


def run_row(row, ctx, panel_label, circuit_label_text, write, results):
    entry = {"panel": panel_label, "circuit": circuit_label_text,
             "target": row.target, "value": u"", "status": u"ok"}
    try:
        value = evaluate(row.node, ctx)
        if row.decimals is not None:
            value = round(value, row.decimals)
        ctx.computed[row.target.lower()] = value
        entry["value"] = format_value(value, row.decimals) + \
            (u" " + row.unit if row.unit else u"")
        target = find_parameter(ctx.element, row.target)
        if target is None:
            entry["status"] = (
                u"value OK, but '{}' is not on this {} - add it as a shared "
                u"parameter to {}".format(
                    row.target, row.applies,
                    u"Electrical Circuits" if row.applies == "circuit"
                    else u"Electrical Equipment"))
        elif write:
            write_parameter(target, value, row.unit, row.decimals)
    except FormulaError as error:
        entry["status"] = u"{}".format(error)
    except Exception as error:
        entry["status"] = u"error: {}".format(error)
    results.append(entry)


def apply(rows, name_filter=u""):
    """Write the values in one transaction. Returns results."""
    transaction = DB.Transaction(doc, "Panel load calculations")
    transaction.Start()
    try:
        results = calculate(rows, name_filter, write=True)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    return results


def report(results, title):
    ok = [r for r in results if r["status"] == u"ok"]
    bad = [r for r in results if r["status"] != u"ok"]
    output.print_md(u"## {} - {} value(s), {} problem(s)".format(
        title, len(ok), len(bad)))
    if results:
        output.print_table(
            [[r["panel"], r["circuit"], r["target"], r["value"], r["status"]]
             for r in results],
            columns=["Panel", "Circuit", "Target", "Value", "Status"])


# =============================================================================
# Stand-alone button
# =============================================================================
def run():
    bind()
    if doc.IsFamilyDocument:
        forms.alert("Run this in a project.", title=TITLE)
        return
    path = get_sheet_path()
    options = ["Pick a formula sheet (CSV)...",
               "Create a starter formula sheet..."]
    if path and os.path.exists(path):
        options.insert(0, "Use formula sheet: " + os.path.basename(path))
    choice = forms.CommandSwitchWindow.show(
        options, message="Load calculations from an Excel formula sheet")
    if not choice:
        return
    if choice.startswith("Create"):
        new_path = forms.save_file(file_ext="csv",
                                   default_name="Panel load formulas")
        if not new_path:
            return
        write_starter(new_path)
        save_sheet_path(new_path)
        forms.alert(u"Starter sheet saved:\n{}\n\nOpen it in Excel, rename "
                    u"the JAC_EL_ parameters to yours, save as CSV UTF-8, "
                    u"then run this again.".format(new_path), title=TITLE)
        try:
            os.startfile(new_path)
        except Exception:
            pass
        return
    if choice.startswith("Pick"):
        path = forms.pick_file(file_ext="csv")
        if not path:
            return
        save_sheet_path(path)
    rows = read_sheet(path)
    name_filter = forms.ask_for_string(
        default=u"", prompt="Only panels whose name contains (blank = all):",
        title=TITLE) or u""
    preview = calculate(rows, name_filter)
    ok = len([r for r in preview if r["status"] == u"ok"])
    bad = len(preview) - ok
    report(preview, "Preview (nothing written yet)")
    if not ok:
        forms.alert("Nothing to write - see the output window.", title=TITLE)
        return
    if forms.alert(u"{} value(s) ready, {} problem(s) (see output).\n\nWrite "
                   u"the values to the panels and circuits?".format(ok, bad),
                   title=TITLE, yes=True, no=True):
        report(apply(rows, name_filter), "Written")
