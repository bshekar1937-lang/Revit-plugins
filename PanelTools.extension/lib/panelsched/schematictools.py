# -*- coding: utf-8 -*-
"""Schematics Tools - one button for the whole job, in the JR Tools window:

  1 CABLE DATA   Excel cable schedule -> circuits / boards (JAC_EL_LS_ ...)
  2 LOAD DATA    Excel TCL / DEMAND FACTOR / MDL -> boards / circuits
  3 SCHEMATICS   panel schedules -> summary sheet (Excel) + DXF schematics

The start window shows the three with what each used last; the tool picked
opens its own window. After it has finished the start window comes back.
"""
import os
import traceback

from pyrevit import forms, script

from panelsched import formatcopy, schematic
from panelsched.jrform import JRForm

TOOLS_VERSION = u"2026-12-16 v1 (Cable Data + Load Data + Schematics in one)"
TOOLS_TITLE = u"Schematics Tools"


def _last(config, key, folder=False):
    value = config.get_option(key, u"") or u""
    if not value:
        return u"(not used yet)"
    return value if folder else os.path.basename(value)


def ask_tool():
    """the start window -> 'cable' / 'load' / 'schematics' or None"""
    config = script.get_config()
    form = JRForm(
        u"SCHEMATICS TOOLS",
        u"Cable and load data from Excel into Revit, then the summary sheet "
        u"and single-line schematics for AutoCAD",
        u"CREATE SCHEMATICS", version=TOOLS_VERSION, tool=TOOLS_TITLE,
        width=1100, height=700)
    body = form.card(u"CABLE DATA", u"Excel -> Revit")
    form.note(body, u"The CIRCUIT/FEEDER NO. table of your cable schedule "
                    u"(PHASE CABLE SIZE, CABLE TYPE, NO OF RUNS, NO OF "
                    u"CORES, ECC CABLE SIZE, BREAKER RATING) into the "
                    u"JAC_EL_LS_ parameters of the circuits with that Load "
                    u"Name - and of each board for its own (INCOMING) row.")
    form.buttons(body, [(u"Open Cable Data ...",
                         lambda f: f.finish(u"cable"))], light=True)
    body = form.card(u"LOAD DATA", u"Excel -> Revit")
    form.note(body, u"TCL / DEMAND FACTOR / MDL per board and feeder into "
                    u"the electrical equipment (by Panel Name) and the "
                    u"circuits (by Load Name): JAC_EL_TCL_kVA, "
                    u"JAC_EL_DemandFactor, JAC_EL_MDL_kVA ... - e.g. from "
                    u"the corrected summary sheet.")
    form.buttons(body, [(u"Open Load Data ...",
                         lambda f: f.finish(u"load"))], light=True)
    body = form.card(u"SCHEMATICS", u"Revit -> Excel + DXF", column=1)
    form.note(body, u"Tick the boards: the summary sheet "
                    u"(summary-schematics-<date>.xlsx - feeder, pole, A, "
                    u"cable, ECC, TCL, MDL, fed from, fault duty, busbar) "
                    u"and a single-line schematic DXF per board, with your "
                    u"own CAD blocks. Nothing in the model is changed.")
    form.buttons(body, [(u"Open Schematics ...",
                         lambda f: f.finish(u"schematics"))], light=True)
    body = form.card(u"ORDER", column=1)
    form.note(body, u"1  Cable Data - the cable sizes into Revit\n"
                    u"2  Load Data - TCL / MDL into Revit (optional)\n"
                    u"3  Schematics - read the panel schedules, write the "
                    u"Excel sheet and the DXF\n"
                    u"Each step opens its own window and comes back here.")
    form.preview_box(u"last", u"LAST USED", mono=False)
    form.set_text(u"last", u"\n".join([
        u"Cable Excel:  " + _last(config, "cable_excel"),
        u"Load Excel:  " + _last(config, "load_excel"),
        u"Schematics folder:  " + _last(config, "sch_folder", True),
        u"CAD blocks:  " + _last(config, "sch_library")]))
    form.preview_box(u"versions", u"VERSIONS", mono=False)
    form.set_text(u"versions", u"\n".join([
        u"Schematics " + schematic.VERSION.split(u" (")[0],
        u"Cable / Load Data " + formatcopy.VERSION.split(u" (")[0]]))
    form.status(u"Pick a step - or CREATE SCHEMATICS to go straight to the "
                u"schematics.")
    action = form.show()
    return u"schematics" if action == u"go" else action


def ask_tool_classic():
    names = {u"1  Cable Data (Excel -> Revit)": u"cable",
             u"2  Load Data (Excel -> Revit)": u"load",
             u"3  Schematics (Revit -> Excel + DXF)": u"schematics"}
    picked = forms.CommandSwitchWindow.show(
        sorted(names), message=u"Schematics Tools - pick a step")
    return names.get(picked)


def run():
    output = script.get_output()
    classic = False
    while True:
        tool = None
        if not classic:
            try:
                tool = ask_tool()
            except Exception:
                classic = True
                output.print_md(u"The JR Tools window could not open - the "
                                u"plain dialog is used. {}"
                                .format(TOOLS_VERSION))
                output.print_code(traceback.format_exc())
        if classic:
            tool = ask_tool_classic()
        if not tool:
            return
        if tool == u"cable":
            formatcopy.run_cable_import()
        elif tool == u"load":
            formatcopy.run_load_import()
        else:
            schematic.run()
