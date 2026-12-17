# -*- coding: utf-8 -*-
__title__ = "Cable\nData"
__doc__ = ("Excel cable schedule -> circuits. Reads the CIRCUIT/FEEDER NO. "
           "table (PHASE CABLE SIZE, CABLE TYPE, NO OF RUNS, NO OF CORES, "
           "ECC CABLE SIZE, BREAKER RATING) and writes the values into the "
           "JAC_EL_LS_ parameters of the circuits with that Load Name. "
           "One window with a preview: JAC_EL_LS_ and JCB_LS_P1-Name ... "
           "P8-Load shared parameters on Electrical Circuits and / or "
           "Electrical Equipment, values also to the board each circuit "
           "feeds. INCOMER rows of the Excel go to the board itself "
           "(the schedule's header INCOMER row). Matches cross-checked "
           "(panel tag, circuit no., poles, breaker, loads +/- 1 kW); close "
           "names (90 %) found when nothing differs. Excel does not need to "
           "be installed. One undo step.")

from panelsched import formatcopy

formatcopy.run_cable_import()
