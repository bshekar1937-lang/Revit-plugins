# -*- coding: utf-8 -*-
__title__ = "Circuit\nParameters"
__doc__ = ("Shared parameters for the <Name> cells of the circuit rows "
           "(e.g. <JCB_LS_P1-Name> ... <JCB_LS_P8-Load>) with the settings "
           "of JAC_EL_LS_CableType, on Electrical Circuits + Electrical "
           "Equipment - cells linked, schedules re-applied. One undo step.")

from panelsched import formatcopy

formatcopy.run_cell_params()
