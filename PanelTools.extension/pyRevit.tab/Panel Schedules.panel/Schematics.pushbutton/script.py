# -*- coding: utf-8 -*-
__title__ = "Schematics"
__doc__ = ("Select boards (panels or their panel schedules) and run: the "
           "summary sheet (summary-schematics-<date>.xlsx - feeder, pole, "
           "A, cable, ECC, TCL, MDL, fed from, fault duty, busbar ...) and "
           "a single-line schematic DXF per board for AutoCAD - with your "
           "own blocks from your CAD file (saved as DXF). Nothing in the "
           "model is changed.")

from panelsched import schematic

schematic.run()
