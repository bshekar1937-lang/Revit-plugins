# -*- coding: utf-8 -*-
__title__ = "Quick\nPrint"
__doc__ = ("Pick the Revit model(s) and print. Links as saved in the model; "
           "last used printer, print setting, copies and sheet sets. One "
           "confirmation first, with 'Change settings' to pick others.")

from panelsched import batch

batch.quick_print()
