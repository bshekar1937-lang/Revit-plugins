# -*- coding: utf-8 -*-
__title__ = "Load\nData"
__doc__ = ("Excel -> TCL / DEMAND FACTOR / MDL into the electrical "
           "equipment (by Panel Name) and the circuits (by Load Name): "
           "JAC_EL_TCL_kVA, JAC_EL_TCL_kW, JAC_EL_DemandFactor, "
           "JAC_EL_MDL_kVA, JAC_EL_MDL_kW. Reads e.g. the Schematics summary "
           "sheet. Excel does not need to be installed. One undo step.")

from panelsched import formatcopy

formatcopy.run_load_import()
