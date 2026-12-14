# -*- coding: utf-8 -*-
__title__ = "Cable\nData"
__doc__ = ("Excel cable schedule -> circuits. Reads the CIRCUIT/FEEDER NO. "
           "table (PHASE CABLE SIZE, CABLE TYPE, NO OF RUNS, NO OF CORES, "
           "ECC CABLE SIZE, BREAKER RATING) and writes the values into the "
           "JAC_EL_LS_ parameters of the circuits with that Load Name. "
           "Excel does not need to be installed. One undo step.")

from panelsched import formatcopy

formatcopy.run_cable_import()
