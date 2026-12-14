# -*- coding: utf-8 -*-
__title__ = "Column\nParameters"
__doc__ = ("Shared parameters like JAC_EL_LS_CableType for the BREAKER "
           "RATING, NO OF RUNS, NO OF CORES, PHASE CABLE SIZE and ECC "
           "CABLE SIZE columns, linked in the templates - values kept. "
           "FAULT DUTY / ELCB are not touched.")

from panelsched import formatcopy

formatcopy.run_params_only()
