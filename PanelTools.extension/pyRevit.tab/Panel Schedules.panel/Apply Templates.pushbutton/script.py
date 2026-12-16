# -*- coding: utf-8 -*-
__title__ = "Apply\nTemplates"
__doc__ = ("One shot: every board gets the panel schedule template of its "
           "kind (SMDB, MDB, DB, LDB, EMCC ...) - missing schedules created, "
           "others switched or re-applied. One window with a preview, one "
           "undo.")

from panelsched import manager

manager.run_one_shot()
