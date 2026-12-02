# -*- coding: utf-8 -*-
__title__ = "Load\nCalcs"
__doc__ = ("Calculate your own formulas (diversified load, currents, ...) "
           "from an Excel formula sheet for every panel and circuit, and "
           "write the results to parameters the panel schedules show.")

from panelsched import calc

calc.run()
