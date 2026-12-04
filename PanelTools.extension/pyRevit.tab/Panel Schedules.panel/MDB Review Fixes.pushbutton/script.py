# -*- coding: utf-8 -*-
__title__ = "MDB Review\nFixes"
__doc__ = ("Applies the MDB schedule review comments: headings, panel "
           "location, voltage, IP rating, incomer busbar cells, text "
           "alignment, blank spare/space rows and missing fault duty.")

from panelsched import review

review.show_menu()
