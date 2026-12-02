# -*- coding: utf-8 -*-
__title__ = "Bulk Delete\nTemplates"
__doc__ = ("Delete many panel schedule templates at once; used ones can be "
           "skipped or their schedules moved to another template first.")

from panelsched import delete

delete.run_bulk_delete()
